"""処理の流れ（パイプライン）をまとめたモジュール。

main.py（コマンドライン）から呼ばれ、各モジュールを順番につなぐ「指揮者」の役割を持つ。
個々の処理の中身は collector / analyzer / storage などに任せ、ここでは順序と保存だけを扱う。
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from research_agent.analyzer.researcher import ResearchError, gather_sources, research_topic
from research_agent.analyzer.scorer import analyze_articles
from research_agent.collector.dedup import deduplicate
from research_agent.collector.fetcher import PageFetcher
from research_agent.collector.http import create_session
from research_agent.collector.normalize import normalize_title
from research_agent.collector.runner import collect_all
from research_agent.config import load_categories, load_settings, load_sources
from research_agent.generator.digest import (
    digest_articles,
    generate_digest,
    render_digest,
    should_generate,
)
from research_agent.generator.document import document_path, render_document
from research_agent.generator.site_index import build_site_indexes
from research_agent.llm.base import LLMBudgetExceeded, LLMClient, LLMError
from research_agent.models import (
    AnalysisResult,
    Article,
    Category,
    CollectResult,
    GeneratedDocument,
    Settings,
    SourceConfig,
)
from research_agent.storage.state import (
    SeenArticlesStore,
    TopicHistoryStore,
    prune_run_logs,
    read_json,
    write_json_atomic,
)

logger = logging.getLogger(__name__)


@dataclass
class AppContext:
    """各処理で共通して使う設定とフォルダの場所。"""

    root: Path
    settings: Settings
    categories: list[Category]
    sources: list[SourceConfig]

    @property
    def data_dir(self) -> Path:
        return self.root / "data"

    @property
    def prompts_dir(self) -> Path:
        return self.root / "prompts"

    def today(self, now: datetime) -> date:
        """設定のタイムゾーン（既定: 日本時間）での日付。GitHub Actions は UTC で動くため変換が必要。"""
        return now.astimezone(timezone(timedelta(hours=self.settings.utc_offset_hours))).date()

    def run_log_path(self, day: date) -> Path:
        return self.data_dir / "runs" / f"{day.isoformat()}.json"

    @classmethod
    def load(cls, root: Path) -> "AppContext":
        config_dir = root / "config"
        categories = load_categories(config_dir)
        return cls(
            root=root,
            settings=load_settings(config_dir),
            categories=categories,
            sources=load_sources(config_dir, categories),
        )


# ---------------------------------------------------------------------------
# 収集
# ---------------------------------------------------------------------------
def run_collect(ctx: AppContext, now: datetime, dry_run: bool) -> tuple[CollectResult, list[Article]]:
    settings = ctx.settings
    today = ctx.today(now)

    session = create_session(settings.collector.user_agent)
    result = collect_all(ctx.sources, session, settings.collector, now)
    logger.info(
        "収集完了: %d/%d 情報源から %d 件（失敗 %d 件）",
        result.sources_total - len(result.errors), result.sources_total,
        len(result.articles), len(result.errors),
    )

    store = SeenArticlesStore(ctx.data_dir / "seen_articles.json")
    candidates = deduplicate(
        result.articles,
        store.contains,
        settings.dedup.title_similarity_threshold,
        is_seen_title=store.contains_title,
    )
    logger.info("重複排除後の新規候補: %d 件", len(candidates))
    for a in candidates:
        published = a.published.strftime("%m-%d %H:%M") if a.published else "--"
        logger.debug("  [%s] %s | %s | %s", a.category, published, a.source_id, a.title)

    if dry_run:
        logger.info("--dry-run のため収集結果は保存しません")
        return result, candidates

    # 候補だけでなく「重複として除外した記事」も既読にする。
    # そうしないと、次回は相方が既読になった結果、除外した側が新規扱いで復活してしまう。
    for a in result.articles:
        store.add(a.id, a.url, normalize_title(a.title), today)
    pruned = store.prune(today, settings.storage.seen_retention_days)
    store.save()

    _save_collect_log(ctx.run_log_path(today), today, now, result, candidates)
    removed = prune_run_logs(ctx.data_dir / "runs", today, settings.storage.run_log_retention_days)
    logger.info(
        "保存しました: 既読 %d 件（期限切れ削除 %d 件）, 実行ログ削除 %d 件",
        len(store), pruned, removed,
    )
    return result, candidates


def _save_collect_log(
    path: Path, day: date, now: datetime, result: CollectResult, candidates: list[Article]
) -> None:
    """当日の実行ログに収集結果を保存する。同じ日に複数回実行した場合は候補を追記する。"""
    log = read_json(path, default={})
    previous = log.get("candidates", [])
    known_ids = {c["id"] for c in previous}
    log.update(
        {
            "date": day.isoformat(),
            "generated_at": now.isoformat(),
            "sources_total": result.sources_total,
            "source_errors": [e.model_dump() for e in result.errors],
            "candidates": previous
            + [a.model_dump(mode="json") for a in candidates if a.id not in known_ids],
        }
    )
    write_json_atomic(path, log)


def load_candidates(ctx: AppContext, day: date) -> list[Article]:
    """保存済みの実行ログから、その日の候補記事を読み込む。"""
    path = ctx.run_log_path(day)
    log = read_json(path, default=None)
    if log is None:
        raise FileNotFoundError(f"{path} がありません。先に collect を実行してください")
    return [Article.model_validate(c) for c in log.get("candidates", [])]


# ---------------------------------------------------------------------------
# 選別（第1段階）
# ---------------------------------------------------------------------------
def run_analyze(
    ctx: AppContext, llm: LLMClient, candidates: list[Article], day: date, dry_run: bool
) -> AnalysisResult | None:
    if not candidates:
        logger.info("候補記事がないため、選別をスキップします")
        return None

    history = TopicHistoryStore(ctx.data_dir / "topics.json")
    past_topics = history.recent(day, ctx.settings.analysis.history_days)

    logger.info("AI による選別を開始します（候補 %d 件、過去テーマ %d 件）", len(candidates), len(past_topics))
    result = analyze_articles(
        llm, ctx.prompts_dir, candidates, ctx.categories, past_topics, ctx.settings.analysis
    )
    _log_analysis(result)

    if dry_run:
        logger.info("--dry-run のため選別結果は保存しません")
    else:
        path = ctx.run_log_path(day)
        log = read_json(path, default={"date": day.isoformat()})
        log["analysis"] = result.model_dump(mode="json")
        write_json_atomic(path, log)
        logger.info("選別結果を保存しました: %s", path.relative_to(ctx.root))
    return result


def load_analysis(ctx: AppContext, day: date) -> tuple[AnalysisResult, dict]:
    """保存済みの選別結果と、当日の実行ログ全体を読み込む。"""
    log = read_json(ctx.run_log_path(day), default={})
    if "analysis" not in log:
        raise FileNotFoundError(f"{day} の選別結果がありません。先に analyze を実行してください")
    return AnalysisResult.model_validate(log["analysis"]), log


# ---------------------------------------------------------------------------
# 深掘り（第2段階）と日次レポート
# ---------------------------------------------------------------------------
def run_research(
    ctx: AppContext,
    llm: LLMClient,
    analysis: AnalysisResult,
    day: date,
    *,
    dry_run: bool,
    force: bool = False,
) -> int:
    """選定テーマの解説資料と日次レポートを作る。失敗したテーマ数を返す。"""
    settings = ctx.settings
    docs_dir = ctx.root / "docs"
    templates_dir = ctx.root / "templates"
    cat_name = {c.id: c.name for c in ctx.categories}

    log_path = ctx.run_log_path(day)
    log = read_json(log_path, default={"date": day.isoformat()})
    previous = log.get("research", {}).get("documents", [])
    documents = [GeneratedDocument.model_validate(d) for d in previous]
    done_ids = set() if force else {d.primary_id for d in documents}

    fetcher = PageFetcher(
        create_session(settings.collector.user_agent),
        user_agent=settings.collector.user_agent,
        timeout=settings.collector.request_timeout_sec,
        max_bytes=settings.research.max_page_bytes,
        max_chars=settings.research.max_chars_per_page,
        interval_sec=settings.research.request_interval_sec,
    )
    history = TopicHistoryStore(ctx.data_dir / "topics.json")
    failures = 0

    for topic in analysis.selected_topics:
        if topic.primary.id in done_ids:
            logger.info("テーマ「%s」は作成済みのためスキップします（--force で再作成）", topic.title)
            continue
        try:
            logger.info("テーマ「%s」の情報源を収集します", topic.title)
            sources = gather_sources(topic, fetcher, settings.research)
            logger.info("AI による解説資料の作成を開始します（情報源 %d 件）", len(sources))
            category = cat_name.get(topic.category, topic.category)
            doc = research_topic(llm, ctx.prompts_dir, topic, sources, category)
            markdown = render_document(
                templates_dir, doc, topic, sources, category, llm.model_name("research"), day
            )
        except LLMBudgetExceeded:
            raise
        except (ResearchError, LLMError) as e:
            logger.error("テーマ「%s」の資料作成に失敗しました: %s", topic.title, e)
            failures += 1
            continue

        if dry_run:
            logger.info("--dry-run のため保存しません（%d 文字）", len(markdown))
            continue
        # 作り直し（--force）の場合は、同じテーマの古い資料と履歴を削除してから保存する
        for old in (d for d in documents if d.primary_id == topic.primary.id):
            (ctx.root / old.path).unlink(missing_ok=True)
            history.remove_by_path(old.path)
        path = document_path(docs_dir, topic.category, day, doc.slug, fallback=topic.primary.id)
        rel = path.relative_to(ctx.root).as_posix()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(markdown, encoding="utf-8", newline="\n")
        history.add(title=doc.title, category=topic.category, on=day, doc_path=rel)
        documents = [d for d in documents if d.primary_id != topic.primary.id]
        documents.append(
            GeneratedDocument(
                topic_title=topic.title, primary_id=topic.primary.id,
                category=topic.category, path=rel, sources=sources,
            )
        )
        logger.info("解説資料を保存しました: %s", rel)

    digest_rel = _run_digest(ctx, llm, analysis, day, documents, log, dry_run)
    if digest_rel is False:
        failures += 1
        digest_rel = None

    if not dry_run:
        history.save()
        log["research"] = {
            "documents": [d.model_dump(mode="json") for d in documents],
            "digest": digest_rel,
            "usage": llm.usage.model_dump(),
        }
        write_json_atomic(log_path, log)
        build_site_indexes(ctx.root, ctx.categories)

    u = llm.usage
    logger.info("LLM 使用量（この処理）: %d 回 / 入力 %d / 出力 %d トークン", u.calls, u.input_tokens, u.output_tokens)
    return failures


def _run_digest(ctx, llm, analysis, day, documents, log, dry_run) -> str | None | bool:
    """日次レポートを作る。保存先（相対パス）、作らなかった場合は None、失敗時は False。"""
    settings = ctx.settings.digest
    if not should_generate(analysis, settings):
        logger.info("重要な情報がないため、日次レポートは作成しません")
        return None
    articles = digest_articles(analysis, settings)
    try:
        logger.info("日次レポートを作成します（対象記事 %d 件）", len(articles))
        digest = generate_digest(llm, ctx.prompts_dir, articles, analysis)
    except LLMBudgetExceeded:
        raise
    except LLMError as e:
        logger.error("日次レポートの作成に失敗しました: %s", e)
        return False

    report_dir = ctx.root / "docs" / "daily-reports"
    markdown = render_digest(
        day=day, digest=digest, articles=articles, analysis=analysis, documents=documents,
        categories=ctx.categories, report_dir=report_dir, root=ctx.root, stats=log,
    )
    path = report_dir / f"{day.isoformat()}.md"
    rel = path.relative_to(ctx.root).as_posix()
    if dry_run:
        logger.info("--dry-run のため日次レポートは保存しません（%d 文字）", len(markdown))
        return rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(markdown, encoding="utf-8", newline="\n")
    logger.info("日次レポートを保存しました: %s", rel)
    return rel


def _log_analysis(result: AnalysisResult) -> None:
    logger.info("--- スコア上位 ---")
    for s in result.scored[:10]:
        logger.info("  %.2f [%s] %s — %s", s.total, s.category, s.article.title, s.reason)

    if not result.selected_topics:
        logger.info("本日は深掘りに値するテーマはありませんでした")
    for i, t in enumerate(result.selected_topics, start=1):
        logger.info("=== 選定テーマ %d: %s（%s, %.2f 点）", i, t.title, t.category, t.score)
        logger.info("    理由: %s", t.why_selected)
        logger.info("    中心記事: %s", t.primary.url)
        for r in t.related:
            logger.info("    関連記事: %s", r.url)
        for q in t.research_questions:
            logger.info("    問い: %s", q)
    u = result.usage
    logger.info("LLM 使用量: %d 回 / 入力 %d / 出力 %d トークン", u.calls, u.input_tokens, u.output_tokens)
