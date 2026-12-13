"""Web ページの本文取得（深掘り用）。

- robots.txt（サイト運営者が「機械的な取得を許可するか」を示すファイル）を確認し、禁止されていれば取得しない
- 同じサイトへの連続アクセスは間隔を空ける
- HTML から本文だけを trafilatura で抜き出す（広告・メニュー等を除去）
- 取得した本文はメモリ上で AI に渡すだけで、ファイルには保存しない（著作権への配慮）
"""

from __future__ import annotations

import logging
import re
import time
import warnings
from dataclasses import dataclass, field
from urllib.parse import urlsplit
from urllib.robotparser import RobotFileParser

import requests

# trafilatura の読み込み時に出る「SOCKS プロキシ未対応」の警告は、本システムでは無関係なため抑制する
warnings.filterwarnings("ignore", message=".*SOCKS support.*")
import trafilatura  # noqa: E402

from research_agent.collector.normalize import canonicalize_url

logger = logging.getLogger(__name__)

_MD_LINK_RE = re.compile(r"\]\((https?://[^)\s]+)\)")
_SKIP_EXTENSIONS = (".pdf", ".zip", ".gz", ".png", ".jpg", ".jpeg", ".gif", ".svg", ".mp4", ".mp3")


class FetchError(Exception):
    """ページの取得・本文抽出に失敗したことを表すエラー。"""


@dataclass
class FetchedPage:
    url: str
    title: str
    text: str                          # 抽出した本文（Markdown 形式・文字数制限済み）
    links: list[str] = field(default_factory=list)  # 本文中のリンク（正規化済み）


def host_matches(host: str, domains: list[str]) -> bool:
    """host が domains のいずれか（またはそのサブドメイン）に該当するか。"""
    host = host.lower()
    return any(host == d or host.endswith("." + d) for d in domains)


class PageFetcher:
    def __init__(
        self,
        session: requests.Session,
        *,
        user_agent: str,
        timeout: float,
        max_bytes: int,
        max_chars: int,
        interval_sec: float,
    ) -> None:
        self.session = session
        self.user_agent = user_agent
        self.timeout = timeout
        self.max_bytes = max_bytes
        self.max_chars = max_chars
        self.interval_sec = interval_sec
        self._robots: dict[str, RobotFileParser] = {}
        self._last_access: dict[str, float] = {}

    # --- robots.txt -------------------------------------------------------
    def _robots_for(self, scheme: str, host: str) -> RobotFileParser:
        key = f"{scheme}://{host}"
        if key in self._robots:
            return self._robots[key]
        parser = RobotFileParser()
        try:
            self._wait(host)
            r = self.session.get(f"{key}/robots.txt", timeout=self.timeout)
            if r.status_code in (401, 403):
                parser.disallow_all = True      # アクセス自体を拒否されている
            elif r.status_code >= 400:
                parser.allow_all = True         # robots.txt がない = 制限なし
            else:
                parser.parse(r.text.splitlines())
        except requests.RequestException:
            parser.allow_all = True
        self._robots[key] = parser
        return parser

    def is_allowed(self, url: str) -> bool:
        parts = urlsplit(url)
        return self._robots_for(parts.scheme, parts.netloc).can_fetch(self.user_agent, url)

    # --- アクセス間隔 -------------------------------------------------------
    def _wait(self, host: str) -> None:
        last = self._last_access.get(host)
        if last is not None:
            remaining = self.interval_sec - (time.monotonic() - last)
            if remaining > 0:
                time.sleep(remaining)
        self._last_access[host] = time.monotonic()

    # --- 取得 -------------------------------------------------------------
    def fetch(self, url: str) -> FetchedPage:
        parts = urlsplit(url)
        if parts.scheme not in ("http", "https"):
            raise FetchError(f"対応していない URL です: {url}")
        if parts.path.lower().endswith(_SKIP_EXTENSIONS):
            raise FetchError(f"HTML 以外のファイルは対象外です: {url}")
        if not self.is_allowed(url):
            raise FetchError(f"robots.txt で取得が禁止されています: {url}")

        self._wait(parts.netloc)
        try:
            with self.session.get(
                url, timeout=self.timeout, stream=True, headers={"Accept": "text/html,*/*;q=0.8"}
            ) as r:
                r.raise_for_status()
                content_type = r.headers.get("Content-Type", "")
                if "html" not in content_type:
                    raise FetchError(f"HTML ではありません（{content_type}）: {url}")
                body = self._read_limited(r)
        except requests.RequestException as e:
            raise FetchError(f"取得に失敗: {e}") from e

        # バイト列のまま渡すと、trafilatura が文字コードを正しく判定してくれる
        text = trafilatura.extract(
            body,
            url=url,
            output_format="markdown",
            include_links=True,
            include_comments=False,
            include_tables=True,
            include_images=False,
        )
        if not text or len(text) < 200:
            raise FetchError(f"本文を抽出できませんでした: {url}")

        links = list(
            dict.fromkeys(canonicalize_url(u) for u in _MD_LINK_RE.findall(text))
        )
        title = self._title(body, text, url)
        if len(text) > self.max_chars:
            text = text[: self.max_chars] + "\n\n（以下省略）"
        return FetchedPage(url=url, title=title, text=text, links=links)

    def _read_limited(self, response: requests.Response) -> bytes:
        chunks, size = [], 0
        for chunk in response.iter_content(chunk_size=65536):
            size += len(chunk)
            if size > self.max_bytes:
                raise FetchError(f"ページが大きすぎます（{self.max_bytes} バイト超）")
            chunks.append(chunk)
        return b"".join(chunks)

    @staticmethod
    def _title(body: bytes, text: str, url: str) -> str:
        """ページのタイトル。本文の見出し → HTML のメタ情報 → URL の順に探す。"""
        for line in text.splitlines():
            if line.startswith("# "):
                return line[2:].strip()
        try:
            meta = trafilatura.extract_metadata(body, default_url=url)
            if meta and meta.title:
                return " ".join(meta.title.split())
        except Exception:  # noqa: BLE001 - タイトルが取れなくても処理は続ける
            pass
        return url
