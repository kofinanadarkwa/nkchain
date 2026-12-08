
SUPPORTED_ASSETS = frozenset({"USDT", "USDC"})


def normalize_asset(asset: str) -> str:
    if not isinstance(asset, str):
        raise ValueError("Asset must be a string")

    normalized = asset.strip().upper()

    if normalized not in SUPPORTED_ASSETS:
        raise ValueError(f"Unsupported asset: {normalized}")

    return normalized

""""This gives the schemas and services one shared definition of supported assets."""
