"""Web サイトの一覧ページ（トップページ・カテゴリ別一覧・日次レポート一覧）の自動生成。

docs/ 配下の資料ファイル先頭の front matter（--- で囲まれたタイトル・日付などの情報）を読み取り、
新しい順に並べた一覧ページを作る。資料を追加・削除するたびに作り直せばよいので、
一覧を手作業で管理する必要がない。
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from pathlib import Path

import yaml

from research_agent.generator.sanitize import sanitize_inline
from research_agent.models import Category
from research_agent.prompts import render_prompt

logger = logging.getLogger(__name__)

REPORTS_DIR = "daily-reports"
AUTO_GENERATED = "<!-- このページは自動生成されます。手動で編集しないでください（research-agent build-index） -->"


@dataclass
class PageInfo:
    path: Path                  # docs/ からの相対パス
    title: str
    date: str
    description: str = ""
    category: str = ""
    score: float | None = None
    tags: list[str] = field(default_factory=list)


def read_front_matter(path: Path) -> dict:
    """Markdown ファイル先頭の front matter を辞書として読む。なければ空の辞書。"""
    text = path.read_text(encoding="utf-8")
    if not text.startswith("---\n"):
        return {}
    end = text.find("\n---", 4)
    if end == -1:
        return {}
    try:
        data = yaml.safe_load(text[4:end])
    except yaml.YAMLError as e:
        logger.warning("front matter を読めません: %s (%s)", path, e)
        return {}
    return data if isinstance(data, dict) else {}


def _page_info(docs_dir: Path, path: Path) -> PageInfo:
    meta = read_front_matter(path)
    return PageInfo(
        path=path.relative_to(docs_dir),
        title=str(meta.get("title") or path.stem),
        date=str(meta.get("date") or path.stem[:10]),
        description=str(meta.get("description") or ""),
        category=str(meta.get("category") or path.parent.name),
        score=meta.get("score"),
        tags=[str(t) for t in meta.get("tags") or []],
    )


def _pages_in(docs_dir: Path, folder: str) -> list[PageInfo]:
    directory = docs_dir / folder
    if not directory.exists():
        return []
    pages = [_page_info(docs_dir, p) for p in directory.glob("*.md") if p.name != "index.md"]
    return sorted(pages, key=lambda p: (p.date, p.title), reverse=True)


def _link(page: PageInfo, from_dir: Path) -> str:
    """from_dir（docs/ からの相対フォルダ）に置くページから page へのリンク。"""
    target = page.path.as_posix()
    if from_dir.as_posix() not in ("", "."):
        prefix = from_dir.as_posix() + "/"
        target = target[len(prefix):] if target.startswith(prefix) else "../" * len(from_dir.parts) + target
    title = sanitize_inline(page.title).replace("[", "(").replace("]", ")")
    return f"[{title}]({target})"


def _document_entry(page: PageInfo, from_dir: Path, cat_name: dict[str, str], show_category: bool) -> str:
    meta = [f"`{page.date}`"]
    if show_category:
        meta.append(cat_name.get(page.category, page.category))
    if page.score is not None:
        meta.append(f"重要度 {float(page.score):.2f}")
    if page.tags:
        meta.append(" ".join(f"#{sanitize_inline(t)}" for t in page.tags[:5]))
    lines = [f"### {_link(page, from_dir)}", "", "　".join(meta)]
    if page.description:
        lines += ["", sanitize_inline(page.description)]
    return "\n".join(lines)


def render_category_index(category: Category, pages: list[PageInfo]) -> str:
    out = [
        "---",
        f"title: {category.name}",
        "---",
        "",
        AUTO_GENERATED,
        "",
        f"# {category.name}",
        "",
    ]
    if category.keywords:
        out += [f"**扱う技術**: {' / '.join(category.keywords)}", ""]
    if not pages:
        out += ["まだ資料はありません。", ""]
        return "\n".join(out)
    out += [f"技術解説資料 {len(pages)} 件（新しい順）", ""]
    out += [_document_entry(p, Path(category.id), {}, show_category=False) + "\n" for p in pages]
    return "\n".join(out)


def render_reports_index(reports: list[PageInfo]) -> str:
    out = ["---", "title: 日次レポート", "---", "", AUTO_GENERATED, "", "# 日次レポート", ""]
    if not reports:
        return "\n".join(out + ["まだレポートはありません。", ""])
    out += ["| 日付 | 今日のまとめ |", "|---|---|"]
    for r in reports:
        summary = sanitize_inline(r.description).replace("|", "/") or "—"
        out.append(f"| {_link(r, Path(REPORTS_DIR)).replace('|', '/')} | {summary} |")
    out.append("")
    return "\n".join(out)


def render_home(
    templates_dir: Path, categories: list[Category], documents: dict[str, list[PageInfo]], reports: list[PageInfo]
) -> str:
    cat_name = {c.id: c.name for c in categories}
    root = Path(".")
    latest = sorted(
        (p for pages in documents.values() for p in pages), key=lambda p: (p.date, p.title), reverse=True
    )[:10]
    latest_documents = (
        "\n\n".join(_document_entry(p, root, cat_name, show_category=True) for p in latest)
        or "まだ資料はありません。"
    )
    latest_reports = "\n".join(
        f"- {_link(r, root)}" + (f" — {sanitize_inline(r.description)}" if r.description else "")
        for r in reports[:7]
    ) or "まだレポートはありません。"
    category_list = "\n".join(
        f"- [{c.name}]({c.id}/index.md)（{len(documents.get(c.id, []))} 件）" for c in categories
    )
    total = sum(len(v) for v in documents.values())
    return render_prompt(
        templates_dir,
        "home",
        auto_generated=AUTO_GENERATED,
        latest_documents=latest_documents,
        latest_reports=latest_reports,
        category_list=category_list,
        stats=f"技術解説資料 {total} 件 / 日次レポート {len(reports)} 件",
    )


def _write_if_changed(path: Path, content: str) -> bool:
    if path.exists() and path.read_text(encoding="utf-8") == content:
        return False
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8", newline="\n")
    return True


def build_site_indexes(root: Path, categories: list[Category]) -> int:
    """一覧ページをすべて作り直し、内容が変わったファイル数を返す。"""
    docs_dir = root / "docs"
    documents = {c.id: _pages_in(docs_dir, c.id) for c in categories}
    reports = _pages_in(docs_dir, REPORTS_DIR)

    changed = 0
    for c in categories:
        changed += _write_if_changed(docs_dir / c.id / "index.md", render_category_index(c, documents[c.id]))
    changed += _write_if_changed(docs_dir / REPORTS_DIR / "index.md", render_reports_index(reports))
    changed += _write_if_changed(
        docs_dir / "index.md", render_home(root / "templates", categories, documents, reports)
    )
    logger.info("一覧ページを更新しました（変更 %d ファイル）", changed)
    return changed
