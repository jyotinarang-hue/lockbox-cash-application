"""The cash application agent.

For each receipt it answers two questions, using only its tools:
  1. Who paid?   -> customer confidence
  2. What for?   -> application confidence
then picks one of four outcomes and explains why in plain language.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal

from .llm import LanguageModel, load_model
from .sources import Inbox, Receipt, Remittance, SapData
from .tools import Toolbox, norm

AUTO_CUSTOMER, AUTO_APPLICATION, SUGGEST_MIN, TIE_MARGIN = 0.97, 0.95, 0.80, 0.15

# How much each kind of evidence says about who paid (combined as independent signals)
WEIGHT = {
    "invoice": 0.95,        # an invoice number on a trusted document is an open item of this customer
    "cleared_invoice": 0.90,  # quoted invoice belongs to this customer but is already cleared
    "bank_account": 0.90,   # payer bank account registered to this customer (KNBK)
    "ach_id": 0.90,         # ACH company ID used only by this customer, more than once
    "ach_id_once": 0.70,
    "group_account": 0.80,  # bank account registered to another company in the same corporate group
    "name": 0.70,           # payer name equals an approved alias or the customer name
    "sender": 0.70,         # remittance came from a sender registered for this customer
    "on_behalf": 0.60,      # remittance says it pays on behalf of this customer
    "history": 0.50,        # payer text matches a past payment from this customer
    "amount_unique": 0.50,  # amount equals open items of this customer only
    "amount_shared": 0.30,  # amount equals open items of several customers
}
CHANNEL_NAME = {"email": "remittance email", "edi820": "EDI 820", "camt054": "camt.054", "portal": "portal export"}
OUR_INVOICE = re.compile(r"^(900|700)\d{5}$")
D2 = Decimal("0.01")


def q(v) -> str:
    return str(Decimal(v).quantize(D2))


def fmt(v) -> str:
    return f"{Decimal(v):,.2f}"


def combine(weights) -> float:
    p = 1.0
    for w in weights:
        p *= (1 - w)
    return round(1 - p, 3)


@dataclass
class Decision:
    receipt: Receipt
    action: str = ""
    customers: list = field(default_factory=list)
    applications: list = field(default_factory=list)
    on_account: Decimal | None = None
    unapplied: Decimal | None = None
    customer_confidence: float = 0.0
    application_confidence: float = 0.0
    evidence: list = field(default_factory=list)      # (kunnr, kind, weight, detail)
    candidates: dict = field(default_factory=dict)    # kunnr -> score
    remittance: Remittance | None = None
    remittance_note: str = ""
    notes: list = field(default_factory=list)         # what the agent noticed
    follow_ups: list = field(default_factory=list)
    explanation: str = ""
    narrative: str = ""                               # optional model-written text; never changes the decision
    tool_calls: list = field(default_factory=list)

    def as_dict(self):
        r = self.receipt
        return {
            "receipt": r.ref, "channel": r.channel, "amount": q(r.amount), "payer_text": r.payer_text,
            "action": self.action, "customers": self.customers,
            "customer_confidence": self.customer_confidence, "application_confidence": self.application_confidence,
            "applications": self.applications,
            **({"on_account": q(self.on_account)} if self.on_account is not None else {}),
            **({"unapplied": q(self.unapplied)} if self.unapplied is not None else {}),
            "remittance": self.remittance.source if self.remittance else None,
            "evidence": [{"customer": k, "signal": s, "weight": w, "detail": d} for k, s, w, d in self.evidence],
            "follow_ups": self.follow_ups, "explanation": self.explanation,
            **({"narrative": self.narrative} if self.narrative else {}),
            "tool_calls": [{"tool": c.tool, "args": {k: str(v) for k, v in c.args.items()}, "denied": c.denied} for c in self.tool_calls],
        }


class CashApplicationAgent:
    def __init__(self, sap: SapData | None = None, llm: LanguageModel | None = None):
        self.sap = sap or SapData.load()
        self.tools = Toolbox(self.sap)
        self.llm = llm if llm is not None else load_model()   # NullModel unless LOCKBOX_LLM is set

    def name(self, kunnr):
        return self.sap.customers[kunnr]["NAME1"]

    # ------------------------------------------------------------------ run

    def run(self, inbox: Inbox, as_of: date) -> list[Decision]:
        rems = [m for m in inbox.remittances if m.received <= as_of]
        for m in rems:
            self._extract_with_model(m)
        return [self.decide(r, rems) for r in inbox.receipts]

    def _extract_with_model(self, m: Remittance):
        """Optional: let a model read a remittance email the parsers couldn't. Its lines are marked as model-extracted."""
        if m.lines or m.channel != "email" or not getattr(m, "text", "") or getattr(m, "extracted_by", None):
            return
        lines = []
        for l in self.llm.extract_remittance_lines(m.text) or []:
            try:
                paid = Decimal(str(l["paid"]))
                lines.append({"xblnr": str(l["xblnr"]).strip(), "paid": paid,
                              "gross": Decimal(str(l.get("gross") or paid)), "note": ""})
            except (KeyError, TypeError, ArithmeticError, ValueError):
                continue                  # a malformed line is dropped, never guessed
        if lines:
            m.lines, m.extracted_by = lines, self.llm.name

    def decide(self, r: Receipt, remittances: list[Remittance]) -> Decision:
        start = len(self.tools.calls)
        d = Decision(r)
        if r.channel == "LOCKBOX_GAP":
            self._lockbox_gap(d)
        else:
            self._find_remittance(d, remittances)
            self._who_paid(d)
            if self._identified(d):
                self._what_for(d)
                self._choose_outcome(d)
            self._follow_ups(d)
        d.tool_calls = self.tools.calls[start:]
        d.explanation = self._explain(d)
        facts = {k: v for k, v in d.as_dict().items() if k in ("action", "customers", "customer_confidence",
                                                                "application_confidence", "applications", "follow_ups")}
        text = self.llm.rewrite_explanation(d.explanation, facts)
        if text and text.strip() != d.explanation:
            d.narrative = text.strip()
        return d

    # ----------------------------------------------------- step 1: remittance

    def _find_remittance(self, d: Decision, remittances):
        r = d.receipt
        keys = {k for k in (r.ref, r.trace, r.customer_ref) if k}
        match = next((m for m in remittances if keys & set(m.refs)), None)
        how = "reference"
        if not match:
            match = next((m for m in remittances if not m.refs and m.total == r.amount and m.received == r.value_date), None)
            how = "amount and date"
        if not match:
            return
        d.remittance = match
        trusted, why = self._trust(match)
        d.remittance_note = f"{match.channel} {match.source.split('/')[-1]} (joined by {how}); {why}"
        match.trusted, match.joined_by = trusted, how

    def _trust(self, m: Remittance):
        t = self.tools
        if m.channel == "camt054":
            return True, "structured bank data"
        if m.channel in ("edi820", "portal"):
            hits = t.call("verify_remittance_sender", channel=m.channel, sender=m.sender)
            return bool(hits), ("registered sender" if hits else "sender not registered")
        hits = t.call("verify_remittance_sender", channel="email", sender=m.sender)
        lookalike = self._lookalike(m.sender)
        if hits and not m.asks_bank_change:
            return True, f"sender domain {m.sender} is registered"
        reasons = []
        if not hits:
            reasons.append(f"sender domain {m.sender} is not registered for any customer")
        if lookalike:
            reasons.append(lookalike)
        if m.asks_bank_change:
            reasons.append("it asks to send refunds to a new bank account")
        m.security = reasons
        return False, "; ".join(reasons)

    def _lookalike(self, domain: str) -> str:
        host = domain.split(".")[0]
        fixed = host.replace("rn", "m").replace("vv", "w").replace("0", "o").replace("1", "l")
        for k, c in self.sap.customers.items():
            word = norm(c["NAME1"]).split()[0].lower()
            if len(word) > 3 and word in fixed and fixed != host:
                trick = next((f"'{a}' reads as '{b}'" for a, b in (("rn", "m"), ("vv", "w"), ("0", "o"), ("1", "l")) if a in host), "")
                return f"'{host}' imitates {c['NAME1']} ({trick})"
            if len(word) > 3 and word in host and not self.tools._verify_remittance_sender("email", domain):
                return f"'{host}' uses the name of {c['NAME1']} but isn't their registered domain"
        return ""

    # ------------------------------------------------------- step 2: who paid

    def _trusted_refs(self, d: Decision):
        refs = list(d.receipt.refs)
        m = d.remittance
        if m and getattr(m, "trusted", False):
            src = {"email": "remittance email", "edi820": "EDI 820", "camt054": "camt.054", "portal": "supplier portal export"}[m.channel]
            refs += [{"xblnr": l["xblnr"], "amount": l["paid"], "line": l, "source": src} for l in m.lines]
        return refs

    def _who_paid(self, d: Decision):
        t, r, m = self.tools, d.receipt, d.remittance
        ev = d.evidence

        def add(k, kind, detail, weight=None):
            ev.append((k, kind, round(weight if weight is not None else WEIGHT[kind], 3), detail))

        d.refs = self._trusted_refs(d)
        d.open_refs, d.cleared_refs, d.unknown_refs = [], [], []
        for ref in d.refs:
            item = t.call("find_open_item", xblnr=ref["xblnr"])
            if item:
                d.open_refs.append((ref, item))
                if item["XBLNR"] == ref["xblnr"]:
                    add(item["KUNNR"], "invoice", f"invoice {ref['xblnr']} on the {ref['source']} is an open item")
                else:
                    add(item["KUNNR"], "invoice", f"PO {ref['xblnr']} on the {ref['source']} points to their open invoice {item['XBLNR']}")
                continue
            cleared = t.call("find_cleared_item", xblnr=ref["xblnr"])
            if cleared:
                d.cleared_refs.append((ref, cleared))
                add(cleared["KUNNR"], "cleared_invoice", f"invoice {ref['xblnr']} belongs to them but was cleared on {cleared['AUGDT']}")
            else:
                d.unknown_refs.append(ref)

        accounts = []
        if r.routing and r.account:
            accounts.append((r.routing, r.account, "payer bank account"))
        if m and getattr(m, "trusted", False) and m.payer_account:
            accounts.append((m.payer_account[0], m.payer_account[1], f"debtor account in the {m.channel}"))
        d.unregistered_account = None
        for routing, acct, label in accounts:
            k = t.call("customer_for_bank_account", routing=routing, account=acct)
            if k:
                add(k, "bank_account", f"{label} {routing}/{acct} is registered to them")
                for k2, c in self.sap.customers.items():
                    if k2 != k and c["KONZS"] == self.sap.customers[k]["KONZS"]:
                        add(k2, "group_account", f"{label} belongs to {self.name(k)}, same corporate group")
            elif label == "payer bank account":
                d.unregistered_account = (routing, acct)

        if r.ach_id:
            hits = t.call("customers_for_ach_id", ach_id=r.ach_id)
            if len(hits) == 1:
                k, n = next(iter(hits.items()))
                add(k, "ach_id" if n > 1 else "ach_id_once", f"ACH company ID {r.ach_id} has paid for them {n} times before" if n > 1 else f"ACH company ID {r.ach_id} has paid for them once before")
            elif not hits:
                d.notes.append(f"ACH company ID {r.ach_id} has never been seen before")

        for k, (score, what) in t.call("match_name", payer_text=r.payer_text).items():
            if score == 1.0:
                add(k, "name", f"payer name '{r.payer_text}' is an {what.replace('exact to ', '')}")
            elif score >= 0.85:
                add(k, "name", f"payer name '{r.payer_text}' is {what} ({score:.0%})", 0.6 * score)
            else:
                add(k, "name", f"payer name is only partly like {what.split(' to ', 1)[1]} ({score:.0%})", 0.4 * score)

        for k, (score, what) in t.call("match_payment_history", payer_text=r.payer_text).items():
            add(k, "history", f"same payer text as a past payment: {what}")

        if m and getattr(m, "trusted", False) and m.channel in ("edi820", "email", "portal"):
            for k in t.call("verify_remittance_sender", channel=m.channel, sender=m.sender):
                add(k, "sender", f"the {CHANNEL_NAME[m.channel]} came from {m.sender}, a registered sender for them")
            if m.on_behalf_of and m.channel == "edi820":
                for k, (score, _) in t.call("match_name", payer_text=m.on_behalf_of).items():
                    if score == 1.0:
                        add(k, "on_behalf", f"the EDI 820 says it pays on behalf of {m.on_behalf_of}")

        combos = t.call("amount_combinations", amount=r.amount)
        who = sorted({k for k, _ in combos})
        for k in who:
            sets = [c for kk, c in combos if kk == k]
            kind = "amount_unique" if len(who) == 1 else "amount_shared"
            add(k, kind, f"{fmt(r.amount)} equals open item{'s' if len(sets[0]) > 1 else ''} {' + '.join(sets[0])}"
                + (f" (and {len(sets) - 1} other combination{'s' if len(sets) > 2 else ''})" if len(sets) > 1 else ""))
        d.combos = combos

        scores = {}
        for k, kind, w, _ in ev:
            scores.setdefault(k, []).append(w)
        # each kind of evidence counts once per customer (strongest instance)
        best = {}
        for k, kind, w, _ in ev:
            best[(k, kind)] = max(best.get((k, kind), 0), w)
        d.candidates = {k: combine([w for (kk, _), w in best.items() if kk == k]) for k in scores}

    def _identified(self, d: Decision) -> bool:
        if not d.candidates:
            d.action, d.unapplied = "EXCEPTION", d.receipt.amount
            return False
        ref_customers = sorted({item["KUNNR"] for _, item in d.open_refs})
        groups = {self.sap.customers[k]["KONZS"] for k in ref_customers}
        if len(ref_customers) > 1 and len(groups) == 1:
            identity = ref_customers                      # one payment for related companies
        else:
            identity = [max(d.candidates, key=d.candidates.get)]
        conf = min(d.candidates[k] for k in identity)
        rivals = {k: v for k, v in d.candidates.items() if k not in identity}
        d.customer_confidence = conf
        d.customers = identity
        if rivals:
            k2, v2 = max(rivals.items(), key=lambda kv: kv[1])
            if conf - v2 < TIE_MARGIN:
                d.notes.append(f"{self.name(identity[0])} ({conf:.2f}) and {self.name(k2)} ({v2:.2f}) fit almost equally")
                d.tie = (identity[0], k2)
                d.action, d.unapplied, d.customers = "EXCEPTION", d.receipt.amount, []
                return False
        if conf < SUGGEST_MIN:
            d.action, d.unapplied, d.customers = "EXCEPTION", d.receipt.amount, []
            return False
        return True

    # ------------------------------------------------------- step 3: what for

    def _what_for(self, d: Decision):
        t, r = self.tools, d.receipt
        apps, conf = [], 0.0
        source_conf = {"lockbox remittance stub": 0.99, "EDI 820": 0.99, "camt.054": 0.99, "ACH addenda": 0.97,
                       "wire payment details (OBI)": 0.97, "remittance email": 0.97, "supplier portal export": 0.97}

        if d.open_refs:
            confs = []
            for ref, item in d.open_refs:
                open_amt = Decimal(item["WRBTR"])
                base = {"kunnr": item["KUNNR"], "xblnr": item["XBLNR"], "belnr": item["BELNR"]}
                line = ref.get("line", {})
                c = source_conf[ref["source"]]
                if item["SHKZG"] == "H":
                    apps.append({**base, "amount": q(-open_amt), "type": "credit_memo"})
                elif ref.get("amount") is None:                         # wire: one invoice, amount from the bank
                    apps.append(self._wire_application(d, base, item, open_amt))
                    c = d._wire_conf
                elif line.get("deduction"):
                    reason = t.call("deduction_reason", kunnr=item["KUNNR"], code=line["code"])
                    paid = ref["amount"]
                    if reason:
                        apps.append({**base, "amount": q(paid), "type": "clear_with_residual",
                                     "residual": q(line["deduction"]), "reason_code": reason["reason_code"]})
                        t.call("create_dispute_case", kunnr=item["KUNNR"], amount=q(line["deduction"]),
                               reason_code=reason["reason_code"], reference=d.remittance.deduction_ref or item["XBLNR"],
                               text=line.get("note") or reason["description"])
                        d.follow_ups.append(f"Dispute case for {fmt(line['deduction'])}, reason {reason['reason_code']} "
                                            f"({reason['description'].lower()}), ref {d.remittance.deduction_ref}")
                        c = 0.98
                    else:
                        apps.append({**base, "amount": q(paid), "type": "partial", "remaining_open": q(open_amt - paid)})
                        c = 0.85
                elif ref["amount"] < open_amt:
                    apps.append({**base, "amount": q(ref["amount"]), "type": "partial", "remaining_open": q(open_amt - ref["amount"])})
                else:
                    apps.append({**base, "amount": q(ref["amount"]), "type": "clear"})
                if getattr(d.remittance, "joined_by", "") == "amount and date" and ref["source"] == "remittance email":
                    c = 0.96
                confs.append(c)
            conf = min(confs)
            applied = sum(Decimal(a["amount"]) for a in apps)
            if any(a["type"] in ("clear_with_write_off", "clear_with_fx_difference") for a in apps):
                applied = r.amount
            if applied != r.amount:
                gap = r.amount - applied
                m = d.remittance
                if m and m.page and m.page[0] < m.page[1]:
                    d.notes.append(f"the remittance is page {m.page[0]} of {m.page[1]}: its lines total {fmt(applied)} against a {fmt(r.amount)} payment")
                else:
                    d.notes.append(f"the remittance lines total {fmt(applied)} against a {fmt(r.amount)} payment")
                k = d.customers[0]
                fill = t.call("amount_combinations", amount=gap, kunnr=k, exclude=tuple(a["xblnr"] for a in apps))
                if len(fill) == 1:
                    for x in fill[0][1]:
                        item = t.call("find_open_item", xblnr=x)
                        apps.append({"kunnr": k, "xblnr": x, "belnr": item["BELNR"], "amount": q(item["WRBTR"]), "type": "clear_inferred"})
                    d.notes.append(f"the missing {fmt(gap)} equals open invoice {' + '.join(fill[0][1])}, so I inferred it")
                    d.follow_ups.append(f"Approve the inferred invoice {' + '.join(fill[0][1])}, or ask the customer for the missing page")
                    conf = min(conf, 0.88)
                else:
                    d.on_account = gap
                    conf = min(conf, 0.7)
        elif d.cleared_refs:
            ref, cleared = d.cleared_refs[0]
            d.notes.append(f"invoice {ref['xblnr']} was already cleared on {cleared['AUGDT']} by payment document {cleared['AUGBL']}")
            d.duplicate = cleared
            conf = 0.0
        else:
            k = d.customers[0]
            mine = [c for kk, c in d.combos if kk == k]
            if getattr(d.remittance, "security", None):
                d.notes.append(f"I ignored the remittance email from {d.remittance.sender}: it isn't a registered sender and asks to change bank details")
            if len(mine) == 1:
                for x in mine[0]:
                    item = t.call("find_open_item", xblnr=x)
                    apps.append({"kunnr": k, "xblnr": x, "belnr": item["BELNR"], "amount": q(item["WRBTR"]), "type": "clear"})
                d.notes.append(f"there's no usable remittance, but {fmt(r.amount)} matches exactly one set of their open items: {' + '.join(mine[0])}")
                conf = 0.86 if getattr(d.remittance, "security", None) else 0.90
            elif len(mine) > 1:
                d.notes.append(f"{fmt(r.amount)} matches {len(mine)} different sets of their open invoices: "
                               + " or ".join("(" + " + ".join(c) + ")" for c in mine) + ", so I can't tell which they meant")
                conf = 0.4
            else:
                d.notes.append(f"{fmt(r.amount)} doesn't match any set of their open items")
                conf = 0.3
        d.applications, d.application_confidence = apps, round(conf, 3)

    def _wire_application(self, d: Decision, base, item, open_amt):
        t, r = self.tools, d.receipt
        ins = r.instructed or {}
        if item["WAERS"] != "USD":
            rate = t.call("exchange_rate", ccy=item["WAERS"])
            expected = (open_amt * rate).quantize(D2)
            diff = r.amount - expected
            tol = t.call("tolerance", group="ZBNK")
            d.notes.append(f"invoice is {fmt(open_amt)} {item['WAERS']}; at the SAP rate {rate} that's {fmt(expected)} USD, "
                           f"the bank used {ins.get('rate')} and {fmt(r.amount)} arrived, a difference of {fmt(abs(diff))}")
            if abs(diff) <= tol["max_amount"]:
                d._wire_conf = 0.96
            else:
                d._wire_conf = 0.90
                d.follow_ups.append(f"Approve clearing with a {fmt(abs(diff))} USD exchange-rate difference (above the ZBNK limit {fmt(tol['max_amount'])})")
            return {**base, "amount": q(r.amount), "type": "clear_with_fx_difference", "doc_currency": item["WAERS"],
                    "doc_amount": q(open_amt), "bank_rate": str(ins.get("rate")), "sap_rate": str(rate),
                    "expected_usd": q(expected), "fx_difference": q(diff)}
        diff = open_amt - r.amount
        if diff == 0:
            d._wire_conf = 0.97
            return {**base, "amount": q(r.amount), "type": "clear"}
        tol = t.call("tolerance", group="ZBNK")
        if 0 < diff <= tol["max_amount"] and diff / open_amt * 100 <= tol["max_pct"] and ins.get("charges") in ("SHA", "BEN"):
            d._wire_conf = 0.97
            d.notes.append(f"{fmt(diff)} short with charges '{ins.get('charges')}': an intermediary bank fee within tolerance ZBNK")
            return {**base, "amount": q(r.amount), "type": "clear_with_write_off", "write_off": q(diff),
                    "reason_code": tol["reason_code"], "tolerance_group": "ZBNK"}
        d._wire_conf = 0.85
        return {**base, "amount": q(r.amount), "type": "partial", "remaining_open": q(diff)}

    # ----------------------------------------------------- step 4: decide

    def _choose_outcome(self, d: Decision):
        c, a = d.customer_confidence, d.application_confidence
        if c >= AUTO_CUSTOMER and a >= AUTO_APPLICATION:
            d.action = "AUTO_POST"
        elif c >= AUTO_CUSTOMER and a < SUGGEST_MIN:
            d.action, d.applications, d.on_account = "POST_ON_ACCOUNT", [], d.receipt.amount
        elif a >= SUGGEST_MIN and c >= SUGGEST_MIN:
            d.action = "SUGGEST"
            if d.on_account is not None:
                pass
        else:
            d.action, d.unapplied, d.customers = "EXCEPTION", d.receipt.amount, []
        # Control 4: a language model is never the sole evidence for posting. Lines a model
        # extracted can prepare a posting, but a person approves it.
        if d.action == "AUTO_POST" and d.remittance is not None and getattr(d.remittance, "extracted_by", None):
            d.action = "SUGGEST"
            d.notes.append(f"the invoice lines were read from the email by a language model ({d.remittance.extracted_by}), "
                           "and model-extracted lines never auto-post")

    def _follow_ups(self, d: Decision):
        t, r, m = self.tools, d.receipt, d.remittance
        f = d.follow_ups
        if m is not None and getattr(m, "security", None):
            t.call("open_security_review", reason="; ".join(m.security), source=m.source)
            f.insert(0, f"Security review opened: {'; '.join(m.security)}. No bank details changed; confirm with the customer through a known contact")
        if d.action == "EXCEPTION":
            if r.ach_id and any("never been seen" in n for n in d.notes):
                f.append(f"Research ACH company ID {r.ach_id} with the bank")
            cands = getattr(d, "tie", None) or [k for k, v in sorted(d.candidates.items(), key=lambda kv: -kv[1]) if v >= 0.3][:2]
            if cands:
                f.append("Candidates to research: " + " and ".join(f"{k} {self.name(k)}" for k in cands))
            for ref in d.unknown_refs:
                if not OUR_INVOICE.match(ref["xblnr"]):
                    d.notes.append(f"invoice '{ref['xblnr']}' doesn't follow our numbering, so this was probably meant for another supplier")
                    f.append("Contact the payer; return the funds if it's unresolved, per policy")
            return
        if d.action == "POST_ON_ACCOUNT":
            k = d.customers[0]
            if getattr(d, "duplicate", None):
                f.append(f"Probable duplicate of payment document {d.duplicate['AUGBL']} (cleared {d.duplicate['AUGDT']}); AR decides refund or credit with the customer")
            else:
                t.call("add_to_watchlist", kunnr=k, watch_for=f"remittance for trace {r.trace or r.ref}, {fmt(r.amount)}")
                f.append(f"Watching for the remittance (trace {r.trace or r.ref}); I'll re-run when it arrives")
        if d.unregistered_account and d.customers:
            routing, acct = d.unregistered_account
            k = d.customers[0]
            if d.action == "AUTO_POST":
                t.call("raise_master_data_change_request", kunnr=k, change=f"add bank account {routing}/{acct} to KNBK",
                       evidence=f"receipt {r.ref}: invoice and name evidence identify {self.name(k)}")
                f.append(f"Master-data change request raised to add {routing}/{acct} for {k}. I can't change KNBK myself")
            elif d.action == "SUGGEST":
                f.append(f"After approval, bank account {routing}/{acct} can be proposed for {k}'s KNBK through a change request")
        if d.customers and d.action in ("AUTO_POST", "SUGGEST"):
            k = d.customers[0]
            named = any(e[0] == k and e[1] == "name" and e[2] >= 0.7 for e in d.evidence)
            if not named and r.payer_text and any(e[0] == k and e[1] in ("sender", "on_behalf") for e in d.evidence):
                t.call("propose_alias", alias=norm(r.payer_text, drop=False), kunnr=k, alias_type="third_party",
                       evidence=f"{m.channel} {m.source}")
                f.append(f"Alias '{r.payer_text}' -> {k} proposed as a third-party payer (needs approval; never sole evidence)")
        if d.action == "SUGGEST" and not any(x.startswith(("Approve", "After approval")) for x in f):
            f.append("Analyst approves with one click")

    def _lockbox_gap(self, d: Decision):
        d.action, d.unapplied = "EXCEPTION", d.receipt.amount
        d.notes.append(f"the bank deposited {fmt(d.receipt.amount)} more on the lockbox account than the lockbox file contains")
        self.tools.call("request_bank_inquiry", question=f"Send the image and data of the check(s) worth {fmt(d.receipt.amount)} missing from the lockbox transmission")
        d.follow_ups += ["Asked the bank for the image and data of the missing check",
                         f"Keep {fmt(d.receipt.amount)} in lockbox clearing; don't post it on account to any customer",
                         "The checks in the file are processed normally"]

    # ---------------------------------------------------------- explanation

    def _explain(self, d: Decision) -> str:
        return tidy(self._explain_raw(d))

    def _explain_raw(self, d: Decision) -> str:
        r = d.receipt
        who = " and ".join(self.name(k) for k in d.customers)
        strong = sorted((e for e in d.evidence if e[0] in d.customers and e[2] >= 0.5), key=lambda e: -e[2])
        reasons, seen = [], set()
        for k, kind, w, detail in strong:
            if kind not in seen:
                reasons.append(detail)
                seen.add(kind)
        because = "; ".join(reasons[:3])
        notes = " ".join(n[0].upper() + n[1:] + "." for n in d.notes)
        if d.action == "AUTO_POST":
            what = ", ".join(f"{a['xblnr']} ({fmt(a['amount'])}{', ' + a['type'].replace('_', ' ') if a['type'] != 'clear' else ''})" for a in d.applications)
            return f"Posted. {who} paid: {because}. Applied to {what}. {notes}".strip()
        if d.action == "SUGGEST":
            what = ", ".join(f"{a['xblnr']} ({fmt(a['amount'])})" for a in d.applications)
            sure = "I'm sure" if d.customer_confidence >= AUTO_CUSTOMER else "I'm fairly sure"
            return (f"Ready for your approval. {sure} {who} paid: {because}. "
                    f"I'd apply it to {what}. I'm not posting it myself because {lower(notes)}").strip()
        if d.action == "POST_ON_ACCOUNT":
            return f"On account. I'm certain {who} paid: {because}. But {lower(notes)} I've posted it on account to {who}."
        if r.channel == "LOCKBOX_GAP":
            return f"Needs you. {notes} I've asked the bank for the missing check and kept the money in lockbox clearing."
        cands = ", ".join(f"{self.name(k)} {v:.2f}" for k, v in sorted(d.candidates.items(), key=lambda kv: -kv[1])[:3] if v >= 0.3)
        return (f"Needs you. I can't tell who paid {fmt(r.amount)} from '{r.payer_text}'. {notes} "
                + (f"Best candidates: {cands}. " if cands else "No customer has any matching evidence. ")
                + "I haven't posted it to anyone.").strip()


def lower(text: str) -> str:
    return text[:1].lower() + text[1:] if text and not text[:2].isupper() else text


def tidy(text: str) -> str:
    return re.sub(r"\.\.+", ".", re.sub(r"\s+", " ", text)).strip()
