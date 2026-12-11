# Benefit-claim reconciliation: specification, verification and register template

Companion material for the paper *Target, Forecast, Confirmed: Reconciling Benefit Claims in Enterprise Digital Portfolios, Including AI Initiatives* (V. Gaylun), submitted to the 26th International Symposium INFOTEH-JAHORINA 2027.

The method keeps three numbers apart for every benefit claim in a digital portfolio:
- the **allocated target**;
- the **remaining forecast**;
- the **confirmed effect**.

It does so while initiatives are added, cancelled, transferred between departments or rescoped, and while one AI agent serves several roles. It has three invariants and eight update rules. Everything in this repository is synthetic or hypothetical. No company data is included.

## Contents

| Path | What it is |
|---|---|
| `reconcile_engine.py` | Executable specification of the eight update rules. It runs the illustrative case (mid-year state, naive register, year-end trace), three deterministic cases, two regression cases, and the synthetic verification with seeded faults. Standard library only. |
| `test_regressions.py` | Regression tests for the two defects found in the first implementations of Transfer and Add. Expected values are set by hand; each test also runs the first version and requires the checks to catch it. |
| `results/reconcile_engine_output.txt` | Output of the run reported in the paper (fixed seeds). |
| `template/` | Blank register: `targets.csv`, `claim_lines.csv` and `cost_lines.csv`, plus the same as one Excel workbook with a "How to use" sheet. |
| `example/` | The paper's hypothetical case at mid-year, filled into the template. |
| `check_register.py` | A starter checker for registers kept in the template. It reports E, R, the uncovered target U, coverage and confirmed attainment per department. It flags: keys above 1; claims on one outcome with different values; cost keys not summing to 1; lines on another monetary basis (U and enterprise totals are then not reported); invalid links to non-cash outcomes; and confirmed linked reductions that need a manual overlap check. |

## Quick start

```
python check_register.py example            # prints E 2.2, R 2.8, U 5.0, coverage 50%, attainment 22% for the hypothetical case
python test_regressions.py                  # the two regression cases, in a second or two
python reconcile_engine.py                  # full run, about 20 minutes; Parts B, D and E take a few seconds
```

Python 3.8 or later. No third-party packages.

## Using the template

1. **Targets** (`targets.csv`). Enter one row per department, with:
   - the target value;
   - the classes that count toward it (for example `CR;AV`);
   - the period and the monetary basis;
   - a target link.

   Revise a target only by a dated row with a reason.
2. **Claim lines** (`claim_lines.csv`). Enter one row per claim and sub-period.
   - Name the outcome and the affected population the same way in every line that claims the same effect.
   - The outcome values are enterprise (gross) values. Each claim takes the share given by its allocation key.
   - A confirmed value needs a date, a confirming role and an evidence locator.
   - Effect classes:
     - `CR`: cash-releasing;
     - `AV`: avoided spend;
     - `NC`: non-cash monetisable, for example released hours valued at a rate;
     - `QL`: qualitative.
   - A planned cash reduction that comes from released hours is a `CR` line. Put the hours outcome in `linked_noncash_outcome`; the checker validates the link. When the reduction is confirmed, lower the confirmed non-cash value by the same amount (the checker reminds you).
3. **Cost lines** (`cost_lines.csv`). Enter one row per AI agent role and sub-period, with the cost forecast or the confirmed cost.
   - The cost keys of one agent in one sub-period must sum to exactly 1, for example by metered consumption.
4. Run `python check_register.py <folder>`.

## What the verification shows, and what it does not

The script checks that the rules keep the record internally consistent on random event sequences. It also checks that six kinds of seeded fault are caught in every run in which they are active. `results/reconcile_engine_output.txt` gives, for each fault, the number of runs in which it acted and was caught (987 to 1,983 of 2,000) and the checks that caught it.

How the checks work:
- **State checks** (keys at most 1, cost keys summing to 1, a single confirmation per sub-period, E and T changing only through confirmation, class change or target revision, conservation under transfer) compare the record before and after each event. They do not call the update rules.
- **The totals check** recomputes each department's eligible E and R with separate code. It reads the same record that the rules write, so a rule that wrote wrong but internally consistent values would pass it. The regression cases (Part E, `test_regressions.py`) and the deterministic cases (Part D) compare against values set by hand.

It cannot detect one outcome entered under two different names: matching outcomes is an input to the method. The results say nothing about how often such errors occur in practice.

**Not checked by `check_register.py` (validate by hand):** each line's period against its target's period, target links, the history of target revisions, and whether two outcome names describe the same effect.

## License

MIT (see `LICENSE`).
