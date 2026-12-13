"""JSON ファイルによる状態の保存。

GitHub Actions は毎回まっさらな環境で動くため、「どの記事を処理済みか」を
リポジトリ内の JSON に保存し、コミットすることで次回に引き継ぐ。
"""

from __future__ import annotations

import json
import logging
import os
import tempfile
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)


class StateFileError(Exception):
    """状態ファイルが壊れている等で読み込めない場合のエラー。"""


def write_json_atomic(path: Path, data: Any) -> None:
    """JSON を「アトミックに」書き込む。

    まず同じフォルダの一時ファイルに書き込み、成功したら本来のファイル名に置き換える。
    途中で処理が中断しても、元のファイルが中途半端な状態で壊れることがない。
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
            json.dump(data, f, ensure_ascii=False, indent=2, default=str)
            f.write("\n")
        os.replace(tmp_name, path)
    except BaseException:
        Path(tmp_name).unlink(missing_ok=True)
        raise


def read_json(path: Path, default: Any) -> Any:
    """JSON を読み込む。ファイルがなければ default を返す。壊れていればエラー。"""
    if not path.exists():
        return default
    try:
        with path.open(encoding="utf-8") as f:
            return json.load(f)
    except json.JSONDecodeError as e:
        # 黙って空として扱うと、過去記事が大量に「新規」扱いになるため明示的に止める
        raise StateFileError(f"{path} が壊れています（JSON として読めません）: {e}") from e


class SeenArticlesStore:
    """処理済み記事 ID の記録（data/seen_articles.json）。

    形式:
    {"version": 1,
     "articles": {"<記事ID>": {"url": "...", "title_key": "<正規化タイトル>", "first_seen": "YYYY-MM-DD"}}}
    """

    VERSION = 1

    def __init__(self, path: Path) -> None:
        self.path = path
        data = read_json(path, default={"version": self.VERSION, "articles": {}})
        self._articles: dict[str, dict[str, str]] = data.get("articles", {})
        self._title_keys: set[str] = {
            v["title_key"] for v in self._articles.values() if v.get("title_key")
        }

    def __len__(self) -> int:
        return len(self._articles)

    def contains(self, article_id: str) -> bool:
        return article_id in self._articles

    def contains_title(self, title_key: str) -> bool:
        return title_key in self._title_keys

    def add(self, article_id: str, url: str, title_key: str, seen_on: date) -> None:
        if article_id in self._articles:
            return
        self._articles[article_id] = {
            "url": url,
            "title_key": title_key,
            "first_seen": seen_on.isoformat(),
        }
        if title_key:
            self._title_keys.add(title_key)

    def prune(self, today: date, retention_days: int) -> int:
        """保持期間を過ぎた記録を削除し、削除件数を返す。"""
        cutoff = (today - timedelta(days=retention_days)).isoformat()
        old = [k for k, v in self._articles.items() if v.get("first_seen", "") < cutoff]
        for k in old:
            del self._articles[k]
        self._title_keys = {
            v["title_key"] for v in self._articles.values() if v.get("title_key")
        }
        return len(old)

    def save(self) -> None:
        # キー順に並べて保存すると、Git の差分が見やすくなる
        write_json_atomic(
            self.path,
            {"version": self.VERSION, "articles": dict(sorted(self._articles.items()))},
        )


class TopicHistoryStore:
    """深掘り済みテーマの履歴（data/topics.json）。

    同じ技術を何度も深掘りしないよう、選別時に AI へ「過去に扱ったテーマ」として渡す。
    形式: {"version": 1, "topics": [{"date": "YYYY-MM-DD", "title": "...", "category": "...", "doc_path": "..."}]}
    """

    VERSION = 1

    def __init__(self, path: Path) -> None:
        self.path = path
        data = read_json(path, default={"version": self.VERSION, "topics": []})
        self.topics: list[dict[str, str]] = data.get("topics", [])

    def recent(self, today: date, days: int) -> list[dict[str, str]]:
        cutoff = (today - timedelta(days=days)).isoformat()
        return [t for t in self.topics if t.get("date", "") >= cutoff]

    def add(self, *, title: str, category: str, on: date, doc_path: str = "") -> None:
        self.topics.append(
            {"date": on.isoformat(), "title": title, "category": category, "doc_path": doc_path}
        )

    def remove_by_path(self, doc_path: str) -> None:
        """資料を作り直すときに、古い履歴を取り除く。"""
        self.topics = [t for t in self.topics if t.get("doc_path") != doc_path]

    def save(self) -> None:
        write_json_atomic(self.path, {"version": self.VERSION, "topics": self.topics})


def prune_run_logs(runs_dir: Path, today: date, retention_days: int) -> int:
    """data/runs/ の古い実行ログ（YYYY-MM-DD.json）を削除する。"""
    if not runs_dir.exists():
        return 0
    cutoff = today - timedelta(days=retention_days)
    removed = 0
    for f in runs_dir.glob("*.json"):
        try:
            file_date = datetime.strptime(f.stem, "%Y-%m-%d").date()
        except ValueError:
            continue  # 命名規則に合わないファイルは触らない
        if file_date < cutoff:
            f.unlink()
            removed += 1
    return removed
