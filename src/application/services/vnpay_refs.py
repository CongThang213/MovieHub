"""Mapping between our payment ids and VNPay's ``vnp_TxnRef``.

A payment id is a 36-character UUID but VNPay limits ``vnp_TxnRef`` to 34
characters, so we send the 32-character hex form and convert it back on callbacks.
"""
import uuid
from typing import Optional


def to_txn_ref(payment_id: str) -> str:
    return payment_id.replace("-", "")


def payment_id_from_txn_ref(txn_ref: Optional[str]) -> Optional[str]:
    try:
        return str(uuid.UUID(txn_ref))
    except (ValueError, AttributeError, TypeError):
        return None
