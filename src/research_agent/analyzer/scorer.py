"""第1段階: 記事の選別（スコアリングとテーマ選定）。

処理の流れ:
1. 候補記事が多すぎる場合は、公式情報・新しい順に絞り込む（費用を抑えるため）
2. 記事のメタ情報（タイトル・概要など）だけを AI に渡し、1 回の呼び出しで全件を評価させる
3. AI の出力をコード側で検証・補正する
   - スコアを 1〜5 に丸める / 不明なカテゴリは情報源の既定値に戻す
   - 情報源の信頼性スコアは AI に任せず、設定（official / media）から決める
   - 総合点が基準未満のテーマは、AI が提案しても採用しない（「重要な情報がない日」を判定）

AI の判断とプログラムによる検証を組み合わせることで、AI の気まぐれな出力に振り回されにくくしている。
"""

from __future__ import annotations

import json
import logging
from datetime import datetime, timezone
from pathlib import Path

from research_agent.llm.base import LLMClient
from research_agent.models import (
    AnalysisResult,
    AnalysisSettings,
    Article,
    Category,
    LLMScoringResponse,
    ScoredArticle,
    Scores,
    SelectedTopic,
)
from research_agent.prompts import render_prompt, sanitize_untrusted

logger = logging.getLogger(__name__)

_RELIABILITY_SCORE = {"official": 5, "media": 3}


def _clamp(value: int) -> int:
    return max(1, min(5, int(value)))


def limit_candidates(articles: list[Article], max_candidates: int) -> list[Article]:
    """候補が多すぎる場合に、公式情報 → 公開日が新しい順で上限件数まで絞る。"""
    if len(articles) <= max_candidates:
        return list(articles)
    ordered = sorted(
        articles,
        key=lambda a: (
            a.reliability != "official",
            -(a.published.timestamp() if a.published else 0),
        ),
    )
    logger.info("候補が %d 件あるため、上位 %d 件に絞り込みます", len(articles), max_candidates)
    return ordered[:max_candidates]


def build_scoring_prompt(
    prompts_dir: Path,
    candidates: list[Article],
    categories: list[Category],
    past_topics: list[dict[str, str]],
    settings: AnalysisSettings,
) -> str:
    # 記事は 1 行 1 件の JSON で渡す。URL や ID はトークン節約のため渡さず、番号で対応付ける
    lines = []
    for i, a in enumerate(candidates, start=1):
        item = {
            "index": i,
            "title": a.title,
            "summary": a.summary,
            "source": a.source_name,
            "source_reliability": a.reliability,
            "default_category": a.category,
            "published": a.published.date().isoformat() if a.published else None,
        }
        lines.append(json.dumps(item, ensure_ascii=False))

    categories_text = "\n".join(
        f"- {c.id}（{c.name}）: {', '.join(c.keywords)}" for c in categories
    )
    past_text = (
        "\n".join(f"- {t['date']} [{t['category']}] {t['title']}" for t in past_topics)
        if past_topics
        else "（なし）"
    )

    return render_prompt(
        prompts_dir,
        "article_analysis",
        max_topics=str(settings.max_topics),
        category_ids=", ".join(c.id for c in categories),
        categories=categories_text,
        history_days=str(settings.history_days),
        past_topics=past_text,
        articles=sanitize_untrusted("\n".join(lines)),
    )


def postprocess(
    response: LLMScoringResponse,
    candidates: list[Article],
    categories: list[Category],
    settings: AnalysisSettings,
) -> tuple[list[ScoredArticle], list[SelectedTopic]]:
    """AI の出力を検証し、スコア付き記事と採用テーマに変換する。"""
    valid_categories = {c.id for c in categories}
    w = settings.weights
    weight_sum = w.importance + w.novelty + w.learning_value + w.practical_relevance + w.reliability

    # --- 記事ごとのスコア ---
    scored_by_index: dict[int, ScoredArticle] = {}
    for ev in response.evaluations:
        if not 1 <= ev.index <= len(candidates) or ev.index in scored_by_index:
            continue  # 範囲外の番号・重複評価は無視
        article = candidates[ev.index - 1]
        scores = Scores(
            importance=_clamp(ev.importance),
            novelty=_clamp(ev.novelty),
            learning_value=_clamp(ev.learning_value),
            practical_relevance=_clamp(ev.practical_relevance),
            reliability=_RELIABILITY_SCORE.get(article.reliability, 3),
        )
        total = (
            w.importance * scores.importance
            + w.novelty * scores.novelty
            + w.learning_value * scores.learning_value
            + w.practical_relevance * scores.practical_relevance
            + w.reliability * scores.reliability
        ) / weight_sum
        scored_by_index[ev.index] = ScoredArticle(
            article=article,
            scores=scores,
            total=round(total, 2),
            category=ev.category if ev.category in valid_categories else article.category,
            reason=ev.reason.strip(),
        )

    missing = len(candidates) - len(scored_by_index)
    if missing:
        logger.warning("AI が評価しなかった記事が %d 件あります（選定対象外になります）", missing)

    # --- テーマの採用判定 ---
    topics: list[SelectedTopic] = []
    used_primary: set[int] = set()
    for proposal in response.topics:
        primary = scored_by_index.get(proposal.primary_index)
        if primary is None or proposal.primary_index in used_primary:
            logger.warning("テーマ「%s」は中心記事の番号が不正なため除外します", proposal.title)
            continue
        if primary.total < settings.min_topic_score:
            logger.info(
                "テーマ「%s」は総合点 %.2f が基準 %.2f 未満のため除外します",
                proposal.title, primary.total, settings.min_topic_score,
            )
            continue
        used_primary.add(proposal.primary_index)
        related = [
            candidates[i - 1]
            for i in dict.fromkeys(proposal.related_indices)  # 順序を保ったまま重複除去
            if 1 <= i <= len(candidates) and i != proposal.primary_index
        ]
        topics.append(
            SelectedTopic(
                title=proposal.title.strip(),
                category=proposal.category if proposal.category in valid_categories else primary.category,
                score=primary.total,
                primary=primary.article,
                related=related,
                why_selected=proposal.why_selected.strip(),
                research_questions=[q.strip() for q in proposal.research_questions if q.strip()],
            )
        )

    topics.sort(key=lambda t: t.score, reverse=True)
    scored = sorted(scored_by_index.values(), key=lambda s: s.total, reverse=True)
    return scored, topics[: settings.max_topics]


def analyze_articles(
    llm: LLMClient,
    prompts_dir: Path,
    candidates: list[Article],
    categories: list[Category],
    past_topics: list[dict[str, str]],
    settings: AnalysisSettings,
) -> AnalysisResult:
    """記事の選別を実行する。"""
    candidates = limit_candidates(candidates, settings.max_candidates)
    system = render_prompt(prompts_dir, "system")
    prompt = build_scoring_prompt(prompts_dir, candidates, categories, past_topics, settings)

    response = llm.generate_json(
        role="analysis", system=system, prompt=prompt, schema=LLMScoringResponse
    )
    scored, topics = postprocess(response, candidates, categories, settings)

    return AnalysisResult(
        model=llm.model_name("analysis"),
        analyzed_at=datetime.now(timezone.utc),
        scored=scored,
        selected_topics=topics,
        usage=llm.usage.model_copy(),
    )


def mock_scoring_responder(candidates: list[Article]):
    """--mock 実行用の、決まりきった応答を作る関数を返す（AI を使わない動作確認用）。

    公式情報を 4 点、それ以外を 3 点とし、先頭の公式記事を 1 件だけテーマに選ぶ。
    """

    def respond(_prompt: str) -> dict:
        evaluations = []
        for i, a in enumerate(candidates, start=1):
            s = 4 if a.reliability == "official" else 3
            evaluations.append(
                dict(index=i, importance=s, novelty=s, learning_value=s,
                     practical_relevance=s, category=a.category, reason="モックによる仮評価")
            )
        first_official = next(
            (i for i, a in enumerate(candidates, start=1) if a.reliability == "official"), None
        )
        topics = []
        if first_official:
            a = candidates[first_official - 1]
            topics.append(
                dict(title=f"[MOCK] {a.title}", category=a.category, primary_index=first_official,
                     related_indices=[], why_selected="モックによる仮選定",
                     research_questions=["これは何か", "なぜ登場したか", "どう動くか"])
            )
        return {"evaluations": evaluations, "topics": topics}

    return respond
