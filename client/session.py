# NKCHAIN FILE SUMMARY
# Purpose: Secure local bearer-token storage for the interactive terminal client.
# Why this file matters: interactive sessions use the OS credential manager rather than plaintext files or environment-injected tokens.
# Keep this module within its layer; cross-layer policy belongs at the owning boundary.

"""Store the interactive CLI bearer token in the OS credential manager."""

import keyring
from keyring.errors import PasswordDeleteError

_SERVICE = "nkchain-cli"
_USERNAME = "current-session"


def get_token() -> str | None:
    try:
        return keyring.get_password(_SERVICE, _USERNAME)
    except Exception:
        return None


def save_token(token: str) -> None:
    if not token:
        raise ValueError("Cannot store an empty access token")
    try:
        keyring.set_password(_SERVICE, _USERNAME, token)
    except Exception as exc:
        raise RuntimeError(
            "The OS credential store is unavailable. Configure a working keyring backend."
        ) from exc


def clear_token() -> None:
    try:
        keyring.delete_password(_SERVICE, _USERNAME)
    except PasswordDeleteError:
        pass
    except Exception as exc:
        raise RuntimeError("Could not clear the stored NKChain session.") from exc
