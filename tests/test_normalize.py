from research_agent.collector.normalize import (
    article_id,
    canonicalize_url,
    clean_text,
    normalize_title,
)


def test_tracking_params_and_fragment_are_removed():
    url = "HTTPS://Example.COM/blog/post/?utm_source=x&b=2&a=1&fbclid=zzz#section"
    assert canonicalize_url(url) == "https://example.com/blog/post?a=1&b=2"


def test_same_article_gets_same_id():
    a = canonicalize_url("https://example.com/post/?utm_campaign=c")
    b = canonicalize_url("https://example.com/post")
    assert article_id(a) == article_id(b)


def test_root_path_slash_is_kept():
    assert canonicalize_url("https://example.com/") == "https://example.com/"


def test_clean_text_strips_html_and_truncates():
    assert clean_text("<p>Hello&nbsp;<b>World</b></p>") == "Hello World"
    long = clean_text("a" * 1000, max_length=10)
    assert len(long) == 10 and long.endswith("…")


def test_normalize_title_ignores_symbols_and_case():
    assert normalize_title("AWS Lambda: New Feature!") == normalize_title("aws lambda new feature")
