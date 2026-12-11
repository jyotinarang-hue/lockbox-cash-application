"""A mock SAP system that keeps state.

It stands in for the real SAP connector. It holds customer master data, open
and cleared items, the bank statement items that came in, and the documents
posted. Two things can change it:

  * SAP standard processing (lockbox FLB2 / bank statement FF_5 style rules)
  * payment advices and on-account postings handed to it after the agent's
    decision (automatically, or after a person approves)

In production this class is replaced by an adapter over S/4HANA OData APIs or
ECC RFC/IDocs (for example REMADV payment advices). The agent never calls it
directly: it only reads a snapshot.
"""
from __future__ import annotations

import copy
from dataclasses import replace
from decimal import Decimal

from agent.sources import SapData
from agent.tools import norm, signed

from . import seed


class MockSap:
    def __init__(self):
        base = SapData.load()
        self.master = base
        self.open_items = [dict(i) for i in base.open_items] + seed.open_items()
        self.cleared_items = [dict(i) for i in base.cleared_items]
        self.documents = []          # posted documents
        self.advices = []            # payment advices received
        self.on_account = {}         # receipt ref -> open on-account credit item
        self._doc = 1400001200
        self._adv = 100000500

    # ------------------------------------------------------------ snapshots

    def snapshot(self, exclude=()) -> SapData:
        """What the agent may read: master data plus today's open invoices,
        minus invoices another receipt has already claimed."""
        items = [dict(i) for i in self.open_items if i["XBLNR"] not in exclude and i["BLART"] != "DZ"]
        return replace(self.master, open_items=items, cleared_items=[dict(i) for i in self.cleared_items])

    def find_open(self, xblnr):
        return next((i for i in self.open_items if i["XBLNR"] == xblnr and i["BLART"] != "DZ"), None)

    # ------------------------------------------------------ standard rules

    def customer_by_micr(self, routing, account):
        acct = (account or "").lstrip("0")
        return next((b["KUNNR"] for b in self.master.banks if b["BANKL"] == routing and b["BANKN"].lstrip("0") == acct), None)

    def standard_match(self, r):
        """SAP's own rules, before any agent. Returns (customer, items) when it can clear, else (None, reason)."""
        if r.channel == "LOCKBOX_GAP":
            return None, "deposit and lockbox file don't agree"
        if not r.refs:
            return None, "no invoice reference"
        refs = [x for x in r.refs if x.get("amount") is not None]
        if len(refs) != len(r.refs):
            return None, "invoice quoted without an amount"
        items = [self.find_open(x["xblnr"]) for x in refs]
        if not all(items):
            return None, "a quoted invoice isn't open"
        kunnrs = {i["KUNNR"] for i in items}
        if len(kunnrs) != 1:
            return None, "invoices belong to different customers"
        k = kunnrs.pop()
        if r.channel == "LOCKBOX":
            if self.customer_by_micr(r.routing, r.account) != k:
                return None, "cheque account (MICR) isn't registered to that customer"
            if norm(r.payer_text) != norm(self.master.customers[k]["NAME1"]):
                return None, "payer name doesn't match the customer name"
        for x, i in zip(refs, items):
            if Decimal(x["amount"]) != signed(i):
                return None, f"amount for {x['xblnr']} differs from the open item"
        if sum(Decimal(x["amount"]) for x in refs) != r.amount:
            return None, "invoice amounts don't add up to the payment"
        return k, items

    # ------------------------------------------------------------- posting

    def _next_doc(self):
        self._doc += 1
        return str(self._doc)

    def post_standard(self, r, kunnr, items, at):
        doc = self._next_doc()
        for i in items:
            self._clear(i, doc, at)
        self.documents.append({"doc": doc, "at": at, "type": "Incoming payment (standard)", "receipt": r.ref,
                               "customer": kunnr, "amount": str(r.amount), "by": "SAP standard",
                               "lines": [f"clear {i['XBLNR']} {i['WRBTR']}" for i in items]})
        return doc

    def create_payment_advice(self, r, decision, at, by):
        self._adv += 1
        adv = {"advice": f"0{self._adv}", "at": at, "receipt": r.ref, "by": by, "amount": str(r.amount),
               "customers": list(decision.customers), "lines": copy.deepcopy(decision.applications)}
        self.advices.append(adv)
        return adv

    def apply_advice(self, r, adv, at):
        """SAP clears from the payment advice, with its own checks."""
        doc = self._next_doc()
        lines = []
        moved = self.on_account.pop(r.ref, None)
        if moved:
            self.open_items.remove(moved)
            lines.append(f"clear on-account credit {moved['WRBTR']} from {moved['BELNR']}")
        for a in adv["lines"]:
            item = self.find_open(a["xblnr"])
            if not item:
                raise ValueError(f"invoice {a['xblnr']} is no longer open")
            t = a["type"]
            if t == "partial":
                item["WRBTR"] = a["remaining_open"]
                lines.append(f"partial {a['xblnr']} {a['amount']}, {a['remaining_open']} stays open")
                continue
            self._clear(item, doc, at)
            if t == "clear_with_residual":
                res = dict(item, BELNR=f"R{doc[-6:]}", WRBTR=str(abs(Decimal(a["residual"]))), BLART="RD",
                           SGTXT=f"Residual {a['reason_code']} (dispute)")
                self.open_items.append(res)
                lines.append(f"clear {a['xblnr']}, residual {abs(Decimal(a['residual']))} open with reason {a['reason_code']}")
            elif t == "clear_with_write_off":
                lines.append(f"clear {a['xblnr']}, write off {a['write_off']} bank charges ({a['reason_code']})")
            elif t == "clear_with_fx_difference":
                lines.append(f"clear {a['xblnr']} {a['doc_amount']} {a['doc_currency']}, FX difference {a['fx_difference']} USD")
            else:
                lines.append(f"clear {a['xblnr']} {a['amount']}")
        self.documents.append({"doc": doc, "at": at, "type": "Incoming payment (payment advice " + adv["advice"] + ")",
                               "receipt": r.ref, "customer": ", ".join(adv["customers"]), "amount": str(r.amount),
                               "by": adv["by"], "lines": lines})
        return doc

    def post_on_account(self, r, kunnr, at, by):
        if r.ref in self.on_account:
            return None
        doc = self._next_doc()
        item = {"BUKRS": "1000", "KUNNR": kunnr, "GJAHR": "2026", "BELNR": doc, "BUZEI": "001", "BLART": "DZ",
                "BLDAT": at[:10], "XBLNR": r.ref, "WRBTR": str(r.amount), "WAERS": "USD", "SHKZG": "H",
                "SGTXT": "Payment on account"}
        self.open_items.append(item)
        self.on_account[r.ref] = item
        self.documents.append({"doc": doc, "at": at, "type": "Payment on account", "receipt": r.ref, "customer": kunnr,
                               "amount": str(r.amount), "by": by, "lines": [f"on account to {kunnr}"]})
        return doc

    def _clear(self, item, doc, at):
        self.open_items.remove(item)
        self.cleared_items.append({**{k: item[k] for k in ("BUKRS", "KUNNR", "GJAHR", "BELNR", "BUZEI", "BLART", "BLDAT",
                                                            "XBLNR", "WRBTR", "WAERS", "SHKZG", "SGTXT")},
                                   "AUGDT": at[:10], "AUGBL": doc})

    def summary(self):
        open_inv = [i for i in self.open_items if i["BLART"] != "DZ"]
        return {"open_invoices": len(open_inv), "open_amount": str(sum(signed(i) for i in open_inv if i["WAERS"] == "USD")),
                "on_account": str(sum(Decimal(i["WRBTR"]) for i in self.on_account.values())),
                "documents": len(self.documents), "advices": len(self.advices)}
