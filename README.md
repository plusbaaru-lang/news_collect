# Personal IT Research Agent

最新の IT 技術情報を毎日自動で収集・選別し、「その技術は何か／なぜ登場したか／どう動くか」を
理解するための学習資料を生成する、個人用のリサーチエージェントです。

**公開サイト**: https://plusbaaru-lang.github.io/news_collect/

| 文書 | 内容 |
|---|---|
| [OPERATIONS.md](OPERATIONS.md) | 運用上の注意点、手動実行の手順、トラブル対応、今後の改善案 |
| [design/basic-design.md](design/basic-design.md) | 基本設計書（要件、システム構成図、処理の流れ、技術選定、セキュリティ・コスト） |
| [design/detailed-design.md](design/detailed-design.md) | 詳細設計書（モジュール、データ形式、設定項目、処理ルール、CLI、Actions、テスト、拡張手順） |

## 開発状況

| Phase | 内容 | 状態 |
|---|---|---|
| 0 | 開発環境・プロジェクト雛形 | ✅ 完了 |
| 1 | 情報収集（RSS）・重複排除・状態保存 | ✅ 完了 |
| 2 | LLM 抽象化（Gemini）・記事の選別 | ✅ 完了 |
| 3 | 技術的な深掘り・資料生成・日次レポート | ✅ 完了 |
| 4 | MkDocs Material によるサイト化 | ✅ 完了 |
| 5 | GitHub Actions による自動実行・GitHub Pages 公開 | 🚧 設定済み・初回実行待ち |

## セットアップ（Windows / PowerShell）

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1          # 仮想環境を有効化（プロンプトに (.venv) が付く）
pip install -e ".[dev,docs]"          # 本プロジェクトと開発用・サイト生成用ライブラリをインストール
copy .env.example .env                # Phase 2 以降で API キーを記入
```

> `Activate.ps1` の実行がブロックされる場合は、一度だけ
> `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned` を実行してください。

## 使い方

```powershell
python -m research_agent collect --dry-run     # 収集結果を確認するだけ（ファイルは更新しない）
python -m research_agent collect               # 収集して既読記録・実行ログを保存
python -m research_agent -v collect --dry-run  # 候補記事の一覧も表示

python -m research_agent analyze --mock        # AI の代わりにモックで選別（API キー不要・費用ゼロ）
python -m research_agent analyze --dry-run     # Gemini で選別し、結果を表示だけする
python -m research_agent analyze               # Gemini で選別し、data/runs/当日.json に保存

python -m research_agent research --mock       # モックで資料作成の流れを確認
python -m research_agent research              # 選定テーマの解説資料と日次レポートを作成
python -m research_agent research --force      # 作成済みのテーマも作り直す

python -m research_agent run                   # collect → analyze → research を続けて実行（日次処理）
```

終了コード: 0 = 正常 / 1 = 全情報源で収集失敗 / 2 = 設定・データファイルの異常 / 3 = AI 処理の失敗

### AI の設定と費用

- モデルや上限値は `config/settings.yaml` の `llm` / `analysis` で変更できます。
- 1 回の実行あたりの呼び出し回数・トークン数に上限があり、超えると処理を中断します（費用の暴走防止）。
- 選別 1 回（約 80 記事）の実測: 入力 約 1.2 万 / 出力 約 0.7 万トークン ≒ 約 0.02 ドル。
- 深掘り 1 テーマの実測（gemini-3.5-flash-lite）: 入力 約 1.3 万 / 出力 約 0.5 万トークン ≒ 約 0.02 ドル。
- プロンプトは `prompts/`、資料の体裁は `templates/technical_document.md` にあり、コードを変えずに調整できます。

### 生成される資料

- `docs/<カテゴリ>/YYYY-MM-DD-<名前>.md` … 技術解説資料（11 項目のテンプレート）
- `docs/daily-reports/YYYY-MM-DD.md` … 日次レポート（重要な情報がない日は作成しない）
- 参考資料の一覧は、実際に取得できたページの記録から機械的に作成します（AI に URL を書かせない）。
- 深掘りでは、中心記事・関連記事に加え、本文中のリンクのうち `settings.yaml` の `official_domains` に該当するページだけを追加で読みます。robots.txt で禁止されたページは読みません。

## Web サイトの確認

```powershell
python -m mkdocs serve            # http://127.0.0.1:8000 で閲覧（ファイルを変更すると自動で再読み込み）
python -m mkdocs build --strict   # site/ に HTML を生成（警告があればエラーにする）
python -m research_agent build-index  # 一覧ページだけを作り直す（research の最後にも自動実行）
```

- `docs/index.md`、`docs/<カテゴリ>/index.md`、`docs/daily-reports/index.md` は自動生成されます。手で編集しないでください。
- トップページの文章は `templates/home.md`、サイトの設定は `mkdocs.yml` で変更できます。
- Material for MkDocs は 2027-05-05 に保守終了予定です。後継の Zensical は `mkdocs.yml` をそのまま使える互換性があるため、それまでに移行を検討します。

## 自動実行（GitHub Actions）

| ワークフロー | タイミング | 内容 |
|---|---|---|
| `daily-research.yml` | 毎日 7:00（日本時間）、手動実行 | 収集 → 選別 → 深掘り・レポート作成 → `data/`・`docs/` をコミット → サイト公開 |
| `ci.yml` | main への push、Pull Request | テスト（Python 3.12 / 3.14）とサイト生成の確認 → main ならサイト公開 |
| `deploy-pages.yml` | 上の 2 つから呼び出し、手動実行 | サイトを生成して GitHub Pages に公開 |

- 手動実行: GitHub の **Actions** タブ → **Daily research** → **Run workflow**（「モックを使う」にチェックすると API を呼ばずに動作確認できる）
- 必要な設定: Repository secrets に `GEMINI_API_KEY`、Settings → Pages の Source を「GitHub Actions」
- 失敗したとき: Actions タブで赤くなった実行を開き、「収集 → 選別 → 深掘り・レポート作成」のログを確認する

## テスト

```powershell
python -m pytest
```

テストはネットワークを使わず、`tests/fixtures/` のサンプルフィードで動作します。

## 情報源の追加・変更

`config/sources.yaml` に項目を追加するだけです。一時停止は `enabled: false`。
追加後は `python -m pytest`（設定ファイルの検証テストを含む）と `collect --dry-run` で確認してください。

## ディレクトリ構成

```
config/        設定（情報源・カテゴリ・動作パラメータ）
src/research_agent/
  collector/   RSS 取得・URL 正規化・重複排除・Web ページ本文の取得（fetcher.py）
  llm/         LLM 接続の抽象化（base.py）と実装（gemini.py / mock.py）
  analyzer/    AI による選別（scorer.py）と深掘り（researcher.py）
  generator/   Markdown 資料・日次レポートの生成と無害化（sanitize.py）
  storage/     JSON による状態保存
  prompts.py   プロンプトファイルの読み込み
  pipeline.py  処理の流れ（収集 → 選別）
  main.py      コマンドラインの入口
prompts/       AI への指示文（system.md = 共通ルール、article_analysis.md = 選別、
               technical_research.md = 深掘り、daily_digest.md = 日次レポート）
templates/     技術解説資料の体裁
docs/          生成された資料（Phase 4 で Web サイト化）
data/
  seen_articles.json   既読記事の記録（次回実行に引き継ぐ）
  topics.json          深掘り済みテーマの履歴（新規性判定に使用。Phase 3 から記録）
  runs/YYYY-MM-DD.json 実行ごとの候補記事と選別結果（30日保持）
tests/         テストコード
```

## セキュリティ上の注意

- API キーは `.env`（ローカル）または GitHub Secrets（Actions）にのみ保存し、コードやチャットには書かないでください。
- 記事本文はリポジトリに保存しません（著作権への配慮）。保存するのはタイトル・概要・URL などのメタ情報のみです。
