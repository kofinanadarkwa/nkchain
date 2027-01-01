"""Regression tests for expired-session recovery and transient API failures."""

import client.main as cli


def test_dashboard_expired_token_clears_session_and_reports_expiry(monkeypatch):
    cleared = []
    output = []

    class FakeClient:
        def me(self):
            raise cli.APIError("HTTP 401: token expired", status_code=401)

        def close(self):
            pass

    monkeypatch.setattr(cli, "_api", lambda: FakeClient())
    monkeypatch.setattr(cli, "clear_token", lambda: cleared.append(True))
    monkeypatch.setattr(cli, "console", type("Console", (), {
        "print": staticmethod(lambda value: output.append(str(value)))
    })())

    result = cli._dashboard()

    assert result == "expired"
    assert cleared == [True]
    assert any("expired" in item.lower() for item in output)


def test_dashboard_network_failure_preserves_saved_token(monkeypatch):
    cleared = []
    output = []

    class FakeClient:
        def me(self):
            raise cli.APIError("Cannot reach NKChain API")

        def close(self):
            pass

    monkeypatch.setattr(cli, "_api", lambda: FakeClient())
    monkeypatch.setattr(cli, "clear_token", lambda: cleared.append(True))
    monkeypatch.setattr(cli, "console", type("Console", (), {
        "print": staticmethod(lambda value: output.append(str(value)))
    })())

    result = cli._dashboard()

    assert result == "unavailable"
    assert cleared == []
    assert any("Cannot reach NKChain API" in item for item in output)


def test_main_returns_expired_session_to_welcome_sign_in(monkeypatch):
    guest_flow = []

    monkeypatch.setattr(cli.sys, "argv", ["nkchain"])
    monkeypatch.setattr(cli, "get_token", lambda: "expired-token")
    monkeypatch.setattr(cli, "_dashboard", lambda: "expired")
    monkeypatch.setattr(cli, "_guest_then_dashboard", lambda: guest_flow.append(True))

    cli.main()

    assert guest_flow == [True]
