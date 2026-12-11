"""The service engine: picks up files from the interfaces, lets SAP standard
processing go first, runs the agent on the leftovers, re-runs it when new
remittances arrive, and keeps the worklist, requests and audit log.
"""
from __future__ import annotations

import hashlib
import json
import re
import shutil
import threading
from contextlib import contextmanager
from datetime import datetime
from decimal import Decimal
from pathlib import Path

from agent.agent import CashApplicationAgent, fmt
from agent.tools import signed
from agent.sources import (ROOT, Receipt, parse_bai2, parse_camt054, parse_edi820, parse_email, parse_lockbox,
                           parse_portal)

from . import seed
from .interfaces import INTERFACES, RUNTIME, SIM, T, day_plan, kind_of
from .sap import MockSap

START = T(8, "0400")
FINAL = {"cleared_standard", "posted_agent", "posted_approved", "manual"}
OPEN = {"awaiting_approval", "on_account", "exception"}
ACTOR = {"bank": "Bank", "edi": "EDI", "mailbox": "Mailbox", "portal": "Portal"}
CHANNEL_LABEL = {"email": "email", "edi820": "EDI 820", "camt054": "camt.054", "portal": "portal export"}


def stamp(t: datetime) -> str:
    return t.strftime("%Y-%m-%dT%H:%M")


def clear(folder: Path):
    """Empty the runtime folder. Files only: OneDrive and Explorer can hold folder handles open."""
    if not folder.exists():
        return
    for p in sorted(folder.rglob("*"), key=lambda p: -len(p.parts)):
        try:
            p.unlink() if p.is_file() else p.rmdir()
        except OSError:
            pass


def rel(p: Path) -> str:
    try:
        return p.resolve().relative_to(ROOT).as_posix()
    except ValueError:
        return p.as_posix()


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def scenarios():
    pack = json.loads((ROOT / "scenarios" / "scenarios.json").read_text(encoding="utf-8"))
    return {Decimal(s["payment"]["amount"]): s for s in pack["scenarios"]}


class Engine:
    def __init__(self):
        self.lock = threading.RLock()
        self.reset()

    # ---------------------------------------------------------------- setup

    def reset(self):
        with self.lock:
            clear(RUNTIME)
            for i in INTERFACES.values():
                i.inbound.mkdir(parents=True, exist_ok=True)
                i.processed.mkdir(parents=True, exist_ok=True)
            seed.write(SIM)
            self.sap = MockSap()
            self.clock = START
            self.plan = day_plan()
            self.delivered = {}
            self.items = {}            # receipt ref -> record
            self.order = []
            self.remittances = []      # (Remittance, arrived, interface)
            self.lockbox_totals = {}   # lockbox no -> file total
            self.deposits = {}         # lockbox no -> BAI2 115 deposit
            self.gaps_done = set()
            self.enriched = None       # outbound enriched lockbox file for SAP FLB2
            self.hashes = {}           # file content hash -> first file name (duplicate files are ignored)
            self.requests = []
            self.events = []
            self.seq = 0
            self.steps = []            # one entry per click (or file dropped in by hand): what it set off
            self._acting = False
            self.scn = scenarios()
            self._begin("Start of the day")
            self.log("Clock", "system", "Service started. Interfaces are listening; SAP has "
                     f"{len(self.sap.open_items)} open invoices.")

    # -------------------------------------------------------------- logging

    def log(self, actor, kind, text, ref=None, at=None):
        self.seq += 1
        e = {"seq": self.seq, "at": stamp(at or self.clock), "actor": actor, "kind": kind, "text": text, "receipt": ref}
        self.events.append(e)
        with open(RUNTIME / "audit.jsonl", "a", encoding="utf-8") as f:
            f.write(json.dumps(e) + "\n")

    # ---------------------------------------------------------------- steps

    def _begin(self, label):
        self.steps.append({"n": len(self.steps), "label": label, "at": stamp(self.clock), "end": stamp(self.clock),
                           "from_seq": self.seq + 1, "req_from": len(self.requests)})

    @contextmanager
    def _action(self, label):
        """Group everything one click sets off, so the control room can show its flow."""
        self._acting = True
        self._begin(label)
        try:
            yield
        finally:
            self.steps[-1]["end"] = stamp(self.clock)
            self._acting = False

    # ---------------------------------------------------------------- clock

    def advance(self, to: datetime):
        """Move the clock forward, delivering every scheduled file on the way, at its scheduled time."""
        with self.lock:
            if to < self.clock:
                raise ValueError("The clock only moves forward. Use Reset to start the day again.")
            with self._action(f"Go to time: {to:%a} {to.day} {to:%b %H:%M}"):
                for d in sorted(self.plan, key=lambda d: d.at):
                    if d.id not in self.delivered and d.at <= to:
                        self.clock = max(self.clock, d.at)
                        self._deliver(d)
                self.clock = to

    def next_delivery(self):
        with self.lock:
            pending = sorted((d for d in self.plan if d.id not in self.delivered), key=lambda d: d.at)
            if not pending:
                return False
            d = pending[0]
            with self._action(f"Next delivery: {d.label}"):
                if d.at > self.clock:
                    self.clock = d.at
                self._deliver(d)
            return True

    def push(self, delivery_id: str):
        """Deliver one scheduled file now, at the current clock time."""
        with self.lock:
            d = next(x for x in self.plan if x.id == delivery_id)
            if d.id in self.delivered:
                raise ValueError(f"{d.source.name} was already delivered")
            with self._action(f"Push now: {d.label}"):
                self._deliver(d)

    def upload(self, interface: str, filename: str, data: bytes):
        with self.lock:
            name = Path(filename).name
            with self._action(f"Upload: {name} into {INTERFACES[interface].name}"):
                (INTERFACES[interface].inbound / name).write_bytes(data)
                self.log(ACTOR[interface], "file", f"File {name} dropped into the {INTERFACES[interface].name} interface by hand")
                self.scan()

    def _deliver(self, d):
        self.delivered[d.id] = stamp(self.clock)
        if digest(d.source) in self.hashes:
            self.log(ACTOR[d.interface], "file", f"{d.source.name} arrived again; the same file was already received, so it's ignored")
            return
        shutil.copy(d.source, INTERFACES[d.interface].inbound / d.source.name)
        self.scan()

    # ------------------------------------------------------------ interfaces

    def scan(self):
        """Pick up every file waiting in an inbound folder (also files dropped in by hand)."""
        with self.lock:
            for key, iface in INTERFACES.items():
                for path in sorted(iface.inbound.iterdir(), key=lambda p: p.stat().st_mtime):
                    if path.is_file():
                        if not self._acting:   # dropped into the folder in Explorer: its own step
                            with self._action(f"File dropped into the {iface.name} folder: {path.name}"):
                                self._pick_up(key, path)
                        else:
                            self._pick_up(key, path)

    def _pick_up(self, key, path):
        target = INTERFACES[key].processed / f"{self.clock:%Y%m%d-%H%M}_{path.name}"
        h = digest(path)
        shutil.move(path, target)
        kind = kind_of(target)
        actor = ACTOR[key]
        if h in self.hashes:
            self.log(actor, "error", f"{path.name} is a duplicate of {self.hashes[h]}, already received; ignored")
            return
        self.hashes[h] = path.name
        try:
            if kind == "lockbox":
                self._lockbox(target, actor)
            elif kind == "bai2":
                self._bai2(target, actor)
            elif kind == "camt054":
                for m in parse_camt054(target):
                    self._remittance(m, key, actor, target)
            elif kind == "edi820":
                self._remittance(parse_edi820(target), key, actor, target)
            elif kind == "email":
                self._remittance(parse_email(target), key, actor, target)
            elif kind == "portal":
                for m in parse_portal(target):
                    self._remittance(m, key, actor, target)
            else:
                self.log(actor, "error", f"{path.name}: unknown file type, moved to processed without reading")
        except Exception as e:  # a bad file must not stop the service
            self.log(actor, "error", f"{path.name} could not be read: {e}")

    # ------------------------------------------------------------ bank files

    def _lockbox(self, path, actor):
        receipts, total, _ = parse_lockbox(path)
        lines = path.read_text(encoding="utf-8").splitlines()
        no = int(next(l for l in lines if l.startswith("5"))[4:14])
        if no != 7741:
            for r in receipts:
                r.ref = r.ref.replace("LBX-", f"LBX{no}-")
        self.lockbox_totals[no] = total
        self.log(actor, "file", f"Lockbox {no:07} transmission {path.name.split('_', 1)[1]}: {len(receipts)} cheques, "
                 f"{fmt(total)}. SAP imports it (lockbox, FLB2).")
        self._new_receipts(receipts, path)
        self._check_gaps()

    def _bai2(self, path, actor):
        receipts, _ = parse_bai2(path)
        text = path.read_text(encoding="utf-8")
        for amt, no in re.findall(r"16,115,(\d+),.*\n88,LOCKBOX (\d+)", text):
            self.deposits[int(no)] = Decimal(amt) / 100
        self.log(actor, "file", f"BAI2 statement {path.name.split('_', 1)[1]}: {len(receipts)} ACH and wire credits, "
                 f"{len(re.findall(r'16,115,', text))} lockbox deposit(s). SAP imports it (bank statement, FF_5).")
        self._new_receipts(receipts, path)
        self._check_gaps()

    def _check_gaps(self):
        for no, dep in self.deposits.items():
            if no in self.lockbox_totals and no not in self.gaps_done:
                self.gaps_done.add(no)
                gap = dep - self.lockbox_totals[no]
                if gap:
                    self.log("SAP", "reconcile", f"Lockbox {no:07}: bank deposited {fmt(dep)} but the lockbox file has "
                             f"{fmt(self.lockbox_totals[no])}. {fmt(gap)} sits in lockbox clearing.")
                    r = Receipt(ref="LBX-GAP" if no == 7741 else f"LBX{no}-GAP", channel="LOCKBOX_GAP", amount=gap,
                                value_date=self.clock.date(), payer_text="(not in lockbox file)",
                                source=f"BAI2 115 deposit vs lockbox {no:07} file total")
                    self._new_receipts([r], None, standard=False)
                else:
                    self.log("SAP", "reconcile", f"Lockbox {no:07}: deposit {fmt(dep)} equals the lockbox file. Reconciled.")

    def _new_receipts(self, receipts, path, standard=True):
        leftovers = []
        for r in receipts:
            if r.ref in self.items:
                self.log("SAP", "error", f"{r.ref} was already imported; duplicate ignored", r.ref)
                continue
            s = self.scn.get(r.amount)
            rec = {"receipt": r, "ref": r.ref, "scenario": s["id"] if s else "", "scenario_title": s["title"] if s else "",
                   "arrived": stamp(self.clock), "file": path.name if path else r.source, "status": "new",
                   "decision": None, "obj": None, "history": [], "docs": [], "standard": ""}
            self.items[r.ref] = rec
            self.order.append(r.ref)
            if standard:
                k, why = self.sap.standard_match(r)
                if k:
                    doc = self.sap.post_standard(r, k, why, stamp(self.clock))
                    rec.update(status="cleared_standard", standard="cleared", docs=[doc],
                               customer=self.sap.master.customers[k]["NAME1"])
                    continue
                rec["standard"] = why
            leftovers.append(rec)
        cleared = len(receipts) - len(leftovers)
        if standard and receipts:
            self.log("SAP", "standard", f"Standard matching cleared {cleared} of {len(receipts)}. "
                     f"{len(leftovers)} left unapplied" + (" and go to the agent." if leftovers else "."))
        for rec in leftovers:
            self._run_agent(rec, reason="new receipt")

    # ----------------------------------------------------------- remittances

    def _remittance(self, m, key, actor, path):
        self.remittances.append((m, stamp(self.clock), key))
        who = m.display_name or m.sender
        total = f", total {fmt(m.total)}" if m.total is not None else ""
        self.log(actor, "remittance", f"{CHANNEL_LABEL.get(m.channel, m.channel)} from {who} ({m.sender}): "
                 f"{len(m.lines)} invoice line(s){total}. Stored in the remittance inbox.")
        probe = CashApplicationAgent(self.sap.snapshot())
        trusted, why = probe._trust(m)
        m.trusted = trusted
        if not trusted and getattr(m, "security", None):
            self._request(None, {"type": "security_review", "reason": "; ".join(m.security), "source": m.source})
            self.log("Agent", "security", f"Not trusting {path.name}: {why}. Security review opened; the email is ignored "
                     "as evidence.")
        elif not trusted:
            self.log("Agent", "security", f"Not trusting {path.name}: {why}.")
        self.rerun_open(f"new remittance {path.name.split('_', 1)[1]}")

    def rerun_open(self, reason):
        for ref in list(self.order):
            rec = self.items[ref]
            if rec["status"] in OPEN and rec["receipt"].channel != "LOCKBOX_GAP":
                self._run_agent(rec, reason=reason)

    # ------------------------------------------------------------------ agent

    def _reserved(self, exclude_ref):
        out = set()
        for ref, rec in self.items.items():
            if ref != exclude_ref and rec["status"] == "awaiting_approval" and rec["obj"]:
                out |= {a["xblnr"] for a in rec["obj"].applications}
        return out

    def _run_agent(self, rec, reason):
        r = rec["receipt"]
        agent = CashApplicationAgent(self.sap.snapshot(exclude=self._reserved(r.ref)))
        d = agent.decide(r, [m for m, _, _ in self.remittances])
        sig = (d.action, tuple(d.customers), tuple((a["xblnr"], a["amount"], a["type"]) for a in d.applications))
        prev = rec.get("sig")
        rec["sig"] = sig
        for p in agent.tools.outbox:
            self._request(r.ref, p)
        names = lambda ks: " and ".join(self.sap.master.customers[k]["NAME1"] for k in ks)
        dd = d.as_dict()
        dd["notes"] = d.notes
        dd["remittance_note"] = d.remittance_note
        rec.update(decision=dd, obj=d, customer=names(d.customers) if d.customers else "")
        if sig == prev:
            return                     # same outcome: refresh the explanation quietly
        rec["history"].append({"at": stamp(self.clock), "action": d.action, "who": d.customer_confidence,
                               "what": d.application_confidence, "reason": reason, "explanation": d.explanation})
        again = " (re-run)" if prev else ""
        at = stamp(self.clock)
        if d.action == "AUTO_POST":
            self._post(rec, d, by="agent")
            self.log("Agent", "decision", f"{r.ref} {fmt(r.amount)}{again}: auto-posted. {d.explanation}", r.ref)
        elif d.action == "SUGGEST":
            rec["status"] = "awaiting_approval"
            self.log("Agent", "decision", f"{r.ref} {fmt(r.amount)}{again}: ready for approval. {d.explanation}", r.ref)
        elif d.action == "POST_ON_ACCOUNT":
            doc = self.sap.post_on_account(r, d.customers[0], at, "agent")
            if doc:
                rec["docs"].append(doc)
            rec["status"] = "on_account"
            self.log("Agent", "decision", f"{r.ref} {fmt(r.amount)}{again}: on account. {d.explanation}", r.ref)
        else:
            rec["status"] = "exception"
            self.log("Agent", "decision", f"{r.ref} {fmt(r.amount)}{again}: needs a person. {d.explanation}", r.ref)

    def _post(self, rec, d, by):
        r = rec["receipt"]
        at = stamp(self.clock)
        adv = self.sap.create_payment_advice(r, d, at, by)
        try:
            doc = self.sap.apply_advice(r, adv, at)
        except ValueError as e:
            rec["status"] = "exception"
            self.log("SAP", "error", f"Payment advice {adv['advice']} for {r.ref} rejected: {e}", r.ref)
            return
        rec["docs"].append(doc)
        rec["advice"] = adv["advice"]
        rec["status"] = "posted_agent" if by == "agent" else "posted_approved"
        self.log("SAP", "posting", f"Payment advice {adv['advice']} received; SAP cleared it with document {doc}.", r.ref)
        self._write_enriched_lockbox()
        for q in self.requests:
            if q["receipt"] == r.ref and q["type"] == "watch" and q["status"] == "open":
                q["status"] = "closed: remittance arrived"

    # ------------------------------------------------ enriched lockbox file

    def _write_enriched_lockbox(self):
        """The other way to hand decisions to SAP: an enriched lockbox file that SAP's standard lockbox
        program (FLB2) posts. Third-party cash application tools commonly return results to SAP like this.
        Every posted decision of the day is written with the invoices it pays, so FLB2 can clear them by
        invoice number. The record layout follows this test pack's lockbox layout; a real file must match
        the lockbox format and invoice-number algorithm configured in the customer's SAP system."""
        posted = [self.items[ref] for ref in self.order
                  if self.items[ref]["status"] in ("posted_agent", "posted_approved") and self.items[ref]["obj"]]
        d = self.clock.strftime("%y%m%d")
        pad = lambda x: x[:80].ljust(80)
        amt = lambda v: (f"-{abs(int(round(v * 100))):09d}" if v < 0 else f"{int(round(v * 100)):010d}")
        recs = [pad(f"100RIDGELINE FLBKUS33  {d}{self.clock:%H%M}"), pad(f"2RIDGELINE FLBKUS33  {d}"),
                pad(f"5001{9001:010}{d}RIDGELINE AGENT")]
        total = Decimal(0)
        for n, rec in enumerate(posted, 1):
            r, dec = rec["receipt"], rec["obj"]
            name = self.sap.master.customers[dec.customers[0]]["NAME1"].upper()
            recs.append(pad(f"6001{n:03}{amt(r.amount)}{r.routing or '':9}{(r.account or '').rjust(10, '0') if r.account else ' ' * 10}"
                            f"{r.ref[-10:]:>10}{name[:34]}"))
            for i, a in enumerate(dec.applications, 1):
                diff = Decimal(a.get("residual") or a.get("write_off") or a.get("fx_difference") or 0)
                note = a.get("reason_code", "") and f"RC{a['reason_code']}"
                recs.append(pad(f"4001{n:03}6{i:02}{'9' if i == len(dec.applications) else '0'}{a['xblnr']:<16}"
                                f"{amt(Decimal(a['amount']))}{amt(diff)}{note}"))
            total += r.amount
        recs.append(pad(f"7001{9001:010}{d}{len(posted):03}{amt(total)}"))
        recs.append(pad(f"8000{9001:010}{d}{len(posted):04}{amt(total)}"))
        recs.append(pad(f"9{len(recs) + 1:06}"))
        out = RUNTIME / "outbound"
        out.mkdir(parents=True, exist_ok=True)
        path = out / f"enriched_lockbox_{self.clock:%Y%m%d}.lbx"
        path.write_text("\n".join(recs) + "\n", encoding="utf-8")
        self.enriched = path

    # -------------------------------------------------------------- requests

    def _request(self, ref, p):
        key = (ref if p["type"] != "security_review" else None, p["type"],
               p.get("source") or p.get("reference") or p.get("alias") or p.get("change") or p.get("question") or p.get("watch_for"))
        if any(q["key"] == key for q in self.requests):
            return
        details = {k: v for k, v in p.items() if k not in ("type", "status")}
        self.requests.append({"id": f"RQ{len(self.requests) + 1:03}", "key": key, "receipt": ref, "type": p["type"],
                              "details": details, "status": "open", "at": stamp(self.clock)})

    # ------------------------------------------------------------- people

    def act(self, kind, target, note=""):
        label = {"approve": "Approve and post", "reject": "Reject", "handled": "Mark as handled",
                 "request_approve": "Send request to owning team", "request_dismiss": "Dismiss request"}.get(kind, kind)
        with self.lock, self._action(f"{label}: {target}"):
            if kind in ("approve", "reject", "handled"):
                rec = self.items[target]
                r = rec["receipt"]
                if kind == "approve":
                    if rec["status"] != "awaiting_approval":
                        raise ValueError(f"{target} isn't waiting for approval")
                    self.log("You", "approval", f"Approved the agent's proposal for {target} {fmt(r.amount)}.", target)
                    self._post(rec, rec["obj"], by="analyst")
                elif kind == "reject":
                    rec["status"] = "manual"
                    self.log("You", "approval", f"Rejected the agent's proposal for {target}; it stays unapplied for manual work.", target)
                else:
                    rec["status"] = "manual"
                    self.log("You", "approval", f"Marked {target} as handled by a person.", target)
                rec["history"].append({"at": stamp(self.clock), "action": kind.upper(), "who": None, "what": None,
                                       "reason": "person", "explanation": note})
                return
            q = next(x for x in self.requests if x["id"] == target)
            q["status"] = "approved: sent to the owning team" if kind == "request_approve" else "dismissed"
            self.log("You", "request", f"{q['id']} {q['type'].replace('_', ' ')}: {q['status']}.", q["receipt"])

    # ------------------------------------------------------------ invoices

    def invoices(self):
        """SAP's open items now, and the items cleared in this simulated day, for the control room."""
        names = self.sap.master.customers
        claimed = {}
        for ref, rec in self.items.items():
            if rec["status"] == "awaiting_approval" and rec["obj"]:
                for a in rec["obj"].applications:
                    claimed[a["xblnr"]] = ref
        on_acct = {i["BELNR"]: ref for ref, i in self.sap.on_account.items()}
        rows = []
        for i in self.sap.open_items:
            rows.append({"kunnr": i["KUNNR"], "name": names.get(i["KUNNR"], {}).get("NAME1", ""), "belnr": i["BELNR"],
                         "xblnr": i["XBLNR"], "blart": i["BLART"], "date": i.get("BLDAT", ""), "due": i.get("DUE_DATE", ""),
                         "amount": str(signed(i)), "currency": i["WAERS"], "text": i.get("SGTXT", ""),
                         "claimed_by": claimed.get(i["XBLNR"]) if i["BLART"] != "DZ" else None,
                         "on_account_for": on_acct.get(i["BELNR"])})
        rows.sort(key=lambda r: (r["name"], r["xblnr"]))
        docs = {d["doc"]: d for d in self.sap.documents}
        cleared = [{"kunnr": c["KUNNR"], "name": names.get(c["KUNNR"], {}).get("NAME1", ""), "belnr": c["BELNR"],
                    "xblnr": c["XBLNR"], "blart": c["BLART"], "amount": str(signed(c)), "currency": c["WAERS"],
                    "augdt": c["AUGDT"], "augbl": c["AUGBL"], "receipt": docs[c["AUGBL"]]["receipt"],
                    "by": docs[c["AUGBL"]]["by"], "at": docs[c["AUGBL"]]["at"]}
                   for c in self.sap.cleared_items if c["AUGBL"] in docs]
        return {"open": rows, "cleared": cleared}

    # ----------------------------------------------------------------- state

    def state(self):
        with self.lock:
            recs = []
            for ref in self.order:
                rec = self.items[ref]
                r = rec["receipt"]
                recs.append({k: rec.get(k) for k in ("ref", "scenario", "scenario_title", "arrived", "file", "status",
                                                      "decision", "history", "docs", "standard", "customer", "advice")}
                            | {"channel": r.channel, "amount": str(r.amount), "payer": r.payer_text, "lines": r.lines})
            kpi = {}
            for rec in self.items.values():
                k = kpi.setdefault(rec["status"], {"count": 0, "amount": Decimal(0)})
                k["count"] += 1
                k["amount"] += rec["receipt"].amount
            return {
                "clock": stamp(self.clock),
                "plan": [{"id": d.id, "at": stamp(d.at), "interface": d.interface, "label": d.label, "file": d.source.name,
                          "path": rel(d.source),
                          "delivered": self.delivered.get(d.id)} for d in self.plan],
                "interfaces": [{"key": i.key, "name": i.name, "real_world": i.real_world,
                                "path": rel(i.inbound), "accepts": i.accepts,
                                "processed": [{"name": f.name, "path": rel(f)}
                                              for f in sorted(i.processed.iterdir())] if i.processed.exists() else []}
                               for i in INTERFACES.values()],
                "receipts": recs,
                "kpi": {k: {"count": v["count"], "amount": str(v["amount"])} for k, v in kpi.items()},
                "requests": [{k: v for k, v in q.items() if k != "key"} for q in self.requests],
                "remittances": [{"source": m.source, "channel": m.channel, "sender": m.sender, "name": m.display_name,
                                 "lines": len(m.lines), "total": str(m.total) if m.total is not None else None,
                                 "trusted": getattr(m, "trusted", None), "arrived": at, "interface": key}
                                for m, at, key in self.remittances],
                "events": self.events[-400:],
                "steps": self.steps[-200:],
                "invoices": self.invoices(),
                "sap": self.sap.summary(),
                "documents": self.sap.documents[-200:],
                "outbound": [{"name": f.name, "path": rel(f)} for f in sorted((RUNTIME / "outbound").glob("*"))]
                            if (RUNTIME / "outbound").exists() else [],
            }
