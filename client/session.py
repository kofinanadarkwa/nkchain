# NKCHAIN FILE SUMMARY
# Purpose: Secure local bearer-token storage for the interactive terminal client.
# Why this file matters: interactive sessions use the OS credential manager rather than plaintext files or environment-injected tokens.
# Keep this module within its layer; cross-layer policy belongs at the owning boundary.

"""Store the interactive CLI bearer token in the OS credential manager."""

import keyring
from keyring.errors import PasswordDeleteError

_SERVICE = "nkchain-cli"
_USERNAME = "current-session"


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
