2026-12-12 17:13 stage 0: speed check: tool wait: calls 3, median 2.6 s, p90 3.0 s
2026-12-12 17:13 path: A, doc = docs/v2-design.md; build doc = requirements.md (copy + section 10 owner facts from HANDOFF and the T1 result, + Open unknowns from the T1 comment)
2026-12-12 17:13 overrides: run in worktree .claude/worktrees/v2-flow (live hooks run tracker.py from the main clone); branch flow/v2-profiles cut from v2 @ 4d601b2, not main; PRs into v2; gate on Windows + WSL (WSL by cloning the pushed branch). Lead runs in the pre-compaction session (owner: "continue"), orchestration only.
