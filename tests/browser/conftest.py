"""One browser for the tests of a file, and a real server for each."""

import pytest

from realserver import Real


@pytest.fixture(scope="module")
def one_browser():
    from agentctl_core.testing import browser  # needs Playwright, which only these tests do

    with browser.shared_browsers():
        yield


@pytest.fixture
def real(tmp_path, isolated, real_tmux_bin):
    server = Real(tmp_path, tilde=True)
    server.start()
    try:
        yield server
        assert "Traceback" not in server.server.stderr, server.server.stderr
    finally:
        server.stop()
