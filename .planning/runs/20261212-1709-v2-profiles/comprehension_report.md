# Goldfish (egm:egm-comprehension) report, 2026-12-12, target requirements.md

No blockers. 7 major, 6 nits.

1. Major: decision 2 says baseline v1.8.0; section 10 says v1.10.0 + #45 (8a54348). Edit decision 2 or point forward.
2. Major: tokens inconsistent (per-hub in decision 9 / step 2, per-machine in step 3, open question 2 still open); `hubs` config has no token field.
3. Major: how a machine becomes a hub is undefined (setting, bind interface, port; 47321 not said to be today's port).
4. Major: "greyed" means two things (silent machine > 10 min vs every remote row on the hub page).
5. Major: "phone view" and its "hash gate" used but not defined (row fields, what is hashed).
6. Major: `exclude_areas` / "area" undefined (matching rule).
7. Major: config file location for `profiles` / `hubs` / `exclude_areas` not named; which `~/.claude` holds the machine file and hub state when profiles are in use.
8. Nit: "source" not defined; relation to Where / WIN-WSL tag.
9. Nit: notifier, install, hook + session commands, "asks you" badge, backup repo, /release-ready, "the flow run" unexplained.
10. Nit: "the v2 issue" vs issue #39; HANDOFF.md / LEARN.md paths; README Develop rules not linked.
11. Nit: section 4 "plus heartbeats" storage vs latest-only snapshot.
12. Nit: section 5 says T1 on the office laptop; result ran on the current laptop; section 5 not marked superseded.
13. Nit: whether the hub's own rows appear in `/all` and with action buttons.

Reviewer's summary: findings 2, 3 and 7 leave the push/hub config contract unclear enough that build steps 2-4 cannot be implemented from this document alone.
