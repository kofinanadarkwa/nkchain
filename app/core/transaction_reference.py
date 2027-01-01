"""Canonical validation for externally addressable ledger transaction references."""

import re

_REFERENCE_PATTERN = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,99}", re.ASCII)


def normalize_transaction_reference(value: str, label: str = "Transaction") -> str:
    """Return a URL-safe reference or reject ambiguous path/query characters."""
    normalized = value.strip()
    if not normalized or _REFERENCE_PATTERN.fullmatch(normalized) is None:
        raise ValueError(
            f"{label} reference must start with an alphanumeric character and "
            "contain only letters, numbers, periods, underscores, colons or hyphens"
        )
    return normalized
