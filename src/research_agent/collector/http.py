"""外部サイトへの HTTP アクセスの共通設定。

requests.Session を使い回すことで、接続の再利用・共通ヘッダー・
リトライ設定を 1 か所で管理する。
"""

from __future__ import annotations

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry


def create_session(user_agent: str) -> requests.Session:
    """リトライ付きの HTTP セッションを作る。

    一時的な障害（429: アクセス過多、5xx: サーバーエラー）のときだけ、
    間隔を空けて最大 2 回まで再試行する。相手サイトに負担をかけないよう回数は控えめ。
    """
    retry = Retry(
        total=2,
        backoff_factor=2,  # 再試行の待ち時間: 2秒, 4秒 …
        status_forcelist=(429, 500, 502, 503, 504),
        allowed_methods=("GET",),
        respect_retry_after_header=True,
    )
    session = requests.Session()
    adapter = HTTPAdapter(max_retries=retry)
    session.mount("https://", adapter)
    session.mount("http://", adapter)
    session.headers.update(
        {
            "User-Agent": user_agent,
            "Accept": "application/rss+xml, application/atom+xml, application/xml;q=0.9, */*;q=0.8",
        }
    )
    return session
