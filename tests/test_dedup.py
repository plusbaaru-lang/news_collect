from datetime import datetime, timezone

from research_agent.collector.dedup import deduplicate
from tests.conftest import make_article


def test_seen_articles_are_excluded():
    articles = [make_article(id="a", title="One"), make_article(id="b", title="Two")]
    result = deduplicate(articles, is_seen=lambda i: i == "a", title_similarity_threshold=0.9)
    assert [a.id for a in result] == ["b"]


def test_same_id_in_batch_is_kept_once():
    articles = [make_article(id="a", title="One"), make_article(id="a", title="One (copy)")]
    result = deduplicate(articles, is_seen=lambda i: False, title_similarity_threshold=0.9)
    assert len(result) == 1


def test_similar_titles_keep_official_source():
    media = make_article(id="m", title="Announcing PostgreSQL 19 Beta 1!", reliability="media")
    official = make_article(id="o", title="Announcing PostgreSQL 19 Beta 1", reliability="official")
    result = deduplicate([media, official], is_seen=lambda i: False, title_similarity_threshold=0.9)
    assert [a.id for a in result] == ["o"]


def test_different_titles_are_kept():
    articles = [
        make_article(id="a", title="Kubernetes 1.36 released"),
        make_article(id="b", title="DuckDB adds new Iceberg support"),
    ]
    result = deduplicate(articles, is_seen=lambda i: False, title_similarity_threshold=0.9)
    assert len(result) == 2


def test_seen_title_from_previous_run_is_excluded():
    """別 URL でも、過去に同じタイトルを見ていれば除外する。"""
    articles = [make_article(id="new-url", title="Kubernetes 1.36 Released!")]
    result = deduplicate(
        articles,
        is_seen=lambda i: False,
        title_similarity_threshold=0.9,
        is_seen_title=lambda t: t == "kubernetes136released",
    )
    assert result == []


def test_dropped_duplicate_does_not_reappear_next_run(tmp_path):
    """回帰テスト: 1 回目に重複として除外した記事が、2 回目に新規扱いで復活しないこと。"""
    from datetime import date

    from research_agent.collector.normalize import normalize_title
    from research_agent.storage.state import SeenArticlesStore

    articles = [
        make_article(id="o", title="PostgreSQL 19 Released", reliability="official"),
        make_article(id="m", title="PostgreSQL 19 Released!", reliability="media"),
    ]
    store = SeenArticlesStore(tmp_path / "seen.json")

    def run() -> list:
        result = deduplicate(articles, store.contains, 0.9, is_seen_title=store.contains_title)
        for a in articles:  # main.py と同じく、収集した全記事を既読にする
            store.add(a.id, a.url, normalize_title(a.title), date(2026, 12, 13))
        return result

    assert [a.id for a in run()] == ["o"]
    assert run() == []


def test_newer_article_wins_among_same_reliability():
    old = make_article(id="old", title="Same title", published=datetime(2026, 12, 1, tzinfo=timezone.utc))
    new = make_article(id="new", title="Same title", published=datetime(2026, 12, 12, tzinfo=timezone.utc))
    result = deduplicate([old, new], is_seen=lambda i: False, title_similarity_threshold=0.9)
    assert [a.id for a in result] == ["new"]
