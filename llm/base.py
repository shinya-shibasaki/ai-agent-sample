"""LLM抽象化レイヤ（正規化した型 + 抽象クラス + ファクトリ）。

Anthropic と OpenAI で tool use 形式が異なるため、正規化した型で吸収し、
agent.py からはプロバイダ非依存で使う。
"""
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any


@dataclass
class ToolCall:
    id: str            # プロバイダが払い出す呼び出しID
    name: str
    arguments: dict    # パース済み引数


@dataclass
class AgentTurn:
    rationale: str | None                  # 「次の行動を選んだ理由」の短い説明(内部推論ではない)
    tool_calls: list[ToolCall] = field(default_factory=list)
    stop_reason: str = "end"               # "tool_use" | "end"
    raw: Any = None                        # プロバイダ native の assistant 内容(履歴に忠実に戻すため)


def user(text: str) -> dict:
    """シンプルなユーザーメッセージ。両プロバイダとも role/content 形式を受け付ける。"""
    return {"role": "user", "content": text}


class LLMClient(ABC):
    @abstractmethod
    def run_turn(self, messages: list[dict], tools: list[dict], system: str) -> AgentTurn:
        ...

    @abstractmethod
    def append_assistant_turn(self, messages: list[dict], turn: AgentTurn) -> None:
        ...

    @abstractmethod
    def append_tool_results(self, messages: list[dict],
                            results: list[tuple[ToolCall, str]]) -> None:
        ...


def get_client(provider: str, model: str) -> LLMClient:
    """プロバイダ名からクライアントを生成するファクトリ。"""
    provider = (provider or "anthropic").lower()
    if provider == "anthropic":
        from .anthropic_client import AnthropicClient
        return AnthropicClient(model)
    if provider == "openai":
        from .openai_client import OpenAIClient
        return OpenAIClient(model)
    if provider == "fake":
        raise ValueError("fake クライアントはテストから直接 FakeLLMClient を生成してください")
    raise ValueError(f"未知のプロバイダです: {provider}")
