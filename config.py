"""設定・環境変数の読み込み。

モデルIDやsemgrepルール名はバージョンで変わりうる。実行前に最新を確認すること。
"""
import os

try:
    from dotenv import load_dotenv

    load_dotenv()
except Exception:  # python-dotenv 未導入でも動くようにする
    pass


def _int(name: str, default: int) -> int:
    try:
        return int(os.getenv(name, str(default)))
    except (TypeError, ValueError):
        return default


# --- プロバイダ / モデル ---
LLM_PROVIDER = os.getenv("LLM_PROVIDER", "anthropic")
ANTHROPIC_API_KEY = os.getenv("ANTHROPIC_API_KEY")
OPENAI_API_KEY = os.getenv("OPENAI_API_KEY")
ANTHROPIC_MODEL = os.getenv("ANTHROPIC_MODEL", "claude-opus-4-8")
OPENAI_MODEL = os.getenv("OPENAI_MODEL", "gpt-4o")

# --- ループ ---
AGENT_MAX_STEPS = _int("AGENT_MAX_STEPS", 40)

# --- ツールの上限（安全制御） ---
READ_MAX_LINES = 300           # read_file の 1 回の最大読み込み行数（既定）
READ_FILE_SIZE_LIMIT = 2_000_000   # read_file が扱う最大ファイルサイズ(bytes)
LIST_MAX_DEPTH = 2
LIST_MAX_ENTRIES = 500
LIST_EXCLUDE = {".git", "node_modules", "venv", ".venv", "__pycache__",
                ".mypy_cache", ".pytest_cache", "dist", "build", ".idea",
                ".tox", "output"}

WRITE_ARTIFACT_MAX_BYTES = 1_000_000

# --- トレース / マスク ---
TRACE_PREVIEW_CHARS = 200          # 通常モードのプレビュー長
TRACE_PREVIEW_CHARS_VERBOSE = 2000  # --verbose 時のプレビュー長
TRACE_STORE_MAX_CHARS = 4000       # trace.jsonl に保存する結果要約の最大長

# --- semgrep ---
SEMGREP_TIMEOUT_DEFAULT = 120
SEMGREP_MAX_MEMORY_MB_DEFAULT = 1024
SEMGREP_OUTPUT_LIMIT = 5_000_000   # semgrep 標準出力の最大取り込みサイズ(bytes)
SEMGREP_SUBPROCESS_TIMEOUT = 300   # subprocess 全体のタイムアウト(秒)

# run_semgrep で許可する config のホワイトリスト（LLMにはツール説明で候補提示）
SEMGREP_CONFIG_WHITELIST = {
    # 汎用
    "p/security-audit", "p/owasp-top-ten", "p/secrets", "p/ci",
    # 言語別
    "p/python", "p/javascript", "p/typescript", "p/java", "p/go",
    "p/ruby", "p/php", "p/docker", "p/bash", "p/nodejs", "p/flask",
    "p/django", "p/express",
}
SEMGREP_SEVERITY_ALLOWED = {"ERROR", "WARNING", "INFO"}
