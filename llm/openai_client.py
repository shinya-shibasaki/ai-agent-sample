"""OpenAI function calling 実装。

tool_calls を ToolCall へ（arguments はJSON文字列なのでパース）。
finish_reason=="tool_calls" を反映。ツール結果は role:"tool" + tool_call_id。
"""
import json

from .base import AgentTurn, LLMClient, ToolCall

# reasoning系(o3 等)は出力前に推論トークンを消費するため余裕をもたせる
MAX_TOKENS = 16000


class OpenAIClient(LLMClient):
    def __init__(self, model: str):
        import openai  # 遅延import

        self._model = model
        self._client = openai.OpenAI()

    def _to_openai_tools(self, tools: list[dict]) -> list[dict]:
        out = []
        for t in tools:
            out.append({
                "type": "function",
                "function": {
                    "name": t["name"],
                    "description": t.get("description", ""),
                    "parameters": t.get("parameters", {"type": "object", "properties": {}}),
                },
            })
        return out

    def run_turn(self, messages, tools, system) -> AgentTurn:
        full = [{"role": "system", "content": system}] + messages
        resp = self._client.chat.completions.create(
            model=self._model,
            # max_tokens ではなく max_completion_tokens を使う。
            # o3 等の reasoning モデルは max_tokens を拒否する（gpt-4o でも本パラメータは有効）。
            max_completion_tokens=MAX_TOKENS,
            tools=self._to_openai_tools(tools),
            tool_choice="auto",
            messages=full,
        )
        choice = resp.choices[0]
        msg = choice.message
        rationale = (msg.content or "").strip() or None
        tool_calls: list[ToolCall] = []
        for tc in (msg.tool_calls or []):
            try:
                args = json.loads(tc.function.arguments or "{}")
            except json.JSONDecodeError:
                args = {}
            tool_calls.append(ToolCall(id=tc.id, name=tc.function.name, arguments=args))
        stop = "tool_use" if choice.finish_reason == "tool_calls" else "end"
        # 履歴に忠実に戻すため native message を保持
        return AgentTurn(rationale=rationale, tool_calls=tool_calls,
                         stop_reason=stop, raw=msg)

    def append_assistant_turn(self, messages, turn: AgentTurn) -> None:
        msg = turn.raw
        entry = {"role": "assistant", "content": msg.content or ""}
        if msg.tool_calls:
            entry["tool_calls"] = [
                {
                    "id": tc.id,
                    "type": "function",
                    "function": {"name": tc.function.name,
                                 "arguments": tc.function.arguments},
                }
                for tc in msg.tool_calls
            ]
        messages.append(entry)

    def append_tool_results(self, messages, results) -> None:
        for call, text in results:
            messages.append({
                "role": "tool",
                "tool_call_id": call.id,
                "content": text,
            })
