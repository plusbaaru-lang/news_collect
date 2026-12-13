"""LLM との接続（プロバイダーを差し替え可能にする抽象化層）。"""

from __future__ import annotations

import os

from research_agent.llm.base import LLMBudgetExceeded, LLMClient, LLMError
from research_agent.models import LLMSettings

__all__ = ["LLMClient", "LLMError", "LLMBudgetExceeded", "create_llm_client"]


def create_llm_client(settings: LLMSettings) -> LLMClient:
    """設定に応じた LLMClient を作る。新しいプロバイダーはここに追加する。"""
    if settings.provider == "gemini":
        api_key = os.environ.get(settings.api_key_env, "").strip()
        if not api_key:
            raise LLMError(
                f"環境変数 {settings.api_key_env} が設定されていません。"
                " ローカルでは .env に、GitHub Actions では Secrets に設定してください。"
            )
        # Gemini を使うときだけ SDK を読み込む（mock 利用時は不要なため）
        from research_agent.llm.gemini import GeminiClient

        return GeminiClient(settings, api_key)

    raise LLMError(f"未対応の LLM プロバイダーです: {settings.provider}")
