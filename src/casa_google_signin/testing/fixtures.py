"""Pytest fixtures for the library's tests and every plugin's tests.

A plugin's root conftest takes them all with
`from casa_google_signin.testing.fixtures import *`.
"""
from __future__ import annotations

import pytest

from . import network_guard

__all__ = ["no_network"]


@pytest.fixture(autouse=True)
def no_network():
    """No test reaches Google or any other host, and nothing asks Google to
    revoke a token. Yields the guard: `.revokes` and `.attempts` list what was
    refused. Either list non-empty fails the test at teardown, also when the
    code under test caught the error. A test that patches urlopen for its own
    call answers locally and is unaffected."""
    with network_guard() as guard:
        yield guard
    guard.check()
