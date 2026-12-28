# NKCHAIN FILE SUMMARY
# Purpose: Local bearer-token storage and headless token loading.
# Why this file matters: interactive credentials use the OS keyring rather than plaintext files, while environment injection supports non-interactive automation.
# Keep this module within its layer; cross-layer policy belongs at the owning boundary.

"""Local CLI token storage backed by the OS credential manager.

Headless environments can inject NKCHAIN_ACCESS_TOKEN. Interactive use stores
the opaque bearer token in keyring rather than a plaintext configuration file.
"""
import os
import keyring
from keyring.errors import PasswordDeleteError

_SERVICE = "nkchain-cli"
_USERNAME = "current-session"


def get_token() -> str | None:
    injected = os.getenv("NKCHAIN_ACCESS_TOKEN")
    if injected:
        return injected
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
            "The OS credential store is unavailable. Configure a keyring backend "
            "or provide NKCHAIN_ACCESS_TOKEN for headless use."
        ) from exc


def clear_token() -> None:
    try:
        keyring.delete_password(_SERVICE, _USERNAME)
    except PasswordDeleteError:
        pass
    except Exception as exc:
        raise RuntimeError("Could not clear the stored NKChain session.") from exc
