"""技術解説資料（Markdown）の組み立て。

AI からは「中身」だけを構造化データで受け取り、見た目（見出し構成・注記・表）は
templates/technical_document.md で決める。こうすることで、
- どの資料も同じ構成になる
- 参考資料の一覧を、AI ではなく実際に取得したページの記録から作れる
- AI の出力を項目ごとに無害化できる
"""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path

from research_agent.generator.sanitize import (
    indent,
    sanitize_inline,
    sanitize_markdown,
    sanitize_mermaid,
    slugify,
)
from research_agent.models import LLMResearchDocument, LLMSection, ResearchSource, SelectedTopic
from research_agent.prompts import render_prompt

_ROLE_LABEL = {"primary": "中心記事", "related": "関連記事", "reference": "追加調査"}
_RELIABILITY_LABEL = {"official": "公式", "media": "二次情報"}


def _bullets(items: list[str], empty: str = "（なし）") -> str:
    lines = [f"- {sanitize_inline(i)}" for i in items if i and i.strip()]
    return "\n".join(lines) or empty


def _sections(sections: list[LLMSection], prefix: str = "") -> str:
    """小見出し付きのセクション群を Markdown にする。"""
    return "\n\n".join(
        f"### {prefix}{sanitize_inline(s.heading).lstrip('#').strip()}\n\n{sanitize_markdown(s.content)}"
        for s in sections
        if s.content.strip()
    )


def _front_matter(doc: LLMResearchDocument, topic: SelectedTopic, day: date, model: str) -> str:
    # JSON の文字列表記は YAML としても正しいため、記号を含むタイトルも安全に書ける
    fields = {
        "title": " ".join(doc.title.split()),
        "description": " ".join(doc.one_line_summary.split()),
        "date": day.isoformat(),
        "category": topic.category,
        "tags": [" ".join(t.split()) for t in doc.tags if t.strip()],
        "score": topic.score,
        "source_url": topic.primary.url,
        "generated_by": model,
    }
    return "\n".join(f"{k}: {json.dumps(v, ensure_ascii=False)}" for k, v in fields.items())


def render_document(
    templates_dir: Path,
    doc: LLMResearchDocument,
    topic: SelectedTopic,
    sources: list[ResearchSource],
    category_name: str,
    model: str,
    day: date,
) -> str:
    mermaid = sanitize_mermaid(doc.architecture_mermaid)
    architecture = (
        f"```mermaid\n{mermaid}\n```" if mermaid else "（図を生成できませんでした）"
    ) + "\n\n" + sanitize_markdown(doc.architecture_explanation)

    glossary = "\n".join(
        f"- **{sanitize_inline(t.term)}**: {sanitize_inline(t.description)}" for t in doc.glossary
    ) or "（なし）"
    related = "\n".join(
        f"- **{sanitize_inline(r.name)}**: {sanitize_inline(r.relation)}" for r in doc.related_technologies
    ) or "（なし）"
    # 解答は折りたたみ（??? = クリックで開く注記ブロック）にして、先に自分で考えられるようにする
    quiz = "\n\n".join(
        f'??? question "Q{i}. {sanitize_inline(q.question).replace(chr(34), "")}"\n'
        f"{indent(sanitize_markdown(q.answer))}"
        for i, q in enumerate(doc.quiz, start=1)
    ) or "（なし）"
    facts = _bullets(
        [f"{f.statement} [{', '.join(f.source_ids)}]" for f in doc.verified_facts]
    )
    references = "| 記号 | 種別 | 資料 |\n|---|---|---|\n" + "\n".join(
        f"| {s.id} | {_ROLE_LABEL[s.role]}・{_RELIABILITY_LABEL[s.reliability]} "
        f"| [{sanitize_inline(s.title).replace('|', '/').replace('[', '(').replace(']', ')')}]({s.url.replace(')', '%29')}) |"
        for s in sources
    )
    meta = (
        f"**カテゴリ**: {category_name}　**作成日**: {day.isoformat()}　"
        f"**重要度スコア**: {topic.score:.2f} / 5　\n"
        f"**選定理由**: {sanitize_inline(topic.why_selected)}"
    )

    return render_prompt(
        templates_dir,
        "technical_document",
        front_matter=_front_matter(doc, topic, day, model),
        title=sanitize_inline(doc.title),
        one_line_summary=indent(sanitize_markdown(doc.one_line_summary)),
        meta=meta,
        glossary=glossary,
        background=sanitize_markdown(doc.background),
        prerequisites=_sections(doc.prerequisites, prefix="前提知識: "),
        mechanism=_sections(doc.mechanism),
        architecture=architecture,
        comparison=sanitize_markdown(doc.comparison),
        pros=_bullets(doc.pros),
        cons=_bullets(doc.cons),
        use_cases=sanitize_markdown(doc.use_cases),
        hands_on=sanitize_markdown(doc.hands_on),
        related_technologies=related,
        quiz=quiz,
        verified_facts=facts,
        inferences=_bullets(doc.inferences),
        unknowns=_bullets(doc.unknowns),
        references=references,
    )


def document_path(docs_dir: Path, category: str, day: date, slug: str, fallback: str) -> Path:
    """保存先のパスを決める（docs/<カテゴリ>/<日付>-<slug>.md）。同名があれば連番を付ける。"""
    base = f"{day.isoformat()}-{slugify(slug, fallback)}"
    path = docs_dir / category / f"{base}.md"
    n = 2
    while path.exists():
        path = docs_dir / category / f"{base}-{n}.md"
        n += 1
    return path
