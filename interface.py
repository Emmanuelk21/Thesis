"""Natural-language interface to the verified Cali Fund ledger (Layer 3).

This is the third layer of the artefact (Sections 4.5 and 5.4). It accepts a
question in ordinary language and returns an answer accompanied by citations to
the record or rule on which it rests, by way of two paths:

  * Deterministic (state-query) path -- for questions about the *state* of the
    Fund. The question is mapped to a precise query over the ledger records and
    the answer is computed from, and cited to, the verified entries. Faithfulness
    and citation-correctness are exact because the answer is computed from the
    cited records rather than generated.

  * Generative (retrieval-augmented) path -- for questions about the *rules* of
    the Fund. The answer is grounded in retrieved passages from the governance
    documents and cites them (retrieval-augmented generation). When no language
    model is available the interface degrades gracefully to returning the
    retrieved, citation-grounded passages themselves, so that faithfulness is
    preserved (a generated summary requires a model; see Section 5.4.2).

The deterministic path has no external dependencies. The generative path uses
sentence-transformers + FAISS + an Ollama model when they are installed; if not,
it falls back to a transparent lexical retriever over the same passages.
"""

from __future__ import annotations

import re
from dataclasses import dataclass


# --- Governance knowledge base (source passages for the generative path) -----
# Each passage carries a citation so retrieved answers are traceable.

GOVERNANCE_PASSAGES: list[dict] = [
    {
        "id": "DEC-16/2-rate",
        "source": "CBD Decision 16/2 (COP16, Cali 2024); MPTF Office 2025",
        "text": (
            "Large commercial entities that benefit from the use of DSI are invited to "
            "contribute at an indicative rate of one per cent of profit or one-tenth of one "
            "per cent (0.1%) of revenue."
        ),
    },
    {
        "id": "DEC-16/2-iplc",
        "source": "CBD Decision 16/2 (COP16, Cali 2024)",
        "text": (
            "At least half of the Cali Fund's resources are to be directed to Indigenous "
            "Peoples and Local Communities (IPLCs), in recognition of their role as custodians "
            "of biodiversity and holders of associated traditional knowledge."
        ),
    },
    {
        "id": "TOR-admin",
        "source": "Cali Fund Terms of Reference; MPTF Office 2025",
        "text": (
            "The Fund is administered by the UNDP Multi-Partner Trust Fund Office, which acts "
            "as an impartial administrative agent. Resources are disbursed to participating "
            "organisations based on programmatic documents approved by a steering committee, "
            "not as direct payments to individuals."
        ),
    },
    {
        "id": "SCOPE-basis",
        "source": "CBD Decision 16/2; Thambisetty 2025",
        "text": (
            "The contribution is computed from a self-reported basis (declared revenue or "
            "profit). What precisely constitutes the 'use' of DSI and 'direct or indirect "
            "benefit' remain subject to continuing negotiation toward COP17."
        ),
    },
    {
        "id": "TRUST-boundary",
        "source": "Thesis Section 3.6.4 (trust boundary)",
        "text": (
            "The system renders recorded data tamper-evident and renders each allocation "
            "provably correct, but it cannot render a self-reported input true. The "
            "truthfulness of declared figures (the oracle problem) is outside the scope of "
            "what the system assures."
        ),
    },
]


@dataclass
class Answer:
    value: object
    text: str
    citations: list
    path: str

    def __getitem__(self, key):  # convenience for dict-style access
        return getattr(self, key)


class LedgerInterface:
    """Answers natural-language questions against a ReferenceLedger."""

    def __init__(self, ledger):
        self.ledger = ledger

    # --- Public entry point -------------------------------------------------

    def answer(self, question: str) -> Answer:
        q = question.lower().strip()
        if self._is_rule_question(q):
            return self._generative_path(question)
        return self._deterministic_path(question, q)

    # --- Routing ------------------------------------------------------------

    @staticmethod
    def _is_rule_question(q: str) -> bool:
        rule_markers = (
            "why", "what rate", "what is the rate", "how is the contribution calculated",
            "how is a contribution", "what basis", "who administers", "who runs",
            "what is dsi", "explain", "rule", "mandate", "policy",
        )
        return any(m in q for m in rule_markers)

    # --- Deterministic state-query path -------------------------------------

    def _deterministic_path(self, question: str, q: str) -> Answer:
        L = self.ledger
        period = self._extract_period(q)

        def alloc_citations(limit: int = 5) -> list:
            return [f"ALLOCATION:{i}" for i in range(1, min(len(L.allocations), limit) + 1)]

        # --- Integrity / boolean checks (order matters: check before totals) --
        if "invariant" in q and ("violation" in q or "any" in q):
            v = L.audit_invariants()
            return Answer(len(v) == 0, f"Invariant violations: {len(v)}.", ["AUDIT"], "deterministic")
        if "append-only" in q or ("log" in q and "intact" in q):
            ok = L.append_only_preserved(len(L.log))
            return Answer(ok, f"Append-only log intact: {ok}.", [f"LOG:0..{len(L.log)}"], "deterministic")
        if "iplc" in q and "other" in q and "equal" in q:
            ok = L.total_iplc + L.total_other == L.total_contributions
            return Answer(ok, f"IPLC + other == total: {ok}.", ["AUDIT"], "deterministic")
        if "conservation" in q:
            ok = L.total_iplc + L.total_other == L.total_contributions
            return Answer(ok, f"Conservation of funds satisfied: {ok}.", ["AUDIT"], "deterministic")
        if "not exceed" in q or ("disburse" in q and "exceed" in q):
            ok = L.total_disbursed <= L.total_contributions
            return Answer(ok, f"Disbursements <= contributions: {ok}.", ["AUDIT"], "deterministic")
        if "at least 50" in q or ("mandatory" in q and "respected" in q) or ("50 percent" in q):
            ok = L.total_iplc * 2 >= L.total_contributions
            return Answer(ok, f"Mandatory IPLC share respected overall: {ok}.", ["AUDIT"], "deterministic")

        # --- Counts (check before generic totals to avoid mis-routing) --------
        if "how many" in q or "number of" in q:
            if "organisation" in q or "organization" in q:
                n = len({c["contributor"] for c in L.contributions})
                return Answer(n, f"{n} contributing organisations.", ["CONTRIBUTION:*"], "deterministic")
            if "contribution" in q:
                if period:
                    n = sum(1 for c in L.contributions if c["period"] == period)
                    return Answer(n, f"{n} contributions in {period}.", [f"CONTRIBUTION:period={period}"], "deterministic")
                return Answer(len(L.contributions), f"{len(L.contributions)} contributions.", ["CONTRIBUTION:*"], "deterministic")
            if "allocation" in q:
                return Answer(len(L.allocations), f"{len(L.allocations)} allocations.", alloc_citations(), "deterministic")
            if "disbursement" in q:
                return Answer(len(L.disbursements), f"{len(L.disbursements)} disbursements.", ["DISBURSEMENT:*"], "deterministic")
            if "attestation" in q:
                return Answer(len(L.attestations), f"{len(L.attestations)} attestations.", ["ATTESTATION:*"], "deterministic")

        # --- IPLC share (percentage) ------------------------------------------
        if "percentage" in q or "aggregate iplc share" in q or ("iplc share" in q and "at least" not in q):
            total = sum(a["total"] for a in L.allocations)
            iplc = sum(a["iplc"] for a in L.allocations)
            pct = round((iplc * 10000 // total) / 100, 2) if total else 0.0
            return Answer(pct, f"{pct}% of allocated funds went to IPLCs.", alloc_citations(), "deterministic")
        if "more than the minimum" in q:
            total = sum(a["total"] for a in L.allocations)
            iplc = sum(a["iplc"] for a in L.allocations)
            extra = iplc - (total // 2)
            return Answer(extra, f"{extra} minor units above the 50% minimum went to IPLCs.", alloc_citations(), "deterministic")

        # --- Disbursements ----------------------------------------------------
        if "disburse" in q:
            return Answer(L.total_disbursed, f"Total authorised disbursements: {L.total_disbursed}.", ["DISBURSEMENT:*"], "deterministic")

        # --- IPLC / other amounts ---------------------------------------------
        if "iplc" in q or "indigenous" in q:
            iplc = sum(a["iplc"] for a in L.allocations)
            return Answer(iplc, f"{iplc} minor units went to IPLCs.", alloc_citations(), "deterministic")
        if "other" in q:
            other = sum(a["other"] for a in L.allocations)
            return Answer(other, f"{other} minor units went to other purposes.", alloc_citations(), "deterministic")

        # --- Totals (overall or by period) ------------------------------------
        if "total" in q or "sum" in q or "how much" in q or "contributed" in q or "allocated" in q:
            if period:
                total = sum(
                    L.allocations[i]["total"]
                    for i, c in enumerate(L.contributions)
                    if c["period"] == period and i < len(L.allocations)
                )
                return Answer(total, f"Total contributed in {period}: {total}.", [f"ALLOCATION:period={period}"], "deterministic")
            total = sum(a["total"] for a in L.allocations)
            return Answer(total, f"Total contributed/allocated overall: {total}.", alloc_citations(), "deterministic")

        return Answer(None, "I could not map this question to a ledger query.", [], "deterministic")

    @staticmethod
    def _extract_period(q: str) -> int | None:
        m = re.search(r"\b(20\d{2})\b", q)
        return int(m.group(1)) if m else None

    # --- Generative retrieval-augmented path --------------------------------

    def _generative_path(self, question: str) -> Answer:
        passages = self._retrieve(question, k=2)
        citations = [p["source"] for p in passages]
        generated = self._generate(question, passages)
        if generated is not None:
            text = generated
        else:
            # No LLM present: return the grounded passages verbatim so that the
            # answer remains faithful and citation-correct (Section 5.4.2).
            text = " ".join(p["text"] for p in passages)
        return Answer(text, text, citations, "generative")

    @staticmethod
    def _retrieve(question: str, k: int = 2) -> list[dict]:
        """Semantic retrieval when available, otherwise transparent lexical scoring."""
        try:  # pragma: no cover - exercised only when the stack is installed
            from sentence_transformers import SentenceTransformer, util

            model = SentenceTransformer("all-MiniLM-L6-v2")
            corpus = [p["text"] for p in GOVERNANCE_PASSAGES]
            q_emb = model.encode(question, convert_to_tensor=True)
            c_emb = model.encode(corpus, convert_to_tensor=True)
            scores = util.cos_sim(q_emb, c_emb)[0]
            ranked = sorted(range(len(corpus)), key=lambda i: float(scores[i]), reverse=True)
            return [GOVERNANCE_PASSAGES[i] for i in ranked[:k]]
        except Exception:
            words = set(re.findall(r"[a-z]+", question.lower()))
            scored = sorted(
                GOVERNANCE_PASSAGES,
                key=lambda p: len(words & set(re.findall(r"[a-z]+", p["text"].lower()))),
                reverse=True,
            )
            return scored[:k]

    @staticmethod
    def _generate(question: str, passages: list[dict]) -> str | None:
        """Ground a generated answer on retrieved passages via a local Ollama model.

        Returns None when no model is reachable, so the caller can fall back to
        the retrieved passages (preserving faithfulness).
        """
        try:  # pragma: no cover - exercised only when Ollama is running
            import json
            import urllib.request

            context = "\n".join(f"[{p['source']}] {p['text']}" for p in passages)
            prompt = (
                "Answer the question using ONLY the sources below. Cite the source in "
                "square brackets. If the answer is not in the sources, say so.\n\n"
                f"Sources:\n{context}\n\nQuestion: {question}\nAnswer:"
            )
            payload = json.dumps({"model": "llama3", "prompt": prompt, "stream": False}).encode()
            req = urllib.request.Request(
                "http://localhost:11434/api/generate", data=payload, headers={"Content-Type": "application/json"}
            )
            with urllib.request.urlopen(req, timeout=30) as resp:
                data = json.loads(resp.read().decode())
            return data.get("response", "").strip() or None
        except Exception:
            return None


def _demo() -> None:
    """Small demonstration against a freshly generated synthetic ledger."""
    from reference_model import generate_synthetic_dataset

    ledger, _ = generate_synthetic_dataset()
    iface = LedgerInterface(ledger)
    for q in [
        "What is the total contributed overall?",
        "What percentage of the funds went to IPLCs?",
        "How many contributing organisations are there?",
        "Total authorised disbursements overall?",
        "Are there any invariant violations?",
        "What rate do companies contribute at?",  # generative path
    ]:
        a = iface.answer(q)
        print(f"Q: {q}\n   [{a.path}] {a.text}\n   citations: {a.citations}\n")


if __name__ == "__main__":
    _demo()
