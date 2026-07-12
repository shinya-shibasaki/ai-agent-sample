"""エージェントループ（FakeLLMClient 使用・APIキー不要）。"""
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

from agent import agent_loop
from llm.base import AgentTurn, ToolCall
from llm.fake_client import FakeLLMClient
from tools import ToolContext, report_exists_and_valid
from trace import Trace


@pytest.fixture()
def env(tmp_path):
    target = tmp_path / "target"
    target.mkdir()
    (target / "app.py").write_text("x = 1\n")
    out = tmp_path / "out"
    ctx = ToolContext(target, out)
    trace = Trace(out, verbose=False)
    return ctx, trace


def _tc(name, args, cid="c1"):
    return ToolCall(id=cid, name=name, arguments=args)


def test_tool_results_added_to_messages(env):
    # run_turn 内部で messages を観察するため、captured を通す
    ctx, trace = env
    captured = {}

    class Capturing(FakeLLMClient):
        def run_turn(self, messages, tools, system):
            captured["len_before"] = len(messages)
            return super().run_turn(messages, tools, system)

    turns = [
        AgentTurn("app.py を読みます", [_tc("read_file", {"path": "app.py"})], "tool_use"),
        AgentTurn("レポートを書きます",
                  [_tc("write_artifact", {"name": "report.md", "content": "# r"})], "tool_use"),
        AgentTurn("終了します",
                  [_tc("finish", {"report_path": "report.md", "summary": "s"})], "tool_use"),
    ]
    client = Capturing(turns)
    status = agent_loop(client, ctx, trace, max_steps=10)
    assert status == "completed"
    # 2ターン目以降は前ターンのツール結果が messages に積まれている
    assert captured["len_before"] >= 3


def test_finish_terminates(env):
    ctx, trace = env
    turns = [
        AgentTurn("書く", [_tc("write_artifact", {"name": "report.md", "content": "# r"})], "tool_use"),
        AgentTurn("終了", [_tc("finish", {"report_path": "report.md", "summary": "s"})], "tool_use"),
    ]
    status = agent_loop(FakeLLMClient(turns), ctx, trace, max_steps=10)
    assert status == "completed"
    assert report_exists_and_valid(ctx)


def test_no_tool_without_report_continues_then_finishes(env):
    ctx, trace = env
    turns = [
        AgentTurn("(ツールなしで終わろうとする)", [], "end"),   # report 無し → 継続促し
        AgentTurn("書く", [_tc("write_artifact", {"name": "report.md", "content": "# r"})], "tool_use"),
        AgentTurn("終了", [_tc("finish", {"report_path": "report.md", "summary": "s"})], "tool_use"),
    ]
    status = agent_loop(FakeLLMClient(turns), ctx, trace, max_steps=10)
    assert status == "completed"
    assert report_exists_and_valid(ctx)


def test_max_steps_triggers_finalize_and_fallback(env):
    ctx, trace = env
    # 常に無害な read を返し続け、finish しない → 上限到達
    loop_turns = [
        AgentTurn("読む", [_tc("read_file", {"path": "app.py"})], "tool_use")
        for _ in range(3)
    ]
    # finalize 用の1ターン（report を書かない → フォールバックに落ちる）
    finalize_turn = AgentTurn("うまく書けない", [], "end")
    client = FakeLLMClient(loop_turns + [finalize_turn])
    status = agent_loop(client, ctx, trace, max_steps=3)
    assert status == "max_steps_exceeded"
    # 最終保証：必ず report.md が残る
    assert report_exists_and_valid(ctx)


def test_max_steps_finalize_can_write_report(env):
    ctx, trace = env
    loop_turns = [
        AgentTurn("読む", [_tc("read_file", {"path": "app.py"})], "tool_use")
        for _ in range(2)
    ]
    finalize_turns = AgentTurn(
        "暫定レポートを書いて終了",
        [_tc("write_artifact", {"name": "report.md", "content": "# 暫定"})],
        "tool_use",
    )
    client = FakeLLMClient(loop_turns + [finalize_turns])
    status = agent_loop(client, ctx, trace, max_steps=2)
    assert status == "max_steps_exceeded"
    assert report_exists_and_valid(ctx)


def test_multiple_tool_calls_in_one_turn(env):
    ctx, trace = env
    turns = [
        AgentTurn(
            "まとめて読む",
            [_tc("read_file", {"path": "app.py"}, "a"),
             _tc("list_dir", {"path": "."}, "b")],
            "tool_use",
        ),
        AgentTurn("書く", [_tc("write_artifact", {"name": "report.md", "content": "# r"})], "tool_use"),
        AgentTurn("終了", [_tc("finish", {"report_path": "report.md", "summary": "s"})], "tool_use"),
    ]
    status = agent_loop(FakeLLMClient(turns), ctx, trace, max_steps=10)
    assert status == "completed"
