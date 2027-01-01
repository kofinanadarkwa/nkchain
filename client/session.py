# NKCHAIN FILE SUMMARY
# Purpose: Secure local bearer-token storage for the interactive terminal client.
# Why this file matters: interactive sessions use the OS credential manager rather than plaintext files or environment-injected tokens.
# Keep this module within its layer; cross-layer policy belongs at the owning boundary.

"""Store the interactive CLI bearer token in the OS credential manager."""

import json
import keyring
from keyring.errors import PasswordDeleteError

_SERVICE = "nkchain-cli"
_USERNAME = "current-session"
_RECOVERY_USERNAME = "recovery-requests"
_PENDING_OPERATION_PREFIX = "pending-financial-operation"
_PENDING_OPERATION_TYPES = {"transfer", "funding", "reversal"}


# Reads the current CLI bearer token from the operating-system credential manager. Returning None when the store is unavailable allows the CLI to fall back to the guest flow instead of reading plaintext token files.
def get_token() -> str | None:
    try:
        return keyring.get_password(_SERVICE, _USERNAME)
    except Exception as exc:
        raise RuntimeError(
            "The OS credential store is unavailable. NKChain cannot safely determine whether a session is saved."
        ) from exc


# Rejects empty tokens and stores a valid bearer token in the OS credential manager. This avoids persisting session credentials in ordinary project files.
def save_token(token: str) -> None:
    if not token:
        raise ValueError("Cannot store an empty access token")
    try:
        keyring.set_password(_SERVICE, _USERNAME, token)
    except Exception as exc:
        raise RuntimeError(
            "The OS credential store is unavailable. Configure a working keyring backend."
        ) from exc


# Deletes the stored CLI session token and treats an already-missing token as a successful cleanup. It surfaces other credential-store failures so logout problems are not silently hidden.
def clear_token() -> None:
    try:
        keyring.delete_password(_SERVICE, _USERNAME)
    except PasswordDeleteError:
        pass
    except Exception as exc:
        raise RuntimeError("Could not clear the stored NKChain session.") from exc

# Stores requester-only recovery receipts in the operating-system credential manager, never in a project file.
def save_recovery_receipt(request_id: int, receipt: str) -> None:
    try:
        raw = keyring.get_password(_SERVICE, _RECOVERY_USERNAME)
        receipts = json.loads(raw) if raw else {}
        receipts[str(request_id)] = receipt
        keyring.set_password(_SERVICE, _RECOVERY_USERNAME, json.dumps(receipts))
    except Exception as exc:
        raise RuntimeError("The OS credential store is unavailable; keep the recovery receipt private and safe.") from exc


# Retrieves the private receipt for a request so a user can resume polling after restarting the CLI.
def get_recovery_receipt(request_id: int) -> str | None:
    try:
        raw = keyring.get_password(_SERVICE, _RECOVERY_USERNAME)
        return json.loads(raw).get(str(request_id)) if raw else None
    except Exception as exc:
        raise RuntimeError(
            "The OS credential store is unavailable. NKChain cannot safely retrieve the private recovery receipt."
        ) from exc


# Removes a receipt after rejection, expiry or successful password change.
def clear_recovery_receipt(request_id: int) -> None:
    try:
        raw = keyring.get_password(_SERVICE, _RECOVERY_USERNAME)
        receipts = json.loads(raw) if raw else {}
        receipts.pop(str(request_id), None)
        if receipts:
            keyring.set_password(_SERVICE, _RECOVERY_USERNAME, json.dumps(receipts))
        else:
            keyring.delete_password(_SERVICE, _RECOVERY_USERNAME)
    except PasswordDeleteError:
        pass
    except Exception:
        # Receipt cleanup is best-effort after the server has already consumed it.
        pass



def _pending_operation_username(user_id: int, operation_type: str) -> str:
    if not isinstance(user_id, int) or isinstance(user_id, bool) or user_id <= 0:
        raise ValueError("A valid user ID is required for pending financial operations.")
    if operation_type not in _PENDING_OPERATION_TYPES:
        raise ValueError("Unsupported pending financial operation type.")
    return f"{_PENDING_OPERATION_PREFIX}:{user_id}:{operation_type}"


# Persists the exact financial request before it is sent so a lost response can be retried with the same idempotency reference, even after restarting the CLI.
def save_pending_financial_operation(user_id: int, operation_type: str, payload: dict) -> None:
    username = _pending_operation_username(user_id, operation_type)
    if not isinstance(payload, dict) or not payload.get("reference"):
        raise ValueError("A pending financial operation must include its original reference.")
    try:
        keyring.set_password(_SERVICE, username, json.dumps(payload, separators=(",", ":")))
    except Exception as exc:
        raise RuntimeError(
            "The OS credential store is unavailable. NKChain will not submit a financial operation without safely retaining its retry reference."
        ) from exc


# Loads the unresolved request for one user and operation type; credential-store failures are surfaced rather than mistaken for no pending request.
def get_pending_financial_operation(user_id: int, operation_type: str) -> dict | None:
    username = _pending_operation_username(user_id, operation_type)
    try:
        raw = keyring.get_password(_SERVICE, username)
        if raw is None:
            return None
        payload = json.loads(raw)
        if not isinstance(payload, dict) or not payload.get("reference"):
            raise ValueError("Stored pending operation is malformed.")
        return payload
    except Exception as exc:
        raise RuntimeError(
            "Could not safely read the pending financial operation from the OS credential store."
        ) from exc


# Removes the retry record only after the API has returned a definitive result or the user has confirmed the operation's outcome.
def clear_pending_financial_operation(user_id: int, operation_type: str) -> None:
    username = _pending_operation_username(user_id, operation_type)
    try:
        keyring.delete_password(_SERVICE, username)
    except PasswordDeleteError:
        pass
    except Exception as exc:
        raise RuntimeError(
            "Could not clear the resolved pending financial operation from the OS credential store."
        ) from exc
