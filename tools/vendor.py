#!/usr/bin/env python3
"""Write the manifest, copy a release into a plugin, check a plugin's copy.

    python tools/vendor.py manifest
    python tools/vendor.py copy <plugin_root>
    python tools/vendor.py check <plugin_root>

A plugin carries `src/casa_google_signin/` as `server/casa_google_signin/` and
`tests/` as `tests/signin/`. The manifest, `src/casa_google_signin/SHA256SUMS`,
lists every one of those files by its path in the plugin, in the
`sha256sum -c` format, sorted by path. It leaves out itself, caches and any .pyc.

`copy` refuses unless this checkout is clean and HEAD is exactly the tag
v<VERSION>, then replaces the two directories in the plugin and runs `check`.
`check` compares the plugin's two directories with what `copy` would write
from this checkout: every file present and byte-identical, the manifest
included, and nothing else (only files inside a __pycache__ or .pytest_cache
directory aside). The plugin's CI runs `check` from
a clone at the tag its VERSION names, which is what catches a vendored file
edited together with its manifest line.

Standard library only: the plugin CI runs it before installing anything.
"""
from __future__ import annotations

import argparse
import hashlib
import shutil
import subprocess
import sys
from pathlib import Path

LIBRARY = Path(__file__).resolve().parent.parent
PACKAGE = LIBRARY / "src" / "casa_google_signin"
TESTS = LIBRARY / "tests"
MANIFEST_NAME = "SHA256SUMS"

# Where each library directory goes in a plugin, relative to the plugin root.
ROOTS = ((PACKAGE, "server/casa_google_signin"), (TESTS, "tests/signin"))
MANIFEST_IN_PLUGIN = f"server/casa_google_signin/{MANIFEST_NAME}"

_CACHE_DIRS = {"__pycache__", ".pytest_cache"}


class Refused(Exception):
    """The command did not run, and nothing was changed."""


def _in_cache(rel: Path) -> bool:
    """A file inside a cache directory. Only the directory parts count: a
    regular file named like a cache is content."""
    return any(part in _CACHE_DIRS for part in rel.parts[:-1])


def _walk(root: Path, *, skip_compiled: bool) -> list[Path]:
    """Every file under `root` (relative to it), files inside cache
    directories left out. `skip_compiled` also leaves out a .pyc anywhere:
    for the library's own tree only, where an ignored stray never reaches
    the manifest. In a plugin's tree a .pyc outside __pycache__ (where
    Python 3 never writes one) is an extra file."""
    if not root.is_dir():
        return []
    out = []
    for path in root.rglob("*"):
        rel = path.relative_to(root)
        if _in_cache(rel) or (skip_compiled and rel.suffix == ".pyc"):
            continue
        if path.is_file() or path.is_symlink():
            out.append(rel)
    return sorted(out)


def vendored_files() -> dict[str, Path]:
    """{path in the plugin: file in this checkout} for every manifest file."""
    files = {}
    for source, target in ROOTS:
        for rel in _walk(source, skip_compiled=True):
            if source == PACKAGE and rel.as_posix() == MANIFEST_NAME:
                continue
            files[f"{target}/{rel.as_posix()}"] = source / rel
    return dict(sorted(files.items()))


def render_manifest() -> bytes:
    lines = [f"{hashlib.sha256(src.read_bytes()).hexdigest()}  {path}\n"
             for path, src in vendored_files().items()]
    return "".join(lines).encode("utf-8")


def version() -> str:
    return (PACKAGE / "VERSION").read_text(encoding="utf-8").strip()


def _expected() -> dict[str, bytes]:
    """What `copy` writes into a plugin: every manifest file and the manifest.
    Refused when this checkout's committed manifest is not current, since
    nothing could then say which bytes a plugin should hold."""
    manifest = PACKAGE / MANIFEST_NAME
    current = render_manifest()
    if not manifest.is_file() or manifest.read_bytes() != current:
        raise Refused(f"{manifest.relative_to(LIBRARY)} is not current: run "
                      "`python tools/vendor.py manifest` and commit it")
    expected = {path: src.read_bytes() for path, src in vendored_files().items()}
    expected[MANIFEST_IN_PLUGIN] = current
    return expected


def _git(*args: str) -> str:
    result = subprocess.run(["git", "-C", str(LIBRARY), *args], capture_output=True, text=True)
    if result.returncode != 0:
        raise Refused(f"git {' '.join(args)} failed: {result.stderr.strip()}")
    return result.stdout.strip()


def _require_release_checkout() -> None:
    status = _git("status", "--porcelain", "--untracked-files=all")
    if status:
        raise Refused("the library checkout is not clean:\n" + status)
    tracked = set(_git("ls-files", "--", "src/casa_google_signin", "tests").splitlines())
    on_disk = {path.relative_to(LIBRARY).as_posix()
               for source, _ in ROOTS
               for path in (source / rel for rel in _walk(source, skip_compiled=True))}
    ignored = sorted(on_disk - tracked)
    if ignored:
        raise Refused("the library checkout is not clean: files git ignores would be copied:\n"
                      + "\n".join(ignored))
    tag = f"v{version()}"
    tagged = subprocess.run(["git", "-C", str(LIBRARY), "rev-parse", "--verify", "--quiet",
                             f"refs/tags/{tag}^{{commit}}"], capture_output=True, text=True)
    head = _git("rev-parse", "HEAD")
    if tagged.returncode != 0 or tagged.stdout.strip() != head:
        raise Refused(f"HEAD is not the tag {tag}: check out the release tag before copying")


def _plugin_files(plugin: Path) -> dict[str, bytes]:
    found = {}
    for _, target in ROOTS:
        for rel in _walk(plugin / target, skip_compiled=False):
            found[f"{target}/{rel.as_posix()}"] = (plugin / target / rel).read_bytes()
    return found


def check(plugin: Path) -> list[str]:
    """Every difference between the plugin's copy and this checkout's."""
    expected, found = _expected(), _plugin_files(plugin)
    problems = []
    for path in sorted(expected.keys() | found.keys()):
        if path not in found:
            problems.append(f"missing: {path}")
        elif path not in expected:
            problems.append(f"not in the release: {path}")
        elif found[path] != expected[path]:
            problems.append(f"differs from the release: {path}")
    return problems


def copy(plugin: Path) -> list[str]:
    if not (plugin / "server").is_dir():
        raise Refused(f"{plugin} has no server/ directory: not a plugin root")
    _require_release_checkout()
    expected = _expected()
    for _, target in ROOTS:
        if (plugin / target).exists():
            shutil.rmtree(plugin / target)
    for path, data in expected.items():
        destination = plugin / path
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_bytes(data)
    return check(plugin)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("manifest", help=f"write src/casa_google_signin/{MANIFEST_NAME}")
    for name, text in (("copy", "vendor this release into a plugin"),
                       ("check", "compare a plugin's copy with this checkout")):
        commands.add_parser(name, help=text).add_argument("plugin_root", type=Path)
    args = parser.parse_args(argv)
    try:
        if args.command == "manifest":
            (PACKAGE / MANIFEST_NAME).write_bytes(render_manifest())
            return 0
        plugin = args.plugin_root.resolve()
        problems = copy(plugin) if args.command == "copy" else check(plugin)
    except Refused as exc:
        print(f"refused: {exc}", file=sys.stderr)
        return 2
    if problems:
        print(f"the sign-in library in {plugin} is not release v{version()}:", file=sys.stderr)
        for problem in problems:
            print(f"  {problem}", file=sys.stderr)
        return 1
    print(f"{plugin}: sign-in library v{version()} verified")
    return 0


if __name__ == "__main__":
    sys.exit(main())
