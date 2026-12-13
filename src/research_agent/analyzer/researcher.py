"""第2段階: 技術的な深掘り。

処理の流れ:
1. 情報源を集める
   - 中心記事（S1）と、選別で同じテーマとされた関連記事の本文を取得
   - 本文中のリンクのうち「公式ドメイン」に該当するものを、追加で数ページ取得
2. すべての本文を <untrusted_data> で囲んで AI に渡し、解説資料（構造化データ）を生成させる
3. AI の出力を検証する（存在しない出典記号を使った「事実」は推論扱いに格下げ）

参考資料の一覧は「実際に取得できたページ」から機械的に作るため、
AI が URL を捏造しても資料には載らない。
"""

from __future__ import annotations

import logging
from pathlib import Path
from urllib.parse import urlsplit

from research_agent.collector.fetcher import FetchError, PageFetcher, host_matches
from research_agent.llm.base import LLMClient
from research_agent.models import (
    Article,
    LLMResearchDocument,
    ResearchSettings,
    ResearchSource,
    SelectedTopic,
)
from research_agent.prompts import render_prompt, sanitize_untrusted

logger = logging.getLogger(__name__)


class ResearchError(Exception):
    """深掘りに必要な情報が集まらなかったことを表すエラー。"""


def _fetch_article(fetcher: PageFetcher, article: Article, sid: str, role) -> tuple[ResearchSource, list[str]] | None:
    try:
        page = fetcher.fetch(article.url)
    except FetchError as e:
        logger.warning("  [%s] 本文を取得できませんでした: %s", sid, e)
        return None
    logger.info("  [%s] %s（%d 文字）", sid, article.title, len(page.text))
    source = ResearchSource(
        id=sid, url=article.url, title=article.title, role=role,
        reliability=article.reliability, text=page.text,
    )
    return source, page.links


def gather_sources(
    topic: SelectedTopic, fetcher: PageFetcher, settings: ResearchSettings
) -> list[ResearchSource]:
    """テーマの情報源を集める。中心記事が取得できない場合は ResearchError。"""
    sources: list[ResearchSource] = []
    candidate_links: list[str] = []

    def next_id() -> str:
        return f"S{len(sources) + 1}"

    # 1. 中心記事（必須）
    fetched = _fetch_article(fetcher, topic.primary, next_id(), "primary")
    if fetched is None:
        raise ResearchError(f"中心記事の本文を取得できませんでした: {topic.primary.url}")
    sources.append(fetched[0])
    candidate_links.extend(fetched[1])

    # 2. 関連記事
    for article in topic.related[: settings.max_related_articles]:
        fetched = _fetch_article(fetcher, article, next_id(), "related")
        if fetched:
            sources.append(fetched[0])
            candidate_links.extend(fetched[1])

    # 3. 本文中のリンクから公式ページを追加調査
    primary_host = urlsplit(topic.primary.url).netloc.lower()
    allowed = settings.official_domains + [primary_host]
    seen = {s.url for s in sources}
    added = 0
    for url in dict.fromkeys(candidate_links):
        if added >= settings.max_extra_pages:
            break
        if url in seen or not host_matches(urlsplit(url).netloc, allowed):
            continue
        seen.add(url)
        try:
            page = fetcher.fetch(url)
        except FetchError as e:
            logger.info("  追加調査をスキップ: %s", e)
            continue
        sid = next_id()
        logger.info("  [%s] %s（%d 文字）", sid, page.title, len(page.text))
        sources.append(
            ResearchSource(
                id=sid, url=url, title=page.title, role="reference",
                reliability="official", text=page.text,
            )
        )
        added += 1

    return sources


def build_research_prompt(
    prompts_dir: Path, topic: SelectedTopic, sources: list[ResearchSource], category_name: str
) -> str:
    role_label = {"primary": "中心記事", "related": "関連記事", "reference": "追加調査した公式ページ"}
    blocks = []
    for s in sources:
        blocks.append(
            f"### [{s.id}] {role_label[s.role]}（{s.reliability}）\n"
            f"URL: {s.url}\n"
            f"<untrusted_data>\n{sanitize_untrusted(s.text)}\n</untrusted_data>"
        )
    questions = "\n".join(f"- {q}" for q in topic.research_questions) or "- （指定なし）"
    return render_prompt(
        prompts_dir,
        "technical_research",
        topic_title=topic.title,
        category_name=category_name,
        why_selected=topic.why_selected,
        research_questions=questions,
        source_ids=", ".join(s.id for s in sources),
        sources="\n\n".join(blocks),
    )


def validate_document(doc: LLMResearchDocument, sources: list[ResearchSource]) -> LLMResearchDocument:
    """出典記号を検証し、根拠のない「事実」を推論扱いに移す。"""
    valid_ids = {s.id for s in sources}
    facts, inferences = [], list(doc.inferences)
    for fact in doc.verified_facts:
        ids = [i for i in dict.fromkeys(fact.source_ids) if i in valid_ids]
        if ids:
            facts.append(fact.model_copy(update={"source_ids": ids}))
        else:
            logger.warning("出典が確認できない事実を推論扱いにします: %s", fact.statement)
            inferences.append(f"{fact.statement}（出典未確認）")
    return doc.model_copy(update={"verified_facts": facts, "inferences": inferences})


def research_topic(
    llm: LLMClient,
    prompts_dir: Path,
    topic: SelectedTopic,
    sources: list[ResearchSource],
    category_name: str,
) -> LLMResearchDocument:
    system = render_prompt(prompts_dir, "system")
    prompt = build_research_prompt(prompts_dir, topic, sources, category_name)
    doc = llm.generate_json(role="research", system=system, prompt=prompt, schema=LLMResearchDocument)
    return validate_document(doc, sources)


def mock_research_responder():
    """--mock 実行用の解説資料（AI を使わない動作確認用）。"""

    def respond(_prompt: str) -> dict:
        return dict(
            title="[MOCK] モック資料", slug="mock-document",
            one_line_summary="モックによる仮の概要です。",
            glossary=[dict(term="モック", description="テスト用の偽物")],
            background="背景（モック）",
            prerequisites=[dict(heading="前提（モック）", content="前提の説明")],
            mechanism=[dict(heading="仕組み（モック）", content="仕組みの説明")],
            architecture_mermaid='flowchart LR\n  A["入力"] --> B["処理"] --> C["出力"]',
            architecture_explanation="図の説明（モック）",
            comparison="| 項目 | 従来 | 新技術 |\n|---|---|---|\n| 例 | A | B |",
            pros=["利点（モック）"], cons=["欠点（モック）"],
            use_cases="利用シーン（モック）", hands_on="```bash\necho mock\n```",
            related_technologies=[dict(name="関連技術", relation="関係（モック）")],
            quiz=[dict(question="問題（モック）", answer="解答（モック）")],
            verified_facts=[dict(statement="事実（モック）", source_ids=["S1"])],
            inferences=["推論（モック）"], unknowns=["不明点（モック）"], tags=["mock"],
        )

    return respond
