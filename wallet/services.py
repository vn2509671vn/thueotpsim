from django.contrib.auth import get_user_model
from django.db import transaction

from .models import Transaction

User = get_user_model()


class InsufficientBalanceError(Exception):
    """Raised when a wallet operation would result in a negative balance."""


def apply(
    user,
    amount: int,
    tx_type: str,
    ref_type: str = "",
    ref_id: str = "",
    note: str = "",
    created_by=None,
) -> Transaction:
    """
    Atomically adjust user's balance and append an immutable Transaction record.
    This is the single entry point for all balance mutations.
    """
    valid_types = {choice[0] for choice in Transaction.Type.choices}
    if tx_type not in valid_types:
        raise ValueError(f"Invalid transaction type: {tx_type}")

    delta = int(amount)

    with transaction.atomic():
        locked_user = User.objects.select_for_update().get(pk=user.pk)
        new_balance = locked_user.balance + delta
        if new_balance < 0:
            raise InsufficientBalanceError(
                f"Số dư không đủ (hiện có {locked_user.balance}đ, cần {-delta}đ)."
            )

        locked_user.balance = new_balance
        locked_user.save(update_fields=["balance"])
        user.balance = new_balance

        return Transaction.objects.create(
            user=locked_user,
            type=tx_type,
            amount=delta,
            balance_after=new_balance,
            ref_type=ref_type,
            ref_id=str(ref_id) if ref_id is not None else "",
            note=note,
            created_by=created_by,
        )
