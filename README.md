# A Verifiable Benefit-Sharing System for the Cali Fund

Reference implementation of the three-layer verification-and-allocation artefact
described in the thesis *"A Verifiable Benefit-Sharing System for the Cali Fund:
Blockchain Records"* (Emmanuel Kaija, Uganda Christian University, 2026).

The Cali Fund (established under CBD Decision 16/2) shares benefits arising from
the use of **digital sequence information (DSI)** and must direct **at least half**
of its resources to **Indigenous Peoples and Local Communities (IPLCs)**. This
project converts the Fund's *trusted* assurance into one that can be **independently
and continuously verified**, through three layers:

| Layer | Purpose | Artefact |
|-------|---------|----------|
| 1. Distributed-ledger verification | Tamper-evident, independently checkable, append-only records | `besu-qbft-genesis.json` (permissioned Hyperledger Besu / QBFT network) |
| 2. Formally verified smart contract | Enforces the mandatory minimum IPLC share **by construction** | `src/AllocationLedger.sol`, `test/AllocationLedger.t.sol`, `foundry.toml` |
| 3. Natural-language interface | Makes the verified record accessible with cited answers | `interface.py` |

An **executable reference model** (`reference_model.py`) re-implements the identical
allocation logic and invariants in Python and produces the verification, mutation,
synthetic-data, and benchmark results (`results.json`).

## The four safety invariants (Table 4.3)

They are written as inline `assert`s in `src/AllocationLedger.sol` and discharged
by the Solidity SMTChecker (CHC engine); the exact transcript is in
[`SMTCHECKER_TRANSCRIPT.txt`](SMTCHECKER_TRANSCRIPT.txt).

1. **Conservation of funds** — `iplc + other == total`.
2. **Mandatory IPLC share** — `2 * iplc >= total` (≥ 50 % to IPLCs, for *every*
   amount; the *other* share is floored and the remainder favours IPLCs, so odd
   amounts at the 50 % boundary never shortchange IPLCs).
3. **No over-disbursement** — cumulative authorised disbursements never exceed the
   funds allocated.
4. **Append-only log** — existing records are never modified or removed.

## Trust boundary

The system renders recorded data **tamper-evident** and each allocation
**provably correct**, but it **cannot render a self-reported input true** (the
oracle problem). The truthfulness of a contributor's declared revenue/profit is
explicitly out of scope.

## Quick start

```bash
# Layer 2 + 3 evaluation (pure Python, no dependencies):
python3 reference_model.py     # writes results.json
python3 interface.py           # demonstrates the natural-language interface

# Layer 2 machine-checked verification (needs Foundry + z3):
forge test                                   # property/invariant tests
FOUNDRY_PROFILE=smtchecker forge build       # discharge the invariants (CHC)
```

Full, reproducible instructions — including installing Foundry, exposing z3 to
the SMTChecker, and running the optional generative interface path with Ollama —
are in [`RUN_INSTRUCTIONS.md`](RUN_INSTRUCTIONS.md).

## Reproducibility

All runs are seeded (`verification seed = 20260224`, `dataset seed = 16022025`),
so every figure in `results.json` and in Chapter 5 of the thesis regenerates
exactly. See `RUN_INSTRUCTIONS.md` for the mapping from commands to thesis tables.
