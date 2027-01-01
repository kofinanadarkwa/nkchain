"""Regression tests ensuring API and credential-store failures stay terminal-safe."""

import client.main as cli


def test_guest_api_health_failure_is_reported_without_traceback(monkeypatch):
    output = []

    class FakeClient:
        def health(self):
            raise cli.APIError("Cannot reach NKChain API")

        def close(self):
            pass

    monkeypatch.setattr(cli.sys, "argv", ["nkchain"])
    monkeypatch.setattr(cli, "get_token", lambda: None)
    monkeypatch.setattr(cli, "NKChainClient", FakeClient)
    monkeypatch.setattr(cli.console, "print", lambda value: output.append(str(value)))

    cli.main()

    assert any("Cannot reach NKChain API" in item for item in output)


def test_main_reports_credential_store_read_failure(monkeypatch):
    output = []

    def unavailable():
        raise RuntimeError("The OS credential store is unavailable.")

    monkeypatch.setattr(cli.sys, "argv", ["nkchain"])
    monkeypatch.setattr(cli, "get_token", unavailable)
    monkeypatch.setattr(cli.console, "print", lambda value: output.append(str(value)))

    cli.main()

    assert any("OS credential store is unavailable" in item for item in output)


def test_main_reports_token_cleanup_failure_after_expiry(monkeypatch):
    output = []

    class FakeClient:
        def me(self):
            raise cli.APIError("HTTP 401: expired", status_code=401)

        def close(self):
            pass

    def cleanup_failure():
        raise RuntimeError("Could not clear the stored NKChain session.")

    monkeypatch.setattr(cli.sys, "argv", ["nkchain"])
    monkeypatch.setattr(cli, "get_token", lambda: "expired-token")
    monkeypatch.setattr(cli, "_api", lambda: FakeClient())
    monkeypatch.setattr(cli, "clear_token", cleanup_failure)
    monkeypatch.setattr(cli.console, "print", lambda value: output.append(str(value)))

    cli.main()

    assert any("Could not clear the stored NKChain session" in item for item in output)


def test_get_token_surfaces_keyring_failure(monkeypatch):
    import client.session as session

    def unavailable(*args, **kwargs):
        raise RuntimeError("backend unavailable")

    monkeypatch.setattr(session.keyring, "get_password", unavailable)

    try:
        session.get_token()
    except RuntimeError as exc:
        assert "credential store" in str(exc).lower()
    else:
        raise AssertionError("Credential-store failure was mistaken for no saved session.")


def test_get_recovery_receipt_surfaces_keyring_failure(monkeypatch):
    import client.session as session

    def unavailable(*args, **kwargs):
        raise RuntimeError("backend unavailable")

    monkeypatch.setattr(session.keyring, "get_password", unavailable)

    try:
        session.get_recovery_receipt(12)
    except RuntimeError as exc:
        assert "credential store" in str(exc).lower()
    else:
        raise AssertionError("Credential-store failure was mistaken for a missing receipt.")
