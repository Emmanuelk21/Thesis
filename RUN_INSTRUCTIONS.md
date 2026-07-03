# Run instructions

This document reproduces every result reported in Chapter 5 of the thesis. It is
organised by layer and maps each command to the table or figure it produces.

## Contents / artefact manifest

| File | Role |
|------|------|
| `src/AllocationLedger.sol` | Layer 2 — the Solidity allocation contract (Listing 4.1) |
| `test/AllocationLedger.t.sol` | Foundry property-based & invariant test suite |
| `foundry.toml` | Foundry + SMTChecker configuration |
| `besu-qbft-genesis.json` | Layer 1 — example permissioned Besu QBFT genesis |
| `reference_model.py` | Executable reference model → `results.json` (Tables 5.2, 5.5; benchmark) |
| `interface.py` | Layer 3 — natural-language interface (deterministic + generative paths) |
| `results.json` | Checked-in snapshot of the reference-model outputs |
| `SMTCHECKER_TRANSCRIPT.txt` | Per-assertion CHC discharge transcript (Section 5.3.1) |
| `GAS_REPORT.txt` | Foundry gas report snapshot (Table 5.3) |

---

## 1. Reference model, interface, and benchmark (no dependencies)

The reference model and the interface's deterministic path use **only the Python
standard library**.

```bash
python3 reference_model.py     # → results.json
python3 interface.py           # interface demonstration
```

`reference_model.py` reproduces:

- **Table 5.2** — property-based testing (300 sequences), guard testing (2,000
  trials each), bounded-exhaustive checking (1,005,201 allocations), mutation
  testing (Mutations A and B), and the seeded end-to-end boundary case.
- **Table 5.5** — the synthetic dataset (seed `16022025`).
- **Table 5.4 / Figure 5.2** — the 32-question ground-truth benchmark; the
  deterministic interface path answers all 32 with 100 % accuracy and citations.

Seeds are fixed (`verification = 20260224`, `dataset = 16022025`) so the figures
regenerate exactly.

> Note on data-dependent totals: the dataset in Table 5.5 of the thesis was
> generated with a particular generator configuration. This artefact ships a
> self-consistent generator whose totals are reproducible from the committed
> seed; the *invariants* (0 violations, ≥ 50 % IPLC share, append-only) hold
> regardless of configuration, which is the property under test.

---

## 2. Smart-contract layer (Foundry + z3)

### 2.1 Install Foundry

```bash
curl -L https://foundry.paradigm.xyz | bash
source ~/.bashrc      # or restart the shell
foundryup
forge install foundry-rs/forge-std --no-git   # test library → lib/forge-std
```

### 2.2 Property-based and invariant tests (Section 5.3.2)

```bash
forge test -vv               # 6 tests: unit, fuzz, guards, stateful invariants
forge test --gas-report      # regenerates the numbers behind GAS_REPORT.txt (Table 5.3)
```

The suite realises the property-based testing method with Foundry's native
fuzzing (2,000 runs) and stateful invariant testing (300 runs × depth 30).

### 2.3 Machine-checked discharge of the invariants (Section 5.3.1)

The Solidity SMTChecker needs a **z3** shared library. The compiler build shipped
with Foundry expects `libz3.so.4.12`, which the matching pip wheel provides:

```bash
pip install z3-solver==4.12.2.0
# Expose the wheel's shared library to the compiler:
export LD_LIBRARY_PATH="$(python3 -c 'import z3,os;print(os.path.dirname(z3.__file__))')/lib:$LD_LIBRARY_PATH"
```

Then discharge the assertions with the dedicated profile:

```bash
FOUNDRY_PROFILE=smtchecker forge build
```

Expected output (also captured in `SMTCHECKER_TRANSCRIPT.txt`):

```
Info: CHC: Assertion violation check is safe!   // (I1) iplc + other == total
Info: CHC: Assertion violation check is safe!   // (I2) 2 * iplc >= total
Info: CHC: Assertion violation check is safe!   // (I3) a.disbursed <= a.total
```

The CHC engine proves these three per-transaction invariants **for all inputs**
(they are linear-integer-arithmetic properties). The two *global* aggregate
relations — `totalIplc + totalOther == totalContributions` and
`totalDisbursed <= totalContributions` — are summation-over-history invariants
that the automated engines do not close within a practical query timeout; they
follow by induction from the per-transaction invariants and are checked
continuously by the reference model's `audit_invariants()` (0 violations across
all runs). See the comments in `src/AllocationLedger.sol`.

You can also invoke the checker directly on the compiler:

```bash
solc --model-checker-engine chc --model-checker-targets assert \
     --model-checker-timeout 30000 --model-checker-show-proved-safe \
     --model-checker-contracts "src/AllocationLedger.sol:AllocationLedger" \
     src/AllocationLedger.sol
```

---

## 3. Ledger layer (Hyperledger Besu / QBFT)

`besu-qbft-genesis.json` is an example permissioned genesis. For a real
multi-validator network, generate the validator set and `extraData` with Besu's
operator tool and start one node per stakeholder:

```bash
besu operator generate-blockchain-config \
    --config-file qbft-config.json --to networkFiles

besu --genesis-file=besu-qbft-genesis.json \
     --rpc-http-enabled --rpc-http-api=ETH,NET,QBFT \
     --min-gas-price=0 --data-path=./node1/data
```

Validators should be operated by **organisationally distinct stakeholders** so
that the honest-majority assumption (Section 3.6.3) is credible. Deploy
`AllocationLedger` to the network with any EVM deployment tool (e.g. `forge
create` or `web3.py`).

---

## 4. Generative interface path (optional — Section 5.4.2)

The deterministic path (state queries) runs with no dependencies. The generative
path (questions about the Fund's *rules*) uses retrieval-augmented generation:

```bash
pip install sentence-transformers faiss-cpu
# Install Ollama (https://ollama.com) and pull a model:
ollama pull llama3
ollama serve            # serves http://localhost:11434
```

With these present, `interface.py` retrieves governance passages semantically and
grounds a generated, cited answer on them. Without them it degrades gracefully to
returning the retrieved, cited passages verbatim, so faithfulness is preserved.
Evaluating the *faithfulness* of the generative path (precision, recall,
hallucination rate, answer-grounding score) is the remaining step of Objective 3
(Section 6.3).
