# 運用メモ・今後の注意点

このシステムを運用するうえで気をつけること、未対応の課題、将来の改善案をまとめたメモです。
状況が変わったら更新してください（最終更新: 2026-12-13）。

> このリポジトリは Public で公開する前提です。このファイルにも API キーや個人情報は書かないでください。

---

## 1. 早めに対応すること

| 優先度 | 内容 | 対応方法 |
|---|---|---|
| 高 | **Gemini API キーの再発行**。開発中にチャットへキーを貼ったため、漏えいしたものとして扱う | Google AI Studio で新しいキーを発行 → GitHub Secrets とローカルの `.env` に設定 → 古いキーを削除（手順は「4. 秘密情報の管理」） |
| 中 | **Gemini の契約プラン（無料 / 有料）の確認** | Google AI Studio の API キー画面で Plan / Tier を確認。結果は下の「2. LLM の利用料金と制限」に追記する |
| 中 | **Google Security Blog のフィードが更新されていない**（最新記事が 2026-04） | フィードの URL が変わった可能性あり。新しい URL を調べるか、`config/sources.yaml` で `enabled: false` にする |
| 低 | **コミットの作成者情報** | 現在のメールアドレスは仮のもの（`plusbaaru@example.com`）なので個人情報の漏えいはない。ただし GitHub アカウントとコミットが紐づかない。紐づけたい場合は GitHub の noreply アドレス（Settings → Emails）を `git config user.email` に設定する |

---

## 2. LLM の利用料金と制限

### 現在の設定（`config/settings.yaml`）

| 用途 | モデル | 1 日の回数 |
|---|---|---|
| 記事の選別 | gemini-3.5-flash-lite | 1 回 |
| 技術的な深掘り | gemini-3.5-flash | 最大 2 回（`analysis.max_topics`） |
| 日次レポート | gemini-3.5-flash-lite | 1 回 |

### 有料プランの場合の費用の目安（2026-12 時点、1 ドル = 150 円で換算）

| 設定 | 月額 |
|---|---|
| 現在（上位モデルで 1 日 2 テーマ） | 約 1,500 円 |
| 上位モデルで 1 日 1 テーマ（`max_topics: 1`） | 約 800 円 |
| すべて flash-lite で 1 日 2 テーマ | 約 270 円 |

- 料金は変わることがある。公式: https://ai.google.dev/gemini-api/docs/pricing
- 有料プランに切り替えたら、予算（月 500〜1,000 円）に収めるため `max_topics: 1` にする。
- 1 回の実行あたりの上限（`llm.max_calls_per_run`、`llm.max_total_tokens_per_run`）を超えると処理は止まる（費用の暴走防止）。

### 無料枠の場合の注意

- 1 分あたり・1 日あたりの回数に上限がある。超えるとその処理は失敗するが、翌日以降は通常どおり動く。
- 送信した内容が Google のサービス改善に使われる場合がある（送るのは公開記事とその要約だけなので実害は小さい）。
- 無料枠で使えるモデルや上限は予告なく変わることがある。モデルが使えなくなったら `llm.models` を変更する。

---

## 3. 生成される資料の品質

- **AI による誤り（ハルシネーション）の可能性**: 出典記号のない記述や、Mermaid 図中の数値・製品名などは AI が補った可能性がある。
  重要な判断の前には、各資料の「参考資料」から公式情報を確認すること。
- **カテゴリの誤分類**: 情報源の既定カテゴリに引きずられることがある（例: Google Cloud ブログのセキュリティ記事が「クラウド」になる）。
  気になる場合は `prompts/article_analysis.md` を調整する。
- **実行ごとの揺らぎ**: 同じ記事でも実行するたびに評価が少し変わる。選定の安定性は `analysis.min_topic_score` で調整する。
- **Mermaid 図の構文エラー**: 現在は自動で構文をチェックしていない。図が表示されない資料があれば、該当ファイルの図を手で直すか、将来 CI でチェックを導入する。
- 資料の品質を改善するときは、まず `prompts/technical_research.md`（指示文）と `templates/technical_document.md`（体裁）を調整する。コードの変更は不要。

---

## 4. 秘密情報の管理

- API キーは **ローカルでは `.env`**、**GitHub Actions では Repository secrets の `GEMINI_API_KEY`** にだけ置く。
- コード、設定ファイル、チャット、Issue、コミットメッセージにキーを書かない。
- `.env` は `.gitignore` で除外済み。`git status` に `.env` が出てきたら絶対にコミットしない。

### キーを再発行する手順

1. Google AI Studio（https://aistudio.google.com/）→ API keys → 「Create API key」で新しいキーを作る
2. GitHub リポジトリの Settings → Secrets and variables → Actions → `GEMINI_API_KEY` の鉛筆アイコン → 新しいキーで更新
3. ローカルの `.env` の `GEMINI_API_KEY=` を新しいキーに書き換える
4. `python -m research_agent analyze --dry-run` で動作を確認
5. Google AI Studio で古いキーを削除する

### 将来

- Google Cloud の Secret Manager などで管理する場合は、`src/research_agent/llm/__init__.py` の `create_llm_client` でキーを取得する部分だけを差し替える。

---

## 5. 情報源（RSS）

- 情報源の追加・停止は `config/sources.yaml` だけで行える。追加後は `python -m pytest` と `python -m research_agent collect --dry-run` で確認する。
- フィードの URL は予告なく変わることがある。日次レポート末尾の「収集状況」に取得失敗が続けて出る情報源は、URL を見直す。
- 「取得 0 件」は、直近 3 日（`collector.max_age_days`）に新しい記事がないだけの場合が多い（週末など）。
- 外部サイトへの配慮: robots.txt を守る、同じサイトへのアクセス間隔を空ける、記事本文はリポジトリに保存しない（著作権への配慮）。この方針は変えないこと。

---

## 6. GitHub Actions / GitHub Pages

- リポジトリ: https://github.com/plusbaaru-lang/news_collect（Public）
- 公開サイト: https://plusbaaru-lang.github.io/news_collect/
- 毎日 7:00（日本時間）に `daily-research.yml` が実行され、結果が `github-actions[bot]` の名前で自動コミットされる。
  ローカルで作業する前に `git pull` して、自動コミットを取り込んでおくこと。

- cron の時刻は **UTC** で指定する（日本時間 = UTC + 9 時間）。混雑時は数十分遅れることがある。
- Public リポジトリでは、**60 日間リポジトリに動きがないと定期実行が自動停止**する。毎日の自動コミットがあれば通常は止まらないが、止まった場合は Actions 画面から再有効化する。
- GitHub Pages を無料で使うには Public リポジトリが必要（Private では有料プラン）。
- 失敗時は Actions 画面のログを確認する。終了コード: 1 = 全情報源で収集失敗 / 2 = 設定・データファイルの異常 / 3 = AI 処理の失敗。

### 6.1 日次処理を手動で実行する手順

定期実行（毎朝 7:00）を待たずに動かしたいとき、設定を変えた後に動作を確かめたいときに使う。

1. https://github.com/plusbaaru-lang/news_collect を開き、上部の **Actions** タブを開く
2. 左の一覧から **Daily research** を選ぶ
3. 右側の **Run workflow** ボタンを押す
4. 表示された画面で設定する
   - **Use workflow from**: `Branch: main` のまま
   - **AI の代わりにモックを使う**: 通常はチェックを外す（チェックすると API を呼ばずに流れだけ確認できる。費用ゼロ）
5. 緑の **Run workflow** を押す
6. 一覧に新しい実行（黄色の ● = 実行中）が現れる。5〜10 分ほどで終わる

#### 結果の確認

| 表示 | 意味 | 確認すること |
|---|---|---|
| 緑の ✓ | 成功 | Code タブに `github-actions[bot]` の「chore: 日次リサーチ YYYY-MM-DD」コミットがあるか。公開サイトに資料が増えているか |
| 赤の × | 一部または全部が失敗 | 実行を開く → **research** ジョブ → 「収集 → 選別 → 深掘り・レポート作成」ステップのログを見る |

- 新しい記事が少ない日は「深掘りに値するテーマはありませんでした」となり、資料が増えないことがある（正常）。
- 同じ日に何度実行しても、処理済みの記事・作成済みのテーマはスキップされる。

#### 失敗したときによくある原因

| ログに出るメッセージ | 原因 | 対処 |
|---|---|---|
| `環境変数 GEMINI_API_KEY が設定されていません` | Secrets 未登録、または名前の誤り | Settings → Secrets and variables → Actions の **Repository secrets** に `GEMINI_API_KEY` があるか確認 |
| `Gemini API エラー（400）` / `（401）` / `（403）` | キーが無効・削除済み | Google AI Studio でキーを確認し、Secrets を更新（「4. 秘密情報の管理」） |
| `Gemini API エラー（429）` / `呼び出しが 3 回失敗` | 利用回数の上限（無料枠） | 時間をおいて再実行。続く場合は `max_topics` を減らす |
| `すべての情報源で収集に失敗しました` | ネットワーク障害など | 時間をおいて再実行 |
| `git push` で失敗 | 実行中に main が更新され競合した | もう一度実行する |
| **deploy** ジョブが失敗 | Pages の設定漏れ | Settings → Pages → Source が「GitHub Actions」になっているか確認 |

### 6.2 サイトだけを作り直す手順

資料ファイルを手で直したときなどは、push すれば `CI` ワークフローが自動でサイトを更新する。
手動で作り直す場合は Actions タブ → **Deploy site** → **Run workflow**。

### 6.3 ローカルで日次処理を実行する手順

```powershell
git pull                                   # 先に GitHub 上の自動コミットを取り込む
.\.venv\Scripts\Activate.ps1
python -m research_agent run --mock --dry-run   # 費用ゼロ・ファイル変更なしで流れを確認
python -m research_agent run                    # 本番と同じ処理（.env の API キーを使用）
git add data docs; git commit -m "chore: 手動リサーチ"; git push
```

---

## 7. 依存ソフトウェア

- **Material for MkDocs は 2027-05-05 に保守終了予定**。後継の Zensical（同じ開発チーム）は `mkdocs.yml` をそのまま使える互換性があるため、それまでに移行する。
  参考: https://zensical.org/docs/compatibility/mkdocs/migration/
- ローカルは Python 3.14、GitHub Actions は Python 3.12 で動かしている。両方で動くことを CI で確認する。
- 依存ライブラリは `pyproject.toml` で管理する。追加は必要最小限にする。

---

## 8. データの増加

| ファイル | 内容 | 自動削除 |
|---|---|---|
| `data/seen_articles.json` | 既読記事の記録 | 90 日経過で削除（`storage.seen_retention_days`） |
| `data/runs/*.json` | 実行ごとの候補・評価・使用量の記録 | 30 日経過で削除（`storage.run_log_retention_days`） |
| `data/topics.json` | 深掘り済みテーマの履歴 | 削除しない（新規性判定に使用。AI に渡すのは直近 60 日分） |
| `docs/**` | 生成した資料 | 削除しない |

- JSON ファイルが壊れた場合は処理が止まる（誤って全記事を新規扱いしないため）。Git の履歴から直前の正常なファイルを復元する。
- 資料が数千件規模になり一覧や検索が重くなったら、SQLite / DuckDB への移行やページ分割を検討する。

---

## 9. 今後の改善案（Phase 6 以降）

- [ ] PWA 化（manifest とアイコン、Service Worker。`mkdocs.yml` の `theme.custom_dir` で追加）
- [ ] Zensical への移行
- [ ] Claude API / Amazon Bedrock への切り替え（`src/research_agent/llm/` に実装を追加）
- [ ] REST API の情報源（CISA KEV、NVD など）への対応
- [ ] 処理失敗時の通知（メールなど）
- [ ] Mermaid 図の構文チェックを CI に追加
- [ ] 学習状況の管理（読んだ資料・理解度確認問題の記録）
- [ ] API キーの Secret Manager 管理

---

## 10. 変更するときの確認手順

1. `python -m pytest` … テストがすべて通ること
2. `python -m research_agent run --mock --dry-run` … 費用ゼロで全体の流れが動くこと
3. （AI の指示文を変えた場合）`python -m research_agent research --force` で実際の資料を確認
4. `python -m mkdocs build --strict` … サイトがエラーなく生成できること
5. `git status` に `.env` が含まれていないことを確認してからコミット
