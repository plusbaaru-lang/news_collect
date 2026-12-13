# Personal IT Research Agent

最新の IT 技術情報を毎日自動で収集・選別し、「その技術は何か／なぜ登場したか／どう動くか」を
理解するための学習資料を生成する、個人用のリサーチエージェントです。

## 開発状況

| Phase | 内容 | 状態 |
|---|---|---|
| 0 | 開発環境・プロジェクト雛形 | ✅ 完了 |
| 1 | 情報収集（RSS）・重複排除・状態保存 | ✅ 完了 |
| 2 | LLM 抽象化（Gemini）・記事の選別 | 未着手 |
| 3 | 技術的な深掘り・資料生成・日次レポート | 未着手 |
| 4 | MkDocs Material によるサイト化 | 未着手 |
| 5 | GitHub Actions による自動実行・GitHub Pages 公開 | 未着手 |

## セットアップ（Windows / PowerShell）

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1          # 仮想環境を有効化（プロンプトに (.venv) が付く）
pip install -e ".[dev]"               # 本プロジェクトと開発用ライブラリをインストール
copy .env.example .env                # Phase 2 以降で API キーを記入
```

> `Activate.ps1` の実行がブロックされる場合は、一度だけ
> `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned` を実行してください。

## 使い方

```powershell
python -m research_agent collect --dry-run   # 収集結果を確認するだけ（ファイルは更新しない）
python -m research_agent collect             # 収集して既読記録・実行ログを保存
python -m research_agent -v collect --dry-run  # 候補記事の一覧も表示
```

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
  collector/   RSS 取得・URL 正規化・重複排除
  storage/     JSON による状態保存
  main.py      コマンドラインの入口
data/
  seen_articles.json   既読記事の記録（次回実行に引き継ぐ）
  runs/YYYY-MM-DD.json 実行ごとの候補記事ログ（30日保持）
tests/         テストコード
```

## セキュリティ上の注意

- API キーは `.env`（ローカル）または GitHub Secrets（Actions）にのみ保存し、コードやチャットには書かないでください。
- 記事本文はリポジトリに保存しません（著作権への配慮）。保存するのはタイトル・概要・URL などのメタ情報のみです。
