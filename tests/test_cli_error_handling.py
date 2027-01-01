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



def test_reversal_timeout_resumes_same_reference_without_second_reversal(monkeypatch):
    pending = {}
    committed_reversals = {}
    calls = []

    class FakeAPI:
        def reverse_transaction(self, transaction_id, reference):
            calls.append((transaction_id, reference))
            if reference not in committed_reversals:
                # Simulate the backend committing the reversal before the
                # HTTP response is lost on the client side.
                committed_reversals[reference] = {
                    "transaction_id": 9001,
                    "reference": reference,
                    "reversal_of_id": transaction_id,
                    "status": "COMPLETED",
                }
                raise cli.OutcomeUnknownError("response timed out after commit")
            return committed_reversals[reference]

    monkeypatch.setattr(
        cli, "save_pending_financial_operation",
        lambda user_id, kind, payload: pending.update({(user_id, kind): dict(payload)}),
    )
    monkeypatch.setattr(
        cli, "clear_pending_financial_operation",
        lambda user_id, kind: pending.pop((user_id, kind), None),
    )
    output = []
    monkeypatch.setattr(cli.console, "print", lambda value: output.append(str(value)))

    api = FakeAPI()
    payload = {"transaction_id": 42, "reference": "REVERSAL-RETRY-001"}

    assert cli._submit_financial_operation(api, 7, "reversal", payload) is None
    assert pending[(7, "reversal")] == payload
    assert len(committed_reversals) == 1

    result = cli._submit_financial_operation(
        api, 7, "reversal", pending[(7, "reversal")], resuming=True
    )

    assert result["transaction_id"] == 9001
    assert calls == [(42, "REVERSAL-RETRY-001"), (42, "REVERSAL-RETRY-001")]
    assert len(committed_reversals) == 1
    assert (7, "reversal") not in pending
