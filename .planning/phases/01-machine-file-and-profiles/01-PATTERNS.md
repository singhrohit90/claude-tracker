# Phase 1: Machine file and profiles - Pattern Map

**Mapped:** 2026-12-12
**Files analyzed:** 10 (5 modified, 4 new tests, docs)
**Analogs found:** 10 / 10 (all in-repo; this is a brownfield change to three files)

Line numbers: worktree at `b948058`. All analogs are git-tracked source (`tracker.py`, `tracker_web.py`,
`tracker_page.html`, `tests/*`). Research (01-RESEARCH.md "Code Map" and "Frozen strings") holds the full map; this
file gives the copy-from excerpts per plan.

## File Classification

| New/Modified File | Role | Data Flow | Closest Analog | Match Quality |
|---|---|---|---|---|
| `tracker.py` (plan A: `default_home`, `profiles`, machine helpers, `collect` per source, live path, `cmd_dismiss`, `cmd_machine`) | service/data layer + CLI | file-I/O, batch read | `home()/claude_dir()` :65-78, `read_config` :166-173, `collect` :1713-1776, `cmd_dismiss` :1917-1921 | exact |
| `tracker.py` (plan C: `cmd_install --profile`, `cmd_uninstall`, selftest per profile) | CLI/config | file-I/O | `cmd_install` :441-474, `add_hooks` :402-438, `write_owned` :375-390, `cmd_selftest` :1949-2026 | exact |
| `tracker_web.py` (plan D: snapshot fields, dismiss/comment/row_of by profile, `ensure_machine` in `_serve`) | controller | request-response | `dismiss` :142-151, `snapshot` :61-106, `_serve` :1864-1905 | exact |
| `tracker_page.html` (plan B: Machines/Profiles chips, Machine · profile cell, CSS) | component | event-driven (client render) | `chips()` :646-652, Where filter in `render()` :680-682, Where cell `row(i)` :588-595, `.env` CSS :75 | exact |
| `tests/test_profiles.py` (new) | test | unit | `tests/test_tracker.py` header :1-38 + `TRACKER_HOME` patch | exact |
| `tests/test_install_profiles.py` (new) | test | unit | `tests/test_tracker.py` install class setUp :920-933 | exact |
| `tests/test_web_profiles.py` (new) | test | integration (subprocess server) | `tests/test_web.py` server fixture :40-60 | exact |
| `tests/test_page_profiles.py` (new) | test | static file check | `tests/test_web.py` page-literal asserts :437-518 | role-match |
| `README.md`, `CHANGELOG.md` (plan E) | docs | - | existing README "Uninstall"/"Release" sections, CHANGELOG "Unreleased" | role-match |

## Pattern Assignments

### `tracker.py` plan A (data layer)

**Folder resolver to copy (do not edit; add `default_home()` beside it)** (:65-78):
```python
def home():
    return os.environ.get("TRACKER_HOME") or claude_dir()
def path(name):
    return os.path.join(home(), name)
def claude_dir():
    return os.environ.get("CLAUDE_CONFIG_DIR") or os.path.join(os.path.expanduser("~"), ".claude")
```
New `default_home()` = `os.environ.get("TRACKER_HOME") or os.path.join(os.path.expanduser("~"), ".claude")`.

**Never-raising config read, copy for `profiles()` / `read_machine()`** (:166-173):
```python
def read_config(file=None):
    try:
        with open(file or path("tracker-config.json"), encoding="utf-8-sig") as f:
            cfg = json.load(f)
        return cfg if isinstance(cfg, dict) else {}
    except (OSError, ValueError):
        return {}
```
`profiles()` calls `read_config(os.path.join(default_home(), "tracker-config.json"))` and returns `(sources, problems)`
(contract in RESEARCH "Data contract").

**Write pattern for intents, retarget to `r["source_dir"]`** (`cmd_dismiss` :1917-1921):
```python
append_json(path("session-intent.jsonl"), {"at": stamp(), "session_id": r["id"], "intent": "done",
                                           "name": r["name"], "cwd": r["cwd"], "by": "dismiss"})
```
-> `append_json(os.path.join(r["source_dir"], "session-intent.jsonl"), {...same dict...})`. Always `append_json`
(:112-145), never `open(..., "a")`.

**collect() per source**: keep the `home` source on today's exact path (:1713-1776: events+intents, WSL appended,
`fold`, `merge_live(s, live_sessions(wsl=cfg))`, costs dict `{"": ..., "wsl": ...}`); other sources repeat the read/
`fold`/`merge_live`/`session_costs(<dir>/session-cost, ids)`. Only add keyword params with defaults
(`live_sessions(..., dirs=None)`); call it once, partition by `e["dir"]`; accumulate `_alias` and assign once.

**Path equality**: `norm()` (:1680-1681) for `home` detection and duplicate-dir rejection.

**Machine file create-once**: `os.open(p, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)`; `FileExistsError` -> do nothing.
Edits (`cmd_machine --label/--timezone`): write `<file>.tmp` then `os.replace`. Imports `uuid`, `platform` at top;
`winreg`/`zoneinfo` inside the function, guarded by `ImportError`/`OSError`.

**main() dispatch**: add `"machine"` (and plan C `"uninstall"`) to the dispatch in `main()` :2331-2391 the same way
`install`/`selftest` are dispatched there.

### `tracker.py` plan C (install / uninstall / selftest)

**Analog:** `cmd_install` :441-474. Per-folder body to loop (reuse unchanged helpers):
```python
add_hooks(os.path.join(cd, "settings.json"), f"{q(py)} -I -S {repo}/tracker.py hook")
os.makedirs(os.path.join(cd, "session-cost"), exist_ok=True)
install_commands(cd, f"python {repo}/tracker.py", os.path.join(cd, "tracker", "session-rules.md"), RESUME_WIN, COMMANDS)
```
Today `if args: ... return 2` -> accept `[]` or `["--profile", L]`; no profiles -> `cd = claude_dir()` exactly as now.
`cmd_uninstall`: identify ours as `add_hooks` does (command ends with `"tracker.py hook"`, dated `.bak-` first); delete
command files only when they contain `MARK` (:344), as `write_owned` (:375-390) checks ownership.
`cmd_selftest`: reuse `check()` (keeps the overall `ok` in its closure); insert machine/profile lines BEFORE the config
block at :1996 - no later line may contain "settings" (`test_tracker.py:290-294`).

### `tracker_web.py` plan D (controller)

**Analog:** `dismiss` :142-151:
```python
rows, _, _ = t.collect(show_all=True)
r = next((r for r in rows if r["id"] == body.get("id")), None)
...
t.append_json(t.path("session-intent.jsonl"), {...})
```
-> match `r["id"] == body.get("id") and (body.get("profile") is None or r.get("profile") == body["profile"])`; write to
`os.path.join(r["source_dir"], "session-intent.jsonl")`. Apply the same match to `comment` :240-260 and `row_of` :302-314.
`snapshot` :61-106 builds items from explicit keys: add `"machine"`, `"profile"` (never `source_dir`) and top-level
`"machine"`, `"profiles"`. `_serve` :1864-1905: call `t.ensure_machine()` after bind inside try/except + log.

### `tracker_page.html` plan B (component)

**Filter section to copy** (`render()` :680-681):
```js
if(data.wsl||inGroups.some(i=>env(i)==="wsl"))chips($("#envs"),onlyEnv,ENVS.map(e=>[e[0],e[1],inGroups.filter(i=>env(i)===e[0]).length]));
else{onlyEnv.clear();$("#envs").replaceChildren()}
```
For Machines/Profiles decide visibility from `data.profiles`/`data.machine` only (not from rows). Keys must be non-empty
(`chips` :646-652: key `""` is All) -> `"p:"+label`, `"m:"+label`.
Sets declared beside `const only=new Set(), onlyArea=new Set(), onlyEnv=new Set();` (:216); extend `inArea(i)` (:641);
add to `savePageState`/`restoreState` (:184-191) before `open:`.
Sidebar HTML (:139-142): copy the Where section markup `<div class="sec"><h2>…</h2><div class="counts" id="…"></div></div>`;
empty `.counts` hides itself via `#side .sec:has(>.counts:empty){display:none}` (:25).
Where cell (:588-595) built with `el()` (textContent); add `el("span","prof",i.profile||"")` + class `two` only when
multi. New CSS appended after :75, never edit the frozen `@media` rules (:130-134); keep `.env` track 112 px.
Dismiss body (:634) and `rowBody` (:340): add `profile:i.profile`.

### Tests (all new files; do NOT edit `tests/test_tracker.py` / `tests/test_web.py`)

**Header to copy** (`test_tracker.py:1-17`):
```python
HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
import tracker  # noqa: E402
tracker.PHONE_IMAGE = False
```
Event helpers `start/end/intent` (:26-38) - copy into the new file (no import from test_tracker).

**Isolation setUp** (install class, `test_tracker.py:922-929`):
```python
self.tmp = tempfile.TemporaryDirectory()
self.home = os.path.join(self.tmp.name, ".claude"); os.makedirs(self.home)
p = unittest.mock.patch.dict(os.environ, {"TRACKER_HOME": self.home, "CLAUDE_CONFIG_DIR": self.home})
p.start(); self.addCleanup(p.stop); self.addCleanup(self.tmp.cleanup)
```
Install calls: `unittest.mock.patch.object(tracker, "_repo", return_value=repo)` + `patch("sys.stdout")` (:931-933).
Profile dirs in tests: absolute temp paths; the `~` test patches both `USERPROFILE` and `HOME`.

**Server fixture** (`test_web.py:51-60`):
```python
env = dict(os.environ, TRACKER_HOME=d, TRACKER_PORT=str(cls.port))
cls.proc = subprocess.Popen([sys.executable, os.path.join(ROOT, "tracker.py"), "serve", "--no-browser"],
                            env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
```
then poll `/ping`. No `creationflags` (WSL, LEARN 2026-12-10).

**Page static test**: read `tracker_page.html` as text and assert substrings / parse `grid-template-columns`, as
`test_web.py:437-518` does; width formula in RESEARCH "Width budget".

## Shared Patterns

- **Never-raise reads**: `try/except (OSError, ValueError)` returning empty (read_config :166-173). Applies to profiles,
  machine file, page server paths (D-06).
- **Appends**: `append_json()` (:112-145) for every intent write.
- **Ownership on install files**: `MARK` (:344) + `.bak-` via `add_hooks`/`write_owned`.
- **Isolation**: `TRACKER_HOME` patched on every test path; machine file created only by `serve`/`install`/`machine`.
- **Frozen literals**: see RESEARCH "Frozen strings and signatures" table - plans must not change them.

## No Analog Found

| File | Role | Data Flow | Reason |
|---|---|---|---|
| time-zone detection (inside `tracker.py`) | utility | transform | no zone code exists; use RESEARCH "Time zone" (winreg + CLDR table, "UTC" fallback) |
| `cmd_uninstall` hook removal | CLI | file-I/O | inverse of `add_hooks`; no remover exists, reuse its detection rule |

## Metadata

**Analog search scope:** `tracker.py`, `tracker_web.py`, `tracker_page.html`, `tests/`
**Files scanned:** 6
**Pattern extraction date:** 2026-12-12
