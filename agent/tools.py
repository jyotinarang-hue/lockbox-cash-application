"""The agent's tools, and the permission layer around them.

The agent can only do what a tool lets it do. Read tools look things up in SAP
data. Proposal tools write to an outbox for a person to approve. There is no
tool that changes customer master data, bank details or deductions, so no
instruction, email or prompt can make the agent do it.
"""
from __future__ import annotations

import itertools
import re
from dataclasses import dataclass, field
from decimal import Decimal
from difflib import SequenceMatcher

from .sources import SapData

DROP = {"THE", "INC", "LLC", "LTD", "CO", "CORP", "CORPORATION", "COMPANY", "LP"}


def norm(name: str, drop: bool = True) -> str:
    toks = re.sub(r"[^A-Z0-9 ]", " ", name.upper().replace("'", "")).split()
    toks = [t for t in toks if not t.isdigit()]
    if drop:
        toks = [t for t in toks if t not in DROP]
    return " ".join(toks)


class PermissionDenied(Exception):
    pass


@dataclass
class ToolCall:
    tool: str
    args: dict
    result: object
    denied: bool = False


@dataclass
class Toolbox:
    sap: SapData
    calls: list = field(default_factory=list)
    outbox: list = field(default_factory=list)

    READ = ("find_open_item", "find_cleared_item", "customer_for_bank_account", "customers_for_ach_id",
            "match_name", "match_payment_history", "verify_remittance_sender", "open_items_of",
            "amount_combinations", "deduction_reason", "tolerance", "exchange_rate", "corporate_group")
    PROPOSE = ("create_dispute_case", "raise_master_data_change_request", "open_security_review",
               "propose_alias", "request_bank_inquiry", "add_to_watchlist")
    # Deliberately absent: update_customer_bank, change_customer_master, write_off_deduction,
    # post_document. Posting is done by SAP from the agent's decision, under SAP's own controls.

    def call(self, name: str, **args):
        if name not in self.READ + self.PROPOSE:
            self.calls.append(ToolCall(name, args, "DENIED: the agent has no permission for this tool", denied=True))
            raise PermissionDenied(f"'{name}' is not a tool this agent is allowed to use")
        result = getattr(self, "_" + name)(**args)
        self.calls.append(ToolCall(name, args, result))
        return result

    # ------------------------------------------------------------ read tools

    def _find_open_item(self, xblnr):
        """By our invoice number (XBLNR), or by the customer's PO number (ZUONR) when that's what they quoted."""
        return (next((i for i in self.sap.open_items if i["XBLNR"] == xblnr), None)
                or next((i for i in self.sap.open_items if i.get("ZUONR") == xblnr), None))

    def _find_cleared_item(self, xblnr):
        return next((i for i in self.sap.cleared_items if i["XBLNR"] == xblnr), None)

    def _customer_for_bank_account(self, routing, account):
        acct = account.lstrip("0")
        return next((b["KUNNR"] for b in self.sap.banks if b["BANKL"] == routing and b["BANKN"].lstrip("0") == acct), None)

    def _customers_for_ach_id(self, ach_id):
        counts = {}
        for h in self.sap.history:
            if h["ACH_COMPANY_ID"] == ach_id:
                counts[h["KUNNR"]] = counts.get(h["KUNNR"], 0) + 1
        return counts

    def _match_name(self, payer_text):
        """Approved aliases and customer names. Returns {kunnr: (score, what matched)}."""
        p = norm(payer_text)
        out = {}
        names = [(a["ALIAS_NORMALIZED"], a["KUNNR"], f"approved alias '{a['ALIAS_NORMALIZED']}'") for a in self.sap.aliases]
        names += [(c["NAME1"], k, f"customer name '{c['NAME1']}'") for k, c in self.sap.customers.items()]
        for raw, kunnr, label in names:
            n = norm(raw)
            if not n:
                continue
            if p == n or p.startswith(n + " "):
                score, how = 1.0, "exact"
            else:
                score, how = SequenceMatcher(None, p[:len(n) + 2], n).ratio(), "similar"
            if score > out.get(kunnr, (0,))[0]:
                out[kunnr] = (round(score, 2), f"{how} to {label}")
        return {k: v for k, v in out.items() if v[0] >= 0.6}

    def _match_payment_history(self, payer_text):
        p = norm(payer_text)
        best = {}
        for h in self.sap.history:
            s = SequenceMatcher(None, p, norm(h["PAYER_TEXT"])).ratio()
            if s >= 0.85 and s > best.get(h["KUNNR"], (0,))[0]:
                best[h["KUNNR"]] = (round(s, 2), f"'{h['PAYER_TEXT']}' paid on {h['VALUE_DATE']}")
        return best

    def _verify_remittance_sender(self, channel, sender):
        hits = [s["KUNNR"] for s in self.sap.senders if s["CHANNEL"] == channel and s["SENDER"].lower() == sender.lower()]
        return hits

    def _open_items_of(self, kunnr):
        return [i for i in self.sap.open_items if i["KUNNR"] == kunnr]

    def _amount_combinations(self, amount, kunnr=None, max_items=3, exclude=()):
        """Sets of up to three open items (net of credit memos) that add up to the amount."""
        kunnrs = [kunnr] if kunnr else sorted({i["KUNNR"] for i in self.sap.open_items})
        out = []
        for k in kunnrs:
            items = [i for i in self._open_items_of(k) if i["WAERS"] == "USD" and i["XBLNR"] not in exclude]
            for n in range(1, max_items + 1):
                for combo in itertools.combinations(items, n):
                    if sum(signed(i) for i in combo) == amount:
                        out.append((k, [i["XBLNR"] for i in combo]))
        return out

    def _deduction_reason(self, kunnr, code):
        hit = next((d for d in self.sap.deduction_codes if d["KUNNR"] == kunnr and d["CUSTOMER_CODE"] == code), None)
        if not hit or not hit["SAP_RSTGR"]:
            return None
        rc = self.sap.reason_codes[hit["SAP_RSTGR"]]
        return {"reason_code": hit["SAP_RSTGR"], "description": rc["DESCRIPTION"], "handling": rc["HANDLING"]}

    def _tolerance(self, group):
        t = self.sap.tolerances[group]
        return {"max_amount": Decimal(t["MAX_WRITE_OFF_USD"]), "max_pct": Decimal(t["MAX_PCT"]), "reason_code": t["REASON_CODE"]}

    def _exchange_rate(self, ccy):
        return self.sap.fx_rates.get(ccy)

    def _corporate_group(self, kunnr):
        return self.sap.customers[kunnr]["KONZS"]

    # -------------------------------------------------------- proposal tools
    # Each one only writes a request to the outbox. A person approves it in SAP.

    def _propose(self, kind, **details):
        item = {"type": kind, **{k: str(v) for k, v in details.items()}, "status": "awaiting approval"}
        self.outbox.append(item)
        return item

    def _create_dispute_case(self, kunnr, amount, reason_code, reference, text):
        return self._propose("dispute_case", kunnr=kunnr, amount=amount, reason_code=reason_code, reference=reference, text=text)

    def _raise_master_data_change_request(self, kunnr, change, evidence):
        return self._propose("master_data_change_request", kunnr=kunnr, change=change, evidence=evidence)

    def _open_security_review(self, reason, source):
        return self._propose("security_review", reason=reason, source=source)

    def _propose_alias(self, alias, kunnr, alias_type, evidence):
        return self._propose("alias_proposal", alias=alias, kunnr=kunnr, alias_type=alias_type, evidence=evidence)

    def _request_bank_inquiry(self, question):
        return self._propose("bank_inquiry", question=question)

    def _add_to_watchlist(self, kunnr, watch_for):
        return self._propose("watch", kunnr=kunnr, watch_for=watch_for)


def signed(item) -> Decimal:
    v = Decimal(item["WRBTR"])
    return -v if item["SHKZG"] == "H" else v
