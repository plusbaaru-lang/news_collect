"""ページ取得のテスト。ネットワークの代わりに偽の HTTP セッションを使う。"""

import pytest

from research_agent.collector.fetcher import FetchError, PageFetcher, host_matches
from tests.conftest import FIXTURES


class FakeResponse:
    def __init__(self, status=200, body=b"", content_type="text/html; charset=utf-8"):
        self.status_code = status
        self._body = body
        self.headers = {"Content-Type": content_type}
        self.text = body.decode("utf-8", "replace")

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def raise_for_status(self):
        if self.status_code >= 400:
            import requests

            raise requests.HTTPError(f"{self.status_code}")

    def iter_content(self, chunk_size):
        for i in range(0, len(self._body), chunk_size):
            yield self._body[i : i + chunk_size]


class FakeSession:
    def __init__(self, routes):
        self.routes = routes
        self.requested = []

    def get(self, url, **kwargs):
        self.requested.append(url)
        return self.routes.get(url, FakeResponse(status=404))


def _fetcher(routes, **overrides):
    params = dict(user_agent="TestAgent", timeout=5, max_bytes=1_000_000, max_chars=5000, interval_sec=0)
    params.update(overrides)
    return PageFetcher(FakeSession(routes), **params)


ARTICLE = (FIXTURES / "sample_article.html").read_bytes()


def test_extracts_text_and_links():
    page = _fetcher({"https://blog.example.com/post": FakeResponse(body=ARTICLE)}).fetch(
        "https://blog.example.com/post"
    )
    assert "prefill" in page.text
    assert "Cloudflare’s" in page.text  # 文字コードを正しく扱える（文字化けしない）
    assert "Home" not in page.text       # メニューは除去される
    assert "https://docs.example.com/engine/architecture" in page.links
    assert "https://github.com/example/engine" in page.links


def test_robots_txt_disallow_is_respected():
    routes = {
        "https://blog.example.com/robots.txt": FakeResponse(body=b"User-agent: *\nDisallow: /private/\n"),
        "https://blog.example.com/private/post": FakeResponse(body=ARTICLE),
    }
    fetcher = _fetcher(routes)
    with pytest.raises(FetchError, match="robots.txt"):
        fetcher.fetch("https://blog.example.com/private/post")
    assert "https://blog.example.com/private/post" not in fetcher.session.requested


def test_non_html_and_large_pages_are_rejected():
    routes = {
        "https://e.com/data": FakeResponse(body=b"{}", content_type="application/json"),
        "https://e.com/big": FakeResponse(body=ARTICLE),
    }
    with pytest.raises(FetchError, match="HTML"):
        _fetcher(routes).fetch("https://e.com/data")
    with pytest.raises(FetchError, match="大きすぎ"):
        _fetcher(routes, max_bytes=100).fetch("https://e.com/big")
    with pytest.raises(FetchError):
        _fetcher(routes).fetch("https://e.com/file.pdf")


def test_text_is_truncated():
    page = _fetcher({"https://e.com/p": FakeResponse(body=ARTICLE)}, max_chars=250).fetch("https://e.com/p")
    assert page.text.endswith("（以下省略）")


def test_host_matches_subdomains_only():
    assert host_matches("docs.aws.amazon.com", ["aws.amazon.com", "amazon.com"])
    assert host_matches("github.com", ["github.com"])
    assert not host_matches("evilgithub.com", ["github.com"])
