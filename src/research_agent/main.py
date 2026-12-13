"""コマンドラインの入口。

使い方（`python -m research_agent <コマンド>`）:
    collect                  情報源から収集し、既読記録と当日の実行ログを保存
    analyze                  当日の候補記事を AI で選別し、結果を実行ログに保存
    research                 選定テーマの解説資料（docs/<カテゴリ>/）と日次レポートを作成
    build-index              Web サイトの一覧ページを作り直す（research の最後にも自動実行）
    run                      collect → analyze → research を続けて実行（日次処理用）

共通オプション:
    -v / --verbose           詳細ログを表示
各コマンドのオプション:
    --dry-run                ファイルを一切更新しない
    --mock                   AI の代わりにモック（偽物）を使う。API キー不要・費用ゼロ
    --date YYYY-MM-DD        analyze で対象日を指定（既定は今日）
"""

from __future__ import annotations

import argparse
import logging
import sys
from datetime import date, datetime, timezone
from pathlib import Path

from dotenv import load_dotenv

from research_agent.analyzer.researcher import mock_research_responder
from research_agent.analyzer.scorer import mock_scoring_responder
from research_agent.config import PROJECT_ROOT, ConfigError
from research_agent.generator.digest import mock_digest_responder
from research_agent.generator.site_index import build_site_indexes
from research_agent.llm import LLMClient, LLMError, create_llm_client
from research_agent.llm.mock import MockLLMClient
from research_agent.models import Article, LLMDigest, LLMResearchDocument, LLMScoringResponse
from research_agent.pipeline import (
    AppContext,
    load_analysis,
    load_candidates,
    run_analyze,
    run_collect,
    run_research,
)
from research_agent.prompts import PromptError
from research_agent.storage.state import StateFileError

logger = logging.getLogger("research_agent")


def setup_logging(verbose: bool) -> None:
    # Windows では出力先によって文字コードが cp932（Shift-JIS）になり、
    # 記事タイトル中の記号などで書き込みエラーになるため UTF-8 に統一する
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    logging.basicConfig(
        level=logging.DEBUG if verbose else logging.INFO,
        format="%(asctime)s %(levelname)-7s %(name)s: %(message)s",
        datefmt="%H:%M:%S",
        stream=sys.stdout,  # GitHub Actions のログで時系列に読めるよう stdout に統一
    )
    # 外部ライブラリの細かいログは抑制する
    for name in ("urllib3", "httpx", "httpx2", "httpcore", "google_genai"):
        logging.getLogger(name).setLevel(logging.WARNING)


def _make_llm(ctx: AppContext, use_mock: bool, candidates: list[Article] | None = None) -> LLMClient:
    if use_mock:
        logger.info("モック LLM を使用します（API は呼び出しません）")
        return MockLLMClient(
            {
                LLMScoringResponse: mock_scoring_responder(candidates or []),
                LLMResearchDocument: mock_research_responder(),
                LLMDigest: mock_digest_responder(),
            }
        )
    return create_llm_client(ctx.settings.llm)


# ---------------------------------------------------------------------------
# 各コマンド
# ---------------------------------------------------------------------------
def cmd_collect(ctx: AppContext, args: argparse.Namespace) -> int:
    result, _ = run_collect(ctx, datetime.now(timezone.utc), args.dry_run)
    return _collect_exit_code(result.sources_total, len(result.errors))


def cmd_analyze(ctx: AppContext, args: argparse.Namespace) -> int:
    day = args.date or ctx.today(datetime.now(timezone.utc))
    candidates = load_candidates(ctx, day)
    llm = _make_llm(ctx, args.mock, candidates)
    run_analyze(ctx, llm, candidates, day, args.dry_run)
    return 0


def cmd_research(ctx: AppContext, args: argparse.Namespace) -> int:
    day = args.date or ctx.today(datetime.now(timezone.utc))
    analysis, _ = load_analysis(ctx, day)
    llm = _make_llm(ctx, args.mock)
    failures = run_research(ctx, llm, analysis, day, dry_run=args.dry_run, force=args.force)
    return 3 if failures else 0


def cmd_build_index(ctx: AppContext, args: argparse.Namespace) -> int:
    build_site_indexes(ctx.root, ctx.categories)
    return 0


def cmd_run(ctx: AppContext, args: argparse.Namespace) -> int:
    now = datetime.now(timezone.utc)
    day = ctx.today(now)
    result, candidates = run_collect(ctx, now, args.dry_run)
    code = _collect_exit_code(result.sources_total, len(result.errors))
    if code:
        return code
    # 当日の候補すべて（同日の過去実行分を含む）を選別対象にする。dry-run では今回分のみ
    if not args.dry_run:
        candidates = load_candidates(ctx, day)
    # 選別・深掘りで同じ LLM クライアントを使い、利用上限を実行全体で共有する
    llm = _make_llm(ctx, args.mock, candidates)
    analysis = run_analyze(ctx, llm, candidates, day, args.dry_run)
    if analysis is None:
        return 0
    failures = run_research(ctx, llm, analysis, day, dry_run=args.dry_run)
    return 3 if failures else 0


def _collect_exit_code(total: int, errors: int) -> int:
    # すべての情報源が失敗した場合はネットワーク障害等の可能性が高いので異常終了にする
    if total and errors == total:
        logger.error("すべての情報源で収集に失敗しました")
        return 1
    return 0


# ---------------------------------------------------------------------------
# 引数の定義
# ---------------------------------------------------------------------------
def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="research-agent", description="Personal IT Research Agent")
    parser.add_argument(
        "--root", type=Path, default=PROJECT_ROOT, help="プロジェクトのルートフォルダ（通常は指定不要）"
    )
    parser.add_argument("-v", "--verbose", action="store_true", help="詳細ログを表示する")
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("collect", help="情報源から記事を収集し、重複を排除する")
    p.add_argument("--dry-run", action="store_true", help="ファイルを更新せずに結果だけ表示する")
    p.set_defaults(func=cmd_collect)

    p = sub.add_parser("analyze", help="当日の候補記事を AI で選別する")
    p.add_argument("--date", type=date.fromisoformat, help="対象日（YYYY-MM-DD）。既定は今日（日本時間）")
    p.add_argument("--mock", action="store_true", help="AI の代わりにモックを使う")
    p.add_argument("--dry-run", action="store_true", help="結果を保存しない")
    p.set_defaults(func=cmd_analyze)

    p = sub.add_parser("research", help="選定テーマの解説資料と日次レポートを作成する")
    p.add_argument("--date", type=date.fromisoformat, help="対象日（YYYY-MM-DD）。既定は今日（日本時間）")
    p.add_argument("--mock", action="store_true", help="AI の代わりにモックを使う")
    p.add_argument("--dry-run", action="store_true", help="資料を保存しない")
    p.add_argument("--force", action="store_true", help="作成済みのテーマも作り直す")
    p.set_defaults(func=cmd_research)

    p = sub.add_parser("build-index", help="Web サイトの一覧ページ（トップ・カテゴリ別・日次レポート）を作り直す")
    p.set_defaults(func=cmd_build_index)

    p = sub.add_parser("run", help="収集 → 選別 → 深掘り・レポート作成 を続けて実行する")
    p.add_argument("--mock", action="store_true", help="AI の代わりにモックを使う")
    p.add_argument("--dry-run", action="store_true", help="ファイルを更新しない")
    p.set_defaults(func=cmd_run)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    setup_logging(args.verbose)
    # .env があれば環境変数として読み込む。既に設定済みの環境変数（GitHub Secrets 等）は上書きしない
    load_dotenv(args.root / ".env", override=False)
    try:
        ctx = AppContext.load(args.root)
        return args.func(ctx, args)
    except (ConfigError, StateFileError, PromptError, FileNotFoundError) as e:
        logger.error("%s", e)
        return 2
    except LLMError as e:
        logger.error("AI の処理に失敗しました: %s", e)
        return 3


if __name__ == "__main__":
    sys.exit(main())
