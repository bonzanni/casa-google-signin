"""The network guard every library and plugin test runs under.

No test may reach Google, and nothing may ever ask Google to revoke a token:
Google's revoke endpoint ends every sign-in of the Google Cloud project the
plugins share. The guard is checked here directly, outside the autouse
fixture, so a failing teardown can be observed instead of failing this test.
"""
import http.client
import socket
import tempfile
import urllib.request

import pytest
import requests

from casa_google_signin.testing import NetworkBlocked, network_guard

REVOKE_URLS = [
    "https://oauth2.googleapis.com/revoke?token=x",
    "https://accounts.google.com/o/oauth2/revoke",
    "https://example.org/some/path/revoke/",
]


@pytest.mark.parametrize("url", REVOKE_URLS)
def test_a_revoke_through_urlopen_is_answered_and_recorded(url):
    with network_guard() as guard:
        with urllib.request.urlopen(urllib.request.Request(url, data=b"token=x")) as answer:
            assert answer.status == 200
    assert guard.revokes == [url]
    with pytest.raises(AssertionError, match="revoke"):
        guard.check()


def test_any_other_urlopen_is_refused_and_recorded():
    with network_guard() as guard:
        with pytest.raises(NetworkBlocked):
            urllib.request.urlopen("https://oauth2.googleapis.com/token")
    assert guard.attempts == ["https://oauth2.googleapis.com/token"]
    assert guard.revokes == []
    with pytest.raises(AssertionError, match="network"):
        guard.check()


def test_a_refusal_swallowed_by_the_code_still_fails_the_check():
    with network_guard() as guard:
        try:
            urllib.request.urlopen("https://www.googleapis.com/x")
        except OSError:
            pass                     # the code under test hid it
    with pytest.raises(AssertionError):
        guard.check()


def test_a_revoke_through_requests_is_recorded_and_never_sent():
    with network_guard() as guard:
        with pytest.raises(NetworkBlocked):
            requests.post("https://oauth2.googleapis.com/revoke", data={"token": "x"}, timeout=1)
    assert guard.revokes == ["https://oauth2.googleapis.com/revoke"]


def test_a_revoke_through_http_client_is_recorded_and_never_sent():
    with network_guard() as guard:
        conn = http.client.HTTPSConnection("oauth2.googleapis.com", timeout=1)
        with pytest.raises(NetworkBlocked):
            conn.request("POST", "/revoke", body="token=x")
        conn.close()
    assert guard.revokes == ["oauth2.googleapis.com/revoke"]
    assert guard.attempts == []


def test_a_request_to_another_host_through_requests_is_refused():
    with network_guard() as guard:
        with pytest.raises(requests.exceptions.ConnectionError):
            requests.get("https://www.googleapis.com/oauth2/v3/userinfo", timeout=1)
    assert guard.attempts, "the refused lookup or connection is recorded"
    with pytest.raises(AssertionError):
        guard.check()


def test_a_name_lookup_for_another_host_is_refused():
    with network_guard() as guard:
        with pytest.raises(NetworkBlocked):
            socket.getaddrinfo("oauth2.googleapis.com", 443)
    assert guard.attempts == ["oauth2.googleapis.com"]


def test_a_socket_connection_to_another_host_is_refused():
    with network_guard() as guard:
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            with pytest.raises(NetworkBlocked):
                sock.connect(("192.0.2.1", 443))
            with pytest.raises(NetworkBlocked):
                sock.connect_ex(("192.0.2.1", 443))
        finally:
            sock.close()
    assert guard.attempts == [("192.0.2.1", 443), ("192.0.2.1", 443)]


def test_unix_sockets_and_loopback_stay_usable():
    """Casa's broker is a Unix socket and the MCP tests run local servers."""
    with network_guard() as guard:
        with tempfile.TemporaryDirectory() as d:
            server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            server.bind(f"{d}/s")
            server.listen(1)
            client = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            client.connect(f"{d}/s")
            client.close()
            server.close()
        listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        listener.bind(("127.0.0.1", 0))
        listener.listen(1)
        client = socket.create_connection(listener.getsockname(), timeout=1)
        client.close()
        listener.close()
        socket.getaddrinfo("localhost", 80)
    guard.check()
    assert guard.attempts == [] and guard.revokes == []


def test_everything_is_restored_when_the_guard_ends():
    before = (urllib.request.urlopen, socket.socket.connect, socket.socket.connect_ex,
              socket.getaddrinfo, requests.adapters.HTTPAdapter.send,
              http.client.HTTPConnection.putrequest)
    with network_guard():
        pass
    after = (urllib.request.urlopen, socket.socket.connect, socket.socket.connect_ex,
             socket.getaddrinfo, requests.adapters.HTTPAdapter.send,
             http.client.HTTPConnection.putrequest)
    # The autouse fixture is still active around this test, so "restored"
    # means: back to what was in place before this guard started.
    assert before == after


def test_the_autouse_fixture_is_active(no_network):
    with pytest.raises(NetworkBlocked):
        urllib.request.urlopen("https://oauth2.googleapis.com/token")
    # This test's own refusal would fail its teardown; clear it, having
    # seen that the fixture recorded it.
    assert no_network.attempts == ["https://oauth2.googleapis.com/token"]
    no_network.attempts.clear()
