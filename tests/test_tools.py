"""ツール検証（APIキー不要）。"""
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

from tools import ToolContext, execute_tool, report_exists_and_valid


@pytest.fixture()
def ctx(tmp_path):
    target = tmp_path / "target"
    target.mkdir()
    (target / "app.py").write_text("print('hello')\n" * 5)
    out = tmp_path / "out"
    return ToolContext(target, out)


def test_unknown_tool_rejected(ctx):
    res = execute_tool(ctx, "definitely_not_a_tool", {})
    assert not res.ok
    assert res.error_code == "unknown_tool"


def test_bad_args_error_result(ctx):
    # read_file に path を渡さない
    res = execute_tool(ctx, "read_file", {})
    assert not res.ok
    assert res.error_code == "bad_args"


def test_read_file_includes_range(ctx):
    res = execute_tool(ctx, "read_file", {"path": "app.py"})
    assert res.ok
    assert "app.py lines 1-" in res.content


def test_read_file_path_denied(ctx):
    res = execute_tool(ctx, "read_file", {"path": "../secret"})
    assert not res.ok
    assert res.error_code in ("path_denied", "not_found")


def test_secret_file_content_not_returned(ctx):
    (ctx.target_root / ".env").write_text("SECRET=topsecretvalue")
    res = execute_tool(ctx, "read_file", {"path": ".env"})
    assert res.ok
    assert "topsecretvalue" not in res.content
    assert "存在のみ" in res.content


def test_write_artifact_stays_in_output(ctx):
    res = execute_tool(ctx, "write_artifact",
                       {"name": "../escape.md", "content": "x"})
    assert not res.ok
    assert res.error_code == "path_denied"


def test_write_artifact_ok(ctx):
    res = execute_tool(ctx, "write_artifact",
                       {"name": "report.md", "content": "# レポート"})
    assert res.ok
    assert (ctx.output_dir / "report.md").is_file()


def test_finish_fails_when_report_missing(ctx):
    res = execute_tool(ctx, "finish",
                       {"report_path": "report.md", "summary": "s"})
    assert not res.ok
    assert res.error_code == "missing"


def test_finish_rejects_empty_report(ctx):
    (ctx.output_dir / "report.md").write_text("")
    res = execute_tool(ctx, "finish",
                       {"report_path": "report.md", "summary": "s"})
    assert not res.ok
    assert res.error_code == "empty"


def test_finish_rejects_wrong_name(ctx):
    (ctx.output_dir / "out.md").write_text("x")
    res = execute_tool(ctx, "finish",
                       {"report_path": "out.md", "summary": "s"})
    assert not res.ok
    assert res.error_code == "bad_path"


def test_finish_ok(ctx):
    (ctx.output_dir / "report.md").write_text("# レポート")
    res = execute_tool(ctx, "finish",
                       {"report_path": "report.md", "summary": "s"})
    assert res.ok
    assert report_exists_and_valid(ctx)


def test_semgrep_config_whitelist(ctx):
    res = execute_tool(ctx, "run_semgrep", {"configs": ["p/evil-not-allowed"]})
    assert not res.ok
    # semgrep 未導入なら semgrep_missing、導入済みなら config_denied
    assert res.error_code in ("config_denied", "semgrep_missing")


def test_allowed_phase_restriction(ctx):
    res = execute_tool(ctx, "read_file", {"path": "app.py"},
                       allowed={"write_artifact", "finish"})
    assert not res.ok
    assert res.error_code == "tool_not_allowed"
