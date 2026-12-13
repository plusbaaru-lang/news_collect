"""Web サイトの一覧ページ生成のテスト。"""

from research_agent.config import PROJECT_ROOT
from research_agent.generator.site_index import build_site_indexes, read_front_matter
from research_agent.models import Category

CATEGORIES = [Category(id="ai", name="AI", keywords=["LLM"]), Category(id="cloud", name="クラウド")]


def _write(path, title, date, **extra):
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = ["---", f'title: "{title}"', f'date: "{date}"']
    lines += [f"{k}: {v}" for k, v in extra.items()]
    path.write_text("\n".join(lines + ["---", "", f"# {title}", ""]), encoding="utf-8")


def _setup(tmp_path):
    (tmp_path / "templates").mkdir()
    (tmp_path / "templates" / "home.md").write_text(
        (PROJECT_ROOT / "templates" / "home.md").read_text(encoding="utf-8"), encoding="utf-8"
    )
    docs = tmp_path / "docs"
    _write(docs / "ai" / "2026-12-12-old.md", "古い資料", "2026-12-12", description='"説明A"', score=4.0)
    _write(docs / "ai" / "2026-12-13-new.md", "新しい [資料]", "2026-12-13", tags='["LLM", "RAG"]')
    _write(docs / "daily-reports" / "2026-12-13.md", "日次レポート 2026-12-13", "2026-12-13",
           description='"今日は | 区切り"')
    return docs


def test_category_index_lists_newest_first(tmp_path):
    docs = _setup(tmp_path)
    build_site_indexes(tmp_path, CATEGORIES)
    ai = (docs / "ai" / "index.md").read_text(encoding="utf-8")
    assert ai.index("2026-12-13-new.md") < ai.index("2026-12-12-old.md")
    assert "[新しい (資料)](2026-12-13-new.md)" in ai     # リンク文字列の [ ] を無害化
    assert "#LLM #RAG" in ai and "説明A" in ai and "重要度 4.00" in ai
    assert "まだ資料はありません" in (docs / "cloud" / "index.md").read_text(encoding="utf-8")


def test_home_and_reports_index(tmp_path):
    docs = _setup(tmp_path)
    build_site_indexes(tmp_path, CATEGORIES)
    home = (docs / "index.md").read_text(encoding="utf-8")
    assert "(ai/2026-12-13-new.md)" in home
    assert "[AI](ai/index.md)（2 件）" in home
    assert "{{" not in home
    reports = (docs / "daily-reports" / "index.md").read_text(encoding="utf-8")
    assert "[日次レポート 2026-12-13](2026-12-13.md)" in reports
    assert "今日は / 区切り" in reports  # 表を壊す | を置き換え


def test_unchanged_files_are_not_rewritten(tmp_path):
    _setup(tmp_path)
    assert build_site_indexes(tmp_path, CATEGORIES) > 0
    assert build_site_indexes(tmp_path, CATEGORIES) == 0


def test_read_front_matter_handles_missing(tmp_path):
    p = tmp_path / "x.md"
    p.write_text("# no front matter", encoding="utf-8")
    assert read_front_matter(p) == {}
