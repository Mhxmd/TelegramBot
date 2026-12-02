from abc import ABC, abstractmethod
from dataclasses import dataclass


@dataclass(frozen=True)
class OnChainPaymentInstruction:
    chain: str
    contract_address: str
    order_code: str
    amount_minor: int
    currency: str
    payload_boc_or_calldata: str


class EscrowProvider(ABC):
    """Chain-agnostic escrow adapter (TON Tact first, EVM Base Sepolia later)."""

    @abstractmethod
    def build_deposit_instruction(
        self, *, order_code: str, seller_address: str, amount_minor: int, currency: str
    ) -> OnChainPaymentInstruction:
        ...

    @abstractmethod
    async def verify_deposit_tx(self, *, tx_hash: str, expected_order_code: str, expected_minor: int) -> bool:
        ...


class TONEscrowProvider(EscrowProvider):
    def __init__(self, contract_address: str) -> None:
        self.contract_address = contract_address

    def build_deposit_instruction(
        self, *, order_code: str, seller_address: str, amount_minor: int, currency: str = "TON"
    ) -> OnChainPaymentInstruction:
        return OnChainPaymentInstruction(
            chain="ton",
            contract_address=self.contract_address,
            order_code=order_code,
            amount_minor=amount_minor,
            currency=currency,
            payload_boc_or_calldata=f"deposit:{order_code}:{seller_address}",
        )

    async def verify_deposit_tx(self, *, tx_hash: str, expected_order_code: str, expected_minor: int) -> bool:
        # Implemented in Phase 4 with TONAPI / TON Center indexer polling
        raise NotImplementedError("TON indexer verification is scheduled for Phase 4.")
