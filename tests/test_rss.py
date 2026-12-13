import pytest

from research_agent.collector.rss import FeedError, parse_feed
from tests.conftest import FIXTURES


def test_parse_rss_filters_and_normalizes(source, now):
    content = (FIXTURES / "sample_rss.xml").read_bytes()
    articles = parse_feed(content, source, now=now, max_items=10, max_age_days=3)

    titles = [a.title for a in articles]
    # 古い記事とタイトルなしの記事は除外、日付なしの記事は残る（末尾に並ぶ）
    assert titles == ["New Managed Kubernetes Feature Released", "Undated Post"]

    first = articles[0]
    assert first.url == "https://example.com/blog/k8s-feature"  # utm_* と末尾 / を除去
    assert first.summary == "We are excited to announce & release..."
    assert first.source_id == "sample"
    assert first.category == "cloud"


def test_parse_atom(source, now):
    content = (FIXTURES / "sample_atom.xml").read_bytes()
    articles = parse_feed(content, source, now=now, max_items=10, max_age_days=3)
    assert len(articles) == 1
    assert articles[0].url == "https://security.example.org/advisory/2026-001"
    assert articles[0].published.isoformat() == "2026-12-12T03:00:00+00:00"


def test_max_items_limit(source, now):
    content = (FIXTURES / "sample_rss.xml").read_bytes()
    articles = parse_feed(content, source, now=now, max_items=1, max_age_days=3)
    assert len(articles) == 1


def test_broken_feed_raises(source, now):
    with pytest.raises(FeedError):
        parse_feed(b"<html>not a feed", source, now=now, max_items=10, max_age_days=3)
