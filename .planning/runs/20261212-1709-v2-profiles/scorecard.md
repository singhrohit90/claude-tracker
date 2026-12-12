# Scorecard: 20261212-1709-v2-profiles

Written by `scripts/scorecard.js`; rerun it to refresh. Goals: `references/scorecard.md`.

| goal | target | value | result | evidence |
|---|---|---|---|---|
| G1 | plan one phase in 45 min or less (stage 3 to brief) | 128 min | miss | 2026-12-12 17:17 -> now (--at-brief) |
| G2 | checker passes in round 1 | not logged | not measured | no `checker: <n> of 3` line in run.md |
| G3 | at most 8 plans in at most 4 waves | 4 plans, 2 waves | pass | PLAN.md files and their `wave` values |
| G4 | a stalled planner is noticed within 10 min | watch armed; largest gap 38 min; 1 stall line(s) | miss | run.md `planning watch` line; git log of the phase dir |
| G5 | tool calls fast (median under 5 s) | worst median 2.6 s | pass | 1 speed check line(s) |

Planning: 2 pass, 2 miss (G1, G4), 1 not measured (G2).
