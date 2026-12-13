from research_agent.generator.sanitize import (
    indent,
    sanitize_markdown,
    sanitize_mermaid,
    slugify,
)


def test_html_is_escaped_outside_code():
    text = "危険 <script>alert(1)</script>\n\n```html\n<div>ok</div>\n```\nインライン `<b>` も可"
    out = sanitize_markdown(text)
    assert "<script>" not in out and "&lt;script>" in out
    assert "<div>ok</div>" in out    # コードブロック内はそのまま
    assert "`<b>`" in out            # インラインコードもそのまま


def test_dangerous_links_are_neutralized():
    out = sanitize_markdown("[click](javascript:alert(1)) と [ok](https://example.com)")
    assert "javascript:" not in out
    assert "[ok](https://example.com)" in out


def test_top_level_headings_are_demoted():
    out = sanitize_markdown("# 大見出し\n## 中見出し\n### 小見出し\n```\n# コメント\n```")
    assert out.splitlines()[:3] == ["### 大見出し", "### 中見出し", "### 小見出し"]
    assert "# コメント" in out  # コード内の # は変更しない


def test_mermaid_sanitize():
    code = '```mermaid\nflowchart LR\n  A["x"] --> B["y"]\n  click A "javascript:alert(1)"\n```'
    out = sanitize_mermaid(code)
    assert out == 'flowchart LR\n  A["x"] --> B["y"]'
    assert sanitize_mermaid("これは図ではありません") is None
    assert sanitize_mermaid("") is None


def test_slugify():
    assert slugify("Infire: Disaggregated Prefill!", "x") == "infire-disaggregated-prefill"
    assert slugify("日本語のみ", "fallback-id") == "fallback-id"


def test_indent_keeps_blank_lines_empty():
    assert indent("a\n\nb") == "    a\n\n    b"


def test_inline_headings_are_moved_to_new_line():
    out = sanitize_markdown("段落の終わり。 ### 次の見出し 本文")
    assert out == "段落の終わり。\n\n### 次の見出し 本文"
    assert sanitize_markdown("C# と F# の比較") == "C# と F# の比較"
