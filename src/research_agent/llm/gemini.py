"""Gemini API を使う LLMClient の実装。"""

from __future__ import annotations

import logging
import time

from google import genai
from google.genai import errors, types
from pydantic import ValidationError

from research_agent.llm.base import LLMClient, LLMError, ModelRole, T
from research_agent.models import LLMSettings

logger = logging.getLogger(__name__)

# 時間をおけば成功する可能性があるエラー（アクセス過多・サーバー側の一時障害）
_RETRYABLE_STATUS = {429, 500, 502, 503, 504}


class GeminiClient(LLMClient):
    def __init__(self, settings: LLMSettings, api_key: str) -> None:
        super().__init__(settings.max_calls_per_run, settings.max_total_tokens_per_run)
        self.settings = settings
        self._client = genai.Client(
            api_key=api_key,
            http_options=types.HttpOptions(timeout=int(settings.timeout_sec * 1000)),  # ミリ秒
        )

    def model_name(self, role: ModelRole) -> str:
        return getattr(self.settings.models, role)

    def _generate_json(self, *, role, system, prompt, schema: type[T]) -> tuple[T, int, int]:
        thinking_level = getattr(self.settings.thinking_level, role)
        config = types.GenerateContentConfig(
            system_instruction=system,
            temperature=self.settings.temperature,
            max_output_tokens=self.settings.max_output_tokens,
            response_mime_type="application/json",  # JSON で返すよう指定
            response_schema=schema,                 # JSON の形を指定（構造化出力）
            thinking_config=(
                types.ThinkingConfig(thinking_level=thinking_level) if thinking_level else None
            ),
        )

        last_error: Exception | None = None
        for attempt in range(1, self.settings.max_retries + 1):
            try:
                response = self._client.models.generate_content(
                    model=self.model_name(role), contents=prompt, config=config
                )
                return self._parse(response, schema)
            except errors.APIError as e:
                last_error = e
                if e.code not in _RETRYABLE_STATUS:
                    # 認証エラー（401/403）やリクエスト誤り（400）は再試行しても直らない
                    raise LLMError(f"Gemini API エラー（{e.code}）: {e.message}") from e
            except (ValidationError, LLMError) as e:
                # 出力が壊れていた・途中で切れた場合。再生成すれば直ることがある
                last_error = e
            except Exception as e:  # noqa: BLE001
                # タイムアウト・通信断など（SDK 内部の HTTP ライブラリの例外）。時間をおけば直ることがある
                last_error = e

            if attempt < self.settings.max_retries:
                wait = 5 * 2 ** (attempt - 1)  # 5秒, 10秒, 20秒 …
                logger.warning("Gemini 呼び出し失敗（%d 回目）、%d 秒後に再試行: %s", attempt, wait, last_error)
                time.sleep(wait)

        raise LLMError(f"Gemini 呼び出しが {self.settings.max_retries} 回失敗しました: {last_error}")

    @staticmethod
    def _parse(response, schema: type[T]) -> tuple[T, int, int]:
        candidate = response.candidates[0] if response.candidates else None
        finish = getattr(candidate, "finish_reason", None)
        if finish is not None and finish.name == "MAX_TOKENS":
            raise LLMError("出力が上限トークン数で途中終了しました（max_output_tokens を増やしてください）")
        if not response.text:
            raise LLMError(f"Gemini から空の応答が返りました（finish_reason={finish}）")

        result = schema.model_validate_json(response.text)

        meta = response.usage_metadata
        input_tokens = (meta.prompt_token_count or 0) if meta else 0
        # 出力トークン = 回答本文 + 内部の推論（thinking）。どちらも課金対象
        output_tokens = ((meta.candidates_token_count or 0) + (meta.thoughts_token_count or 0)) if meta else 0
        return result, input_tokens, output_tokens
