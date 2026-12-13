"""システム全体で受け渡すデータの「型」を定義する。

pydantic の BaseModel を使うと、
- 必須項目の欠落や型の誤りを自動で検出できる
- JSON との相互変換が簡単にできる（model_dump / model_validate）
ため、モジュール間のデータ受け渡しのミスを早期に発見できる。
"""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

Reliability = Literal["official", "media"]


# ---------------------------------------------------------------------------
# 設定ファイル由来の型
# ---------------------------------------------------------------------------
class SourceConfig(BaseModel):
    """sources.yaml の 1 件分。"""

    id: str
    name: str
    url: str
    type: Literal["rss"] = "rss"
    category: str
    reliability: Reliability = "official"
    enabled: bool = True


class Category(BaseModel):
    """categories.yaml の 1 件分。"""

    id: str
    name: str
    keywords: list[str] = Field(default_factory=list)


class CollectorSettings(BaseModel):
    request_timeout_sec: float = 20
    max_items_per_source: int = 30
    max_age_days: int = 3
    user_agent: str = "PersonalITResearchAgent/0.1"


class DedupSettings(BaseModel):
    title_similarity_threshold: float = Field(0.9, ge=0.0, le=1.0)


class StorageSettings(BaseModel):
    seen_retention_days: int = 90
    run_log_retention_days: int = 30


class LLMModels(BaseModel):
    """用途（役割）ごとのモデル名。コード側は役割名だけを指定する。"""

    analysis: str = "gemini-3.5-flash-lite"   # 第1段階: 記事の選別
    research: str = "gemini-3.5-flash-lite"   # 第2段階: 技術的な深掘り（Phase 3）


class LLMSettings(BaseModel):
    provider: Literal["gemini"] = "gemini"    # 将来 "claude" / "bedrock" を追加予定
    api_key_env: str = "GEMINI_API_KEY"       # API キーを読む環境変数名（キー自体は書かない）
    models: LLMModels = Field(default_factory=LLMModels)
    temperature: float = 0.2
    thinking_level: str | None = "low"        # 推論の深さ。低いほど安く速い
    max_output_tokens: int = 16384
    timeout_sec: float = 180
    max_retries: int = 3
    # 費用の暴走を防ぐ上限（1 回の実行あたり）
    max_calls_per_run: int = 10
    max_total_tokens_per_run: int = 400_000


class ScoreWeights(BaseModel):
    importance: float = 0.3
    novelty: float = 0.2
    learning_value: float = 0.3
    practical_relevance: float = 0.1
    reliability: float = 0.1


class AnalysisSettings(BaseModel):
    max_candidates: int = 120     # 1 回の選別で AI に渡す最大件数
    max_topics: int = 2           # 深掘りするテーマ数の上限
    min_topic_score: float = 3.5  # この総合点未満なら「重要な情報なし」として選ばない
    history_days: int = 60        # 新規性判定のために AI に渡す過去テーマの期間
    weights: ScoreWeights = Field(default_factory=ScoreWeights)


class Settings(BaseModel):
    """settings.yaml 全体。項目が省略されていても既定値で動くようにしている。"""

    collector: CollectorSettings = Field(default_factory=CollectorSettings)
    dedup: DedupSettings = Field(default_factory=DedupSettings)
    storage: StorageSettings = Field(default_factory=StorageSettings)
    llm: LLMSettings = Field(default_factory=LLMSettings)
    analysis: AnalysisSettings = Field(default_factory=AnalysisSettings)


# ---------------------------------------------------------------------------
# 処理中に流れるデータの型
# ---------------------------------------------------------------------------
class Article(BaseModel):
    """収集した記事 1 件分のメタ情報（本文は含まない）。"""

    id: str                       # 正規化 URL のハッシュ。重複判定のキー
    url: str                      # 正規化済み URL
    title: str
    summary: str = ""             # フィードに含まれる概要（HTML 除去・短縮済み）
    published: datetime | None = None
    source_id: str
    source_name: str
    category: str                 # 情報源の既定カテゴリ
    reliability: Reliability


class SourceError(BaseModel):
    """取得に失敗した情報源の記録。日次レポートやログで確認するために残す。"""

    source_id: str
    message: str


class CollectResult(BaseModel):
    """収集処理全体の結果。"""

    articles: list[Article] = Field(default_factory=list)
    errors: list[SourceError] = Field(default_factory=list)
    sources_total: int = 0


# ---------------------------------------------------------------------------
# 第1段階（選別）: AI が返す JSON の型
#   Gemini の「構造化出力」機能にこの型を渡すと、この形の JSON だけを返すようになる。
#   AI に複雑な制約（数値の範囲など）を課すとエラーになりやすいので、型は単純にし、
#   範囲チェック等はコード側で行う。
# ---------------------------------------------------------------------------
class LLMArticleEvaluation(BaseModel):
    index: int                    # 入力した記事の番号
    importance: int               # 技術的重要度 1〜5
    novelty: int                  # 新規性 1〜5
    learning_value: int           # 学習価値 1〜5
    practical_relevance: int      # 実務への関連性 1〜5
    category: str                 # categories.yaml の id
    reason: str                   # 評価理由（短文）


class LLMTopicProposal(BaseModel):
    title: str                    # テーマ名（日本語）
    category: str
    primary_index: int            # 中心となる記事の番号
    related_indices: list[int]    # 同じテーマの関連記事の番号
    why_selected: str             # 選定理由
    research_questions: list[str] # 深掘りで明らかにすべき問い


class LLMScoringResponse(BaseModel):
    evaluations: list[LLMArticleEvaluation]
    topics: list[LLMTopicProposal]


# ---------------------------------------------------------------------------
# 第1段階（選別）: コード側で検証・整形した結果
# ---------------------------------------------------------------------------
class Scores(BaseModel):
    importance: int
    novelty: int
    learning_value: int
    practical_relevance: int
    reliability: int              # AI ではなく情報源の設定から決める


class ScoredArticle(BaseModel):
    article: Article
    scores: Scores
    total: float                  # 重み付き総合点（1〜5）
    category: str                 # AI が判定したカテゴリ
    reason: str


class SelectedTopic(BaseModel):
    title: str
    category: str
    score: float
    primary: Article
    related: list[Article] = Field(default_factory=list)
    why_selected: str
    research_questions: list[str] = Field(default_factory=list)


class LLMUsageSummary(BaseModel):
    calls: int = 0
    input_tokens: int = 0
    output_tokens: int = 0


class AnalysisResult(BaseModel):
    model: str
    analyzed_at: datetime
    scored: list[ScoredArticle]
    selected_topics: list[SelectedTopic]
    usage: LLMUsageSummary
