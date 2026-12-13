import pytest
from pydantic import BaseModel

from research_agent.llm import LLMBudgetExceeded, LLMError, create_llm_client
from research_agent.llm.mock import MockLLMClient
from research_agent.models import LLMSettings
from research_agent.prompts import PromptError, render_prompt


class Echo(BaseModel):
    text: str


def _call(llm):
    return llm.generate_json(role="analysis", system="s", prompt="p", schema=Echo)


def test_budget_limits_number_of_calls():
    llm = MockLLMClient({Echo: lambda p: {"text": "ok"}}, max_calls=2)
    _call(llm)
    _call(llm)
    with pytest.raises(LLMBudgetExceeded):
        _call(llm)


def test_budget_limits_tokens():
    llm = MockLLMClient({Echo: lambda p: {"text": "x" * 400}}, max_total_tokens=50)
    _call(llm)  # この呼び出しで上限を超える
    with pytest.raises(LLMBudgetExceeded):
        _call(llm)


def test_mock_without_responder_raises():
    with pytest.raises(LLMError):
        _call(MockLLMClient())


def test_missing_api_key_gives_clear_error(monkeypatch):
    monkeypatch.delenv("TEST_NO_SUCH_KEY", raising=False)
    with pytest.raises(LLMError, match="TEST_NO_SUCH_KEY"):
        create_llm_client(LLMSettings(api_key_env="TEST_NO_SUCH_KEY"))


def test_render_prompt_requires_all_variables(tmp_path):
    (tmp_path / "p.md").write_text("Hello {{name}} {{ other }}", encoding="utf-8")
    assert render_prompt(tmp_path, "p", name="A", other="B") == "Hello A B"
    with pytest.raises(PromptError):
        render_prompt(tmp_path, "p", name="A")
