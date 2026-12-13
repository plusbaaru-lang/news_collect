"""日次レポートの作成。

重要な情報がない日（深掘りテーマがなく、高評価の記事もない日）はレポートを作らない。
"""

from __future__ import annotations

import json
import logging
import os
from datetime import date
from pathlib import Path

from research_agent.generator.sanitize import sanitize_inline
from research_agent.llm.base import LLMClient
from research_agent.models import (
    AnalysisResult,
    Category,
    DigestSettings,
    GeneratedDocument,
    LLMDigest,
    ScoredArticle,
)
from research_agent.prompts import render_prompt, sanitize_untrusted

logger = logging.getLogger(__name__)


def digest_articles(analysis: AnalysisResult, settings: DigestSettings) -> list[ScoredArticle]:
    """レポート対象の記事（基準点以上の上位記事）。"""
    return [s for s in analysis.scored if s.total >= settings.min_article_score][: settings.max_articles]


def should_generate(analysis: AnalysisResult, settings: DigestSettings) -> bool:
    return bool(analysis.selected_topics) or bool(digest_articles(analysis, settings))


def build_digest_prompt(prompts_dir: Path, articles: list[ScoredArticle], analysis: AnalysisResult) -> str:
    lines = [
        json.dumps(
            {
                "index": i,
                "title": s.article.title,
                "summary": s.article.summary,
                "source": s.article.source_name,
                "category": s.category,
                "score": s.total,
                "evaluation": s.reason,
            },
            ensure_ascii=False,
        )
        for i, s in enumerate(articles, start=1)
    ]
    topics = "\n".join(f"- {t.title}" for t in analysis.selected_topics) or "（なし）"
    return render_prompt(
        prompts_dir, "daily_digest", topics=topics, articles=sanitize_untrusted("\n".join(lines))
    )


def generate_digest(
    llm: LLMClient, prompts_dir: Path, articles: list[ScoredArticle], analysis: AnalysisResult
) -> LLMDigest:
    system = render_prompt(prompts_dir, "system")
    prompt = build_digest_prompt(prompts_dir, articles, analysis)
    return llm.generate_json(role="digest", system=system, prompt=prompt, schema=LLMDigest)


def _link(s: ScoredArticle) -> str:
    title = sanitize_inline(s.article.title).replace("[", "(").replace("]", ")")
    return f"[{title}]({s.article.url.replace(')', '%29')})"


def render_digest(
    *,
    day: date,
    digest: LLMDigest,
    articles: list[ScoredArticle],
    analysis: AnalysisResult,
    documents: list[GeneratedDocument],
    categories: list[Category],
    report_dir: Path,
    root: Path,
    stats: dict,
) -> str:
    cat_name = {c.id: c.name for c in categories}

    def article(index: int) -> ScoredArticle | None:
        return articles[index - 1] if 1 <= index <= len(articles) else None

    out = [
        "---",
        f'title: "日次レポート {day.isoformat()}"',
        f"description: {json.dumps(' '.join(digest.headline.split()), ensure_ascii=False)}",
        f'date: "{day.isoformat()}"',
        "---",
        "",
        f"# 日次レポート {day.isoformat()}",
        "",
        "!!! abstract \"今日のまとめ\"",
        f"    {sanitize_inline(digest.headline)}",
        "",
        "## 今日の重要技術 TOP",
        "",
    ]

    if analysis.selected_topics:
        doc_by_title = {d.topic_title: d for d in documents}
        for i, t in enumerate(analysis.selected_topics, start=1):
            doc = doc_by_title.get(t.title)
            if doc:
                rel = Path(os.path.relpath(root / doc.path, report_dir)).as_posix()
                heading = f"[{sanitize_inline(t.title)}]({rel})"
            else:
                heading = f"{sanitize_inline(t.title)}（解説資料は未作成）"
            out += [
                f"### {i}. {heading}",
                "",
                f"- **カテゴリ**: {cat_name.get(t.category, t.category)}　**スコア**: {t.score:.2f}",
                f"- **選定理由**: {sanitize_inline(t.why_selected)}",
                f"- **元記事**: [{sanitize_inline(t.primary.title)}]({t.primary.url})",
                "",
            ]
    else:
        out += ["本日は深掘りするテーマはありませんでした。", ""]

    def section(title: str, items) -> None:
        out.extend([f"## {title}", ""])
        rows = []
        for item in items:
            s = article(item.index)
            if s:
                rows.append(
                    f"- **{_link(s)}**（{s.article.source_name} / {cat_name.get(s.category, s.category)}）  \n"
                    f"  {sanitize_inline(item.impact)}"
                )
        out.extend(rows or ["（該当なし）"])
        out.append("")

    section("重要なアップデートと実務への影響", digest.important_updates)
    section("注目すべき新技術", digest.new_technologies)

    out += ["## 学習を推奨する技術", ""]
    out += [
        f"- **{sanitize_inline(r.name)}**: {sanitize_inline(r.reason)}" for r in digest.learning_recommendations
    ] or ["（該当なし）"]
    out.append("")

    out += ["## 参考URL（本日の高評価記事）", "", "| スコア | カテゴリ | 記事 | 情報源 |", "|---|---|---|---|"]
    for s in articles:
        out.append(
            f"| {s.total:.2f} | {cat_name.get(s.category, s.category)} | {_link(s).replace('|', '/')} "
            f"| {s.article.source_name}{'' if s.article.reliability == 'official' else '（二次情報）'} |"
        )
    out.append("")

    errors = stats.get("source_errors", [])
    out += [
        "## 収集状況",
        "",
        f"- 情報源: {stats.get('sources_total', 0)} 件（取得失敗 {len(errors)} 件）",
        f"- 新規記事: {len(analysis.scored)} 件を AI が評価",
    ]
    for e in errors:
        out.append(f"- 取得失敗: `{e.get('source_id')}`")
    out += [
        "",
        "!!! note \"\"",
        "    このレポートは AI が自動生成しています。各記事の内容は必ずリンク先で確認してください。",
        "",
    ]
    return "\n".join(out)


def mock_digest_responder():
    def respond(_prompt: str) -> dict:
        return dict(
            headline="モックによる総括です。",
            important_updates=[dict(index=1, impact="モックによる影響の説明")],
            new_technologies=[],
            learning_recommendations=[dict(name="モック技術", reason="モックによる理由")],
        )

    return respond
