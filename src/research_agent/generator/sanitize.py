"""AI が生成した文章を、Web サイトに載せても安全な Markdown に整える。

MkDocs は Markdown 中の HTML をそのまま表示するため、AI の出力に
<script> などが混入すると、サイトの閲覧者のブラウザで実行されてしまう恐れがある。
（取得したページに仕込まれた攻撃文を、AI がそのまま書き写すケースを想定）
そこで、コードブロックの外にある "<" をすべて無害な文字表現に置き換える。
"""

from __future__ import annotations

import re
import unicodedata

# ``` で囲まれたコードブロック、または `インラインコード`
_CODE_RE = re.compile(r"(```.*?```|`[^`\n]*`)", re.DOTALL)
# [文字](javascript:...) のような危険なリンク
_DANGEROUS_LINK_RE = re.compile(r"\]\(\s*(?:javascript|data|vbscript|file):[^)]*\)", re.IGNORECASE)
# 見出しレベル 1・2（テンプレート側で使うため、AI の本文では ### 以下に揃える）
_TOP_HEADING_RE = re.compile(r"^#{1,2}(?=\s)", re.MULTILINE)
# 行の途中に書かれてしまった見出し（AI が改行を省略した場合）
_INLINE_HEADING_RE = re.compile(r"(?<=\S)[ \t]+(#{3,6}[ \t])")


def sanitize_markdown(text: str) -> str:
    """コードブロック以外の HTML を無効化し、危険なリンクを除去する。"""
    parts = _CODE_RE.split(text or "")
    for i in range(0, len(parts), 2):  # 偶数番目 = コード以外の部分
        part = parts[i].replace("<", "&lt;")
        part = _DANGEROUS_LINK_RE.sub("](#)", part)
        part = _INLINE_HEADING_RE.sub(r"\n\n\1", part)
        parts[i] = _TOP_HEADING_RE.sub("###", part)
    return "".join(parts).strip()


def sanitize_inline(text: str) -> str:
    """1 行に収めるべきテキスト（タイトル・箇条書きの項目など）用。"""
    return sanitize_markdown(" ".join((text or "").split()))


_MERMAID_TYPES = ("flowchart", "graph", "sequenceDiagram", "classDiagram", "stateDiagram", "erDiagram")
_MERMAID_FORBIDDEN = re.compile(r"^\s*(click|%%\{|style|classDef)\b", re.IGNORECASE)


def sanitize_mermaid(code: str) -> str | None:
    """Mermaid 図のコードを検証する。使えない場合は None。

    - 誤って付けられた ``` を除去
    - 対応する図の種類で始まっているか確認
    - クリック時の動作指定（click）や設定の上書き（%%{init}）など、危険・崩れやすい行を除去
    """
    lines = [l for l in (code or "").strip().splitlines() if not l.strip().startswith("```")]
    lines = [l for l in lines if not _MERMAID_FORBIDDEN.match(l) and "```" not in l]
    if not lines or not lines[0].strip().startswith(_MERMAID_TYPES):
        return None
    return "\n".join(lines)


def slugify(text: str, fallback: str) -> str:
    """ファイル名に使える英小文字・数字・ハイフンだけの文字列にする。"""
    text = unicodedata.normalize("NFKD", text or "").encode("ascii", "ignore").decode()
    slug = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:60].strip("-")
    return slug or fallback


def indent(text: str, spaces: int = 4) -> str:
    """MkDocs の注記ブロック（!!! note 等）の中身は字下げが必要なため。"""
    pad = " " * spaces
    return "\n".join(pad + line if line.strip() else "" for line in text.splitlines())
