"""コマンドラインの入口。

使い方:
    research-agent collect             # 収集して既読記録を更新
    research-agent collect --dry-run   # 収集結果を表示するだけ（ファイルを一切更新しない）
    research-agent collect -v          # 詳細ログを表示

（`python -m research_agent collect` でも同じ）
"""

from __future__ import annotations

import argparse
import logging
import sys
from datetime import datetime, timezone
from pathlib import Path

from research_agent.collector.dedup import deduplicate
from research_agent.collector.http import create_session
from research_agent.collector.normalize import normalize_title
from research_agent.collector.runner import collect_all
from research_agent.config import (
    PROJECT_ROOT,
    ConfigError,
    load_categories,
    load_settings,
    load_sources,
)
from research_agent.models import Article, CollectResult
from research_agent.storage.state import (
    SeenArticlesStore,
    StateFileError,
    prune_run_logs,
    read_json,
    write_json_atomic,
)

logger = logging.getLogger("research_agent")


def setup_logging(verbose: bool) -> None:
    logging.basicConfig(
        level=logging.DEBUG if verbose else logging.INFO,
        format="%(asctime)s %(levelname)-7s %(name)s: %(message)s",
        datefmt="%H:%M:%S",
        stream=sys.stdout,  # GitHub Actions のログで時系列に読めるよう stdout に統一
    )
    # 外部ライブラリの細かいログは抑制する
    logging.getLogger("urllib3").setLevel(logging.WARNING)


def save_run_log(path: Path, now: datetime, result: CollectResult, candidates: list[Article]) -> None:
    """当日の実行ログを保存する。同じ日に複数回実行した場合は候補を追記する。"""
    previous = read_json(path, default={}).get("candidates", [])
    known_ids = {c["id"] for c in previous}
    merged = previous + [
        a.model_dump(mode="json") for a in candidates if a.id not in known_ids
    ]
    write_json_atomic(
        path,
        {
            "date": now.date().isoformat(),
            "generated_at": now.isoformat(),
            "sources_total": result.sources_total,
            "source_errors": [e.model_dump() for e in result.errors],
            "candidates": merged,
        },
    )


def cmd_collect(args: argparse.Namespace) -> int:
    root: Path = args.root
    config_dir = root / "config"
    data_dir = root / "data"

    settings = load_settings(config_dir)
    categories = load_categories(config_dir)
    sources = load_sources(config_dir, categories)

    now = datetime.now(timezone.utc)
    today = now.date()

    # 1. 収集
    session = create_session(settings.collector.user_agent)
    result = collect_all(sources, session, settings.collector, now)
    logger.info(
        "収集完了: %d/%d 情報源から %d 件（失敗 %d 件）",
        result.sources_total - len(result.errors),
        result.sources_total,
        len(result.articles),
        len(result.errors),
    )

    # 2. 重複排除
    store = SeenArticlesStore(data_dir / "seen_articles.json")
    candidates = deduplicate(
        result.articles,
        store.contains,
        settings.dedup.title_similarity_threshold,
        is_seen_title=store.contains_title,
    )
    logger.info("重複排除後の新規候補: %d 件", len(candidates))

    for a in candidates:
        published = a.published.strftime("%m-%d %H:%M") if a.published else "--"
        logger.debug("  [%s] %s | %s | %s", a.category, published, a.source_id, a.title)

    # 3. 保存（dry-run では何も書き込まない）
    if args.dry_run:
        logger.info("--dry-run のためファイルは更新しません")
    else:
        # 候補だけでなく「重複として除外した記事」も既読にする。
        # そうしないと、次回は相方が既読になった結果、除外した側が新規扱いで復活してしまう。
        for a in result.articles:
            store.add(a.id, a.url, normalize_title(a.title), today)
        pruned = store.prune(today, settings.storage.seen_retention_days)
        store.save()

        runs_dir = data_dir / "runs"
        save_run_log(runs_dir / f"{today.isoformat()}.json", now, result, candidates)
        removed = prune_run_logs(runs_dir, today, settings.storage.run_log_retention_days)
        logger.info(
            "保存しました: 既読 %d 件（期限切れ削除 %d 件）, 実行ログ削除 %d 件",
            len(store), pruned, removed,
        )

    # すべての情報源が失敗した場合はネットワーク障害等の可能性が高いので異常終了にする
    if result.sources_total and len(result.errors) == result.sources_total:
        logger.error("すべての情報源で収集に失敗しました")
        return 1
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="research-agent", description="Personal IT Research Agent")
    parser.add_argument(
        "--root", type=Path, default=PROJECT_ROOT, help="プロジェクトのルートフォルダ（通常は指定不要）"
    )
    parser.add_argument("-v", "--verbose", action="store_true", help="詳細ログを表示する")
    sub = parser.add_subparsers(dest="command", required=True)

    p_collect = sub.add_parser("collect", help="情報源から記事を収集し、重複を排除する")
    p_collect.add_argument("--dry-run", action="store_true", help="ファイルを更新せずに結果だけ表示する")
    p_collect.set_defaults(func=cmd_collect)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    setup_logging(args.verbose)
    try:
        return args.func(args)
    except (ConfigError, StateFileError) as e:
        logger.error("%s", e)
        return 2


if __name__ == "__main__":
    sys.exit(main())
