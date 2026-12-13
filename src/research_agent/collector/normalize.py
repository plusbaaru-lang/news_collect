"""URL やテキストの正規化。

同じ記事でも、URL に追跡用パラメータ（utm_source 等）が付いていたり、
末尾のスラッシュの有無が違ったりすると、別の記事と誤認してしまう。
そこで URL を一定のルールで「正規化」してから ID（ハッシュ値）を作る。
"""

from __future__ import annotations

import hashlib
import html
import re
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

# 記事の内容に関係しない、アクセス解析用のクエリパラメータ
_TRACKING_PARAMS = {
    "fbclid", "gclid", "mc_cid", "mc_eid", "ref", "ref_src", "sc_channel",
    "sc_campaign", "sc_medium", "sc_content", "sc_country", "sc_geo",
    "sc_outcome", "sc_publisher", "sc_category", "trk", "trkcampaign",
}
_TRACKING_PREFIXES = ("utm_",)


def canonicalize_url(url: str) -> str:
    """URL を正規化する。

    - 前後の空白を除去
    - スキームとホスト名を小文字に統一
    - 追跡用パラメータを削除し、残りのパラメータは名前順に並べ替え
    - フラグメント（# 以降）を削除
    - パス末尾のスラッシュを削除（ルート "/" は除く）
    """
    parts = urlsplit(url.strip())
    query = [
        (k, v)
        for k, v in parse_qsl(parts.query, keep_blank_values=True)
        if k.lower() not in _TRACKING_PARAMS
        and not k.lower().startswith(_TRACKING_PREFIXES)
    ]
    query.sort()
    path = parts.path
    if len(path) > 1 and path.endswith("/"):
        path = path.rstrip("/")
    return urlunsplit(
        (parts.scheme.lower(), parts.netloc.lower(), path, urlencode(query), "")
    )


def article_id(canonical_url: str) -> str:
    """正規化済み URL から記事 ID（16 桁の 16 進数）を作る。"""
    return hashlib.sha256(canonical_url.encode("utf-8")).hexdigest()[:16]


_TAG_RE = re.compile(r"<[^>]+>")
_SPACE_RE = re.compile(r"\s+")


def clean_text(text: str, max_length: int = 500) -> str:
    """フィードの概要から HTML タグを除去し、空白を整えて長さを制限する。

    概要は AI に渡すだけなので、厳密な HTML 解析は不要。
    """
    text = _TAG_RE.sub(" ", text or "")
    text = html.unescape(text)
    text = _SPACE_RE.sub(" ", text).strip()
    if len(text) > max_length:
        text = text[: max_length - 1].rstrip() + "…"
    return text


_TITLE_NORMALIZE_RE = re.compile(r"[\W_]+", re.UNICODE)


def normalize_title(title: str) -> str:
    """タイトル比較用に、記号・空白を除いて小文字化する。"""
    return _TITLE_NORMALIZE_RE.sub("", title or "").lower()
