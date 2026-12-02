# Xchange TON Escrow Contract (Tact)

`escrow.tact` implements a non-custodial escrow contract on **The Open Network (TON)**:
- **DepositEscrow**: Locks TON from `buyer` for a given `orderIdHash` and `seller`.
- **ReleaseEscrow**: Triggered by `buyer` (or `arbiter`), sending locked TON directly to `seller`.
- **DisputeEscrow**: Freezes a `LOCKED` order into `DISPUTED`.
- **ResolveDispute**: Triggered by `arbiter` with `refundBps` (`0..10000`), supporting full refunds, full releases, or partial splits.

## Deploying to TON Testnet / Mainnet
1. Scaffold a Tact/Blueprint project:
   ```bash
   npm create ton@latest xchange-ton
   ```
2. Copy `escrow.tact` into `contracts/xchange_escrow.tact`.
3. Build and deploy:
   ```bash
   npx blueprint build
   npx blueprint run --testnet
   ```
4. Set `TON_ESCROW_CONTRACT=<deployed-address>` and `TON_NETWORK=testnet` (or `mainnet`) in Render's Environment Variables.
