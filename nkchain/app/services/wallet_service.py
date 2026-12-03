#This is a wallet lookup and validation operations that is used by the app services

from sqlalchemy.orm import Session

from app.models.wallet import Wallet


class WalletNotFoundError(Exception):
    """
    This is raised when a requested wallet does not exist.
    """

class WalletAssetMismatchError(Exception):
    """
    This is raised when a wallet does not hold the asset required by an operation.
    """


def get_wallet_or_raise(
        
    db: Session,
    wallet_id: int,
    wallet_role: str,

) -> Wallet:
    #This returns a wallet or raise a role-specific not-found error.
    wallet = db.get(Wallet, wallet_id)

    if wallet is None:

        raise WalletNotFoundError(f"{wallet_role} wallet not found")

    return wallet


def validate_wallet_asset(wallet: Wallet, asset: str, wallet_role: str) -> None:

    """
    This ensures that a wallet holds the asset requested by an operation.
    """

    if wallet.asset.upper() != asset.upper():
        if wallet_role.lower() == "sender":

            message = "Sender Wallet asset does not match transfer asset"
        else:

            message = "Receiver wallet asset does not match transfer asset"

        raise WalletAssetMismatchError(message)
