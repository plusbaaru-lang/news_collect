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


class Settings(BaseModel):
    """settings.yaml 全体。項目が省略されていても既定値で動くようにしている。"""

    collector: CollectorSettings = Field(default_factory=CollectorSettings)
    dedup: DedupSettings = Field(default_factory=DedupSettings)
    storage: StorageSettings = Field(default_factory=StorageSettings)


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
