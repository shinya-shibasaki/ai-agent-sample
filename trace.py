"""行動理由/ツール呼び出しの可視化 + trace.jsonl 記録。

内部推論ではなく「行動理由(rationale)」を見せる。
秘密情報はマスクしてから表示・保存する。
"""
import json
from pathlib import Path

import config
from safety import mask_secrets


def _preview(text: str, verbose: bool) -> str:
    text = mask_secrets(text or "")
    limit = config.TRACE_PREVIEW_CHARS_VERBOSE if verbose else config.TRACE_PREVIEW_CHARS
    if len(text) <= limit:
        return text
    return text[:limit] + f" …（残り {len(text) - limit} 文字省略）"


class Trace:
    def __init__(self, output_dir: Path, verbose: bool = False):
        self.verbose = verbose
        self.path = Path(output_dir) / "trace.jsonl"
        self.path.parent.mkdir(parents=True, exist_ok=True)
        # 追記ではなく毎回まっさらに
        self.path.write_text("", encoding="utf-8")

    def show(self, step: int, turn) -> None:
        """行動理由 + ツール呼び出しを整形表示。"""
        print(f"\n──────── STEP {step} ────────")
        if turn.rationale:
            print(f"💡 行動理由: {mask_secrets(turn.rationale)}")
        else:
            print("💡 行動理由: (なし)")
        for call in turn.tool_calls:
            args = mask_secrets(json.dumps(call.arguments, ensure_ascii=False))
            print(f"🔧 ツール: {call.name}({args})")
        if not turn.tool_calls:
            print("🔧 ツール: (呼び出しなし)")

    def show_tool_result(self, call, result) -> None:
        icon = "📄" if result.ok else "⚠️"
        status = "" if result.ok else f" [失敗:{result.error_code}]"
        print(f"{icon} 結果{status}: {_preview(result.content, self.verbose)}")

    def record(self, step: int, turn, results: list) -> None:
        """1ターン1行のJSONを trace.jsonl に記録（マスク済み）。"""
        entry = {
            "step": step,
            "rationale": mask_secrets(turn.rationale or ""),
            "stop_reason": turn.stop_reason,
            "tool_calls": [
                {"name": c.name,
                 "arguments": json.loads(mask_secrets(json.dumps(c.arguments, ensure_ascii=False)))}
                for c in turn.tool_calls
            ],
            "tool_results": [
                {
                    "name": call.name,
                    "ok": res.ok,
                    "error_code": res.error_code,
                    "content": mask_secrets(res.content or "")[:config.TRACE_STORE_MAX_CHARS],
                }
                for (call, res) in results
            ],
        }
        with self.path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(entry, ensure_ascii=False) + "\n")
