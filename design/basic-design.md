# 基本設計書 — Personal IT Research Agent

| 項目 | 内容 |
|---|---|
| 文書 | 基本設計書 |
| 対象システム | Personal IT Research Agent（リポジトリ: `plusbaaru-lang/news_collect`） |
| 版 | 1.0（Phase 1〜5 実装時点） |
| 作成日 | 2026-12-13 |
| 関連文書 | [詳細設計書](detailed-design.md) / [運用メモ](../OPERATIONS.md) / [README](../README.md) |

---

## 1. システムの目的

毎日自動で IT 関連の公式ブログ・技術記事を収集し、AI で重要な技術を選んで深く調査し、
**「その技術は何か・なぜ登場したか・どう動くか・従来技術と何が違うか」**を理解できる学習資料を生成する。
生成した資料は Web サイトとして公開し、PC やスマートフォンから閲覧できる個人用の技術ライブラリとする。

ニュースを大量に要約することは目的としない。1 日 1〜2 テーマを深く掘り下げることを優先する。

---

## 2. 要件

### 2.1 機能要件

| No. | 要件 | 実装状況 |
|---|---|---|
| F-1 | 公式ブログ・技術記事・RSS から情報を自動収集する | ✅ RSS / Atom（20 情報源） |
| F-2 | 収集した情報の重複を排除する | ✅ URL 正規化＋タイトル類似度 |
| F-3 | AI で重要度・新規性・学習価値・実務関連性・信頼性を評価する | ✅ |
| F-4 | 重要な技術について追加調査と技術的な深掘りを行う | ✅ 中心記事・関連記事・公式ページを参照 |
| F-5 | 技術解説資料を Markdown で生成する（11 項目のテンプレート） | ✅ |
| F-6 | 日次レポートを生成する（重要な情報がない日は生成しない） | ✅ |
| F-7 | 生成した資料を GitHub に保存する | ✅ GitHub Actions が自動コミット |
| F-8 | MkDocs Material で Web サイト化する | ✅ |
| F-9 | GitHub Pages で Web 公開する | ✅ |
| F-10 | PWA 化してスマートフォンからアプリのように使う | 未（将来） |
| F-11 | 情報源を設定ファイルで追加・変更できる | ✅ `config/sources.yaml` |
| F-12 | REST API の情報源（NVD、CISA KEV など） | 未（将来） |

### 2.2 非機能要件

| 区分 | 要件 | 対応方針 |
|---|---|---|
| コスト | LLM 費用は月 500〜1,000 円以内を目標 | 2 段階処理（安いモデルで選別 → 上位モデルで深掘り）、1 回の実行あたりの利用上限 |
| コスト | 可能な限り無料のサービスを使う | GitHub Actions / Pages（Public リポジトリは無料）、OSS ライブラリ |
| インフラ | 初期段階では AWS・DB を使わない | サーバーレス（GitHub Actions）、状態は JSON ファイル |
| 拡張性 | LLM を Claude / Bedrock に切り替え可能にする | LLM 接続部分を抽象化（`LLMClient`） |
| セキュリティ | API キーをコードに書かない | 環境変数（ローカル: `.env`、Actions: Secrets） |
| セキュリティ | 取得した Web ページ内の命令に従わない | 信頼できないデータとして隔離して AI に渡す |
| 品質 | 推測で断定しない。事実と推論を区別する | 出典記号の必須化と検証、参考資料は実取得ページから機械生成 |
| 法令・規約 | 外部サイトの利用条件を守る | robots.txt の遵守、アクセス間隔、本文を保存しない |
| 保守性 | 初心者でも理解・保守できる | 責務ごとのモジュール分割、日本語コメント、テスト、プロンプトのファイル分離 |
| 可用性 | 一部の失敗で全体を止めない | 情報源単位・テーマ単位で失敗を隔離 |

---

## 3. システム構成

### 3.1 システム構成図

```mermaid
flowchart LR
    subgraph Sources["外部の情報源"]
        RSS["公式ブログ・技術メディアの RSS / Atom<br/>（AWS, Azure, Google Cloud, K8s, JPCERT など 20 件）"]
        WEB["記事本文・公式ドキュメントの Web ページ"]
    end

    subgraph GitHub["GitHub（無料枠）"]
        subgraph Actions["GitHub Actions"]
            DAILY["daily-research.yml<br/>毎日 7:00 JST"]
            CI["ci.yml<br/>push 時"]
            DEPLOY["deploy-pages.yml<br/>サイト生成・公開"]
        end
        REPO[("リポジトリ news_collect<br/>コード / 設定 / data/*.json / docs/*.md")]
        SECRET["Secrets<br/>GEMINI_API_KEY"]
        PAGES["GitHub Pages<br/>静的 Web サイト"]
    end

    GEMINI["Google Gemini API<br/>flash-lite: 選別・レポート<br/>flash: 深掘り"]
    USER["利用者<br/>PC / スマートフォンのブラウザ"]
    DEV["開発者 PC<br/>VS Code + Claude Code"]

    DAILY -->|"RSS 取得"| RSS
    DAILY -->|"本文取得（robots.txt 遵守）"| WEB
    DAILY -->|"評価・資料生成"| GEMINI
    SECRET -.->|"環境変数で渡す"| DAILY
    DAILY -->|"結果をコミット"| REPO
    DAILY --> DEPLOY
    CI --> DEPLOY
    REPO --> DEPLOY
    DEPLOY -->|"HTML を公開"| PAGES
    USER -->|"閲覧・検索"| PAGES
    DEV -->|"git push"| REPO
    REPO -->|"push で起動"| CI
```

### 3.2 構成要素の役割

| 構成要素 | 役割 | 選定理由 |
|---|---|---|
| GitHub Actions | 日次処理の定期実行、テスト、サイト公開 | Public リポジトリなら無料。サーバーの管理が不要 |
| GitHub リポジトリ | コード・設定・状態（JSON）・生成資料の保存 | Actions の実行環境は毎回初期化されるため、状態をリポジトリにコミットして引き継ぐ。履歴が残り復元も容易 |
| GitHub Pages | 静的 Web サイトの公開 | 無料・HTTPS 対応・Actions から直接公開できる |
| Google Gemini API | 記事の評価、技術解説資料・日次レポートの生成 | 低価格なモデルがあり、構造化出力（JSON スキーマ指定）に対応 |
| MkDocs Material | Markdown から Web サイトを生成 | 検索（日本語対応）・スマホ対応・Mermaid 図・折りたたみ表示がプラグインなしで使える |

---

## 4. 処理概要

### 4.1 日次処理の流れ

```mermaid
sequenceDiagram
    autonumber
    participant GA as GitHub Actions
    participant APP as research_agent
    participant SRC as RSS / Web
    participant LLM as Gemini API
    participant REPO as リポジトリ
    participant WEB as GitHub Pages

    GA->>APP: python -m research_agent run（毎日 7:00 JST）
    Note over APP: ① 収集
    APP->>SRC: 20 情報源の RSS を取得
    APP->>APP: URL 正規化・重複排除（既読記録と照合）
    Note over APP: ② 選別（第1段階）
    APP->>LLM: 候補記事のタイトル・概要（全件を 1 回で）
    LLM-->>APP: 各記事のスコア＋深掘りテーマ案
    APP->>APP: 検証・総合点計算・基準点未満は不採用
    Note over APP: ③ 深掘り（第2段階、テーマごと）
    APP->>SRC: 中心記事・関連記事・公式ページの本文を取得
    APP->>LLM: 本文（信頼できないデータとして隔離）
    LLM-->>APP: 11 項目の解説資料（構造化データ）
    APP->>APP: 出典の検証・無害化・Markdown 化
    Note over APP: ④ 日次レポート・一覧ページ
    APP->>LLM: 高評価記事の一覧
    LLM-->>APP: 総括・重要アップデート・学習推奨
    APP->>APP: docs/ に資料・レポート・一覧ページを保存
    GA->>REPO: data/・docs/ をコミット
    GA->>WEB: mkdocs build → Pages に公開
```

### 4.2 機能一覧

| 機能 | 概要 | 主なモジュール |
|---|---|---|
| 収集 | RSS / Atom を取得し、記事のメタ情報（タイトル・概要・URL・公開日）を抽出 | `collector/rss.py`, `collector/runner.py` |
| 重複排除 | URL 正規化とタイトル比較で、既読記事と同一話題を除外 | `collector/normalize.py`, `collector/dedup.py` |
| 選別 | AI が全候補を 4 観点で採点し、深掘りテーマを最大 2 件選定 | `analyzer/scorer.py` |
| 深掘り | 本文と公式ページを読み、AI が解説資料を生成 | `collector/fetcher.py`, `analyzer/researcher.py` |
| 資料生成 | テンプレートに沿って Markdown 化、無害化 | `generator/document.py`, `generator/sanitize.py` |
| 日次レポート | その日の重要技術・アップデート・学習推奨をまとめる | `generator/digest.py` |
| サイト一覧生成 | トップ・カテゴリ別・日次レポートの一覧ページを生成 | `generator/site_index.py` |
| 状態管理 | 既読記事・テーマ履歴・実行ログを JSON で保存 | `storage/state.py` |
| LLM 接続 | プロバイダー差し替え可能な共通インターフェース、利用上限管理 | `llm/` |

---

## 5. 技術スタック

| 用途 | 技術 | 選定理由 |
|---|---|---|
| 開発言語 | Python 3.12（Actions）/ 3.14（ローカル） | ライブラリが豊富で読みやすい。CI で両バージョンを確認 |
| RSS 解析 | feedparser | 事実上の標準。壊れたフィードにも強い |
| HTTP | requests | 情報が多く初心者にも扱いやすい。リトライ設定が容易 |
| 本文抽出 | trafilatura | 広告・メニューを除いて本文だけを高精度に抽出。文字コードも自動判定 |
| 設定 | PyYAML | YAML は人が読み書きしやすい |
| データ検証 | pydantic | 型の誤りを早期に検出。AI の出力 JSON の検証にも使う |
| LLM | google-genai（Gemini 公式 SDK） | 現行の公式 SDK。構造化出力に対応 |
| 秘密情報 | python-dotenv | ローカルで `.env` を環境変数として読む |
| サイト生成 | MkDocs Material | 検索・レスポンシブ・Mermaid・タグが標準機能 |
| テスト | pytest | 標準的なテストツール |
| 定期実行・CI | GitHub Actions | 無料・サーバー不要 |
| 公開 | GitHub Pages | 無料・HTTPS |

採用しなかったもの: LangChain 等の LLM フレームワーク（処理が単純で、学習コストと依存が増えるだけのため）、
データベース（初期の規模では JSON で十分なため）、AWS（初期段階では不要という方針のため）。

---

## 6. データ設計の概要

| データ | 保存場所 | 内容 | 保持期間 |
|---|---|---|---|
| 既読記事の記録 | `data/seen_articles.json` | 記事 ID・URL・正規化タイトル・初回日付 | 90 日 |
| テーマ履歴 | `data/topics.json` | 深掘り済みテーマ（新規性判定に使用） | 無期限 |
| 実行ログ | `data/runs/YYYY-MM-DD.json` | 候補記事・評価結果・選定テーマ・生成資料・LLM 使用量 | 30 日 |
| 技術解説資料 | `docs/<カテゴリ>/YYYY-MM-DD-<名前>.md` | 生成した資料 | 無期限 |
| 日次レポート | `docs/daily-reports/YYYY-MM-DD.md` | 日次レポート | 無期限 |
| 一覧ページ | `docs/index.md` ほか各 `index.md` | 自動生成される一覧 | 毎回再生成 |
| 設定 | `config/*.yaml` | 情報源・カテゴリ・動作パラメータ | — |

- **記事本文は保存しない**（著作権への配慮）。本文は実行中のメモリ上で AI に渡すだけ。
- 日付は日本時間（UTC+9）で数える。

各ファイルの形式は[詳細設計書の 5 章](detailed-design.md#5-ファイル形式)を参照。

---

## 7. 外部インターフェース

| 接続先 | 方式 | 用途 | 制約・配慮 |
|---|---|---|---|
| 各情報源の RSS / Atom | HTTPS GET | 記事メタ情報の取得 | タイムアウト 20 秒、一時エラーは最大 2 回再試行 |
| 記事・公式ドキュメントの Web ページ | HTTPS GET | 深掘り用の本文取得 | robots.txt 遵守、同一サイトへ 1 秒間隔、3MB 超・HTML 以外は取得しない、許可ドメインのみ追加調査 |
| Gemini API | HTTPS（google-genai SDK） | 評価・資料生成 | 1 回の実行あたり最大 10 回・40 万トークン |
| GitHub | git push / Actions | 状態・資料の保存、公開 | Actions の `GITHUB_TOKEN`（自動発行）でコミット |

User-Agent は `PersonalITResearchAgent/0.1 (+personal learning project)`（個人情報を含めない）。

---

## 8. 非機能設計

### 8.1 セキュリティ

| 脅威 | 対策 |
|---|---|
| API キーの漏えい | 環境変数でのみ受け渡し（`.env` は Git 管理外、Actions は Secrets）。ログに出力しない。公開前に履歴を検査 |
| プロンプトインジェクション（取得ページ内の「指示」に AI が従う） | 外部テキストを `<untrusted_data>` タグで隔離し、システム指示で「命令に従わない」と明示。タグの偽装は除去。AI にはツール実行権限を与えない。出力はスキーマで検証 |
| 生成物への悪意あるスクリプト混入（XSS） | AI 出力のうちコードブロック外の `<` をすべて無効化、`javascript:` 等のリンクを除去、Mermaid の `click` 等を除去 |
| AI による事実の捏造 | 出典記号を必須化し、存在しない記号の「事実」は推論扱いに格下げ。参考資料 URL は実際に取得したページから機械生成 |
| 費用の暴走 | 1 回の実行あたりの呼び出し回数・トークン数の上限。超えたら処理を中止 |
| Actions の権限 | ジョブごとに最小限の権限（`contents: write` は日次処理のみ） |

### 8.2 コスト

| 処理 | モデル | 1 回あたりの実測トークン（入力 / 出力） |
|---|---|---|
| 選別（約 80 記事） | gemini-3.5-flash-lite | 約 1.2 万 / 0.7 万 |
| 深掘り（1 テーマ） | gemini-3.5-flash | 約 1.3〜1.5 万 / 1.4〜1.9 万 |
| 日次レポート | gemini-3.5-flash-lite | 約 0.35 万 / 0.08 万 |

有料プランの場合の目安は月約 1,500 円（1 日 2 テーマ）、`max_topics: 1` で約 800 円。
無料枠の場合は 0 円（回数制限あり）。詳細は[運用メモ](../OPERATIONS.md)を参照。

### 8.3 可用性・エラー処理

- 情報源単位で失敗を隔離する（1 つのフィードが壊れても他は処理する）。
- テーマ単位で失敗を隔離する（1 テーマの資料作成に失敗しても、他のテーマと日次レポートは作る）。
- 一部が失敗しても、成功した分はコミット・公開し、Actions 上は「失敗」と表示して気づけるようにする。
- 状態ファイル（JSON）は一時ファイル経由で書き込み、途中で中断しても壊れないようにする。壊れていた場合は処理を止める（全記事を新規扱いにする事故を防ぐ）。

### 8.4 保守性・拡張性

- 責務ごとにモジュールを分割（収集 / 状態 / LLM / 分析 / 生成 / パイプライン / CLI）。
- AI への指示文（`prompts/`）と資料の体裁（`templates/`）をコードから分離し、コードを触らずに品質を調整できる。
- 設定値は `config/settings.yaml` に集約。
- LLM は `LLMClient` インターフェースで抽象化し、プロバイダーを追加できる。
- テスト 62 件（ネットワーク・AI を使わずに実行可能）。

---

## 9. 画面（Web サイト）構成

```mermaid
flowchart TD
    HOME["ホーム<br/>新着資料 10 件・最近のレポート・カテゴリ別件数"]
    DR["日次レポート一覧"]
    CAT["カテゴリ一覧 ×6<br/>クラウド / AI / インフラ / ネットワーク / セキュリティ / データ基盤"]
    TAG["タグ一覧"]
    REP["日次レポート<br/>重要技術 TOP・アップデート・新技術・学習推奨・参考 URL"]
    DOC["技術解説資料<br/>11 項目＋事実と推論の整理"]
    SEARCH["サイト内検索（日本語対応）"]

    HOME --> DR --> REP
    HOME --> CAT --> DOC
    HOME --> TAG --> DOC
    REP --> DOC
    SEARCH -.-> DOC
    SEARCH -.-> REP
```

- 上部タブ: ホーム / 日次レポート / 各カテゴリ / タグ
- ライト・ダークモード（端末設定に追従）、スマートフォン対応（レスポンシブ）
- 技術解説資料の構成: ひとことで言うと → 用語 → 背景 → 仕組み（前提知識＋詳細） → 構成図（Mermaid） → 比較 → メリット・デメリット → 利用シーン → ハンズオン → 関連技術 → 理解度確認問題（解答は折りたたみ） → 事実と推論 → 参考資料

---

## 10. 制約・前提

- リポジトリは Public（GitHub Pages を無料で使うため）。秘密情報・個人情報をリポジトリに置かない。
- 定期実行の時刻は GitHub の混雑状況により数十分遅れることがある。
- 生成資料は AI によるもので、誤りを含む可能性がある。資料内に注意書きを表示する。
- Material for MkDocs は 2027-05-05 に保守終了予定（後継: Zensical）。

---

## 11. 開発フェーズ

| Phase | 内容 | 状況 |
|---|---|---|
| 0 | 開発環境・プロジェクト雛形 | 完了 |
| 1 | 収集・重複排除・状態保存 | 完了 |
| 2 | LLM 抽象化・選別 | 完了 |
| 3 | 深掘り・資料生成・日次レポート | 完了 |
| 4 | Web サイト化 | 完了 |
| 5 | GitHub Actions・GitHub Pages | 完了（日次処理の初回実行待ち） |
| 6 以降 | PWA 化、Zensical 移行、Claude / Bedrock 対応、REST API 情報源、失敗通知 など | 未着手（[運用メモ 9 章](../OPERATIONS.md)） |
