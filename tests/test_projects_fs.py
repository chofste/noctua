import os

import pytest

from noctua.projects_fs import PathError, ensure_dir, resolve_project_dir

ROOT = "/home/claude/noctua-projects"


def test_empty_returns_none():
    assert resolve_project_dir("", ROOT, False) is None
    assert resolve_project_dir("   ", ROOT, False) is None


def test_relative_goes_under_root():
    p = resolve_project_dir("logo-praxis", ROOT, False)
    assert str(p) == os.path.join(os.path.expanduser(ROOT), "logo-praxis")


def test_absolute_inside_root_ok():
    p = resolve_project_dir(f"{ROOT}/foo/bar", ROOT, False)
    assert str(p).endswith("/noctua-projects/foo/bar")


def test_absolute_outside_root_rejected():
    with pytest.raises(PathError):
        resolve_project_dir("/etc/cron.d/evil", ROOT, False)


def test_traversal_escape_rejected():
    with pytest.raises(PathError):
        resolve_project_dir("../../etc/passwd", ROOT, False)


def test_traversal_back_inside_ok():
    # bleibt am Ende innerhalb root → erlaubt
    p = resolve_project_dir("a/../b", ROOT, False)
    assert str(p).endswith("/noctua-projects/b")


def test_allow_outside_lets_anything_through():
    p = resolve_project_dir("/tmp/whatever", ROOT, True)
    assert str(p) == "/tmp/whatever"


def test_ensure_dir_creates(tmp_path):
    target = tmp_path / "proj1"
    assert ensure_dir(target, git_init=False) is True
    assert target.is_dir()
    assert ensure_dir(target, git_init=False) is False  # existiert schon


def test_ensure_dir_git_init(tmp_path):
    target = tmp_path / "proj2"
    ensure_dir(target, git_init=True)
    assert (target / ".git").is_dir()
