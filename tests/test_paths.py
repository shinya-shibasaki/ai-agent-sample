"""パス境界の検証（APIキー不要）。"""
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

from safety import mask_secrets, resolve_inside


def test_allows_normal_relative(tmp_path):
    (tmp_path / "sub").mkdir()
    (tmp_path / "sub" / "a.py").write_text("x")
    resolved = resolve_inside(tmp_path, "sub/a.py")
    assert resolved == (tmp_path / "sub" / "a.py").resolve()


def test_rejects_parent_traversal(tmp_path):
    root = tmp_path / "root"
    root.mkdir()
    (tmp_path / "secret.txt").write_text("s")
    with pytest.raises(ValueError):
        resolve_inside(root, "../secret.txt")


def test_rejects_absolute_outside(tmp_path):
    root = tmp_path / "root"
    root.mkdir()
    with pytest.raises(ValueError):
        resolve_inside(root, "/etc/passwd")


def test_rejects_symlink_escape(tmp_path):
    root = tmp_path / "root"
    root.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "secret.txt").write_text("s")
    link = root / "link"
    try:
        link.symlink_to(outside)
    except (OSError, NotImplementedError):
        pytest.skip("シンボリックリンクを作成できない環境")
    with pytest.raises(ValueError):
        resolve_inside(root, "link/secret.txt")


def test_prefix_confusion_not_allowed(tmp_path):
    # /tmp/app と /tmp/application-secret を取り違えないこと
    root = tmp_path / "app"
    root.mkdir()
    sibling = tmp_path / "application-secret"
    sibling.mkdir()
    (sibling / "x").write_text("s")
    with pytest.raises(ValueError):
        resolve_inside(root, "../application-secret/x")


def test_root_itself_allowed(tmp_path):
    assert resolve_inside(tmp_path, ".") == tmp_path.resolve()


def test_mask_secrets():
    assert "MASKED" in mask_secrets("API_KEY=abcdef123456")
    assert "sk-live" not in mask_secrets("key sk-live-1234567890abcdef")
    pem = "-----BEGIN PRIVATE KEY-----\nAAAA\n-----END PRIVATE KEY-----"
    assert "AAAA" not in mask_secrets(pem)
