"""FakeLLMClient（テスト用・APIキー不要）。

あらかじめ用意した AgentTurn 列を順に返すことで、APIを呼ばずに
エージェントループ全体をCIテストできる。
"""
from .base import AgentTurn, LLMClient, ToolCall


class FakeLLMClient(LLMClient):
    def __init__(self, turns: list[AgentTurn]):
        self._turns = iter(turns)

    def run_turn(self, messages, tools, system) -> AgentTurn:
        return next(self._turns)

    def append_assistant_turn(self, messages, turn: AgentTurn) -> None:
        messages.append({
            "role": "assistant",
            "rationale": turn.rationale,
            "tool_calls": [
                {"id": c.id, "name": c.name, "arguments": c.arguments}
                for c in turn.tool_calls
            ],
        })

    def append_tool_results(self, messages, results: list[tuple[ToolCall, str]]) -> None:
        for call, content in results:
            messages.append({
                "role": "tool",
                "tool_call_id": call.id,
                "name": call.name,
                "content": content,
            })
