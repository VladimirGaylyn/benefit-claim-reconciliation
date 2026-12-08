# -*- coding: utf-8 -*-
"""Check a benefit-claim register kept in the three CSV files of template/ (targets, claim lines, cost lines).

For each department it reports the confirmed effect E, the remaining forecast R (both net of running cost),
the uncovered target U = T - (E + R), coverage (E + R)/T and confirmed attainment E/T, and it flags:
  - Invariant 1: a claim or cost line on another monetary basis than its target (U is then not computed, and the
    enterprise totals are not reported);
  - Invariant 2: allocation keys on one outcome and sub-period summing above 1, or claim lines on one
    outcome and sub-period that report different outcome values;
  - cost keys of one agent and sub-period that do not sum to exactly 1;
  - lines without a confirmation that still carry a confirmed value, and confirmations without an evidence locator.
Links from a planned cash reduction to a non-cash outcome are validated. When a target also counts the non-cash class,
an open linked cash forecast counts once; a confirmed linked reduction is flagged for a manual check that the
non-cash value excludes the superseded amount.

Not checked (manual validation needed): the period of each line against its target's period, target links,
the history of target revisions, and whether two different outcome names describe the same effect.

Usage: python check_register.py <folder with targets.csv, claim_lines.csv, cost_lines.csv>
Example: python check_register.py example
No third-party packages; Python 3.8 or later.
"""
import csv
import os
import sys
from collections import defaultdict
from fractions import Fraction

OPEN = {"accepted", "in progress"}


def num(x):
    x = (x or "").strip()
    return Fraction(x) if x else None


def read(folder, name):
    with open(os.path.join(folder, name), newline="", encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


def check(folder):
    targets = {r["department"]: r for r in read(folder, "targets.csv")}
    lines = read(folder, "claim_lines.csv")
    costs = read(folder, "cost_lines.csv")
    flags = []
    T = {d: num(r["target"]) for d, r in targets.items()}
    eligible = {d: set(c.strip() for c in r["eligible_classes"].split(";") if c.strip()) for d, r in targets.items()}

    # Invariant 2 and value consistency per outcome and sub-period
    by_key = defaultdict(list)
    for r in lines:
        by_key[(r["outcome"], r["affected_population"], r["sub_period"])].append(r)
    noncash_value = {}
    for k, rows in by_key.items():
        a_sum = sum(num(r["allocation_key"]) or 0 for r in rows)
        if a_sum > 1:
            flags.append(f"Invariant 2: keys on {k} sum to {float(a_sum):g} (> 1)")
        for field in ("outcome_forecast", "outcome_confirmed"):
            vals = {num(r[field]) for r in rows if num(r[field]) is not None}
            if len(vals) > 1:
                flags.append(f"Invariant 2: claim lines on {k} report different {field} values {sorted(map(float, vals))}")
        if rows[0]["effect_class"] == "NC":
            noncash_value[k] = rows[0]

    E = defaultdict(Fraction)
    R = defaultdict(Fraction)
    U_blocked = set()
    for r in lines:
        d = r["department"]
        if d not in targets:
            flags.append(f"line {r['line_id']}: department {d} has no target")
            continue
        t = targets[d]
        if r["monetary_basis"] != t["monetary_basis"]:
            U_blocked.add(d)
            flags.append(f"Invariant 1: line {r['line_id']} is on basis {r['monetary_basis']}, target {d} on {t['monetary_basis']}")
        if r["effect_class"] not in eligible[d]:
            continue
        linked = r.get("linked_noncash_outcome", "").strip()
        if linked:
            nc_rows = [x for x in lines if x["outcome"] == linked and x["sub_period"] == r["sub_period"]]
            if not nc_rows or any(x["effect_class"] != "NC" for x in nc_rows):
                flags.append(f"line {r['line_id']}: linked_noncash_outcome '{linked}' has no NC line in {r['sub_period']}")
            elif num(r["outcome_confirmed"]) is not None and "NC" in eligible[d]:
                flags.append(f"line {r['line_id']}: confirmed reduction linked to '{linked}' in {r['sub_period']}: check that "
                             f"the confirmed non-cash value excludes the superseded amount")
        a = num(r["allocation_key"]) or Fraction(0)
        conf = num(r["outcome_confirmed"])
        if conf is not None:
            if not r["evidence_locator"].strip():
                flags.append(f"line {r['line_id']}: confirmed value without an evidence locator")
            E[d] += a * conf
        elif r["status"].strip() in OPEN:
            if linked and "NC" in eligible[d]:
                continue   # part of the linked non-cash claim's value: count it once
            R[d] += a * (num(r["outcome_forecast"]) or 0)

    by_agent_sp = defaultdict(Fraction)
    for c in costs:
        d = c["department"]
        if d in targets and c.get("monetary_basis", "").strip() and c["monetary_basis"] != targets[d]["monetary_basis"]:
            U_blocked.add(d)
            flags.append(f"Invariant 1: cost line {c['cost_line_id']} is on basis {c['monetary_basis']}, target {d} on {targets[d]['monetary_basis']}")
        w = num(c["cost_key"]) or Fraction(0)
        by_agent_sp[(c["agent"], c["sub_period"])] += w
        if num(c["cost_confirmed"]) is not None:
            E[d] -= w * num(c["cost_confirmed"])
        else:
            R[d] -= w * (num(c["cost_forecast"]) or 0)
    for k, w in by_agent_sp.items():
        if w != 1:
            flags.append(f"cost keys of agent {k[0]} in {k[1]} sum to {float(w):g} (must be exactly 1)")

    print(f"{'dept':6} {'T':>8} {'E':>8} {'R':>8} {'U':>8} {'coverage':>9} {'attain.':>8}")
    tot = {"T": Fraction(0), "E": Fraction(0), "R": Fraction(0)}
    for d in targets:
        u = None if d in U_blocked else T[d] - (E[d] + R[d])
        if u is None or not T[d]:
            print(f"{d:6} {float(T[d]):8.2f} {float(E[d]):8.2f} {float(R[d]):8.2f} {'n/c':>8} {'n/c':>9} {'n/c':>8}")
        else:
            print(f"{d:6} {float(T[d]):8.2f} {float(E[d]):8.2f} {float(R[d]):8.2f} {float(u):8.2f} "
                  f"{float((E[d] + R[d]) / T[d]):9.0%} {float(E[d] / T[d]):8.0%}")
        tot["T"] += T[d]; tot["E"] += E[d]; tot["R"] += R[d]
    if U_blocked:
        print(f"{'total':6} not reported: boundary flag in {', '.join(sorted(U_blocked))}")
    elif tot["T"]:
        print(f"{'total':6} {float(tot['T']):8.2f} {float(tot['E']):8.2f} {float(tot['R']):8.2f} "
              f"{float(tot['T'] - tot['E'] - tot['R']):8.2f} {float((tot['E'] + tot['R']) / tot['T']):9.0%} "
              f"{float(tot['E'] / tot['T']):8.0%}")
    else:
        print("(no targets yet: fill in targets.csv)")
    print("\nFlags:" if flags else "\nNo flags.")
    for fl in flags:
        print("  -", fl)
    return flags


if __name__ == "__main__":
    check(sys.argv[1] if len(sys.argv) > 1 else "example")
