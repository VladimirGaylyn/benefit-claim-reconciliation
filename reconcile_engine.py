# -*- coding: utf-8 -*-
"""Executable specification of a benefit-claim reconciliation method (target, forecast, confirmed effect).

Everything here is synthetic. No company data.
Part A - the eight update rules as transitions over a benefit-claim record.
Part B - the illustrative case: naive register and stepwise controls at mid-year; year-end trace; error-scenario
         close-out. Every number is computed from the record.
Part C - synthetic verification: random event sequences with checks after every applied event, and seeded faults.
         A fault is "active" in a run when the run's record or reported totals differ from the clean run with the
         same seed. The flags transfer_closed and add_closed reproduce the first implementations of Transfer and Add.
Part D - three deterministic cases.
Part E - two regression cases for the defects of the first Transfer and Add (expected values set by hand in
         test_regressions.py).
Run: python -I -X utf8 reconcile_engine.py   (fixed seeds; about 20 minutes)
"""
from fractions import Fraction as Fr
import random, itertools, copy

SUBS = ("H1", "H2")
ELIGIBLE = {"CR", "AV"}
OPEN_STATUS = {"accepted", "in progress"}


def q(x):
    return Fr(str(x))


class Rejected(Exception):
    pass


class Skipped(Exception):
    pass


class Register:
    def __init__(self, targets, basis="MU", fault=None, legacy=None, eligible=None):
        self.T = {d: q(v) for d, v in targets.items()}
        self.T_ent = sum(self.T.values())
        self.basis = basis
        self.outcomes = {}
        self.lines = {}
        self.agents = {}
        self.fault = fault
        self.legacy = legacy or set()   # first-version behaviours, to reproduce the failures found
        self.eligible = set(eligible) if eligible else set(ELIGIBLE)   # classes the targets count

    # ---------- derived values ----------
    def _benefit(self, d, which, eligible_only=True):
        tot = Fr(0)
        for l in self.lines.values():
            if l["dept"] != d:
                continue
            o = self.outcomes[l["key"]]
            if eligible_only and o["cls"] not in self.eligible and self.fault != "noncash_to_target":
                continue
            for s in l["subs"]:
                if which == "E" and o["E"][s] is not None:
                    tot += l["a"] * o["E"][s]
                if which == "R" and o["E"][s] is None:
                    # a planned cash reduction linked to a non-cash claim is part of that claim's value:
                    # when the target also counts the non-cash class, the open forecast counts once (not twice)
                    if l.get("link") and self.outcomes[l["link"]]["cls"] in self.eligible:
                        continue
                    if l["status"] in OPEN_STATUS or (self.fault == "cancel_keeps_R" and l["status"] == "cancelled"):
                        tot += l["a"] * o["F"][s]
        return tot

    def _cost(self, d, which):
        tot = Fr(0)
        for ag in self.agents.values():
            for s in SUBS:
                conf = ag["E"][s] is not None
                if (which == "E") != conf:
                    continue
                c = ag["E"][s] if conf else ag["F"][s]
                for role, w in ag["w"][s].items():
                    if ag["role_dept"][role] == d:
                        tot += w * c
        return tot

    def E(self, d):
        return self._benefit(d, "E") - self._cost(d, "E")

    def R(self, d):
        return self._benefit(d, "R") - self._cost(d, "R")

    def U(self, d):
        if any(l["dept"] == d and l["basis"] != self.basis for l in self.lines.values()):
            return None
        return self.T[d] - (self.E(d) + self.R(d))

    def ent(self):
        E = sum(self.E(d) for d in self.T)
        R = sum(self.R(d) for d in self.T)
        return E, R, E + R

    def state(self):
        return repr((sorted((k, sorted(v.items())) for k, v in self.lines.items()),
                     sorted((k, v["cls"], sorted(v["F"].items()), sorted(v["E"].items())) for k, v in self.outcomes.items()),
                     sorted((k, sorted(v["F"].items()), sorted(v["E"].items()),
                             sorted((s, sorted(w.items())) for s, w in v["w"].items())) for k, v in self.agents.items()),
                     sorted(self.T.items()),
                     sorted((d, self._benefit(d, "E"), self._benefit(d, "R"), self.E(d), self.R(d)) for d in self.T)))

    # ---------- the eight rules (Table I) ----------
    def add(self, lid, ini, dept, key, a=1, subs=SUBS, cls=None, F=None, basis=None, driver=None, status="accepted",
            link=None):
        a = q(a)
        if a < 0:
            raise Rejected("negative key")
        if key not in self.outcomes:
            self.outcomes[key] = {"cls": cls, "F": {s: q((F or {}).get(s, 0)) for s in SUBS},
                                  "E": {s: None for s in SUBS}}
        o = self.outcomes[key]
        if "add_closed" not in self.legacy:
            subs = tuple(s for s in subs if o["E"][s] is None)     # open sub-periods only
            if not subs:
                raise Rejected("no open sub-period")
        for s in subs:
            tot = a + sum(l["a"] for l in self.lines.values() if l["key"] == key and s in l["subs"])
            if tot > 1 and self.fault != "keys_above_one":
                raise Rejected("keys above 1")
        self.lines[lid] = {"ini": ini, "dept": dept, "key": key, "a": a, "subs": tuple(subs), "orig": tuple(subs),
                           "status": status, "basis": basis or self.basis, "driver": driver, "link": link}

    def cancel(self, ini):
        hit = [l for l in self.lines.values() if l["ini"] == ini and l["status"] in OPEN_STATUS]
        if not hit:
            raise Skipped("no open line")
        for l in hit:
            l["status"] = "cancelled"

    def transfer(self, lid, to_dept, at="H2"):
        l = self.lines[lid]
        o = self.outcomes[l["key"]]
        i = SUBS.index(at)
        if "transfer_closed" in self.legacy:
            after = tuple(s for s in l["subs"] if SUBS.index(s) >= i)
        else:
            after = tuple(s for s in l["subs"] if SUBS.index(s) >= i and o["E"][s] is None)
        before = tuple(s for s in l["subs"] if s not in after)
        if not after:
            raise Rejected("nothing open to transfer")
        new = dict(l, dept=to_dept, subs=after)
        if self.fault != "transfer_copies":
            l["subs"] = before
            if not before:
                l["status"] = "transferred"
        self.lines[lid + "@" + to_dept] = new

    def rescope(self, key, s, new_F):
        if key not in self.outcomes:
            raise Skipped("no such outcome")
        o = self.outcomes[key]
        if o["E"][s] is not None:
            raise Rejected("sub-period already confirmed")
        o["F"][s] = q(new_F)

    def rescope_cost(self, agent, s, new_F):
        ag = self.agents[agent]
        if ag["E"][s] is not None:
            raise Rejected("cost sub-period already confirmed")
        ag["F"][s] = q(new_F)

    def confirm(self, key, s, value, correction=False):
        if key not in self.outcomes:
            raise Skipped("no such outcome")
        o = self.outcomes[key]
        if o["E"][s] is not None and not correction:
            if self.fault == "double_confirm":
                o["E"][s] += q(value)
                return
            raise Rejected("sub-period already confirmed")
        o["E"][s] = q(value)

    def confirm_cost(self, agent, s, value, keys=None):
        if agent is None or agent not in self.agents:
            raise Skipped("no agent")
        ag = self.agents[agent]
        if ag["E"][s] is not None:
            raise Rejected("cost sub-period already confirmed")
        new_w = {r: q(w) for r, w in keys.items()} if keys else ag["w"][s]
        if self.fault != "cost_line_omitted" and sum(new_w.values()) != 1:
            raise Rejected("cost keys must sum to 1")
        ag["E"][s] = q(value)
        ag["w"][s] = new_w

    def class_change(self, nc_key, cr_key, s, amount):
        amount = q(amount)
        nc = self.outcomes[nc_key]
        if nc["E"][s] is None or nc["E"][s] < amount:
            raise Rejected("no confirmed non-cash value to supersede")
        self.confirm(cr_key, s, amount)
        nc["E"][s] -= amount

    def revise_targets(self, new):
        new = {d: q(v) for d, v in new.items()}
        T = dict(self.T, **new)
        if sum(T.values()) != self.T_ent:
            raise Rejected("departmental targets must sum to the enterprise target")
        if any(v <= 0 for v in T.values()):
            raise Rejected("departmental targets must be positive")
        self.T = T

    def add_agent(self, agent, role_dept, F, keys):
        self.agents[agent] = {"F": {s: q(F[s]) for s in SUBS}, "E": {s: None for s in SUBS},
                              "w": {s: {r: q(w) for r, w in keys.items()} for s in SUBS},
                              "role_dept": role_dept}
        if self.fault == "cost_line_omitted":
            first = next(iter(keys))
            for s in SUBS:
                self.agents[agent]["w"][s].pop(first)


# ======================= Part B: the illustrative case =======================
HOURS, INV, CONTR = "planner hours, planning team", "supplier overpayments recovered", "contractor spending, planning team"


def build_case(fault=None, cancel_I4=True):
    r = Register({"P": 6.0, "Q": 4.0}, fault=fault)
    r.add_agent("I2", {"r1": "P", "r2": "Q"}, F={"H1": 0.2, "H2": 0.2}, keys={"r1": 0.5, "r2": 0.5})
    r.add("I1", "I1", "P", "repair spend, line 2", cls="AV", F={"H1": 1.2, "H2": 1.5})
    r.add("I2r2", "I2", "Q", INV, cls="CR", F={"H1": 0.4, "H2": 0.5}, driver="second supplier group from H2")
    r.add("I2r1h", "I2", "P", HOURS, a=0.6, cls="NC", F={"H1": 0.5, "H2": 0.5})
    r.add("I2r2h", "I2", "Q", HOURS, a=0.4)
    r.add("I3", "I3", "Q", "compressed-air energy cost", cls="AV", F={"H1": 0.8, "H2": 1.0})
    r.add("I4", "I4", "Q", "spare-parts write-offs", cls="AV", F={"H1": 0, "H2": 1.5})
    for key, v in [("repair spend, line 2", 1.2), (INV, 0.4), (HOURS, 0.5),
                   ("compressed-air energy cost", 0.8), ("spare-parts write-offs", 0)]:
        r.confirm(key, "H1", v)
    r.confirm_cost("I2", "H1", 0.2)
    r.transfer("I3", "P", at="H2")
    if cancel_I4:
        r.cancel("I4")              # at mid-year
    return r


def naive(r, eligible=False, cost=False, status=False, once=False):
    """Naive register: each department sums confirmed + remaining forecast of every line it lists, ignoring keys;
    a listed initiative carries its whole record (orig sub-periods) unless once=True."""
    total = Fr(0)
    for d in r.T:
        for l in r.lines.values():
            if l["dept"] != d:
                continue
            o = r.outcomes[l["key"]]
            if eligible and o["cls"] not in ELIGIBLE:
                continue
            subs = l["subs"] if once else tuple(dict.fromkeys(l["orig"] + l["subs"]))
            if not once and l["ini"] in {x["ini"] for x in r.lines.values() if x is not l}:
                # the whole record of the initiative: all sub-periods of its outcome
                subs = SUBS if any(x["ini"] == l["ini"] and x["key"] == l["key"] and x is not l
                                   for x in r.lines.values()) else subs
            for s in subs:
                if o["E"][s] is not None:
                    total += o["E"][s]
                elif not status or l["status"] in OPEN_STATUS:
                    total += o["F"][s]
        if cost:
            total -= r._cost(d, "E") + r._cost(d, "R")
    return total


def trace(eligible=None, stop_after=None):
    r = build_case()
    if eligible:
        r.eligible = set(eligible)
    rows = []
    def snap(step, event):
        E, R, C = r.ent()
        rows.append((step, event, E, R, C, C / r.T_ent))
    snap(0, "Mid-year state")
    r.rescope_cost("I2", "H2", 0.3)
    snap(1, "Price rise: cost forecast 0.2 -> 0.3 (Rescope)")
    r.add("CSp", "I5", "P", CONTR, a=0.6, subs=("H2",), cls="CR", F={"H2": 0.3}, link=HOURS)
    r.add("CSq", "I5", "Q", CONTR, a=0.4, subs=("H2",), link=HOURS)
    snap(2, "Planned contractor saving 0.3, keys 0.6/0.4 (Add, Shared)")
    if stop_after == 2:
        return r, rows
    for key, v in [("repair spend, line 2", 1.5), ("compressed-air energy cost", 1.0), (INV, 0.4), (HOURS, 0.5)]:
        r.confirm(key, "H2", v)
    snap(3, "Second-half benefits; invoice role 0.4 vs. 0.5 (Confirm)")
    r.confirm_cost("I2", "H2", 0.3, keys={"r1": Fr(1, 3), "r2": Fr(2, 3)})
    snap(4, "Running cost 0.3; metered keys 1/3, 2/3 (Confirm)")
    r.class_change(HOURS, CONTR, "H2", 0.3)
    snap(5, "Spending falls by 0.3 (Confirm, Class change)")
    return r, rows


def error_closeout():
    """Close-out without the three controls on the agent's lines: both departments book the second-half hours
    at their rate as cash (no keys, no class), no contractor line, cost kept at its earlier forecast."""
    r = build_case(fault="keys_above_one")
    r.add("HcP", "I2", "P", "hours booked as cash, H2", a=1, subs=("H2",), cls="CR", F={"H2": 0.5})
    r.add("HcQ", "I2", "Q", "hours booked as cash, H2", a=1, subs=("H2",))
    for key, v in [("repair spend, line 2", 1.5), ("compressed-air energy cost", 1.0), (INV, 0.4), (HOURS, 0.5),
                   ("hours booked as cash, H2", 0.5)]:
        r.confirm(key, "H2", v)
    r.confirm_cost("I2", "H2", 0.2)          # earlier forecast kept
    return r


# ======================= Part C: synthetic verification =======================
CHECKS = ["C2 keys <= 1", "C3 E and T change only through confirmation, class change or target revision",
          "C4 departmental targets sum to the enterprise target", "C5 cost keys sum to 1",
          "C6 confirm once", "C7 reported E and R equal a recomputation from the record",
          "C8 transfer keeps key sums and enterprise R"]


def reference_totals(r):
    out = {}
    for d in r.T:
        E = R = Fr(0)
        for l in r.lines.values():
            o = r.outcomes[l["key"]]
            if l["dept"] != d or o["cls"] not in r.eligible:
                continue
            for s in l["subs"]:
                if o["E"][s] is not None:
                    E += l["a"] * o["E"][s]
                elif l["status"] in OPEN_STATUS and not (l.get("link") and r.outcomes[l["link"]]["cls"] in r.eligible):
                    R += l["a"] * o["F"][s]
        out[d] = (E, R)
    return out


def key_sums(r):
    return {(k, s): sum(l["a"] for l in r.lines.values() if l["key"] == k and s in l["subs"])
            for k in r.outcomes for s in SUBS}


def snapshot(r):
    return {"E": {d: r.E(d) for d in r.T}, "T": dict(r.T), "R_ent": sum(r.R(d) for d in r.T),
            "keys": key_sums(r), "conf": {(k, s): v["E"][s] for k, v in r.outcomes.items() for s in SUBS}}


def check(r, before, kind):
    failed = []
    if any(v > 1 for v in key_sums(r).values()):
        failed.append(CHECKS[0])
    if kind not in ("confirm", "confirm_cost", "class_change"):
        if any(r.E(d) != before["E"][d] for d in r.T):
            failed.append(CHECKS[1])
    if kind != "revise" and r.T != before["T"]:
        failed.append(CHECKS[1])
    if sum(r.T.values()) != r.T_ent:
        failed.append(CHECKS[2])
    for ag in r.agents.values():
        for s in SUBS:
            if sum(ag["w"][s].values()) != 1:
                failed.append(CHECKS[3])
    for ks, v in before["conf"].items():
        now = r.outcomes[ks[0]]["E"][ks[1]]
        if v is not None and now != v:
            # a class change may only reduce a confirmed NON-CASH value (the superseded part); nothing else
            # that was confirmed may change
            if not (kind == "class_change" and r.outcomes[ks[0]]["cls"] == "NC" and now < v):
                failed.append(CHECKS[4])
    ref = reference_totals(r)
    for d in r.T:
        if (r._benefit(d, "E"), r._benefit(d, "R")) != ref[d]:
            failed.append(CHECKS[5])
    if kind == "transfer":
        if key_sums(r) != {k: v for k, v in before["keys"].items()} or sum(r.R(d) for d in r.T) != before["R_ent"]:
            failed.append(CHECKS[6])
    return sorted(set(failed))


def random_run(seed, fault=None, legacy=None, n_events=40, record_states=False):
    rnd = random.Random(seed)
    depts = [f"D{i}" for i in range(rnd.randint(2, 4))]
    r = Register({d: rnd.randint(2, 9) for d in depts}, fault=fault, legacy=legacy)
    keys = [f"k{i}" for i in range(rnd.randint(3, 8))]
    cls = {k: rnd.choice(["CR", "AV", "NC", "QL"]) for k in keys}
    ag = None
    if rnd.random() < 0.8:
        roles = {f"r{i}": rnd.choice(depts) for i in range(rnd.randint(2, 3))}
        ws = [Fr(rnd.randint(1, 4)) for _ in roles]
        r.add_agent("A", roles, F={s: rnd.randint(0, 3) / 10 for s in SUBS},
                    keys={k: w / sum(ws) for k, w in zip(roles, ws)})
        ag = "A"
    lid = itertools.count()
    stats = {"applied": 0, "rejected": 0, "skipped": 0}
    failures, states = [], []
    for _ in range(n_events):
        kind = rnd.choice(["add", "add", "add", "cancel", "transfer", "rescope", "confirm", "confirm",
                           "confirm_cost", "class_change", "revise", "add_basis"])
        before = snapshot(r)
        try:
            if kind in ("add", "add_basis"):
                k = rnd.choice(keys)
                r.add(f"L{next(lid)}", f"I{rnd.randint(0, 6)}", rnd.choice(depts), k,
                      a=rnd.choice([1, 0.5, 0.4, 0.6, 0.3, 0.7]), cls=cls[k],
                      F={s: rnd.randint(0, 20) / 10 for s in SUBS},
                      basis=("other" if kind == "add_basis" and rnd.random() < 0.5 else None))
            elif kind == "cancel":
                r.cancel(f"I{rnd.randint(0, 6)}")
            elif kind == "transfer":
                cands = [i for i, l in r.lines.items() if "H2" in l["subs"] and l["status"] in OPEN_STATUS]
                if not cands:
                    raise Skipped("no open line")
                i = rnd.choice(cands)
                r.transfer(i, rnd.choice([d for d in depts if d != r.lines[i]["dept"]]), at="H2")
            elif kind == "rescope":
                r.rescope(rnd.choice(keys), rnd.choice(SUBS), rnd.randint(0, 20) / 10)
            elif kind == "confirm":
                r.confirm(rnd.choice(keys), rnd.choice(SUBS), rnd.randint(1, 20) / 10)
            elif kind == "confirm_cost":
                r.confirm_cost(ag, rnd.choice(SUBS), rnd.randint(0, 3) / 10)
            elif kind == "class_change":
                ncs = [k for k in keys if cls[k] == "NC" and k in r.outcomes]
                crs = [k for k in keys if cls[k] == "CR" and k in r.outcomes]
                if not (ncs and crs):
                    raise Skipped("no eligible pair")
                r.class_change(rnd.choice(ncs), rnd.choice(crs), rnd.choice(SUBS), rnd.randint(1, 5) / 10)
            elif kind == "revise":
                a_, b_ = rnd.sample(depts, 2)
                m = Fr(rnd.randint(1, 3))
                r.revise_targets({a_: r.T[a_] + m, b_: r.T[b_] - m})
        except Rejected:
            stats["rejected"] += 1
            if record_states: states.append(r.state())
            continue
        except Skipped:
            stats["skipped"] += 1
            if record_states: states.append(r.state())
            continue
        stats["applied"] += 1
        if record_states: states.append(r.state())
        bad = check(r, before, kind)
        if bad:
            failures.append(bad)
            break
    return stats, failures, states


FAULTS = [
    ("transfer_copies", "Transfer also leaves the line with the sender"),
    ("cancel_keeps_R", "Cancellation keeps its forecast"),
    ("keys_above_one", "Shared outcome accepts keys above 1"),
    ("noncash_to_target", "Non-cash line counted toward a cash target"),
    ("cost_line_omitted", "One role's cost line left out"),
    ("double_confirm", "Second confirmation adds its value again"),
]


def two_keys_case():
    r = Register({"D0": 5, "D1": 5})
    r.add("x", "Ia", "D0", "hours, team A", cls="CR", F={"H1": 1, "H2": 1})
    before = snapshot(r)
    r.add("y", "Ib", "D1", "team A hours", cls="CR", F={"H1": 1, "H2": 1})
    return check(r, before, "add")


# ======================= Part D: three deterministic cases =======================
def case_mixed_target():
    """A target that counts cash AND non-cash classes. The planned contractor saving (0.3, linked to the hours key)
    is part of the hours' value, so the enterprise counts the hours once: 0.5 for the second half, not 0.8."""
    mixed = {"CR", "AV", "NC"}
    r2, _ = trace(eligible=mixed, stop_after=2)
    E2, R2, C2 = r2.ent()
    for l in r2.lines.values():
        l["link"] = None
    _, _, C2_nolink = r2.ent()
    r5, _ = trace(eligible=mixed)
    E5, R5, C5 = r5.ent()
    h2_hours = r5.outcomes[HOURS]["E"]["H2"] + r5.outcomes[CONTR]["E"]["H2"]
    return {"coverage_step2_linked": C2, "coverage_step2_unlinked": C2_nolink, "double_count_avoided": C2_nolink - C2,
            "coverage_step5": C5, "H2_hours_value_after_class_change": h2_hours}


def case_boundary():
    """Invariant 1: a line on another monetary basis makes U of its department not computable."""
    r = build_case()
    before = {d: r.U(d) for d in r.T}
    r.add("X", "I9", "P", "spare-parts freight", cls="AV", F={"H2": 0.2}, basis="USD", subs=("H2",))
    after = {d: r.U(d) for d in r.T}
    return before, after


def case_target_revision():
    """A dated target revision moves 1.0 from P to Q; E and R stay; sums that miss the enterprise target, or
    non-positive targets, are rejected."""
    r = build_case()
    E0 = {d: r.E(d) for d in r.T}; R0 = {d: r.R(d) for d in r.T}; U0 = {d: r.U(d) for d in r.T}
    r.revise_targets({"P": 5.0, "Q": 5.0})
    E1 = {d: r.E(d) for d in r.T}; R1 = {d: r.R(d) for d in r.T}; U1 = {d: r.U(d) for d in r.T}
    rejected = []
    for bad in ({"P": 7.0}, {"P": 10.0, "Q": 0.0}):
        try:
            r.revise_targets(bad)
        except Rejected as e:
            rejected.append(str(e))
    return E0 == E1 and R0 == R1, U0, U1, r.T_ent, rejected


# ======================= Part E: regression cases for the two defects found =======================
# Each case is the smallest sequence that shows one defect of a first implementation. The expected values are set
# by hand in test_regressions.py; the first version (legacy flag) must fail the checks, the current rule must pass.
def regression_transfer(legacy=None):
    """First Transfer defect. The second half (H2) of a line in Q is confirmed early at 0.9; the line then moves
    from Q to P at H1. Expected: only the open H1 moves (forecast 1.0 to P); the confirmed H2 stays with Q.
    The first version moved H2 as well, so P gained a confirmed effect without a confirmation."""
    r = Register({"P": 6, "Q": 4}, legacy=legacy)
    r.add("L1", "I1", "Q", "repair spend avoided", cls="AV", F={"H1": 1.0, "H2": 1.0})
    r.confirm("repair spend avoided", "H2", 0.9)
    before = snapshot(r)
    r.transfer("L1", "P", at="H1")
    return {"E": {d: r.E(d) for d in r.T}, "R": {d: r.R(d) for d in r.T}, "failed": check(r, before, "transfer")}


def regression_add(legacy=None):
    """First Add defect. P claims an outcome with key 0.6, and its first half (H1) is confirmed at 1.0. Q then adds
    a claim on the same outcome with key 0.4. Expected: Q's line covers the open H2 only (forecast 0.4 x 1.0); the
    confirmed H1 stays 0.6 for P and 0 for Q. The first version gave Q 0.4 of the confirmed H1."""
    r = Register({"P": 6, "Q": 4}, legacy=legacy)
    r.add("L1", "I1", "P", "supplier overpayments recovered", a=0.6, cls="CR", F={"H1": 1.0, "H2": 1.0})
    r.confirm("supplier overpayments recovered", "H1", 1.0)
    before = snapshot(r)
    r.add("L2", "I2", "Q", "supplier overpayments recovered", a=0.4)
    return {"E": {d: r.E(d) for d in r.T}, "R": {d: r.R(d) for d in r.T}, "failed": check(r, before, "add")}


if __name__ == "__main__":
    f = lambda x: f"{float(x):.2f}".rstrip("0").rstrip(".")
    # ---- Part B
    base = build_case()
    E, R, C = base.ent()
    print("MID-YEAR:", {d: (f(base.E(d)), f(base.R(d)), f(base.U(d))) for d in base.T},
          f"enterprise E={f(E)} R={f(R)} U={f(base.T_ent - C)} coverage={float(C / base.T_ent):.0%} attainment={float(E / base.T_ent):.0%}")
    assert (E, R) == (q(2.2), q(2.8))
    steps = [naive(base), naive(base, eligible=True, cost=True), naive(base, eligible=True, cost=True, status=True),
             naive(base, eligible=True, cost=True, status=True, once=True)]
    print("NAIVE and controls one at a time:", " -> ".join(f(x) for x in steps))
    assert [f(x) for x in steps] == ["10.7", "8.3", "6.8", "5"]
    r, rows = trace()
    print("YEAR-END TRACE (Table III):")
    for step, ev, E, R, C, cov in rows:
        print(f"  {step} | {ev} | E={f(E)} R={f(R)} cov={float(cov):.0%}")
    print("  year-end by department:", {d: (f(r.E(d)), f(r.U(d))) for d in r.T})
    er = error_closeout()
    eE = er.ent()[0]
    print(f"  error-scenario close-out: E={f(eE)} ({float(eE / er.T_ent):.0%}); difference {f(eE - rows[-1][2])}")
    assert rows[-1][2] == q(5.1) and eE == q(5.9)
    # ---- Part D
    m = case_mixed_target()
    print("DETERMINISTIC CASE 1 (target counting cash and non-cash):",
          f"step-2 coverage {f(m['coverage_step2_linked'])} with linked keys vs {f(m['coverage_step2_unlinked'])} without;",
          f"double count avoided {f(m['double_count_avoided'])}; second-half hours value after class change {f(m['H2_hours_value_after_class_change'])}")
    assert m["double_count_avoided"] == q(0.3) and m["H2_hours_value_after_class_change"] == q(0.5)
    b, a = case_boundary()
    print("DETERMINISTIC CASE 2 (line on another basis):", {d: f(v) if v is not None else "not computed" for d, v in a.items()})
    assert a["P"] is None and a["Q"] == b["Q"]
    same, U0, U1, Tent, rej = case_target_revision()
    print("DETERMINISTIC CASE 3 (target revision P 6->5, Q 4->5): E and R unchanged:", same,
          "| U before", {d: f(v) for d, v in U0.items()}, "after", {d: f(v) for d, v in U1.items()},
          "| enterprise T", f(Tent), "| rejected:", rej)
    assert same and Tent == 10 and len(rej) == 2
    # ---- Part E
    fd = lambda d: {k: f(v) for k, v in d.items()}
    for name, fn in (("Transfer", regression_transfer), ("Add", regression_add)):
        cur, old = fn(), fn(legacy={"transfer_closed" if name == "Transfer" else "add_closed"})
        print(f"REGRESSION CASE {name}: current E={fd(cur['E'])} R={fd(cur['R'])} failed={cur['failed']} | "
              f"first version E={fd(old['E'])} R={fd(old['R'])} failed={old['failed']}")
        assert not cur["failed"] and old["failed"]
    # ---- Part C, first versions (to document the failures found)
    for leg in ("transfer_closed", "add_closed"):
        fails = sum(1 for seed in range(2000) if random_run(seed, legacy={leg})[1])
        print(f"FIRST VERSION '{leg}': failing runs {fails}/2000")
    # ---- Part C, current rules
    N = 2000
    tot = {"applied": 0, "rejected": 0, "skipped": 0}
    for seed in range(N):
        st, fl, _ = random_run(seed)
        for k in tot: tot[k] += st[k]
        assert not fl, (seed, fl)
    print(f"SYNTHETIC VERIFICATION: {N} runs x 40 proposed events = {N*40}; applied {tot['applied']}, "
          f"rejected {tot['rejected']}, skipped {tot['skipped']}; no check failed")
    print("SEEDED FAULTS (acted = state differs from the clean run with the same seed):")
    for name, label in FAULTS:
        acted = caught = 0
        by = set()
        for seed in range(N):
            _, fl, st_f = random_run(seed, fault=name, record_states=True)
            _, _, st_c = random_run(seed, record_states=True)
            if fl:
                caught += 1; acted += 1; by.update(fl[0])
            elif st_f != st_c:
                acted += 1
        print(f"  {label}: acted in {acted}, caught in {caught}, passed {acted - caught}; by {sorted(by)}")
    print("  One outcome entered under two different keys:", two_keys_case() or "NOT caught (matching is an input)")
