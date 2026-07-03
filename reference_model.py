"""Executable reference model for the Cali Fund AllocationLedger contract.

This module is the second verification track described in Section 4.7 of the
thesis. It re-implements the *identical* allocation logic and the *identical*
four safety invariants of the Solidity contract (Listing 4.1 / Table 4.3) in
pure Python, and then:

  1. exercises the logic with property-based (randomised) operation sequences,
  2. runs guard tests (operations that must be rejected),
  3. performs bounded-exhaustive checking over the small-value space,
  4. runs mutation testing to show the invariant checks are not vacuous,
  5. generates the reproducible synthetic dataset (Section 3.9, Table 5.5), and
  6. answers the thirty-two-question ground-truth benchmark (Table 5.4).

All randomness is seeded, so every figure in ``results.json`` is reproducible.

Run:  python3 reference_model.py
"""

from __future__ import annotations

import json
import random
from dataclasses import dataclass, field, asdict
from typing import Callable

# --- Governance constants (mirrors AllocationLedger.sol) ---------------------

IPLC_MIN_BPS = 5000  # mandatory minimum IPLC share (50.00%)
RATE_PROFIT_BPS = 100  # indicative 1% of profit
RATE_REVENUE_BPS = 10  # indicative 0.1% of revenue

# Seeds documented in the thesis so the figures are reproducible.
VERIFICATION_SEED = 20260224  # Figure 5.1
DATASET_SEED = 16022025  # Table 5.5


# --- Allocation core --------------------------------------------------------


def split_allocation(total: int, iplc_bps: int) -> tuple[int, int]:
    """Correct split: floor the *other* share, remainder favours IPLC.

    This is exactly the logic of ``recordAllocation`` in the Solidity contract
    and guarantees ``2 * iplc >= total`` for every amount (Section 4.4).
    """
    other = (total * (10000 - iplc_bps)) // 10000
    iplc = total - other
    return iplc, other


def split_allocation_mutation_a(total: int, iplc_bps: int) -> tuple[int, int]:
    """Mutation A: floor the IPLC share directly (the error the design avoids)."""
    iplc = (total * iplc_bps) // 10000
    other = total - iplc
    return iplc, other


# --- Invariant checks (Table 4.3) -------------------------------------------


def check_conservation(total: int, iplc: int, other: int) -> bool:
    return iplc + other == total  # (I1)


def check_mandatory_share(total: int, iplc: int) -> bool:
    return 2 * iplc >= total  # (I2)


# --- Reference ledger -------------------------------------------------------


@dataclass
class LogEntry:
    index: int
    kind: str
    ref_id: int
    digest: str


@dataclass
class ReferenceLedger:
    """Append-only reference implementation used across all checks."""

    guard_min_share: bool = True  # disabled by Mutation B
    split_fn: Callable[[int, int], tuple[int, int]] = split_allocation

    utilisations: list = field(default_factory=list)
    contributions: list = field(default_factory=list)
    allocations: list = field(default_factory=list)
    disbursements: list = field(default_factory=list)
    attestations: list = field(default_factory=list)
    log: list = field(default_factory=list)

    total_contributions: int = 0
    total_iplc: int = 0
    total_other: int = 0
    total_disbursed: int = 0

    def _append_log(self, kind: str, ref_id: int) -> None:
        self.log.append(LogEntry(len(self.log), kind, ref_id, f"{kind}:{ref_id}"))

    def record_utilisation(self, contributor: str, basis: str, amount: int, period: int) -> int:
        rec = {"contributor": contributor, "basis": basis, "amount": amount, "period": period}
        self.utilisations.append(rec)
        uid = len(self.utilisations)
        self._append_log("UTILISATION", uid)
        return uid

    def record_contribution(self, utilisation_id: int) -> int:
        u = self.utilisations[utilisation_id - 1]
        rate = RATE_PROFIT_BPS if u["basis"] == "profit" else RATE_REVENUE_BPS
        amount = (u["amount"] * rate) // 10000
        rec = {
            "contributor": u["contributor"],
            "rate_bps": rate,
            "amount": amount,
            "period": u["period"],
        }
        self.contributions.append(rec)
        cid = len(self.contributions)
        self._append_log("CONTRIBUTION", cid)
        return cid

    def record_allocation(self, total: int, iplc_bps: int) -> int:
        if self.guard_min_share and not (IPLC_MIN_BPS <= iplc_bps <= 10000):
            raise ValueError("IPLC share below mandatory minimum")
        iplc, other = self.split_fn(total, iplc_bps)
        rec = {"total": total, "iplc": iplc, "other": other, "disbursed": 0}
        self.allocations.append(rec)
        aid = len(self.allocations)
        self.total_contributions += total
        self.total_iplc += iplc
        self.total_other += other
        self._append_log("ALLOCATION", aid)
        return aid

    def authorise_disbursement(self, allocation_id: int, recipient: str, amount: int) -> int:
        a = self.allocations[allocation_id - 1]
        if amount <= 0:
            raise ValueError("zero amount")
        if a["disbursed"] + amount > a["total"]:
            raise ValueError("over-disbursement")
        a["disbursed"] += amount
        self.total_disbursed += amount
        rec = {"allocation_id": allocation_id, "recipient": recipient, "amount": amount}
        self.disbursements.append(rec)
        did = len(self.disbursements)
        self._append_log("DISBURSEMENT", did)
        return did

    def issue_attestation(self, subject: str, compliant: bool) -> int:
        rec = {"subject": subject, "compliant": compliant}
        self.attestations.append(rec)
        atid = len(self.attestations)
        self._append_log("ATTESTATION", atid)
        return atid

    # --- Whole-ledger invariant audit --------------------------------------

    def audit_invariants(self) -> list[str]:
        """Returns a list of invariant violations (empty when all hold)."""
        violations = []
        for i, a in enumerate(self.allocations, start=1):
            if not check_conservation(a["total"], a["iplc"], a["other"]):
                violations.append(f"I1 conservation @ allocation {i}")
            if not check_mandatory_share(a["total"], a["iplc"]):
                violations.append(f"I2 mandatory-share @ allocation {i}")
            if a["disbursed"] > a["total"]:
                violations.append(f"I3 over-disbursement @ allocation {i}")
        if self.total_iplc + self.total_other != self.total_contributions:
            violations.append("I1 global conservation")
        if self.total_disbursed > self.total_contributions:
            violations.append("I3 global over-disbursement")
        return violations

    def append_only_preserved(self, snapshot_len: int) -> bool:
        """The log only ever grows; entries keep their index/kind (I4)."""
        return len(self.log) >= snapshot_len and all(e.index == i for i, e in enumerate(self.log))


# --- 1. Property-based testing ----------------------------------------------


def property_based_testing(sequences: int = 300, max_ops: int = 40, seed: int = VERIFICATION_SEED) -> dict:
    rng = random.Random(seed)
    ledger = ReferenceLedger()
    total_ops = 0
    allocation_checks = 0
    violations: list[str] = []
    append_only_ok = True

    for _ in range(sequences):
        ops = rng.randint(1, max_ops)
        for _ in range(ops):
            total_ops += 1
            before = len(ledger.log)
            choice = rng.random()
            if choice < 0.30 or not ledger.utilisations:
                ledger.record_utilisation(
                    f"org{rng.randint(1, 50)}",
                    rng.choice(["revenue", "profit"]),
                    rng.randint(1, 10_000_000),
                    rng.choice([2025, 2026, 2027]),
                )
            elif choice < 0.45:
                ledger.record_contribution(rng.randint(1, len(ledger.utilisations)))
            elif choice < 0.75:
                total = rng.randint(0, 5_000_000)
                bps = rng.randint(IPLC_MIN_BPS, 10000)
                ledger.record_allocation(total, bps)
                allocation_checks += 1
                # Check invariants after every allocation operation.
                violations.extend(ledger.audit_invariants())
            elif choice < 0.90 and ledger.allocations:
                aid = rng.randint(1, len(ledger.allocations))
                a = ledger.allocations[aid - 1]
                room = a["total"] - a["disbursed"]
                if room > 0:
                    ledger.authorise_disbursement(aid, f"impl{rng.randint(1, 10)}", rng.randint(1, room))
            else:
                ledger.issue_attestation(f"subject{total_ops}", True)

            if not ledger.append_only_preserved(before):
                append_only_ok = False

    return {
        "sequences": sequences,
        "operations": total_ops,
        "allocation_invariant_checks": allocation_checks,
        "violations": len(violations),
        "append_only_preserved": append_only_ok,
        "log_entries": len(ledger.log),
    }


# --- 2. Guard testing -------------------------------------------------------


def guard_testing(trials: int = 2000, seed: int = VERIFICATION_SEED) -> dict:
    rng = random.Random(seed + 1)

    below_min_rejected = 0
    for _ in range(trials):
        ledger = ReferenceLedger()
        bps = rng.randint(0, IPLC_MIN_BPS - 1)
        try:
            ledger.record_allocation(rng.randint(1, 1_000_000), bps)
        except ValueError:
            below_min_rejected += 1

    over_disb_rejected = 0
    for _ in range(trials):
        ledger = ReferenceLedger()
        total = rng.randint(2, 1_000_000)
        aid = ledger.record_allocation(total, rng.randint(IPLC_MIN_BPS, 10000))
        try:
            ledger.authorise_disbursement(aid, "impl", total + rng.randint(1, 1_000_000))
        except ValueError:
            over_disb_rejected += 1

    return {
        "trials_each": trials,
        "below_minimum_rejected": below_min_rejected,
        "over_disbursement_rejected": over_disb_rejected,
    }


# --- 3. Bounded-exhaustive checking -----------------------------------------


def bounded_exhaustive(amount_max: int = 200) -> dict:
    cases = 0
    violations = 0
    for total in range(0, amount_max + 1):
        for bps in range(IPLC_MIN_BPS, 10000 + 1):
            cases += 1
            iplc, other = split_allocation(total, bps)
            if not check_conservation(total, iplc, other) or not check_mandatory_share(total, iplc):
                violations += 1
    return {
        "cases": cases,
        "amount_range": [0, amount_max],
        "bps_range": [IPLC_MIN_BPS, 10000],
        "violations": violations,
    }


# --- 4. Mutation testing ----------------------------------------------------


def mutation_testing(amount_max: int = 200) -> dict:
    # Mutation A: floor the IPLC share directly, over the admissible bps range.
    mut_a_cases = 0
    mut_a_detected = 0
    for total in range(0, amount_max + 1):
        for bps in range(IPLC_MIN_BPS, 10000 + 1):
            mut_a_cases += 1
            iplc, _ = split_allocation_mutation_a(total, bps)
            if not check_mandatory_share(total, iplc):
                mut_a_detected += 1

    # Mutation B: remove the mandatory-minimum guard, exposing sub-minimum shares.
    mut_b_cases = 0
    mut_b_detected = 0
    for total in range(0, amount_max + 1):
        for bps in range(0, IPLC_MIN_BPS):  # sub-minimum shares only
            mut_b_cases += 1
            iplc, _ = split_allocation(total, bps)
            if not check_mandatory_share(total, iplc):
                mut_b_detected += 1

    # Seeded end-to-end bug: contribution = 3, share = 50%.
    correct_iplc, correct_other = split_allocation(3, 5000)
    mut_iplc, mut_other = split_allocation_mutation_a(3, 5000)
    seeded = {
        "total": 3,
        "correct": {"iplc": correct_iplc, "other": correct_other, "ok": check_mandatory_share(3, correct_iplc)},
        "mutation_a": {"iplc": mut_iplc, "other": mut_other, "ok": check_mandatory_share(3, mut_iplc)},
    }

    return {
        "mutation_a": {"cases": mut_a_cases, "violations_detected": mut_a_detected},
        "mutation_b": {"cases": mut_b_cases, "violations_detected": mut_b_detected},
        "seeded_end_to_end": seeded,
    }


# --- 5. Synthetic dataset (Section 3.9, Table 5.5) --------------------------


def generate_synthetic_dataset(
    organisations: int = 50,
    contributions: int = 500,
    seed: int = DATASET_SEED,
    above_min_proportion: float = 0.6,
    disbursed_proportion: float = 0.5,
) -> tuple[ReferenceLedger, dict]:
    rng = random.Random(seed)
    ledger = ReferenceLedger()
    orgs = [f"org{n:03d}" for n in range(1, organisations + 1)]
    periods = [2025, 2026, 2027]

    for _ in range(contributions):
        org = rng.choice(orgs)
        basis = rng.choice(["revenue", "profit"])
        period = rng.choice(periods)
        declared = rng.randint(100_000, 50_000_000)

        uid = ledger.record_utilisation(org, basis, declared, period)
        cid = ledger.record_contribution(uid)
        amount = ledger.contributions[cid - 1]["amount"]

        # A controlled proportion of allocations direct more than the minimum.
        if rng.random() < above_min_proportion:
            iplc_bps = rng.randint(IPLC_MIN_BPS + 1, 8000)
        else:
            iplc_bps = IPLC_MIN_BPS
        aid = ledger.record_allocation(amount, iplc_bps)

        # Authorise disbursement for a proportion of allocations.
        alloc = ledger.allocations[aid - 1]
        if rng.random() < disbursed_proportion and alloc["total"] > 0:
            frac = rng.uniform(0.2, 1.0)
            amt = max(1, int(alloc["total"] * frac))
            amt = min(amt, alloc["total"])
            ledger.authorise_disbursement(aid, f"impl{rng.randint(1, 20)}", amt)
            ledger.issue_attestation(f"allocation:{aid}", True)

    aggregate_bps = (ledger.total_iplc * 10000) // ledger.total_contributions if ledger.total_contributions else 0
    stats = {
        "log_entries": len(ledger.log),
        "organisations": organisations,
        "contributions": len(ledger.contributions),
        "allocations": len(ledger.allocations),
        "total_contributions_minor_units": ledger.total_contributions,
        "total_iplc_minor_units": ledger.total_iplc,
        "aggregate_iplc_share_percent": round(aggregate_bps / 100, 2),
        "total_disbursements_minor_units": ledger.total_disbursed,
        "invariant_violations": len(ledger.audit_invariants()),
        "seed": seed,
    }
    return ledger, stats


# --- 6. Ground-truth benchmark (Table 5.4) ----------------------------------


def build_benchmark(ledger: ReferenceLedger) -> tuple[list[dict], dict]:
    """Constructs 32 questions with independently computed ground-truth values."""
    from interface import LedgerInterface  # local import to avoid a hard dependency

    iface = LedgerInterface(ledger)
    periods = sorted({c["period"] for c in ledger.contributions})

    # Independent ground-truth computed directly from records (separate routine).
    def gt_total() -> int:
        return sum(a["total"] for a in ledger.allocations)

    def gt_iplc() -> int:
        return sum(a["iplc"] for a in ledger.allocations)

    def gt_other() -> int:
        return sum(a["other"] for a in ledger.allocations)

    def gt_total_period(p: int) -> int:
        return sum(
            ledger.allocations[i]["total"]
            for i, c in enumerate(ledger.contributions)
            if c["period"] == p and i < len(ledger.allocations)
        )

    questions: list[dict] = []

    # Totals (overall) x8
    questions.append({"q": "What is the total contributed overall?", "gt": gt_total()})
    questions.append({"q": "What is the total allocated overall?", "gt": gt_total()})
    questions.append({"q": "How much went to IPLCs overall?", "gt": gt_iplc()})
    questions.append({"q": "How much went to other purposes overall?", "gt": gt_other()})
    questions.append({"q": "What is the total number of allocations?", "gt": len(ledger.allocations)})
    questions.append({"q": "What is the total contributed?", "gt": gt_total()})
    questions.append({"q": "What is the sum of all IPLC amounts?", "gt": gt_iplc()})
    questions.append({"q": "What is the sum of all other amounts?", "gt": gt_other()})

    # IPLC shares x4
    agg = round((gt_iplc() * 10000 // gt_total()) / 100, 2)
    questions.append({"q": "What percentage of the funds went to IPLCs?", "gt": agg})
    questions.append({"q": "What is the aggregate IPLC share?", "gt": agg})
    questions.append({"q": "Is the IPLC share at least 50 percent?", "gt": gt_iplc() * 2 >= gt_total()})
    questions.append({"q": "How much more than the minimum went to IPLCs?", "gt": gt_iplc() - (gt_total() // 2)})

    # Counts x5
    questions.append({"q": "How many contributing organisations are there?", "gt": len({c["contributor"] for c in ledger.contributions})})
    questions.append({"q": "How many contributions are there?", "gt": len(ledger.contributions)})
    questions.append({"q": "How many allocations are there?", "gt": len(ledger.allocations)})
    questions.append({"q": "How many disbursements are there?", "gt": len(ledger.disbursements)})
    questions.append({"q": "How many attestations are there?", "gt": len(ledger.attestations)})

    # Disbursements x3
    questions.append({"q": "What are the total authorised disbursements overall?", "gt": ledger.total_disbursed})
    questions.append({"q": "What is the total disbursed?", "gt": ledger.total_disbursed})
    questions.append({"q": "How many disbursement authorisations were issued?", "gt": len(ledger.disbursements)})

    # By reporting period x6
    for p in periods[:3]:
        questions.append({"q": f"What is the total contributed in {p}?", "gt": gt_total_period(p)})
    for p in periods[:3]:
        questions.append({"q": f"How many contributions were made in {p}?", "gt": sum(1 for c in ledger.contributions if c["period"] == p)})

    # Integrity checks x6
    questions.append({"q": "Does IPLC plus other equal total contributions?", "gt": ledger.total_iplc + ledger.total_other == ledger.total_contributions})
    questions.append({"q": "Are there any invariant violations?", "gt": len(ledger.audit_invariants()) == 0})
    questions.append({"q": "Is the append-only log intact?", "gt": ledger.append_only_preserved(len(ledger.log))})
    questions.append({"q": "Do total disbursements not exceed total contributions?", "gt": ledger.total_disbursed <= ledger.total_contributions})
    questions.append({"q": "Is conservation of funds satisfied?", "gt": ledger.total_iplc + ledger.total_other == ledger.total_contributions})
    questions.append({"q": "Is the mandatory IPLC share respected overall?", "gt": ledger.total_iplc * 2 >= ledger.total_contributions})

    correct = 0
    results = []
    for item in questions:
        answer = iface.answer(item["q"])
        ok = _answers_match(answer["value"], item["gt"])
        correct += 1 if ok else 0
        results.append({
            "question": item["q"],
            "ground_truth": item["gt"],
            "interface_value": answer["value"],
            "citations": len(answer["citations"]),
            "correct": ok,
        })

    summary = {
        "questions": len(questions),
        "correct": correct,
        "accuracy_percent": round(100 * correct / len(questions), 2),
    }
    return results, summary


def _answers_match(a, b) -> bool:
    if isinstance(a, bool) or isinstance(b, bool):
        return bool(a) == bool(b)
    if isinstance(a, float) or isinstance(b, float):
        return abs(float(a) - float(b)) < 1e-6
    return a == b


# --- Orchestration ----------------------------------------------------------


def main() -> None:
    print("Cali Fund AllocationLedger - executable reference model")
    print(f"verification seed = {VERIFICATION_SEED}, dataset seed = {DATASET_SEED}\n")

    pbt = property_based_testing()
    print(f"[1] Property-based testing: {pbt['sequences']} sequences, "
          f"{pbt['operations']} operations, {pbt['allocation_invariant_checks']} allocation checks, "
          f"{pbt['violations']} violations, append-only preserved = {pbt['append_only_preserved']}")

    guards = guard_testing()
    print(f"[2] Guard testing: below-minimum {guards['below_minimum_rejected']}/{guards['trials_each']} rejected; "
          f"over-disbursement {guards['over_disbursement_rejected']}/{guards['trials_each']} rejected")

    be = bounded_exhaustive()
    print(f"[3] Bounded-exhaustive: {be['cases']} allocations, {be['violations']} violations")

    mut = mutation_testing()
    print(f"[4] Mutation A: {mut['mutation_a']['violations_detected']} of {mut['mutation_a']['cases']} detected; "
          f"Mutation B: {mut['mutation_b']['violations_detected']} of {mut['mutation_b']['cases']} detected")
    seeded = mut["seeded_end_to_end"]
    print(f"    Seeded bug (total=3, 50%): correct iplc={seeded['correct']['iplc']} other={seeded['correct']['other']}; "
          f"mutation iplc={seeded['mutation_a']['iplc']} other={seeded['mutation_a']['other']} "
          f"(flagged={not seeded['mutation_a']['ok']})")

    ledger, dataset = generate_synthetic_dataset()
    print(f"[5] Synthetic dataset: {dataset['log_entries']} log entries, "
          f"{dataset['contributions']} contributions, total {dataset['total_contributions_minor_units']}, "
          f"IPLC share {dataset['aggregate_iplc_share_percent']}%, "
          f"{dataset['invariant_violations']} violations")

    bench_results, bench_summary = build_benchmark(ledger)
    print(f"[6] Benchmark: {bench_summary['correct']}/{bench_summary['questions']} correct "
          f"({bench_summary['accuracy_percent']}%)")

    results = {
        "seeds": {"verification": VERIFICATION_SEED, "dataset": DATASET_SEED},
        "property_based_testing": pbt,
        "guard_testing": guards,
        "bounded_exhaustive": be,
        "mutation_testing": mut,
        "synthetic_dataset": dataset,
        "benchmark_summary": bench_summary,
        "benchmark_results": bench_results,
    }
    with open("results.json", "w", encoding="utf-8") as fh:
        json.dump(results, fh, indent=2)
    print("\nWrote results.json")


if __name__ == "__main__":
    main()
