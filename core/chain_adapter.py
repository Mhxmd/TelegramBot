from abc import ABC, abstractmethod
from dataclasses import dataclass
import httpx

from core.config import settings


@dataclass(frozen=True)
class OnChainPaymentInstruction:
    chain: str
    contract_address: str
    order_code: str
    amount_minor: int
    currency: str
    payload_comment: str


def sgd_minor_to_nanoton(sgd_minor: int) -> int:
    """Convert SGD cents to nanotons using configured SGD_CENTS_PER_TON rate."""
    cents_per_ton = max(1, settings.sgd_cents_per_ton)
    return int((sgd_minor * 1_000_000_000) // cents_per_ton)


class EscrowProvider(ABC):
    """Chain-agnostic escrow adapter (TON Tact first, EVM Base Sepolia later)."""

    @abstractmethod
    def build_deposit_instruction(
        self, *, order_code: str, seller_address: str, amount_minor: int, currency: str
    ) -> OnChainPaymentInstruction:
        ...

    @abstractmethod
    async def verify_deposit_tx(
        self, *, tx_hash: str, expected_order_code: str, expected_minor: int
    ) -> bool:
        ...


class TONEscrowProvider(EscrowProvider):
    def __init__(self, contract_address: str | None = None) -> None:
        self.contract_address = contract_address or settings.ton_escrow_contract

    def build_deposit_instruction(
        self, *, order_code: str, seller_address: str, amount_minor: int, currency: str = "TON"
    ) -> OnChainPaymentInstruction:
        nanotons = sgd_minor_to_nanoton(amount_minor) if currency == "SGD" else amount_minor
        return OnChainPaymentInstruction(
            chain=f"ton:{settings.ton_network}",
            contract_address=self.contract_address,
            order_code=order_code,
            amount_minor=nanotons,
            currency="TON",
            payload_comment=f"XCHANGE:{order_code}",
        )

    async def verify_deposit_tx(
        self, *, tx_hash: str, expected_order_code: str, expected_minor: int
    ) -> bool:
        """
        Verify a deposit transaction on TON Center v3 API by matching
        destination contract, order_code in comment/body, and nanoton value.
        """
        if not self.contract_address:
            return False

        headers: dict[str, str] = {}
        if settings.ton_center_api_key:
            headers["X-API-Key"] = settings.ton_center_api_key

        url = f"{settings.ton_center_api_base}/transactions"
        params = {"account": self.contract_address, "limit": 25}
        async with httpx.AsyncClient(timeout=15) as client:
            resp = await client.get(url, params=params, headers=headers)
            resp.raise_for_status()
            data = resp.json()

        for tx in data.get("transactions", []):
            if tx_hash and tx.get("hash") != tx_hash:
                continue
            desc = tx.get("description") or {}
            if desc.get("aborted"):
                continue
            in_msg = tx.get("in_msg") or {}
            val = int(in_msg.get("value") or 0)
            decoded = str((in_msg.get("message_content") or {}).get("decoded") or "")
            if expected_order_code in decoded and val >= expected_minor:
                return True
        return False
