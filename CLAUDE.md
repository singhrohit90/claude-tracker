@LEARN.md

LEARN.md is a private file on the owner's computer and is not in this repo. This repo is public: no company, product,
computer or user names and no personal folder paths in any committed file, issue or pull request.

Tests:
- Each change, before a merge: everything in WSL, with `scripts/windows/wsl_test.py <this folder or a worktree>` of the
  owner's claude-config repo (1 to 3 minutes). And on Windows, from the folder of the change,
  `python tests/run_parallel.py <files>` with the files that test what changed plus those with tests that WSL skips
  (Windows only, or they need the git history): test_aborted, test_commands_source, test_connections, test_hub_version,
  test_install_backup_task, test_install_hub, test_install_profiles, test_move_history, test_move_hub, test_page_check,
  test_page_hubs, test_page_profiles, test_profiles, test_saved_index, test_send_counts, test_tracker, test_web,
  test_web_config, test_web_hub (each `.py`). A new test that WSL skips: add its file here.
- Before each release: the full Windows run, `python tests/run_parallel.py`, on the commit to be tagged. No release
  without it.
- A change of the page or of what it shows is also tried in a real browser before the merge.

Release rules: README.md, section "Release" (tag and CHANGELOG.md, no version file).
