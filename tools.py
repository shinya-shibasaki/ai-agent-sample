"""ツール実体 + JSONスキーマ + 検証 + ToolResult。

LLMが返す引数は信頼せず、必ずPython側で型・値・パスを検証する。
ツールは例外を投げず、失敗も ToolResult(ok=False, ...) として返す
（エージェントが自己修復できる）。
"""
import json
import os
import subprocess
from dataclasses import dataclass
from pathlib import Path

import config
from safety import mask_secrets, resolve_inside

# 内容を返さず「存在のみ」通知するファイル名（秘密情報）
_SECRET_FILENAMES = {".env", ".env.local", ".env.production",
                     "id_rsa", "id_dsa", "id_ecdsa", "id_ed25519"}
_SECRET_SUFFIXES = {".pem", ".key", ".p12", ".pfx"}
# バイナリ／内容を返さない拡張子（拒否種別）
_BINARY_SUFFIXES = {
    ".png", ".jpg", ".jpeg", ".gif", ".bmp", ".ico", ".webp", ".pdf",
    ".zip", ".tar", ".gz", ".bz2", ".xz", ".7z", ".rar", ".jar",
    ".exe", ".dll", ".so", ".dylib", ".class", ".o", ".a",
    ".mp3", ".mp4", ".mov", ".avi", ".woff", ".woff2", ".ttf",
    ".pyc", ".wasm",
}


@dataclass
class ToolResult:
    ok: bool
    content: str            # LLMに見せる要約テキスト
    error_code: str | None = None


class ToolContext:
    """1回の実行に紐づく状態（対象ルート・出力先・semgrep結果キャッシュ）。"""

    def __init__(self, target_root: Path, output_dir: Path):
        self.target_root = Path(target_root).resolve()
        self.output_dir = Path(output_dir).resolve()
        self.output_dir.mkdir(parents=True, exist_ok=True)
        self.semgrep_findings: dict[str, dict] = {}  # SG-001 -> finding
        self._semgrep_seq = 0


# --- ツール実体 --------------------------------------------------------------

def _is_binary_bytes(data: bytes) -> bool:
    return b"\x00" in data


def list_dir(ctx: ToolContext, path=".", recursive=False, max_depth=2,
             max_entries=500) -> ToolResult:
    try:
        max_depth = min(int(max_depth), config.LIST_MAX_DEPTH) if not recursive else int(max_depth)
    except (TypeError, ValueError):
        max_depth = config.LIST_MAX_DEPTH
    try:
        max_entries = min(int(max_entries), config.LIST_MAX_ENTRIES)
    except (TypeError, ValueError):
        max_entries = config.LIST_MAX_ENTRIES
    try:
        root = resolve_inside(ctx.target_root, path)
    except ValueError as e:
        return ToolResult(False, str(e), "path_denied")
    if not root.exists():
        return ToolResult(False, f"{path} は存在しません。", "not_found")
    if not root.is_dir():
        return ToolResult(False, f"{path} はディレクトリではありません。", "not_dir")

    lines: list[str] = []
    truncated = False

    def rel(p: Path) -> str:
        return str(p.relative_to(ctx.target_root)) or "."

    base_depth = 0 if recursive else max_depth
    # BFS で深さと件数を制御
    stack = [(root, 0)]
    while stack:
        current, depth = stack.pop(0)
        try:
            entries = sorted(current.iterdir(), key=lambda x: (not x.is_dir(), x.name))
        except OSError as e:
            lines.append(f"[読み取り不可: {rel(current)}] {e}")
            continue
        for entry in entries:
            if entry.name in config.LIST_EXCLUDE:
                continue
            if len(lines) >= max_entries:
                truncated = True
                break
            marker = "/" if entry.is_dir() else ""
            lines.append(f"{rel(entry)}{marker}")
            if entry.is_dir() and (recursive or depth + 1 <= base_depth) \
                    and depth + 1 <= max_depth:
                stack.append((entry, depth + 1))
        if len(lines) >= max_entries:
            truncated = True
            break

    out = "\n".join(lines) if lines else "(空)"
    if truncated:
        out += f"\n...（{max_entries}件で切り詰め）"
    return ToolResult(True, out)


def read_file(ctx: ToolContext, path=None, start_line=1, max_lines=None) -> ToolResult:
    if not path:
        return ToolResult(False, "path が必要です。", "bad_args")
    try:
        start_line = max(1, int(start_line))
    except (TypeError, ValueError):
        start_line = 1
    try:
        max_lines = int(max_lines) if max_lines is not None else config.READ_MAX_LINES
    except (TypeError, ValueError):
        max_lines = config.READ_MAX_LINES
    max_lines = max(1, min(max_lines, config.READ_MAX_LINES))

    try:
        target = resolve_inside(ctx.target_root, path)
    except ValueError as e:
        return ToolResult(False, str(e), "path_denied")
    if not target.exists():
        return ToolResult(False, f"{path} は存在しません。", "not_found")
    if not target.is_file():
        return ToolResult(False, f"{path} はファイルではありません。", "not_file")

    name = target.name
    if name in _SECRET_FILENAMES or target.suffix in _SECRET_SUFFIXES:
        return ToolResult(
            True,
            f"[存在のみ通知] {path} は秘密情報の可能性が高いため内容は返しません"
            f"（サイズ: {target.stat().st_size} bytes）。",
        )
    if target.suffix.lower() in _BINARY_SUFFIXES:
        return ToolResult(
            True,
            f"[バイナリ/非テキスト: {target.suffix}] {path} の内容は返しません。",
        )

    size = target.stat().st_size
    if size > config.READ_FILE_SIZE_LIMIT:
        return ToolResult(
            False,
            f"{path} はサイズ上限({config.READ_FILE_SIZE_LIMIT} bytes)を超えています"
            f"（{size} bytes）。",
            "too_large",
        )
    raw = target.read_bytes()
    if _is_binary_bytes(raw[:4096]):
        return ToolResult(True, f"[バイナリと判定] {path} の内容は返しません。")

    text = raw.decode("utf-8", errors="replace")
    all_lines = text.splitlines()
    total = len(all_lines)
    end = min(start_line - 1 + max_lines, total)
    chunk = "\n".join(all_lines[start_line - 1:end])
    chunk = mask_secrets(chunk)
    header = f"{path} lines {start_line}-{end} of {total}"
    return ToolResult(True, f"{header}\n{chunk}")


def _semgrep_available() -> bool:
    from shutil import which
    return which("semgrep") is not None


def run_semgrep(ctx: ToolContext, configs=None, exclude_paths=None,
                severity=None, timeout_seconds=None, max_memory_mb=None) -> ToolResult:
    if not _semgrep_available():
        return ToolResult(
            False,
            "semgrep が見つかりません。未導入のため実行できません"
            "（README のインストール手順を参照）。",
            "semgrep_missing",
        )
    configs = configs or ["p/security-audit"]
    if not isinstance(configs, list):
        return ToolResult(False, "configs はリストで指定してください。", "bad_args")
    bad = [c for c in configs if c not in config.SEMGREP_CONFIG_WHITELIST]
    if bad:
        return ToolResult(
            False,
            f"許可されていない config です: {bad}。"
            f"利用可能: {sorted(config.SEMGREP_CONFIG_WHITELIST)}",
            "config_denied",
        )
    exclude_paths = exclude_paths or []
    if not isinstance(exclude_paths, list):
        return ToolResult(False, "exclude_paths はリストで指定してください。", "bad_args")
    severity = severity or []
    if not isinstance(severity, list):
        return ToolResult(False, "severity はリストで指定してください。", "bad_args")
    bad_sev = [s for s in severity if s not in config.SEMGREP_SEVERITY_ALLOWED]
    if bad_sev:
        return ToolResult(
            False,
            f"許可されていない severity です: {bad_sev}。"
            f"利用可能: {sorted(config.SEMGREP_SEVERITY_ALLOWED)}",
            "bad_args",
        )
    try:
        timeout_seconds = int(timeout_seconds) if timeout_seconds else config.SEMGREP_TIMEOUT_DEFAULT
    except (TypeError, ValueError):
        timeout_seconds = config.SEMGREP_TIMEOUT_DEFAULT
    try:
        max_memory_mb = int(max_memory_mb) if max_memory_mb else config.SEMGREP_MAX_MEMORY_MB_DEFAULT
    except (TypeError, ValueError):
        max_memory_mb = config.SEMGREP_MAX_MEMORY_MB_DEFAULT

    # 構造化パラメータを固定コマンドに変換（自由なCLI引数は受け取らない）
    cmd = ["semgrep", "scan", "--json", "--metrics=off",
           "--timeout", str(timeout_seconds),
           "--max-memory", str(max_memory_mb)]
    for c in configs:
        cmd += ["--config", c]
    for e in exclude_paths:
        # 除外パスは文字列としてのみ渡す（シェルは介さない）
        cmd += ["--exclude", str(e)]
    for s in severity:
        cmd += ["--severity", s]
    cmd += ["."]

    env = {"PATH": os.environ.get("PATH", ""), "HOME": os.environ.get("HOME", "")}
    try:
        proc = subprocess.run(  # shell=False（リスト渡し）
            cmd,
            cwd=str(ctx.target_root),
            capture_output=True,
            text=True,
            timeout=config.SEMGREP_SUBPROCESS_TIMEOUT,
            env=env,
        )
    except subprocess.TimeoutExpired:
        return ToolResult(False, "semgrep がタイムアウトしました。", "semgrep_timeout")
    except OSError as e:
        return ToolResult(False, f"semgrep 実行に失敗しました: {e}", "semgrep_error")

    stdout = proc.stdout or ""
    if len(stdout) > config.SEMGREP_OUTPUT_LIMIT:
        # 巨大JSONの暴発防止：生JSONは保存するが解析は行わない
        raw_path = ctx.output_dir / "semgrep_results_raw.json"
        raw_path.write_text(stdout[:config.SEMGREP_OUTPUT_LIMIT], encoding="utf-8")
        return ToolResult(
            False,
            "semgrep の出力が大きすぎます（対象を絞ってください）。"
            f"生出力の一部を {raw_path.name} に保存しました。",
            "semgrep_output_too_large",
        )

    try:
        data = json.loads(stdout) if stdout.strip() else {"results": [], "errors": []}
    except json.JSONDecodeError:
        # エラー時も生stderrを保存して落とさない
        err_path = ctx.output_dir / "semgrep_stderr.txt"
        err_path.write_text(mask_secrets(proc.stderr or ""), encoding="utf-8")
        return ToolResult(
            False,
            f"semgrep のJSON解析に失敗しました（終了コード {proc.returncode}）。"
            f"stderr を {err_path.name} に保存しました。",
            "semgrep_parse_error",
        )

    # 生JSONを保存
    seq = len([p for p in ctx.output_dir.glob("semgrep_results_*.json")]) + 1
    raw_path = ctx.output_dir / f"semgrep_results_{seq}.json"
    raw_path.write_text(mask_secrets(stdout), encoding="utf-8")

    results = data.get("results", [])
    errors = data.get("errors", [])

    # ID付きサマリを作る（値そのものは保存しない：場所・種別のみ）
    summary_lines = []
    for r in results:
        ctx._semgrep_seq += 1
        sg_id = f"SG-{ctx._semgrep_seq:03d}"
        check_id = r.get("check_id", "?")
        pth = r.get("path", "?")
        line = r.get("start", {}).get("line", "?")
        sev = r.get("extra", {}).get("severity", "?")
        msg = mask_secrets(str(r.get("extra", {}).get("message", "")))[:200]
        ctx.semgrep_findings[sg_id] = r
        summary_lines.append(f"{sg_id} [{sev}] {check_id} @ {pth}:{line} — {msg}")

    head = (f"semgrep 実行完了。検出 {len(results)} 件"
            f"（生JSON: {raw_path.name}"
            + (f", エラー {len(errors)} 件" if errors else "") + "）。")
    if not summary_lines:
        return ToolResult(True, head + "\n検出はありませんでした。")
    body = "\n".join(summary_lines)
    note = ("\n（詳細は read_semgrep_findings(ids=[...]) で取得できます）"
            if len(results) > 0 else "")
    return ToolResult(True, f"{head}\n{body}{note}")


def read_semgrep_findings(ctx: ToolContext, ids=None) -> ToolResult:
    if not ids or not isinstance(ids, list):
        return ToolResult(False, "ids はリストで指定してください。", "bad_args")
    out = []
    for sg_id in ids:
        finding = ctx.semgrep_findings.get(sg_id)
        if not finding:
            out.append(f"{sg_id}: 見つかりません。")
            continue
        extra = finding.get("extra", {})
        detail = {
            "id": sg_id,
            "check_id": finding.get("check_id"),
            "path": finding.get("path"),
            "start": finding.get("start", {}).get("line"),
            "end": finding.get("end", {}).get("line"),
            "severity": extra.get("severity"),
            "message": extra.get("message"),
            "lines": extra.get("lines"),
            "cwe": extra.get("metadata", {}).get("cwe"),
            "owasp": extra.get("metadata", {}).get("owasp"),
        }
        out.append(mask_secrets(json.dumps(detail, ensure_ascii=False, indent=2)))
    return ToolResult(True, "\n".join(out))


def write_artifact(ctx: ToolContext, name=None, content=None) -> ToolResult:
    if not name:
        return ToolResult(False, "name が必要です。", "bad_args")
    if content is None:
        return ToolResult(False, "content が必要です。", "bad_args")
    content = str(content)
    if len(content.encode("utf-8")) > config.WRITE_ARTIFACT_MAX_BYTES:
        return ToolResult(False, "content が大きすぎます。", "too_large")
    try:
        target = resolve_inside(ctx.output_dir, name)
    except ValueError as e:
        return ToolResult(False, str(e), "path_denied")
    if target.is_dir():
        return ToolResult(False, f"{name} はディレクトリです。", "is_dir")
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
    except OSError as e:
        return ToolResult(False, f"書き込みに失敗しました: {e}", "write_error")
    return ToolResult(True, f"{target.name} を出力ディレクトリに書き込みました"
                            f"（{len(content)} 文字）。")


def finish(ctx: ToolContext, report_path=None, summary=None) -> ToolResult:
    """終了宣言。成果物 report.md をホスト側で検証する。"""
    if not report_path:
        return ToolResult(False, "report_path が必要です。", "bad_args")
    try:
        resolved = resolve_inside(ctx.output_dir, report_path)
    except ValueError as e:
        return ToolResult(False, str(e), "path_denied")
    if resolved.name != "report.md":
        return ToolResult(False, "report_path には report.md を指定してください。", "bad_path")
    if not resolved.is_file():
        return ToolResult(False, "report.md がまだ作成されていません。", "missing")
    if resolved.stat().st_size == 0:
        return ToolResult(False, "report.md が空です。", "empty")
    return ToolResult(True, "診断を正常に終了しました。")


# --- ディスパッチ ------------------------------------------------------------
_DISPATCH = {
    "list_dir": list_dir,
    "read_file": read_file,
    "run_semgrep": run_semgrep,
    "read_semgrep_findings": read_semgrep_findings,
    "write_artifact": write_artifact,
    "finish": finish,
}


def execute_tool(ctx: ToolContext, name: str, arguments: dict,
                 allowed: set[str] | None = None) -> ToolResult:
    """未知ツール名は拒否。引数は各ツール側で検証。例外は投げずに ToolResult 化。"""
    if allowed is not None and name not in allowed:
        return ToolResult(False, f"このフェーズでは {name} は使用できません。", "tool_not_allowed")
    fn = _DISPATCH.get(name)
    if fn is None:
        return ToolResult(False, f"未知のツールです: {name}", "unknown_tool")
    if not isinstance(arguments, dict):
        return ToolResult(False, "引数はオブジェクトで指定してください。", "bad_args")
    try:
        return fn(ctx, **arguments)
    except TypeError as e:
        return ToolResult(False, f"引数が不正です: {e}", "bad_args")
    except Exception as e:  # ツールは例外を投げない
        return ToolResult(False, f"ツール実行中にエラー: {e}", "tool_error")


# --- ホスト側の成果物検証 ----------------------------------------------------

def report_exists_and_valid(ctx: ToolContext) -> bool:
    report = ctx.output_dir / "report.md"
    return report.is_file() and report.stat().st_size > 0


def write_fallback_report(ctx: ToolContext, run_status: str, note: str = "") -> None:
    """どうしても report.md が無ければホスト側でエラー情報を含む report.md を生成。"""
    report = ctx.output_dir / "report.md"
    body = (
        "# セキュリティ診断レポート（フォールバック）\n\n"
        f"- 終了ステータス: `{run_status}`\n"
        "- このレポートはエージェントが有効な report.md を生成できなかったため、"
        "ホストプログラムが自動生成したものです。\n"
    )
    if note:
        body += f"\n## 補足\n\n{note}\n"
    report.write_text(body, encoding="utf-8")


# --- JSONスキーマ（LLM提示用・プロバイダ非依存） -----------------------------
TOOL_SCHEMAS = [
    {
        "name": "list_dir",
        "description": "対象ルート配下のファイル/ディレクトリ一覧を返す。"
                       "除外(.git, node_modules, venv 等)を適用。件数・深さ上限あり。",
        "parameters": {
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "対象ルートからの相対パス。既定は '.'。"},
                "recursive": {"type": "boolean"},
                "max_depth": {"type": "integer"},
                "max_entries": {"type": "integer"},
            },
        },
    },
    {
        "name": "read_file",
        "description": "ファイルの指定範囲を返す。戻り値に範囲情報(例: app.py lines 1-300 of 1240)"
                       "を含む。サイズ上限・バイナリ判定あり。.env や秘密鍵は存在のみ通知。",
        "parameters": {
            "type": "object",
            "properties": {
                "path": {"type": "string"},
                "start_line": {"type": "integer"},
                "max_lines": {"type": "integer", "description": "1回の最大読み込み行数(既定300)。"},
            },
            "required": ["path"],
        },
    },
    {
        "name": "run_semgrep",
        "description": "semgrep を構造化パラメータで実行する（自由なCLI引数は不可）。"
                       "config はホワイトリストから選ぶ。汎用: p/security-audit, p/owasp-top-ten, "
                       "p/secrets, p/ci。言語別: p/python, p/javascript, p/typescript, p/java, "
                       "p/go, p/ruby, p/php, p/docker 等。検出言語・構成に応じて選ぶこと。",
        "parameters": {
            "type": "object",
            "properties": {
                "configs": {"type": "array", "items": {"type": "string"},
                            "description": "ルールパック。ホワイトリスト内のみ。"},
                "exclude_paths": {"type": "array", "items": {"type": "string"}},
                "severity": {"type": "array", "items": {"type": "string"},
                             "description": "ERROR / WARNING / INFO。"},
                "timeout_seconds": {"type": "integer"},
                "max_memory_mb": {"type": "integer"},
            },
        },
    },
    {
        "name": "read_semgrep_findings",
        "description": "検出件数が多い場合に、指定IDの詳細(該当コード・ルール・CWE/OWASP)を返す。"
                       "ids には SG-001 形式のIDを渡す。",
        "parameters": {
            "type": "object",
            "properties": {
                "ids": {"type": "array", "items": {"type": "string"}},
            },
            "required": ["ids"],
        },
    },
    {
        "name": "write_artifact",
        "description": "出力ディレクトリ内にのみファイルを書き込む(report.md, attack_map.md 等)。",
        "parameters": {
            "type": "object",
            "properties": {
                "name": {"type": "string"},
                "content": {"type": "string"},
            },
            "required": ["name", "content"],
        },
    },
    {
        "name": "finish",
        "description": "診断の終了を宣言する。report.md 作成後に単独で呼ぶこと。"
                       "ホスト側で成果物(存在・非空・出力先内)を検証する。",
        "parameters": {
            "type": "object",
            "properties": {
                "report_path": {"type": "string", "description": "report.md のパス。"},
                "summary": {"type": "string", "description": "診断結果の短い要約。"},
            },
            "required": ["report_path", "summary"],
        },
    },
]
