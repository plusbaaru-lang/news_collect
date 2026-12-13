"""収集処理全体と設定ファイルのテスト（ネットワークは使わない）。"""

import pytest

from research_agent.collector.http import create_session
from research_agent.collector.rss import FeedError
from research_agent.collector.runner import collect_all
from research_agent.config import PROJECT_ROOT, ConfigError, load_categories, load_settings, load_sources
from research_agent.models import CollectorSettings, SourceConfig
from tests.conftest import FIXTURES


def test_one_failing_source_does_not_stop_others(now):
    sources = [
        SourceConfig(id="ok", name="OK", url="https://ok.example/feed", category="cloud"),
        SourceConfig(id="ng", name="NG", url="https://ng.example/feed", category="cloud"),
        SourceConfig(id="off", name="Off", url="https://off.example/feed", category="cloud", enabled=False),
    ]

    def fake_fetch(session, url, timeout):
        if "ng." in url:
            raise FeedError("404")
        return (FIXTURES / "sample_rss.xml").read_bytes()

    result = collect_all(sources, create_session("test"), CollectorSettings(), now, fetch=fake_fetch)

    assert result.sources_total == 2  # 無効化した情報源は数えない
    assert [e.source_id for e in result.errors] == ["ng"]
    assert len(result.articles) == 2
    assert all(a.source_id == "ok" for a in result.articles)


def test_project_config_files_are_valid():
    """実際の config/*.yaml が読み込めること（設定ファイル編集時の書き間違いを検出する）。"""
    config_dir = PROJECT_ROOT / "config"
    load_settings(config_dir)
    categories = load_categories(config_dir)
    sources = load_sources(config_dir, categories)
    assert sources, "情報源が 1 件も定義されていません"


def test_unknown_category_is_rejected(tmp_path):
    (tmp_path / "categories.yaml").write_text("categories:\n  - {id: cloud, name: Cloud}\n", encoding="utf-8")
    (tmp_path / "sources.yaml").write_text(
        "sources:\n  - {id: x, name: X, url: 'https://x', category: unknown}\n", encoding="utf-8"
    )
    with pytest.raises(ConfigError):
        load_sources(tmp_path, load_categories(tmp_path))


def test_today_uses_japan_time():
    """UTC 22:00 は日本時間の翌朝 7:00。資料の日付は日本時間で数える。"""
    from datetime import date, datetime, timezone

    from research_agent.pipeline import AppContext

    ctx = AppContext.load(PROJECT_ROOT)
    assert ctx.today(datetime(2026, 12, 13, 22, 0, tzinfo=timezone.utc)) == date(2026, 12, 14)
    assert ctx.today(datetime(2026, 12, 13, 14, 59, tzinfo=timezone.utc)) == date(2026, 12, 13)
