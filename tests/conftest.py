"""テスト共通の部品（pytest の fixture）。"""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

import pytest

from research_agent.models import Article, SourceConfig

FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture
def now() -> datetime:
    """テストの「現在時刻」を固定する（実行日によって結果が変わらないように）。"""
    return datetime(2026, 12, 13, 0, 0, tzinfo=timezone.utc)


@pytest.fixture
def source() -> SourceConfig:
    return SourceConfig(
        id="sample", name="Sample", url="https://example.com/feed", category="cloud"
    )


def make_article(**overrides) -> Article:
    """テスト用の Article を簡単に作るヘルパー。"""
    base = dict(
        id="id1",
        url="https://example.com/a",
        title="Title",
        summary="",
        published=datetime(2026, 12, 12, tzinfo=timezone.utc),
        source_id="s",
        source_name="S",
        category="cloud",
        reliability="official",
    )
    base.update(overrides)
    return Article(**base)
