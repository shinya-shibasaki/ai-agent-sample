"""安全・堅牢性のためのユーティリティ。

- パス境界判定（前方一致ではなく Path.is_relative_to を使う）
- 秘密情報のマスク（トレース／ログに残さない）

このパス制限は教材用のアプリケーションレベル制限であり、
OSレベルの完全なサンドボックスではない。
"""
import re
from pathlib import Path


def resolve_inside(root: Path, user_path: str) -> Path:
    """user_path を root 配下に解決する。root の外へ出る場合は ValueError。

    `..`・絶対パス・シンボリックリンクを resolve() で正規化した上で、
    前方一致ではなく is_relative_to() で境界を判定する。
    （/tmp/app と /tmp/application-secret を取り違えない）
    """
    root = Path(root).resolve()
    if user_path is None:
        user_path = "."
    # 絶対パスが渡されても root 起点として扱い、外へ出れば下で弾く
    candidate = (root / user_path)
    resolved = candidate.resolve()
    if resolved != root and not resolved.is_relative_to(root):
        raise ValueError("対象ディレクトリ外へのアクセスです")
    return resolved


# --- 秘密情報のマスク ---------------------------------------------------------
# APIキー・トークン・秘密鍵などの「値そのもの」をトレースに残さない。
_SECRET_PATTERNS = [
    # PEM 秘密鍵ブロック（複数行）
    (re.compile(
        r"-----BEGIN (?:RSA |EC |DSA |OPENSSH |PGP )?PRIVATE KEY-----.*?"
        r"-----END (?:RSA |EC |DSA |OPENSSH |PGP )?PRIVATE KEY-----",
        re.DOTALL), "[MASKED_PRIVATE_KEY]"),
    # AWS アクセスキーID
    (re.compile(r"\bAKIA[0-9A-Z]{16}\b"), "[MASKED_AWS_KEY]"),
    # Anthropic / OpenAI / Slack 風トークン、GitHub PAT など sk- / xox / ghp_ 等
    (re.compile(r"\b(?:sk|pk|rk)-[A-Za-z0-9_\-]{16,}\b"), "[MASKED_API_KEY]"),
    (re.compile(r"\bxox[baprs]-[A-Za-z0-9\-]{10,}\b"), "[MASKED_SLACK_TOKEN]"),
    (re.compile(r"\bgh[pousr]_[A-Za-z0-9]{20,}\b"), "[MASKED_GITHUB_TOKEN]"),
    (re.compile(r"\bAIza[0-9A-Za-z_\-]{30,}\b"), "[MASKED_GOOGLE_KEY]"),
    # JWT 風
    (re.compile(r"\beyJ[A-Za-z0-9_\-]+\.[A-Za-z0-9_\-]+\.[A-Za-z0-9_\-]+\b"),
     "[MASKED_JWT]"),
    # key/token/secret/password = "value" 形式の代入
    (re.compile(
        r"(?i)\b(api[_-]?key|secret|token|password|passwd|pwd|access[_-]?key)\b"
        r"(\s*[:=]\s*)"
        r"(['\"]?)([^\s'\"]{6,})(\3)"),
     r"\1\2\3[MASKED]\5"),
]


def mask_secrets(text: str) -> str:
    """テキスト中の秘密情報らしき箇所をマスクする。"""
    if not text:
        return text
    for pattern, repl in _SECRET_PATTERNS:
        text = pattern.sub(repl, text)
    return text
