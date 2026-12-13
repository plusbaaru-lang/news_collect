"""LLM（大規模言語モデル）との接続部分の共通インターフェース。

アプリケーションのほかの部分は、この LLMClient だけを使い、Gemini 固有のコードを知らない。
そのため将来 Claude API や Amazon Bedrock に切り替えるときは、
このインターフェースを実装したクラス（例: claude.py）を追加し、設定を変えるだけで済む。

また、費用の暴走を防ぐため「1 回の実行で使える呼び出し回数・トークン数」の上限を
ここで一元的に管理する。
"""

from __future__ import annotations

import logging
from abc import ABC, abstractmethod
from typing import Literal, TypeVar

from pydantic import BaseModel

from research_agent.models import LLMUsageSummary

logger = logging.getLogger(__name__)

T = TypeVar("T", bound=BaseModel)

# 用途（役割）。実際のモデル名は settings.yaml の llm.models で対応付ける
ModelRole = Literal["analysis", "research", "digest"]


class LLMError(Exception):
    """LLM の呼び出しに失敗したことを表すエラー。"""


class LLMBudgetExceeded(LLMError):
    """1 回の実行あたりの利用上限を超えたことを表すエラー。"""


class LLMClient(ABC):
    """すべての LLM 実装が従う共通の型。"""

    def __init__(self, max_calls: int, max_total_tokens: int) -> None:
        self.max_calls = max_calls
        self.max_total_tokens = max_total_tokens
        self.usage = LLMUsageSummary()

    # --- 各実装が用意するメソッド ------------------------------------------
    @abstractmethod
    def model_name(self, role: ModelRole) -> str:
        """役割に対応する実際のモデル名を返す。"""

    @abstractmethod
    def _generate_json(
        self, *, role: ModelRole, system: str, prompt: str, schema: type[T]
    ) -> tuple[T, int, int]:
        """実際の API 呼び出し。(結果, 入力トークン数, 出力トークン数) を返す。"""

    # --- 呼び出し側が使うメソッド -------------------------------------------
    def generate_json(self, *, role: ModelRole, system: str, prompt: str, schema: type[T]) -> T:
        """schema の形をした JSON を生成させ、検証済みのオブジェクトとして返す。"""
        self._check_budget()
        result, input_tokens, output_tokens = self._generate_json(
            role=role, system=system, prompt=prompt, schema=schema
        )
        self.usage.calls += 1
        self.usage.input_tokens += input_tokens
        self.usage.output_tokens += output_tokens
        logger.info(
            "LLM 呼び出し: model=%s 入力=%d 出力=%d トークン（累計 %d 回 / %d トークン）",
            self.model_name(role), input_tokens, output_tokens,
            self.usage.calls, self.usage.input_tokens + self.usage.output_tokens,
        )
        return result

    def _check_budget(self) -> None:
        if self.usage.calls >= self.max_calls:
            raise LLMBudgetExceeded(f"LLM の呼び出し回数が上限（{self.max_calls} 回）に達しました")
        total = self.usage.input_tokens + self.usage.output_tokens
        if total >= self.max_total_tokens:
            raise LLMBudgetExceeded(
                f"LLM のトークン使用量が上限（{self.max_total_tokens}）に達しました: {total}"
            )
