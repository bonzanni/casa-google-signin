"""`tools/vendor.py` against real git repositories.

Each test builds a throwaway copy of this library (its src/, tests/ and
tools/ as they are now) as a git repository, so tags, a dirty tree and a
stale manifest are real, and a throwaway plugin tree to copy into.
"""
import hashlib
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

LIBRARY = Path(__file__).resolve().parent.parent
GIT_ENV = {
    **os.environ,
    "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1",
    "GIT_AUTHOR_NAME": "Test", "GIT_AUTHOR_EMAIL": "test@example.com",
    "GIT_COMMITTER_NAME": "Test", "GIT_COMMITTER_EMAIL": "test@example.com",
}
_IGNORE = shutil.ignore_patterns("__pycache__", "*.pyc", ".pytest_cache")


def git(repo, *args) -> str:
    return subprocess.run(["git", "-C", str(repo), *args], env=GIT_ENV, check=True,
                          capture_output=True, text=True).stdout.strip()


def vendor(repo, *args):
    return subprocess.run([sys.executable, str(repo / "tools" / "vendor.py"), *args],
                          env=GIT_ENV, capture_output=True, text=True)


def make_library(tmp_path, *, tag=True, version="0.1.0") -> Path:
    repo = tmp_path / "library"
    for part in ("src", "tests", "tools"):
        shutil.copytree(LIBRARY / part, repo / part, ignore=_IGNORE)
    shutil.copy(LIBRARY / "requirements.txt", repo / "requirements.txt")
    (repo / ".gitignore").write_text("__pycache__/\n*.pyc\n.pytest_cache/\n")
    (repo / "src" / "casa_google_signin" / "VERSION").write_text(version + "\n")
    git(tmp_path, "init", "-q", "-b", "main", str(repo))
    assert vendor(repo, "manifest").returncode == 0
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "library")
    if tag:
        git(repo, "tag", "-a", f"v{version}", "-m", f"v{version}")
    return repo


def make_plugin(tmp_path) -> Path:
    plugin = tmp_path / "plugin"
    (plugin / "server" / "vendor").mkdir(parents=True)
    (plugin / "server" / "server.py").write_text("# the plugin's own server\n")
    (plugin / "tests").mkdir()
    (plugin / "tests" / "test_server.py").write_text("# the plugin's own tests\n")
    return plugin


def snapshot(root: Path) -> dict[str, bytes]:
    return {p.relative_to(root).as_posix(): p.read_bytes()
            for p in sorted(root.rglob("*")) if p.is_file()}


def manifest_lines(repo) -> list[str]:
    return (repo / "src" / "casa_google_signin" / "SHA256SUMS").read_text().splitlines()


# ── manifest ─────────────────────────────────────────────────────────────────

def test_the_manifest_lists_every_vendored_file_once_sorted_with_its_hash(tmp_path):
    repo = make_library(tmp_path)
    raw = (repo / "src" / "casa_google_signin" / "SHA256SUMS").read_bytes()
    assert raw.endswith(b"\n") and b"\r" not in raw
    lines = raw.decode().splitlines()
    paths = [line.split("  ", 1)[1] for line in lines]
    assert paths == sorted(paths)
    package = repo / "src" / "casa_google_signin"
    expected = sorted(
        [f"server/casa_google_signin/{p.relative_to(package).as_posix()}"
         for p in package.rglob("*") if p.is_file() and p.name != "SHA256SUMS"]
        + [f"tests/signin/{p.relative_to(repo / 'tests').as_posix()}"
           for p in (repo / "tests").rglob("*") if p.is_file()])
    assert paths == expected
    for line in lines:
        digest, path = line.split("  ", 1)
        local = (package / path.removeprefix("server/casa_google_signin/")
                 if path.startswith("server/") else repo / "tests" / path.removeprefix("tests/signin/"))
        assert digest == hashlib.sha256(local.read_bytes()).hexdigest()


def test_the_manifest_leaves_out_itself_and_caches(tmp_path):
    repo = make_library(tmp_path)
    package = repo / "src" / "casa_google_signin"
    (package / "__pycache__").mkdir()
    (package / "__pycache__" / "errors.cpython-311.pyc").write_bytes(b"x")
    (repo / "tests" / "stray.pyc").write_bytes(b"x")
    (repo / "tests" / ".pytest_cache").mkdir()
    (repo / "tests" / ".pytest_cache" / "README.md").write_text("cache")
    before = manifest_lines(repo)
    assert vendor(repo, "manifest").returncode == 0
    assert manifest_lines(repo) == before
    assert not any("SHA256SUMS" in line or "cache" in line or line.endswith(".pyc")
                   for line in before)


def test_the_manifest_is_rewritten_when_a_file_changes(tmp_path):
    repo = make_library(tmp_path)
    before = manifest_lines(repo)
    (repo / "src" / "casa_google_signin" / "errors.py").write_text("# changed\n")
    assert vendor(repo, "manifest").returncode == 0
    after = manifest_lines(repo)
    changed = [line for line in after if line not in before]
    assert [line.split("  ", 1)[1] for line in changed] == ["server/casa_google_signin/errors.py"]


# ── copy ─────────────────────────────────────────────────────────────────────

def test_copy_from_the_tagged_clean_checkout_vendors_exactly_the_manifest(tmp_path):
    repo, plugin = make_library(tmp_path), make_plugin(tmp_path)
    result = vendor(repo, "copy", str(plugin))
    assert result.returncode == 0, result.stderr
    got = snapshot(plugin)
    assert got.pop("server/server.py") == b"# the plugin's own server\n"
    assert got.pop("tests/test_server.py") == b"# the plugin's own tests\n"
    expected = {line.split("  ", 1)[1] for line in manifest_lines(repo)}
    expected.add("server/casa_google_signin/SHA256SUMS")
    assert set(got) == expected
    assert got["server/casa_google_signin/SHA256SUMS"] == \
        (repo / "src" / "casa_google_signin" / "SHA256SUMS").read_bytes()
    assert got["server/casa_google_signin/errors.py"] == \
        (repo / "src" / "casa_google_signin" / "errors.py").read_bytes()
    assert got["tests/signin/conftest.py"] == (repo / "tests" / "conftest.py").read_bytes()


def _load_vendor(repo):
    """The library copy's tools/vendor.py, imported in this process."""
    import importlib.util
    spec = importlib.util.spec_from_file_location("vendor_under_test", repo / "tools" / "vendor.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_copy_reads_back_what_it_wrote_and_reports_a_bad_write(tmp_path, monkeypatch):
    """A write that lands wrong is reported by copy itself, before it returns."""
    repo, plugin = make_library(tmp_path), make_plugin(tmp_path)
    for name, value in GIT_ENV.items():
        monkeypatch.setenv(name, value)
    module = _load_vendor(repo)
    real_write_bytes = Path.write_bytes

    def write_bytes(path, data):
        if path.as_posix().endswith("server/casa_google_signin/locks.py"):
            data = data + b"# torn\n"
        return real_write_bytes(path, data)

    monkeypatch.setattr(Path, "write_bytes", write_bytes)
    assert module.copy(plugin) == ["differs from the release: server/casa_google_signin/locks.py"]


def test_copy_replaces_the_two_roots_entirely(tmp_path):
    repo, plugin = make_library(tmp_path), make_plugin(tmp_path)
    (plugin / "server" / "casa_google_signin").mkdir()
    (plugin / "server" / "casa_google_signin" / "old_module.py").write_text("old")
    (plugin / "tests" / "signin").mkdir()
    (plugin / "tests" / "signin" / "test_signin_old.py").write_text("old")
    assert vendor(repo, "copy", str(plugin)).returncode == 0
    assert not (plugin / "server" / "casa_google_signin" / "old_module.py").exists()
    assert not (plugin / "tests" / "signin" / "test_signin_old.py").exists()
    assert vendor(repo, "check", str(plugin)).returncode == 0


def test_copy_refuses_an_untagged_checkout(tmp_path):
    repo, plugin = make_library(tmp_path, tag=False), make_plugin(tmp_path)
    before = snapshot(plugin)
    result = vendor(repo, "copy", str(plugin))
    assert result.returncode != 0
    assert "v0.1.0" in result.stderr
    assert snapshot(plugin) == before


def test_copy_refuses_when_the_tag_is_on_another_commit(tmp_path):
    repo, plugin = make_library(tmp_path), make_plugin(tmp_path)
    (repo / "README.md").write_text("later\n")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "after the tag")
    before = snapshot(plugin)
    result = vendor(repo, "copy", str(plugin))
    assert result.returncode != 0
    assert "v0.1.0" in result.stderr
    assert snapshot(plugin) == before


def test_copy_refuses_a_tag_of_another_version(tmp_path):
    repo, plugin = make_library(tmp_path, tag=False), make_plugin(tmp_path)
    git(repo, "tag", "-a", "v0.0.9", "-m", "v0.0.9")
    assert vendor(repo, "copy", str(plugin)).returncode != 0


@pytest.mark.parametrize("dirt", ["modified", "staged", "untracked", "ignored_in_package"])
def test_copy_refuses_a_dirty_checkout(tmp_path, dirt):
    repo, plugin = make_library(tmp_path), make_plugin(tmp_path)
    package = repo / "src" / "casa_google_signin"
    if dirt == "modified":
        (package / "errors.py").write_text("# edited after the tag\n")
    elif dirt == "staged":
        (package / "new.py").write_text("x = 1\n")
        git(repo, "add", "-A")
    elif dirt == "untracked":
        (repo / "tests" / "test_signin_extra.py").write_text("")
    else:                      # a file git ignores would still be copied
        (repo / ".gitignore").write_text("__pycache__/\n*.pyc\n.pytest_cache/\n*.local\n")
        git(repo, "commit", "-q", "-am", "ignore *.local")
        git(repo, "tag", "-f", "-a", "v0.1.0", "-m", "v0.1.0")
        (package / "secrets.local").write_text("not for a plugin")
    before = snapshot(plugin)
    result = vendor(repo, "copy", str(plugin))
    assert result.returncode != 0
    assert "clean" in result.stderr
    assert snapshot(plugin) == before


def test_copy_refuses_a_stale_manifest(tmp_path):
    repo, plugin = make_library(tmp_path, tag=False), make_plugin(tmp_path)
    (repo / "src" / "casa_google_signin" / "errors.py").write_text("# changed\n")
    git(repo, "commit", "-q", "-am", "changed without the manifest")
    git(repo, "tag", "-a", "v0.1.0", "-m", "v0.1.0")
    before = snapshot(plugin)
    result = vendor(repo, "copy", str(plugin))
    assert result.returncode != 0
    assert "manifest" in result.stderr
    assert snapshot(plugin) == before


def test_copy_refuses_a_plugin_root_without_a_server_directory(tmp_path):
    repo = make_library(tmp_path)
    (tmp_path / "nothing").mkdir()
    result = vendor(repo, "copy", str(tmp_path / "nothing"))
    assert result.returncode != 0
    assert not (tmp_path / "nothing" / "server").exists()


# ── check ────────────────────────────────────────────────────────────────────

@pytest.fixture
def vendored(tmp_path):
    repo, plugin = make_library(tmp_path), make_plugin(tmp_path)
    assert vendor(repo, "copy", str(plugin)).returncode == 0
    return repo, plugin


def test_check_passes_on_a_fresh_copy_and_ignores_caches(vendored):
    repo, plugin = vendored
    cache = plugin / "server" / "casa_google_signin" / "__pycache__"
    cache.mkdir()
    (cache / "errors.cpython-311.pyc").write_bytes(b"x")
    (plugin / "tests" / "signin" / "__pycache__").mkdir()
    (plugin / "tests" / "signin" / ".pytest_cache").mkdir()
    (plugin / "tests" / "signin" / ".pytest_cache" / "v").write_text("x")
    result = vendor(repo, "check", str(plugin))
    assert result.returncode == 0, result.stderr


def test_check_finds_one_changed_byte(vendored):
    """An edit to a vendored file."""
    repo, plugin = vendored
    target = plugin / "server" / "casa_google_signin" / "locks.py"
    data = bytearray(target.read_bytes())
    data[-2] ^= 0x01
    target.write_bytes(bytes(data))
    result = vendor(repo, "check", str(plugin))
    assert result.returncode == 1
    assert "server/casa_google_signin/locks.py" in result.stderr


def test_check_finds_an_added_file(vendored):
    """A file added under a vendored root."""
    repo, plugin = vendored
    (plugin / "tests" / "signin" / "test_signin_local.py").write_text("def test(): pass\n")
    result = vendor(repo, "check", str(plugin))
    assert result.returncode == 1
    assert "tests/signin/test_signin_local.py" in result.stderr


@pytest.mark.parametrize("name", ["server/casa_google_signin/__pycache__",
                                  "tests/signin/.pytest_cache",
                                  "server/casa_google_signin/x.pyc"])
def test_check_finds_a_cache_like_file_outside_a_cache_directory(vendored, name):
    """Only files inside a __pycache__ or .pytest_cache directory are caches;
    a file named like one, or a .pyc anywhere else, is not in the release."""
    repo, plugin = vendored
    (plugin / name).write_bytes(b"not in the release\n")
    result = vendor(repo, "check", str(plugin))
    assert result.returncode == 1
    assert f"not in the release: {name}" in result.stderr


def test_check_finds_a_file_changed_together_with_its_manifest_line(vendored):
    """The edit the plugin's offline test cannot see."""
    repo, plugin = vendored
    target = plugin / "server" / "casa_google_signin" / "durable.py"
    target.write_text(target.read_text() + "\n# a local change\n")
    sums = plugin / "server" / "casa_google_signin" / "SHA256SUMS"
    digest = hashlib.sha256(target.read_bytes()).hexdigest()
    sums.write_text("".join(
        f"{digest}  {line.split('  ', 1)[1]}\n" if line.endswith("  server/casa_google_signin/durable.py")
        else line + "\n" for line in sums.read_text().splitlines()))
    result = vendor(repo, "check", str(plugin))
    assert result.returncode == 1
    assert "server/casa_google_signin/durable.py" in result.stderr
    assert "server/casa_google_signin/SHA256SUMS" in result.stderr


def test_check_finds_a_missing_file(vendored):
    repo, plugin = vendored
    (plugin / "tests" / "signin" / "test_signin_locks.py").unlink()
    result = vendor(repo, "check", str(plugin))
    assert result.returncode == 1
    assert "tests/signin/test_signin_locks.py" in result.stderr


def test_check_finds_a_plugin_without_the_library(tmp_path):
    repo, plugin = make_library(tmp_path), make_plugin(tmp_path)
    assert vendor(repo, "check", str(plugin)).returncode == 1


def test_check_compares_with_the_checkout_it_runs_in(vendored, tmp_path):
    """The plugin CI clones the library at the plugin's VERSION tag and runs
    check from there; a copy of another release does not pass."""
    repo, plugin = vendored
    other = make_library(tmp_path / "other", version="0.1.1")
    (other / "src" / "casa_google_signin" / "errors.py").write_text("# 0.1.1\n")
    assert vendor(other, "manifest").returncode == 0
    result = vendor(other, "check", str(plugin))
    assert result.returncode == 1
    assert "server/casa_google_signin/VERSION" in result.stderr


def test_an_unknown_command_is_refused(tmp_path):
    repo = make_library(tmp_path)
    assert vendor(repo, "publish").returncode != 0
