"""The saved index of what was read from the transcripts (tracker-index.db, README "The saved index").

One SQLite file in the tracker's shared data folder: for each transcript its size, time, the position read, a hash of
the last bytes before it (never the bytes: no conversation text is saved), its latest custom title, and the artifact
links found. It also keeps what each hub last accepted from this machine (table "sent", tracker_push's send counts:
a key that names neither the address nor the token, a time and one fingerprint per session). It lets a restarted page server read only new bytes, and keeps the links and titles of a conversation that
Claude Code has since deleted, so it is data to keep, not a cache.

Only the page server opens it for writing. The MCP server and the backup open it read-only and never create it. Hooks
and the other commands never open it. Whenever it cannot be used (a newer tracker wrote it, the disk is full, a network
folder, another program holds it), the caller goes on from memory: nothing here raises.

A state is {"size", "mtime", "pos", "tail_len", "tail", "rules", "title", "found"}; "found" holds artifacts
{"url", "title", "version", "at"[, "slug"]} and delete markers {"deleted": slug}, in reading order. A state that came
from the backup's text file has the key BACKUP + session id and no size.

Standard library only; it never imports tracker (which imports this module when it needs it)."""
import json
import os
import sqlite3
import threading
import time
import urllib.request

FILE = "tracker-index.db"
EXPORT = "tracker-links.json"   # the text copy of links and titles in the backup, never the database itself
SCHEMA = 1                      # PRAGMA user_version; a higher number was written by a newer tracker
BACKUP = "backup:"              # key prefix of a state loaded from EXPORT
BUSY_SECONDS = 0.5

_TABLES = (
    "CREATE TABLE IF NOT EXISTS transcript (path TEXT PRIMARY KEY, sid TEXT NOT NULL, size INTEGER, mtime_ns INTEGER,"
    " position INTEGER, tail_len INTEGER, tail_hash BLOB, rules INTEGER, title TEXT)",
    "CREATE TABLE IF NOT EXISTS artifact (path TEXT NOT NULL, ord INTEGER NOT NULL, sid TEXT NOT NULL, url TEXT,"
    " slug TEXT, title TEXT, version TEXT, at TEXT, deleted TEXT, PRIMARY KEY (path, ord))",
)
# What each hub last accepted (tracker_push, send counts). Made when first saved, not by a higher SCHEMA: an older
# tracker goes on using the file and never looks at this table.
_TYPED = "CREATE TABLE IF NOT EXISTS typed (path TEXT PRIMARY KEY, at TEXT, pending TEXT)"
_TITLED = "CREATE TABLE IF NOT EXISTS titled (path TEXT PRIMARY KEY, ai TEXT)"
_SENT = "CREATE TABLE IF NOT EXISTS sent (hub TEXT PRIMARY KEY, at REAL, count INTEGER, sessions TEXT)"


def sid_of(path):
    """The session id a state belongs to: the transcript's file name, or what follows BACKUP."""
    if path.startswith(BACKUP):
        return path[len(BACKUP):]
    name = os.path.basename(path)
    return name[:-6] if name.lower().endswith(".jsonl") else name


def network_path(path):
    """True for a network or WSL share: SQLite's locks do not work reliably there."""
    full = os.path.abspath(path)
    if full.startswith(("\\\\", "//")):
        return True
    if os.name != "nt":
        return False
    try:
        import ctypes
        return ctypes.windll.kernel32.GetDriveTypeW(os.path.splitdrive(full)[0] + "\\") == 4   # DRIVE_REMOTE
    except Exception:
        return False


def _text(v):
    """v as SQLite can store it: a lone surrogate from a transcript's JSON would fail the whole save."""
    return v.encode("utf-8", "replace").decode("utf-8") if isinstance(v, str) else v


def _damaged(e):
    """SQLite raises exactly DatabaseError for "not a database" and "malformed"; busy, disk full and read-only are
    its subclass OperationalError and must never get a healthy file set aside."""
    return type(e) is sqlite3.DatabaseError


class Index:
    """One saved index file. usable: it was opened and can be read (and, when writable, saved to). created: this open
    made a new file. notice: what to tell the user (a damaged file was set aside), else ""."""

    def __init__(self, path, writable=True, log=lambda msg: None):
        self.path, self.writable, self._log = path, writable, log
        self.usable, self.created, self.notice = False, False, ""
        self._states, self._dirty, self._logged = {}, {}, set()
        self._sent = {}   # send counts not saved yet: {hub key: record or None (delete)}
        self._lock = threading.Lock()

    def _say(self, msg):
        if msg not in self._logged:   # once per problem, not on every refresh
            self._logged.add(msg)
            self._log("saved index: " + msg)

    def _connect(self):
        if self.writable:
            return sqlite3.connect(self.path, timeout=BUSY_SECONDS)
        url = urllib.request.pathname2url(os.path.abspath(self.path))
        return sqlite3.connect(f"file:{url}?mode=ro", uri=True, timeout=BUSY_SECONDS)

    def open(self):
        """Read the file: {path: state}, or None when it cannot be used (then nothing is saved to it either).
        Writable: a missing file is created, an older one upgraded in place, a damaged one set aside and made anew; a
        newer one is left untouched."""
        if network_path(self.path):
            self._say("its folder is on a network share, so it is not used")
            return None
        if not self.writable and not os.path.isfile(self.path):
            return None
        try:
            return self._open()
        except sqlite3.DatabaseError as e:
            if not (_damaged(e) and self.writable and self._set_aside()):
                self._say(f"not used: {e}")
                return None
        except (OSError, ValueError, TypeError) as e:
            self._say(f"not used: {e}")
            return None
        try:
            return self._open()
        except (sqlite3.DatabaseError, OSError, ValueError, TypeError) as e:
            self._say(f"not used: {e}")
            return None

    def _open(self):
        new = not os.path.isfile(self.path) or not os.path.getsize(self.path)
        db = self._connect()
        try:
            version = db.execute("PRAGMA user_version").fetchone()[0]
            if version > SCHEMA:
                self._say("it was written by a newer tracker, so it is left as it is")
                return None
            if not new and db.execute("PRAGMA quick_check").fetchone()[0] != "ok":
                raise sqlite3.DatabaseError("database disk image is malformed")
            if version < SCHEMA:
                if not self.writable:
                    return None
                with db:
                    for sql in _TABLES:
                        db.execute(sql)
                    db.execute(f"PRAGMA user_version = {SCHEMA}")
            states = {}
            for path, size, mtime, pos, tail_len, tail, rules, title in db.execute(
                    "SELECT path, size, mtime_ns, position, tail_len, tail_hash, rules, title FROM transcript"):
                states[path] = {"size": size, "mtime": mtime, "pos": pos or 0, "tail_len": tail_len or 0, "tail": tail,
                                "rules": rules, "title": title or "", "found": []}
            for path, url, slug, title, ver, at, deleted in db.execute(
                    "SELECT path, url, slug, title, version, at, deleted FROM artifact ORDER BY path, ord"):
                if path not in states:
                    continue
                if deleted:
                    states[path]["found"].append({"deleted": deleted})
                    continue
                a = {"url": url, "title": title, "version": ver, "at": at or ""}
                if slug:
                    a["slug"] = slug
                states[path]["found"].append(a)
            if db.execute("SELECT 1 FROM sqlite_master WHERE name = 'typed'").fetchone():
                for path, at, pending in db.execute("SELECT path, at, pending FROM typed"):
                    if path in states:
                        states[path].update(typed=at or "", pending=pending or "")
            if db.execute("SELECT 1 FROM sqlite_master WHERE name = 'titled'").fetchone():
                for path, ai in db.execute("SELECT path, ai FROM titled"):
                    if path in states:
                        states[path]["ai"] = ai or ""
        finally:
            db.close()
        self.usable, self.created, self._states = True, new, states
        return dict(states)

    def _set_aside(self):
        """Rename a damaged file (never delete it), so a new one can be made. False when it cannot be renamed, for
        example while another program has it open."""
        aside = f"{self.path}.damaged-{time.strftime('%Y%m%d-%H%M%S')}"
        try:
            os.replace(self.path, aside)
        except OSError as e:
            self._say(f"damaged and cannot be set aside: {e}")
            return False
        try:
            os.replace(self.path + "-journal", aside + "-journal")
        except OSError:
            pass
        self.notice = f"The saved index was damaged: it was set aside as {os.path.basename(aside)} and rebuilt."
        self._log("saved index: " + self.notice)
        return True

    def save(self, path, state):
        """Save one transcript's state: save_many of one."""
        self.save_many({path: state})

    def save_many(self, states):
        """Save {path: state} in one transaction: a crash leaves the last complete save. Busy or full: kept and saved
        with a later one."""
        if not (self.usable and self.writable):
            return
        with self._lock:
            self._states.update(states)
            self._dirty.update(states)
            self._flush()

    def flush(self):
        if self.usable and self.writable:
            with self._lock:
                self._flush()
                self._flush_sent()

    def sent_load(self, key):
        """{"at", "count", "sessions"} a hub last accepted; None when none is saved (or it is not one); False when
        the file cannot be read now (another program holds it)."""
        if not self.usable:
            return None
        with self._lock:
            if key in self._sent:
                return self._sent[key]
        try:
            db = self._connect()
            try:
                row = db.execute("SELECT at, count, sessions FROM sent WHERE hub = ?", (key,)).fetchone()
            finally:
                db.close()
            if row is None:
                return None
            sessions = json.loads(row[2])
            if not (isinstance(row[0], float) and isinstance(row[1], int) and isinstance(sessions, dict)):
                return None
            return {"at": row[0], "count": row[1], "sessions": sessions}
        except sqlite3.OperationalError as e:
            return None if "no such table" in str(e) else False
        except (sqlite3.Error, OSError):
            return False
        except (ValueError, TypeError, RecursionError):
            return None

    def sent_save(self, key, record):
        """Save (None: forget) what a hub accepted. Busy or full: kept in memory and saved with a later one."""
        if not (self.usable and self.writable):
            return
        with self._lock:
            self._sent[key] = record
            self._flush_sent()

    def _flush_sent(self):
        if not self._sent:
            return
        try:
            db = self._connect()
            try:
                with db:
                    db.execute(_SENT)
                    for key, r in self._sent.items():
                        if r is None:
                            db.execute("DELETE FROM sent WHERE hub = ?", (key,))
                        else:
                            db.execute("INSERT OR REPLACE INTO sent VALUES (?,?,?,?)",
                                       (key, float(r["at"]), r["count"], json.dumps(r["sessions"])))
            finally:
                db.close()
            self._sent.clear()
        except (sqlite3.Error, OSError, ValueError, TypeError, OverflowError) as e:
            self._say(f"send counts not saved, working from memory: {e}")

    def _flush(self):
        for attempt in (0, 1):
            if not self._dirty:
                return
            try:
                db = self._connect()
                try:
                    with db:
                        for path, state in self._dirty.items():
                            self._write(db, path, state)
                    self._dirty.clear()
                finally:
                    db.close()
                return
            except sqlite3.DatabaseError as e:
                if attempt or not (_damaged(e) and self._set_aside()):
                    self._say(f"not saved, working from memory: {e}")
                    return
                try:   # a new file, with everything this run holds
                    keep = dict(self._states)
                    if self._open() is None:
                        self.usable = False
                        return
                    self._states, self._dirty = keep, dict(keep)
                except (sqlite3.DatabaseError, OSError) as e2:
                    self.usable = False
                    self._say(f"not used: {e2}")
                    return
            except (OSError, ValueError, TypeError, OverflowError) as e:
                self._say(f"not saved: {e}")
                self._dirty.clear()
                return

    @staticmethod
    def _write(db, path, s):
        key, sid = _text(path), _text(sid_of(path))
        db.execute("INSERT OR REPLACE INTO transcript VALUES (?,?,?,?,?,?,?,?,?)",
                   (key, sid, s.get("size"), s.get("mtime"), s.get("pos"), s.get("tail_len"), s.get("tail"),
                    s.get("rules"), _text(s.get("title"))))
        db.execute(_TYPED)
        db.execute("INSERT OR REPLACE INTO typed VALUES (?,?,?)",
                   (key, _text(s.get("typed")), _text(s.get("pending"))))
        db.execute(_TITLED)
        db.execute("INSERT OR REPLACE INTO titled VALUES (?,?)", (key, _text(s.get("ai"))))
        db.execute("DELETE FROM artifact WHERE path = ?", (key,))
        db.executemany("INSERT INTO artifact VALUES (?,?,?,?,?,?,?,?,?)",
                       [(key, n, sid, _text(a.get("url")), _text(a.get("slug")), _text(a.get("title")),
                         _text(a.get("version")), _text(a.get("at")), _text(a.get("deleted")))
                        for n, a in enumerate(s.get("found") or [])])


# ---------------------------------------------------------------- the backup's text copy


def entries(states):
    """{session id: {"title", "links"}} of states: what the files hold wins over what an older text copy said; two
    files of one session (a moved one) are joined. A session with neither a title nor a link is left out."""
    by_sid = {}
    for path in sorted(states, key=lambda p: (states[p].get("mtime") or 0, p)):
        by_sid.setdefault(sid_of(path), []).append((path.startswith(BACKUP), states[path]))
    out = {}
    for sid, got in by_sid.items():
        real = [s for copied, s in got if not copied] or [s for _, s in got]
        title, ai, links, seen = "", "", [], set()
        for s in real:
            title, ai = s.get("title") or title, s.get("ai") or ai
            for a in s.get("found") or []:
                key = json.dumps(a, sort_keys=True)
                if key not in seen:
                    seen.add(key)
                    links.append(a)
        if title or ai or links:
            out[sid] = {"title": title or ai, "links": links}
    return out


def merge(old, new):
    """Two records ({"title", "links"[, "host"]}) of one session as one, nothing lost: old's links (delete markers
    included) and then those only new has, so merging the same again changes nothing; new's title, else old's."""
    links, seen = [], set()
    for a in old["links"] + new["links"]:
        key = json.dumps(a, sort_keys=True)
        if key not in seen:
            seen.add(key)
            links.append(a)
    out = {"title": new["title"] or old["title"], "links": links}
    host = new.get("host") or old.get("host")
    if host:
        out["host"] = host
    return out


def read_export(file, url_ok):
    """{session id: {"title", "links"[, "host"]}} of an EXPORT file; {} when there is no file, None when it cannot be
    read or is not one (so the caller never overwrites it). The file comes from a Git repo: every value is checked,
    url_ok(url) deciding which links count."""
    try:
        with open(file, encoding="utf-8-sig") as f:
            data = json.load(f)
    except FileNotFoundError:
        return {}
    except (OSError, ValueError, RecursionError):
        return None
    if not isinstance(data, dict) or data.get("version") != 1 or not isinstance(data.get("sessions"), dict):
        return None
    out = {}
    for sid, e in data["sessions"].items():
        if not isinstance(e, dict):
            continue
        links = []
        for a in e.get("links") if isinstance(e.get("links"), list) else []:
            if not isinstance(a, dict):
                continue
            if isinstance(a.get("deleted"), str):
                links.append({"deleted": a["deleted"]})
            elif url_ok(a.get("url")) and all(isinstance(a.get(k), str) for k in ("title", "version", "at")):
                got = {k: a[k] for k in ("url", "title", "version", "at")}
                if isinstance(a.get("slug"), str):
                    got["slug"] = a["slug"]
                links.append(got)
        out[sid] = {"title": e["title"] if isinstance(e.get("title"), str) else "", "links": links}
        if e.get("host") == "wsl":
            out[sid]["host"] = "wsl"
    return out


def export_text(sessions):
    """The text of EXPORT: sorted and without a time, so an unchanged index makes no commit."""
    doc = {"version": 1, "sessions": sessions}
    text = json.dumps(doc, indent=1, sort_keys=True, ensure_ascii=False)
    try:
        text.encode("utf-8")
    except UnicodeEncodeError:
        text = json.dumps(doc, indent=1, sort_keys=True)
    return text + "\n"


def backup_states(sessions, rules):
    """The states of an EXPORT file's sessions, under BACKUP keys."""
    return {BACKUP + sid: {"size": None, "mtime": None, "pos": 0, "tail_len": 0, "tail": None, "rules": rules,
                           "title": e["title"], "found": e["links"]} for sid, e in sessions.items()}
