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


# Reads the current CLI bearer token from the operating-system credential manager. Returning None when the store is unavailable allows the CLI to fall back to the guest flow instead of reading plaintext token files.
def get_token() -> str | None:
    try:
        return keyring.get_password(_SERVICE, _USERNAME)
    except Exception:
        return None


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
    except Exception:
        return None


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
