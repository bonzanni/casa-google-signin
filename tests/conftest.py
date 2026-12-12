"""Path setup for the library's tests, in either of their two homes.

In this repository the tests sit in `tests/` and the package in
`src/casa_google_signin/`, with the runtime requirements installed in the
environment. A plugin carries the same files as `tests/signin/` and
`server/casa_google_signin/`, with the requirements in `server/vendor/`.
Every test asks the `signin_home` fixture which of the two it runs in, so
none of them hard-codes a layout.
"""
import sys
from dataclasses import dataclass
from pathlib import Path

import pytest

_HERE = Path(__file__).resolve().parent


@dataclass(frozen=True)
class SignInHome:
    package: Path          # the casa_google_signin package directory
    tests: Path            # this directory
    vendor: Path | None    # the plugin's server/vendor, None in the library repository

    @property
    def in_plugin(self) -> bool:
        return self.vendor is not None


def _find_home() -> SignInHome:
    library_src = _HERE.parent / "src"
    if (library_src / "casa_google_signin").is_dir():
        return SignInHome(library_src / "casa_google_signin", _HERE, None)
    server = _HERE.parent.parent / "server"
    if (server / "casa_google_signin").is_dir():
        return SignInHome(server / "casa_google_signin", _HERE, server / "vendor")
    raise RuntimeError(f"no casa_google_signin package found near {_HERE}")


_HOME = _find_home()

# Appended after anything already on the path, never inserted in front: in a
# plugin the root conftest has already put server/ and server/vendor/ first.
for _path in (_HOME.package.parent, _HOME.vendor):
    if _path is not None and str(_path) not in sys.path:
        sys.path.append(str(_path))

from casa_google_signin.testing.fixtures import *  # noqa: E402,F401,F403


@pytest.fixture
def signin_home() -> SignInHome:
    return _HOME

