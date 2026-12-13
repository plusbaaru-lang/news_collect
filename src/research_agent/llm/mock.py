"""テストや動作確認用の「偽物の LLM」。

API キーなし・費用ゼロで、パイプライン全体の動作を確認できる。
schema（求められた出力の型）ごとに、応答を作る関数を登録しておく。
"""

from __future__ import annotations

from typing import Any, Callable

from pydantic import BaseModel

from research_agent.llm.base import LLMClient, LLMError, ModelRole, T

# 入力プロンプトを受け取り、応答（BaseModel か dict）を返す関数
Responder = Callable[[str], BaseModel | dict[str, Any]]


class MockLLMClient(LLMClient):
    def __init__(
        self,
        responders: dict[type[BaseModel], Responder] | None = None,
        max_calls: int = 100,
        max_total_tokens: int = 10**9,
    ) -> None:
        super().__init__(max_calls, max_total_tokens)
        self.responders = responders or {}
        self.prompts: list[str] = []  # テストで「何を渡したか」を確認できるよう記録する

    def model_name(self, role: ModelRole) -> str:
        return f"mock-{role}"

    def _generate_json(self, *, role, system, prompt, schema: type[T]) -> tuple[T, int, int]:
        self.prompts.append(prompt)
        responder = self.responders.get(schema)
        if responder is None:
            raise LLMError(f"MockLLMClient に {schema.__name__} 用の応答が登録されていません")
        raw = responder(prompt)
        result = raw if isinstance(raw, schema) else schema.model_validate(raw)
        # トークン数はおおよその目安（文字数 / 4）
        return result, len(prompt) // 4, len(result.model_dump_json()) // 4
