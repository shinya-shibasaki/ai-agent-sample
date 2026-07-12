"""Anthropic tool use 実装。

content を走査して text→rationale、tool_use→ToolCall（index決め打ち禁止）。
stop_reason=="tool_use" を反映。ツール結果は role:"user" + tool_result。
"""
from .base import AgentTurn, LLMClient, ToolCall

MAX_TOKENS = 8000


class AnthropicClient(LLMClient):
    def __init__(self, model: str):
        import anthropic  # 遅延importでAPIキー無し環境のテストを妨げない

        self._model = model
        self._client = anthropic.Anthropic()

    def _to_anthropic_tools(self, tools: list[dict]) -> list[dict]:
        # 共通スキーマ {name, description, parameters} を Anthropic 形式へ
        out = []
        for t in tools:
            out.append({
                "name": t["name"],
                "description": t.get("description", ""),
                "input_schema": t.get("parameters", {"type": "object", "properties": {}}),
            })
        return out

    def run_turn(self, messages, tools, system) -> AgentTurn:
        resp = self._client.messages.create(
            model=self._model,
            max_tokens=MAX_TOKENS,
            system=system,
            tools=self._to_anthropic_tools(tools),
            messages=messages,
        )
        rationale_parts: list[str] = []
        tool_calls: list[ToolCall] = []
        for block in resp.content:  # index決め打ちせず type で分岐
            if block.type == "text":
                rationale_parts.append(block.text)
            elif block.type == "tool_use":
                tool_calls.append(ToolCall(
                    id=block.id, name=block.name, arguments=dict(block.input)))
        rationale = "\n".join(p for p in rationale_parts if p).strip() or None
        stop = "tool_use" if resp.stop_reason == "tool_use" else "end"
        return AgentTurn(rationale=rationale, tool_calls=tool_calls,
                         stop_reason=stop, raw=resp.content)

    def append_assistant_turn(self, messages, turn: AgentTurn) -> None:
        # native の content ブロック列をそのまま履歴へ戻す
        messages.append({"role": "assistant", "content": turn.raw})

    def append_tool_results(self, messages, results) -> None:
        if not results:
            return
        content = []
        for call, text in results:
            content.append({
                "type": "tool_result",
                "tool_use_id": call.id,
                "content": text,
            })
        messages.append({"role": "user", "content": content})
