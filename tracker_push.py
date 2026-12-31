"""The push: sends this machine's snapshot to each hub (claude-tracker v2, phase 2).

This is the only module of the tracker that opens a connection to another computer. It sends this machine's
snapshot to each hub in the hub list that has a token on this machine, and to nothing else: a hub without a token
gets nothing, and with no tokened hub no push thread starts and no snapshot leaves. Besides the pushes, probe_hub
(Join hub's reachability check) sends one POST with a throwaway token and the body {} to the address the owner typed.
post() is how every send leaves; it connects directly (no proxy) and follows no redirect. Before the token or any
snapshot goes out, post() asks the answerer to prove that it holds this pairing (POST /api/prove with a fresh nonce,
answered with an HMAC keyed on the token's SHA-256), and sends on the same TCP connection, so both reach one peer.
Only a pairing that never saw a proof, with a token from before proofs, still falls back to a plain send, and only to
an answerer that replies as an older hub does. hub_kind and hub_proves ask the same question and send nothing after
it (Join hub). A hub that answers a heartbeat
with 409 has an old or no snapshot of this machine, so the next send to it is a full push. check_now
(Check connection) sends, on demand, a heartbeat or a full push to each tokened hub and reports one line per hub;
it sends to nothing else.

For the send counts it keeps, per pairing, what each hub last accepted (one fingerprint per session) in the saved
index the page server opened (t._store, tracker_index's "sent" table); elsewhere in memory only.

It never imports tracker_web or tracker_snapshot: the hub list arrives as plain dicts {"url", "host", "token"} and
the document only through a build() callable returning (doc, digest, problem). Time (clock) and the transport (send)
are injectable for tests; the constants below are read at call time, so tests patch them.
"""
import collections
import datetime
import hashlib
import hmac
import http.client
import json
import secrets
import socket
import ssl
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

import tracker as t

PUSH_EVERY = 30          # seconds between ticks
HEARTBEAT_AFTER = 300    # seconds without contact before a heartbeat
REQUEST_TIMEOUT = 10     # seconds per request
PROBE_TIMEOUT = 5        # seconds Join hub's reachability check waits for the hub (read at call time)
SYNC_WAIT = 12           # seconds Sync now answers within, counted from the call, the build included
PUSH_JOIN = 15           # seconds a restart waits for the push thread and its sends
PUSH_PATH = "/api/push"
MOVES_PATH = "/api/moves"   # what a hub tells this machine about moves to it (tracker_news)
PUSH_MAX = 2 * 1024 * 1024   # tracker_hub.PUSH_MAX: a longer push body is not sent, every hub would refuse it
TOO_LARGE = "list too large to send"
PROOF_PATH = "/api/prove"
# A token that starts with this was made by, or for, a hub that can prove itself: it is never sent without a proof.
PROOF_TOKEN = "ctp1_"
PROOF_MAX = 1000         # bytes of a proof request, and of its answer, at most
NOT_HUB = "not your hub: it could not prove it, so nothing was sent"
NO_PROOF = ("not your hub (it gave no proof), so nothing was sent; if your hub runs an older tracker again, "
            "Leave hub and join it again")
UNKNOWN_HUB = "not your hub, or the hub no longer lists this machine (HTTP 401): nothing was sent"
CLOSED = ("your hub proved itself but closed the connection, so nothing was sent: turn keep-alive on in the proxy "
          "between this machine and the hub")
NO_MARK = ("tracker-machine.json cannot be read, so it is not known whether this hub proved itself before: nothing "
           "was sent")
_proven = set()          # (machine file, fingerprint) of the proofs this run has seen
_saved = set()           # those of them already in the machine file

_SENT = "sent, no answer: "   # starts post()'s detail when the request left and no whole answer came back
_ANSWER_MAX = 65536      # bytes of a hub's answer read at most
_TOKEN_MAX = 512
SAME_ID = "same machine id as this hub"   # tracker_hub.SAME_ID, the error text of that 403
SAME_ID_LINE = "refused (HTTP 403): this machine has the same machine id as the hub, see README Troubleshooting"
ALREADY_LISTED = "this machine is already listed on the hub"   # tracker_hub.ALREADY_LISTED
LISTED_LINE = "refused (HTTP 403): the hub still lists this machine, Remove its old entry on the hub first"
_REFUSAL_LINES = {SAME_ID: SAME_ID_LINE, ALREADY_LISTED: LISTED_LINE}


def utc_iso(ts):
    """UTC ISO time at second resolution ("2026-12-13T08:00:00+00:00"); None for None."""
    if ts is None:
        return None
    return datetime.datetime.fromtimestamp(ts, datetime.timezone.utc).isoformat(timespec="seconds")


# ---------------------------------------------------------------- transport

class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """Refuses every redirect: urllib then raises HTTPError with the 3xx code, so the Bearer header never goes to
    another host."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _token_ok(token):
    """1 to 512 characters, each visible ASCII ("!".."~"): safe in an Authorization header."""
    return isinstance(token, str) and 0 < len(token) <= _TOKEN_MAX and all("!" <= c <= "~" for c in token)


def _scrub(text, token):
    """text with the token replaced by ****; unchanged when the token is not a non-empty str."""
    if isinstance(token, str) and token and isinstance(text, str):
        return text.replace(token, "****")
    return text


def _refusal_line(e):
    """This side's line for a 403 whose answer is one of the hub's known errors, else None. The hub's text is only
    compared, never shown."""
    try:
        answer = json.loads(e.read(4096).decode("utf-8"))
        return _REFUSAL_LINES.get(answer.get("error"))
    except Exception:
        return None


# ---------------------------------------------------------------- the hub proves itself

def proof_key(token):
    """The HMAC key of a pairing: the SHA-256 of the token, which is all the hub stores. Never sent."""
    return hashlib.sha256(token.encode("utf-8")).digest()


def _mac(key, label, nonce=""):
    return hmac.new(key, f"claude-tracker {label} 1\n{nonce}".encode("utf-8"), hashlib.sha256).hexdigest()


def sender_tag(key, nonce):
    """Tells the hub which pairing is asking, without naming the token or its hash."""
    return _mac(key, "sender", nonce)


def hub_proof(key, nonce):
    """The hub's answer. Another label than sender_tag, so a request cannot be echoed back as its own proof."""
    return _mac(key, "hub", nonce)


def _open(url, timeout, peer=None):
    """(connection, path prefix) to url, connected, and never reconnecting by itself: what is asked and what is then
    sent reach the same peer. peer: the (address, port) to connect to instead of looking the name up again; TLS still
    checks the certificate against the name in url."""
    parts = urllib.parse.urlsplit(url)
    cls = http.client.HTTPSConnection if parts.scheme == "https" else http.client.HTTPConnection
    conn = cls(parts.netloc, timeout=timeout)
    if peer is not None:
        conn._create_connection = lambda address, *a, **kw: socket.create_connection(peer, *a, **kw)
    conn.connect()
    conn.auto_open = 0
    return conn, parts.path


def _identity(conn):
    """((address, port), certificate) of a TLS connection's peer, else (None, None)."""
    sock = conn.sock
    if not isinstance(sock, ssl.SSLSocket):
        return None, None
    return sock.getpeername()[:2], sock.getpeercert(binary_form=True)


def _reopen(url, timeout, peer, cert):
    """A second connection after the proof's was closed, or None when it cannot be shown to reach the same peer. Over
    http nothing can show that. Over TLS: the same address, and the very same certificate, so whoever takes the token
    holds the private key of the endpoint the proof came through."""
    if not cert:
        return None
    conn = _open(url, timeout, peer)[0]
    if _identity(conn)[1] != cert:
        conn.close()
        return None
    return conn


def _challenge(conn, prefix, key):
    """Ask for a proof: "proven", "unknown" (a hub that does proofs but not this pairing's), "old" (answers as a hub
    from before proofs), "busy" (a closing hub), "HTTP <code>" (another error status, 400 or higher) or "wrong" (anything
    else, such as a 200 without a valid proof)."""
    nonce = secrets.token_hex(32)
    data = json.dumps({"nonce": nonce, "tag": sender_tag(key, nonce)}).encode("ascii")
    conn.request("POST", prefix + PROOF_PATH, data, {"Content-Type": "application/json", "User-Agent": "claude-tracker"})
    answer = conn.getresponse()
    raw = answer.read(PROOF_MAX + 1)
    if answer.status == 401:
        return "unknown"
    if answer.status == 503:
        return "busy"
    try:
        obj = json.loads(raw.decode("utf-8")) if len(raw) <= PROOF_MAX else None
    except (ValueError, RecursionError):
        obj = None
    if answer.status == 403 and obj == {"error": "forbidden"}:
        return "old"
    if answer.status >= 400:
        return f"HTTP {answer.status}"
    if answer.status != 200 or not isinstance(obj, dict):
        return "wrong"
    proof = obj.get("proof")
    if (isinstance(proof, str)
            and hmac.compare_digest(proof.encode("utf-8", "replace"), hub_proof(key, nonce).encode("ascii"))):
        return "proven"
    return "wrong"


def _ask(url, key, timeout):
    """_challenge on a connection of its own, or None when no answer came. Never raises."""
    conn = None
    try:
        conn, prefix = _open(url, PROBE_TIMEOUT if timeout is None else timeout)
        return _challenge(conn, prefix, key)
    except Exception:
        return None
    finally:
        if conn is not None:
            conn.close()


def hub_kind(url, timeout=None):
    """For Join hub: "proves" when url refuses a random pairing as a hub that does proofs would, "old" when it answers
    as a hub from before proofs, None when the check got neither (no answer, a closing hub, anything else). Sends no
    token and no data."""
    answer = _ask(url, proof_key(secrets.token_urlsafe(32)), timeout)
    return {"unknown": "proves", "old": "old"}.get(answer)


def hub_proves(url, token, timeout=None):
    """Does url prove this token's pairing? Sends no token and no data."""
    return _ask(url, proof_key(token), timeout) == "proven"


def _fingerprint(key):
    return _mac(key, "proven")


def _has_proven(key):
    """True or False; None when the machine file cannot say."""
    fp = _fingerprint(key)
    return True if (t.machine_path(), fp) in _proven else t.hub_proven(fp)


def _remember_proof(key):
    fp = _fingerprint(key)
    mark = (t.machine_path(), fp)
    if mark in _saved:
        return
    first = mark not in _proven
    _proven.add(mark)
    problem = t.set_hub_proven(fp)
    if not problem:
        _saved.add(mark)
    elif first:
        t.log(f"push: the hub's proof could not be saved: {problem}")


# ---------------------------------------------------------------- sending

def _headers(token):
    return {"Authorization": "Bearer " + token, "Content-Type": "application/json; charset=utf-8",
            "User-Agent": "claude-tracker"}


def _refused(code, answer):
    """The error text of an answer that is not 2xx. answer: what a 403's body is read from."""
    error = f"token refused (HTTP {code})" if code in (401, 403) else f"HTTP {code}"
    if code == 403:
        error = _refusal_line(answer) or error
    return error


def post(url, token, body, timeout=None, prove=True, path=None, reply=None):
    """POST body as JSON to url + PUSH_PATH with 'Authorization: Bearer <token>', after url has proved it holds this
    pairing. Returns (status, error, detail): (2xx, None, "") on success; never raises. The token never appears in
    error or detail. An answerer that gives no proof gets neither the token nor the body (the one exception: a token
    and pairing from before proofs, answered as an older hub answers). prove=False asks for none: only for
    probe_hub, whose token is made up and whose body is {}. path: another path than PUSH_PATH, which only a hub that
    proves itself has; the answer's body (capped) is then appended to the list reply."""
    if not isinstance(url, str) or not (url.startswith("http://") or url.startswith("https://")):
        return None, "not an http address", ""
    if not _token_ok(token):
        return None, "token not sendable", ""
    try:
        data = json.dumps(body, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode("utf-8")
    except (ValueError, TypeError) as e:
        return None, "snapshot not sendable", _scrub(repr(e), token)
    if len(data) > PUSH_MAX:   # decided here: the hub refuses before reading, which the sender can see as a reset
        return 413, TOO_LARGE, ""
    timeout = REQUEST_TIMEOUT if timeout is None else timeout
    if not prove:
        return _send_bearer(url, token, data, timeout)
    conn = None
    try:
        key = proof_key(token)
        conn, prefix = _open(url, timeout)
        peer, cert = _identity(conn)   # before an answer that closes the connection drops the socket
        who = _challenge(conn, prefix, key)
        if who == "proven":
            _remember_proof(key)
            if conn.sock is None:
                conn = _reopen(url, timeout, peer, cert)
                if conn is None:
                    return None, CLOSED, ""
            conn.request("POST", prefix + (path or PUSH_PATH), data, dict(_headers(token), Connection="close"))
            try:
                answer = conn.getresponse()
                status = answer.status
                if 200 <= status < 300:
                    got = answer.read(_ANSWER_MAX)
                    if reply is not None:
                        reply.append(got)
                    return status, None, ""
                return status, _refused(status, answer), f"HTTP {status}"
            except (OSError, http.client.HTTPException) as e:
                return None, "not reachable", _SENT + _scrub(repr(e), token)
        if who == "unknown":
            return 401, UNKNOWN_HUB, ""
        if who == "busy":
            return 503, "HTTP 503", ""
        if who != "old":   # no status: nothing was sent
            return None, who if who.startswith("HTTP ") else NOT_HUB, ""
        if path:   # a hub from before proofs has only the push path: no token for nothing
            return None, NOT_HUB, ""
        seen = True if token.startswith(PROOF_TOKEN) else _has_proven(key)
        if seen is None:
            return None, NO_MARK, ""
        if seen:
            return None, NO_PROOF, ""
    except Exception as e:   # not sent whole: asking for the proof, or writing the push after it, failed
        return None, "not reachable", _scrub(repr(e), token)
    finally:
        if conn is not None:
            conn.close()
    return _send_bearer(url, token, data, timeout)


def _send_bearer(url, token, data, timeout):
    """The plain send, no proof asked: only post() calls it."""
    try:
        req = urllib.request.Request(url + PUSH_PATH, data=data, method="POST", headers=_headers(token))
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect())
        answer = opener.open(req, timeout=timeout)
        try:
            status = answer.status
            answer.read(_ANSWER_MAX)
        finally:
            answer.close()
        if 200 <= status < 300:
            return status, None, ""
        return status, f"HTTP {status}", ""
    except urllib.error.HTTPError as e:
        code = e.code
        error = _refused(code, e)
        try:
            e.close()
        except Exception:
            pass
        return code, error, _scrub(repr(e), token)
    except (urllib.error.URLError, http.client.InvalidURL) as e:   # not sent: urllib wraps a connect, TLS or send
        return None, "not reachable", _scrub(repr(e), token)       # error in URLError
    except (OSError, http.client.HTTPException) as e:   # raised bare only once the request left: a read timeout, a
        return None, "not reachable", _SENT + _scrub(repr(e), token)   # closed or reset connection, a bad answer
    except Exception as e:
        return None, "not reachable", _scrub(repr(e), token)


def sent_unanswered(result):
    """True for a post() result whose request was sent and got no whole answer: the hub may have taken it."""
    return result[0] is None and str(result[2]).startswith(_SENT)


# ---------------------------------------------------------------- per-hub state

class HubEntry:
    """Per-hub state. Fields are written only by the thread holding send_lock (held for one whole send)."""

    def __init__(self, token=None):
        self.send_lock = threading.Lock()
        self.accepted = None     # digest of the last snapshot this hub answered 2xx
        self.contact = None      # time of the last 2xx answer (full push or heartbeat)
        self.refused_at = None   # time (clock()) of the last 401 answer with this token, None after a 2xx; never output
        self.error = None        # short text of the last failure, None after a 2xx
        self.logged = None       # set of error texts logged since the last 2xx (None: none yet)
        self.token = token       # the token it was last used with; never output
        self._problem = False    # error holds a build problem (cleared by the next build that works)
        self.unconfirmed = False   # a full push left and got no answer: send the whole list again
        self.current = None      # row_prints of the list as last built
        self.record = None       # what this hub last accepted: {"at", "count", "sessions": row_prints}
        self.record_key = None   # the pairing's key in the saved index (never the URL or the token)
        self.loaded = False      # record was read from the saved index, or there is none to read
        self.dropped = False     # the pairing is gone: a send still running saves no record


class PushState:
    """All hubs' state for one server run: hubs keyed by URL (never by host), and the send threads in flight."""

    def __init__(self):
        self.lock = threading.Lock()
        self.hubs = {}
        self.inflight = []
        self.abandoned = []   # Sync now builds still running after their Sync answered (no second build meanwhile)
        self.wake = threading.Event()   # set: something changed that the hubs should hear now, not at the next tick

    def entry(self, url, token):
        with self.lock:
            e = self.hubs.get(url)
            if e is None:
                e = self.hubs[url] = HubEntry(token)
            return e

    def prune(self, urls):
        keep = set(urls)
        with self.lock:
            gone = [(url, self.hubs.pop(url)) for url in [u for u in self.hubs if u not in keep]]
        if not gone:
            return
        # urls can be empty because a file could not be read: the saved counts go only when a read that worked
        # does not list the hub
        listed = t.hub_urls_for_sure()
        for url, e in gone:
            if listed is not None and url not in listed:
                e.dropped = True
                _drop_record(url, e.token)

    def _track(self, threads):
        """Start threads and add them to inflight, dropping the ones that have ended, in one step under lock (an
        unstarted thread reads as not alive, so starting first keeps a concurrent tick or Sync from dropping it)."""
        with self.lock:
            for th in threads:
                th.start()
            self.inflight = [th for th in self.inflight if th.is_alive()] + list(threads)


_BUILD_FAILED = "snapshot failed, see tracker.log"


def _drop_record(url, token):
    """Forget the saved counts of a pairing that is gone."""
    store = getattr(t, "_store", None)
    if store is not None and token:
        store.sent_save(_record_key(url, token), None)


def forget(state, url, token):
    """Leave hub: drop what is held and saved for this pairing, also when no send of this run knows the hub."""
    with state.lock:
        e = state.hubs.pop(url, None)
    if e is not None:
        e.dropped = True
        _drop_record(url, e.token)
    _drop_record(url, token)


def _adopt(entry, url, token):
    """A changed token is a new registration at that hub: forget what it accepted, so the next send is a full push.
    Runs only in the thread holding entry.send_lock, so an old-token send still in flight cannot overwrite it."""
    if entry.token != token:
        _drop_record(url, entry.token)
        entry.accepted = entry.contact = entry.refused_at = entry.error = entry.logged = None
        entry.unconfirmed, entry.current, entry.record, entry.record_key, entry.loaded = False, None, None, None, False
        entry.token = token


def _log_once(entry, host, error, detail):
    """Log a hub's failure once per distinct error text (D-14) until its next 2xx, which clears the set: a hub that
    alternates between failures, or fails with another detail (timeout, refused, DNS), adds no new line."""
    if entry.logged is None:
        entry.logged = set()
    if error not in entry.logged:
        t.log(f"push: {host}: {error}" + (f": {detail}" if detail else ""))
        entry.logged.add(error)


def _record(entry, host, status, error, detail, digest, clock, sent=None):
    """Store the outcome of one send. A 2xx: accepted = digest (a full push; None for a heartbeat keeps it),
    contact = clock(). A 409 to a heartbeat (digest None): the hub has an old or no snapshot of this machine, so
    accepted is cleared and the next send is a full push; no error, no log line, contact stays the last 2xx.
    Anything else, a 409 to a full push included: accepted and contact unchanged, error set and logged once. A 401
    also sets refused_at = clock() (the latest refusal); a 2xx clears it, any other answer leaves it.
    sent: _sent_list of a full push. The counts' record follows: a 2xx full push replaces it, a 2xx heartbeat renews
    its time, a 409 to a heartbeat drops it. A full push that left and got no answer sets unconfirmed."""
    entry._problem = False
    if error is None and isinstance(status, int) and 200 <= status < 300:
        if digest is not None:
            entry.accepted = digest
        entry.contact = clock()
        entry.refused_at = None
        entry.error = None
        entry.logged = None
        entry.unconfirmed = False
        if digest is not None and sent is not None:
            _keep(entry, dict(sent, at=entry.contact))
        elif digest is None and entry.record is not None:
            _keep(entry, dict(entry.record, at=entry.contact))
        return
    if status == 409 and digest is None:
        entry.accepted = entry.error = entry.logged = None
        entry.unconfirmed = False
        _keep(entry, None)
        return
    if digest is not None and str(detail).startswith(_SENT):
        entry.unconfirmed = True
    if status == 401:
        entry.refused_at = clock()
    entry.error = error or f"HTTP {status}"
    _log_once(entry, host, entry.error, detail or "")


def _send(send, url, token, body):
    """Call the transport; an exception from an injected send counts as not reachable, so nothing escapes."""
    try:
        return send(url, token, body)
    except Exception as e:
        return None, "not reachable", _scrub(repr(e), token)


def heartbeat_body(doc, accepted, now):
    """The heartbeat (D-32): no rows, no version."""
    return {"format": doc["format"], "machine": doc["machine"], "heartbeat": True, "hash": accepted,
            "sent": utc_iso(now)}


def _digest(doc):
    """tracker_snapshot.snapshot_hash, copied: this module must not import tracker_snapshot (a test checks)."""
    return hashlib.sha256(json.dumps({k: v for k, v in doc.items() if k != "sent"}, sort_keys=True,
                                     separators=(",", ":"), ensure_ascii=False).encode("utf-8")).hexdigest()


def _shape(hub, doc, digest):
    """(doc, digest) as this hub may get them. A hub marked "waiting" (a page join no hub has accepted: the typed
    address is not yet known to be a tracker hub) gets the document with no session rows; the first 2xx ends the
    wait and the next send is the full snapshot."""
    if hub.get("waiting"):
        bare = {k: v for k, v in dict(doc, rows=[]).items() if k != "moves"}
        return bare, _digest(bare)
    return doc, digest


# ---------------------------------------------------------------- send counts

def row_prints(rows):
    """{session id: the fingerprints of its rows, comma-joined} of a list. A session is normally one row; one listed
    twice (a copy in WSL and in a Windows profile) has two, and each counts, as in the list's own length."""
    got = {}
    for r in rows if isinstance(rows, list) else []:
        if isinstance(r, dict):
            text = json.dumps(r, sort_keys=True, default=repr)   # ASCII, so any text a row holds can be encoded
            got.setdefault(str(r.get("id")), []).append(hashlib.sha256(text.encode("ascii")).hexdigest()[:16])
    return {sid: ",".join(sorted(v)) for sid, v in got.items()}


def count_changes(old, new):
    """{"same", "new", "changed", "removed"}: the sessions of new against those of old (two row_prints)."""
    out = {"same": 0, "new": 0, "changed": 0, "removed": 0}
    for sid in old.keys() | new.keys():
        was, now = (collections.Counter(str(d[sid]).split(",") if sid in d else ()) for d in (old, new))
        same = sum((was & now).values())
        gone, came = sum(was.values()) - same, sum(now.values()) - same
        out["same"] += same
        out["changed"] += min(gone, came)
        out["new"] += came - min(gone, came)
        out["removed"] += gone - min(gone, came)
    return out


def _record_key(url, token):
    return _mac(proof_key(token), "sent", url)


def _load_record(entry, url):
    """The entry's record from the saved index, once; the index is the page server's (t._store), else memory only."""
    if entry.record_key is None:
        entry.record_key = _record_key(url, entry.token)
    store = getattr(t, "_store", None)
    if not entry.loaded and store is not None:
        saved = store.sent_load(entry.record_key)
        if saved is not False:   # False: it cannot be read now, so ask again at the next send
            entry.record, entry.loaded = entry.record or saved, True


def _keep(entry, record):
    """entry.record = record (None: the hub holds nothing of ours), here and in the saved index. The dict is replaced,
    never changed, as other threads read it."""
    entry.record, entry.loaded = record, True
    store = getattr(t, "_store", None)
    if store is not None and entry.record_key is not None:
        if not entry.dropped:
            store.sent_save(entry.record_key, record)
        if entry.dropped:   # the hub was left while this send ran, or between the two lines above
            store.sent_save(entry.record_key, None)


def _prepare(entry, hub, doc, digest):
    """Before a send, under the send lock: (doc, digest) as this hub gets them, and what the counts need."""
    _adopt(entry, hub["url"], hub["token"])
    try:   # counting must never stop a send
        _load_record(entry, hub["url"])
        entry.current = row_prints(doc.get("rows"))
    except Exception as e:
        entry.current = None
        t.log(f"push: counts: {e!r}")
    return _shape(hub, doc, digest)


def _sent_list(hub, doc):
    """What a 2xx to this full push of doc makes the record hold, without the time; None for a waiting join (its list
    is bare)."""
    if hub.get("waiting"):
        return None
    rows = doc.get("rows")
    rows = rows if isinstance(rows, list) else []
    return {"count": len(rows), "sessions": row_prints(rows)}


# ---------------------------------------------------------------- one tick

def _push_hub(state, entry, hub, doc, digest, clock, send):
    if not entry.send_lock.acquire(blocking=False):
        return   # an earlier send or a Sync holds it: skip this tick, nothing queued
    try:
        doc, digest = _prepare(entry, hub, doc, digest)
        if entry._problem:   # the build works again: clear its problem text (the log memory waits for a 2xx)
            entry.error = None
            entry._problem = False
        now = clock()
        if entry.accepted is None or digest != entry.accepted or entry.unconfirmed:
            status, error, detail = _send(send, hub["url"], hub["token"], dict(doc, sent=utc_iso(now)))
            _record(entry, hub["host"], status, error, detail, digest, clock, _sent_list(hub, doc))
        elif entry.contact is None or now - entry.contact >= HEARTBEAT_AFTER:
            status, error, detail = _send(send, hub["url"], hub["token"], heartbeat_body(doc, entry.accepted, now))
            _record(entry, hub["host"], status, error, detail, None, clock)
    except Exception as e:
        try:
            t.log(f"push: {hub.get('host')}: {e!r}")
        except Exception:
            pass
    finally:
        entry.send_lock.release()


def _build_problem(state, tokened, problem):
    """A build that failed: each tokened hub shows the problem (logged once per hub), nothing is sent. A hub whose
    send lock is held is left alone; the send in flight records its own result."""
    for h in tokened:
        entry = state.entry(h["url"], h["token"])
        if entry.send_lock.acquire(blocking=False):
            try:
                _adopt(entry, h["url"], h["token"])
                entry.error = problem
                entry._problem = True
                _log_once(entry, h["host"], problem, "")
            finally:
                entry.send_lock.release()


def _build(state, build):
    """(doc, digest, problem) from build(); a raise or a malformed result is the problem _BUILD_FAILED, and the
    exception is logged once per state until a build succeeds."""
    try:
        doc, digest, problem = build()
    except Exception as e:
        if repr(e) != getattr(state, "_tick_logged", None):
            t.log(f"push: {e!r}")
        state._tick_logged = repr(e)
        return None, None, _BUILD_FAILED
    state._tick_logged = None
    if problem:
        return None, None, str(problem)
    if not isinstance(doc, dict) or not isinstance(digest, str):
        return None, None, _BUILD_FAILED
    return doc, digest, ""


def push_once(state, build, hubs, clock=None, send=None):
    """One tick (D-11): for each tokened hub, a full push when its accepted digest differs, a heartbeat after
    HEARTBEAT_AFTER s without contact, else nothing. Each hub is sent from its own daemon thread; returns the threads
    started. hubs None means the config was missing or could not be read this tick: nothing is sent and nothing
    pruned, so every hub keeps its accepted digest and contact. Never raises."""
    try:
        if hubs is None:
            return []
        clock = clock or time.time
        send = send or post
        state.prune([h["url"] for h in hubs])
        tokened = [h for h in hubs if h.get("token")]
        if not tokened:
            return []
        doc, digest, problem = _build(state, build)
        if problem:
            _build_problem(state, tokened, problem)
            return []
        threads = []
        for h in tokened:
            entry = state.entry(h["url"], h["token"])
            threads.append(threading.Thread(target=_push_hub, args=(state, entry, h, doc, digest, clock, send),
                                            name="tracker-push-hub", daemon=True))
        state._track(threads)   # starts them
        return threads
    except Exception as e:
        try:
            if repr(e) != getattr(state, "_tick_logged", None):
                t.log(f"push: {e!r}")
            state._tick_logged = repr(e)
        except Exception:
            pass
        return []


WAKE_EVERY = 0.5   # seconds between two looks at state.wake while the push thread waits


def _pause(stop, state, seconds):
    """Wait for the next tick. True when stop is set."""
    end = time.monotonic() + seconds
    while not state.wake.is_set():
        left = end - time.monotonic()
        if left <= 0:
            return stop.is_set()
        if stop.wait(min(left, WAKE_EVERY)):
            return True
    with state.lock:
        sending = list(state.inflight)
    for th in sending:
        th.join(REQUEST_TIMEOUT)
    state.wake.clear()   # before the build: a change during it wakes again
    return stop.is_set()


def pusher(stop, state, build, hubs, every=None, clock=None, send=None):
    """The push thread (D-10): one tick at once, then one every `every` (PUSH_EVERY) seconds until stop is set, and
    sooner when state.wake is set (after the sends under way, so that none of them swallows the news); the
    hub list is re-read each tick. An exception is logged once until a different one comes; never ends the loop."""
    if stop.is_set():
        return
    last = None
    while True:
        try:
            push_once(state, build, hubs(), clock, send)
            last = None
        except Exception as e:
            if repr(e) != last:
                t.log(f"push: {e!r}")
            last = repr(e)
        if _pause(stop, state, every or PUSH_EVERY):
            return


# ---------------------------------------------------------------- Sync now and status

_BUSY = "busy: another send to this hub is still running"


def _result(host, ok, value, at):
    if ok:
        return {"host": host, "ok": True, "status": value, "at": at}
    return {"host": host, "ok": False, "error": value, "at": at}


def sync_now(state, build, hubs, wait=None, clock=None, send=None):
    """Sync now (D-23): a full push to every tokened hub at once, ignoring the accepted digest, under the same send
    lock as the tick. Returns one result per hub in hubs order, always within the `wait` (SYNC_WAIT) seconds counted
    from the call, the build included. The build runs in a daemon thread "tracker-push-build"; one not done by the
    deadline is left to finish in the background, its result is never sent (the next tick sends), and every tokened
    hub answers "no answer within <wait> s". While such a build still runs, another Sync starts no build and answers
    busy. A send still running at the deadline keeps going in its thread and updates the hub's state when it ends."""
    w = SYNC_WAIT if wait is None else wait
    clock = clock or time.time
    send = send or post
    results = [None] * len(hubs)
    tokened = []
    for i, h in enumerate(hubs):
        if h.get("token"):
            tokened.append((i, h))
        else:
            results[i] = _result(h["host"], False, "no token", utc_iso(clock()))
    if not tokened:
        return results
    deadline = time.monotonic() + w   # before the build: the wait covers the build (WSL read) and the sends
    box = []
    with state.lock:
        state.abandoned = [th for th in state.abandoned if th.is_alive()]
        busy = bool(state.abandoned)
        if not busy:
            builder = threading.Thread(target=lambda: box.append(_build(state, build)), name="tracker-push-build",
                                       daemon=True)
            builder.start()
    if busy:   # an earlier Sync's build is still running: no second build
        for i, h in tokened:
            results[i] = _result(h["host"], False, _BUSY, utc_iso(clock()))
        return results
    builder.join(max(0.0, deadline - time.monotonic()))
    with state.lock:
        if not box:   # still building: answer now, its result is dropped
            if builder.is_alive():
                state.abandoned.append(builder)
            done = None
        else:
            done = box[0]
    if done is None:
        for i, h in tokened:
            results[i] = _result(h["host"], False, f"no answer within {w:g} s", utc_iso(clock()))
        return results
    doc, digest, problem = done
    if problem:
        _build_problem(state, [h for _, h in tokened], problem)
        for i, h in tokened:
            results[i] = _result(h["host"], False, problem, utc_iso(clock()))
        return results
    if time.monotonic() >= deadline:   # the build used the whole wait: send nothing, the next tick sends
        for i, h in tokened:
            results[i] = _result(h["host"], False, f"no answer within {w:g} s", utc_iso(clock()))
        return results

    guard = threading.Lock()   # guards results, sending and closed
    sending = set()
    closed = [False]

    def run(i, h, entry):
        if not entry.send_lock.acquire(timeout=max(0.0, deadline - time.monotonic())):
            with guard:
                if not closed[0]:
                    results[i] = _result(h["host"], False, _BUSY, utc_iso(clock()))
            return
        try:
            with guard:
                if closed[0]:
                    return   # the call has already answered: send nothing
                sending.add(i)
            shaped, shaped_digest = _prepare(entry, h, doc, digest)
            now = clock()
            status, error, detail = _send(send, h["url"], h["token"], dict(shaped, sent=utc_iso(now)))
            _record(entry, h["host"], status, error, detail, shaped_digest, clock, _sent_list(h, shaped))
            ok = error is None and isinstance(status, int) and 200 <= status < 300
            res = _result(h["host"], ok, status if ok else (error or f"HTTP {status}"), utc_iso(clock()))
            with guard:
                if not closed[0]:
                    results[i] = res
        except Exception as e:
            try:
                t.log(f"push: {h.get('host')}: {e!r}")
            except Exception:
                pass
        finally:
            entry.send_lock.release()

    threads = []
    for i, h in tokened:
        entry = state.entry(h["url"], h["token"])
        threads.append(threading.Thread(target=run, args=(i, h, entry), name="tracker-push-sync", daemon=True))
    state._track(threads)   # starts them
    for th in threads:
        th.join(max(0.0, deadline - time.monotonic()))
    with guard:
        closed[0] = True
        for i, h in tokened:
            if results[i] is None:
                text = f"no answer within {w:g} s" if i in sending else _BUSY
                results[i] = _result(h["host"], False, text, utc_iso(clock()))
    return results


# ---------------------------------------------------------------- Check connection

CHECK_OK = "reachable, token ok"


def _check_result(host, ok, line, last_ok, at):
    return {"host": host, "ok": bool(ok), "line": line, "last_ok": last_ok, "at": at}


def _last_ok(state, url):
    """The hub's last 2xx contact as UTC ISO text, or None. Like hub_status: no send lock, creates no entry."""
    with state.lock:
        e = state.hubs.get(url)
    return None if e is None else utc_iso(e.contact)


def check_now(state, build, hubs, wait=None, clock=None, send=None):
    """Check connection (D-29): one {"host", "ok", "line", "last_ok", "at"} per hub in hubs order, within the `wait`
    (SYNC_WAIT) seconds counted from the call, the build included; the same frame and send lock as sync_now. A hub
    that has accepted nothing from this run gets a full push, any other a heartbeat with its accepted hash; a
    heartbeat answered 409 is followed by one full push while time is left, and nothing is sent after that. ok is
    True, with the line CHECK_OK, only when the hub's last send was answered 2xx; else line says why. last_ok is the
    last 2xx contact. A send still running at the deadline goes on in its thread and updates the hub's state when it
    ends; a build still running then is dropped, and until it ends another Check or Sync answers busy."""
    w = SYNC_WAIT if wait is None else wait
    clock = clock or time.time
    send = send or post
    results = [None] * len(hubs)
    tokened = []
    for i, h in enumerate(hubs):
        if h.get("token"):
            tokened.append((i, h))
        else:
            results[i] = _check_result(h["host"], False, "no token", None, utc_iso(clock()))
    if not tokened:
        return results

    def all_tokened(line):
        for i, h in tokened:
            results[i] = _check_result(h["host"], False, line, _last_ok(state, h["url"]), utc_iso(clock()))
        return results

    no_answer = f"no answer within {w:g} s"
    deadline = time.monotonic() + w   # before the build: the wait covers the build (WSL read) and the sends
    box = []
    with state.lock:
        state.abandoned = [th for th in state.abandoned if th.is_alive()]
        busy = bool(state.abandoned)
        if not busy:
            builder = threading.Thread(target=lambda: box.append(_build(state, build)), name="tracker-push-build",
                                       daemon=True)
            builder.start()
    if busy:   # an earlier Check's or Sync's build is still running: no second build
        return all_tokened(_BUSY)
    builder.join(max(0.0, deadline - time.monotonic()))
    with state.lock:
        done = box[0] if box else None
        if done is None and builder.is_alive():   # still building: answer now, its result is dropped
            state.abandoned.append(builder)
    if done is None:
        return all_tokened(no_answer)
    doc, digest, problem = done
    if problem:
        _build_problem(state, [h for _, h in tokened], problem)
        return all_tokened(problem)
    if time.monotonic() >= deadline:   # the build used the whole wait: send nothing, the next tick sends
        return all_tokened(no_answer)

    guard = threading.Lock()   # guards results, sending and closed
    sending = set()
    closed = [False]

    def store(i, h, ok, line, last_ok):
        res = _check_result(h["host"], ok, line, last_ok, utc_iso(clock()))
        with guard:
            if not closed[0]:
                results[i] = res

    def full_push(h, entry, now):
        shaped, shaped_digest = _shape(h, doc, digest)
        status, error, detail = _send(send, h["url"], h["token"], dict(shaped, sent=utc_iso(now)))
        _record(entry, h["host"], status, error, detail, shaped_digest, clock, _sent_list(h, shaped))
        return status, error

    def run(i, h, entry):
        if not entry.send_lock.acquire(timeout=max(0.0, deadline - time.monotonic())):
            store(i, h, False, _BUSY, utc_iso(entry.contact))
            return
        try:
            with guard:
                if closed[0]:
                    return   # the call has already answered: send nothing
                sending.add(i)
            _prepare(entry, h, doc, digest)
            now = clock()
            if entry.accepted is None or entry.unconfirmed:
                status, error = full_push(h, entry, now)
            else:
                status, error, detail = _send(send, h["url"], h["token"], heartbeat_body(doc, entry.accepted, now))
                _record(entry, h["host"], status, error, detail, None, clock)
                # _record has cleared accepted: the hub needs the whole snapshot (with no time left, the next tick
                # sends it)
                if status == 409 and time.monotonic() < deadline:
                    status, error = full_push(h, entry, clock())
            ok = error is None and isinstance(status, int) and 200 <= status < 300
            store(i, h, ok, CHECK_OK if ok else (error or f"HTTP {status}"), utc_iso(entry.contact))
        except Exception as e:
            try:
                t.log(f"push: {h.get('host')}: {e!r}")
            except Exception:
                pass
        finally:
            entry.send_lock.release()

    threads = []
    for i, h in tokened:
        entry = state.entry(h["url"], h["token"])
        threads.append(threading.Thread(target=run, args=(i, h, entry), name="tracker-push-check", daemon=True))
    state._track(threads)   # starts them
    for th in threads:
        th.join(max(0.0, deadline - time.monotonic()))
    with guard:
        closed[0] = True
        for i, h in tokened:
            if results[i] is None:
                results[i] = _check_result(h["host"], False, no_answer if i in sending else _BUSY,
                                           _last_ok(state, h["url"]), utc_iso(clock()))
    return results


def hub_status(state, hubs):
    """Per hub, in hubs order: host, last contact, error and whether this machine has a token (D-24). Reads the
    entries under state.lock only: never takes a send lock, never creates an entry, never gives the URL or token."""
    out = []
    for h in hubs:
        token = bool(h.get("token"))
        with state.lock:
            e = state.hubs.get(h.get("url"))
        last_ok = error = None
        if token and e is not None:
            last_ok, error = utc_iso(e.contact), e.error or None
        out.append({"host": h.get("host"), "last_ok": last_ok, "error": error, "token": token})
        if token and e is not None and e.token == h["token"]:
            out[-1].update(_counts(e))
    return out


_count_problems = set()   # _counts' log-once memory


def _counts(e):
    """The counts keys of one hub_status line, each only when there is something to say: "sent" {"count", "at"} (what
    the hub last accepted, also from before a restart), and after a failed send "waiting" (count_changes of the list as
    last built) and "unconfirmed"."""
    record, current, out = e.record, e.current, {}
    try:
        if record is not None:
            out["sent"] = {"count": record["count"], "at": utc_iso(record["at"])}
        known = record is not None or e.loaded or getattr(t, "_store", None) is None   # not while it cannot be read
        if e.error and not e._problem and current is not None and known:
            out["waiting"] = count_changes(record["sessions"] if record else {}, current)
            if e.unconfirmed:
                out["unconfirmed"] = True
    except Exception as ex:   # a saved record another program changed
        if repr(ex) not in _count_problems:   # once: the page asks every 2 s
            _count_problems.add(repr(ex))
            t.log(f"push: counts: {ex!r}")
        return {}
    return out


# ---------------------------------------------------------------- Join hub reachability

def probe_hub(url, timeout=None):
    """Join hub's reachability check (D-11): (ok, line) for the hub address the owner typed. One POST to url +
    PUSH_PATH (no proof asked: nothing secret is in it; no proxy, no redirect, the answer read capped) with a throwaway token, made per call and
    never stored, and the body {}: no machine data leaves this computer. A tracker hub refuses an unknown token with
    401 before it reads the body, so only 401 is (True, "reachable"); a tracker that is not in hub mode does not
    listen on the network. The lines: "reachable", "not reachable" (no answer, a timeout, not an http address) and
    "answers HTTP <code>, not as a tracker hub" (any other HTTP answer). Never raises, logs nothing, writes no file;
    the line never holds the token."""
    try:
        status, _, _ = post(url, secrets.token_urlsafe(32), {}, PROBE_TIMEOUT if timeout is None else timeout,
                            prove=False)
        if status == 401:
            return True, "reachable"
        if isinstance(status, int):
            return False, f"answers HTTP {status}, not as a tracker hub"
    except Exception:
        pass
    return False, "not reachable"


def token_answer(state, url, token):
    """What this run's sends to url with this token got: {"accepted": a 2xx came, "refused_at": time of the latest 401
    or None}. For a pending join (04.1-06): accepted clears it, a 401 at or after its deadline expires it. Only an
    entry that holds this very token counts (an older token's contact never does). Reads under state.lock only:
    takes no send lock, creates no entry."""
    with state.lock:
        e = state.hubs.get(url)
        if e is None or e.token != token:
            return {"accepted": False, "refused_at": None}
        return {"accepted": e.contact is not None, "refused_at": e.refused_at}


def join(state, thread, timeout=None):
    """Join thread and every in-flight send within one deadline; True when all ended. Never raises."""
    try:
        deadline = time.monotonic() + (PUSH_JOIN if timeout is None else timeout)
        if thread is not None:
            thread.join(max(0.0, deadline - time.monotonic()))
        with state.lock:
            pending = list(state.inflight)
        for th in pending:
            th.join(max(0.0, deadline - time.monotonic()))
        alive = (thread is not None and thread.is_alive()) or any(th.is_alive() for th in pending)
        return not alive
    except Exception:
        return False
