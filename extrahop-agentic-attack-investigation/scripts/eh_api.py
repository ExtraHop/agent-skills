#!/usr/bin/env python3
"""Read-only ExtraHop REST API client for the extrahop-agentic-attack-investigation skill.

Run as a script (python3 -I scripts/eh_api.py ...), one call per process.

Credentials (never printed, never passed on a command line):
  EH_HOST                 console host, e.g. revealx.example.com
  EH_CLIENT_ID_CMD        command that prints the client ID, e.g. "op read op://Vault/ExtraHop/client_id"
  EH_CLIENT_SECRET_CMD    command that prints the client secret
  EH_TOKEN_FILE           optional; token cache path (default: <tmpdir>/eh_token_<uid>, mode 0600)
  EH_BASE_URL             optional override (testing only), e.g. http://127.0.0.1:8099

Commands:
  probe                         capability probe (detections, metrics, records, EQL); prints status only
  get PATH                      GET an allow-listed path
  post PATH JSON                POST an allow-listed read endpoint; JSON is a string or @file
  detections JSON [--cap N]     paged /detections/search, then client-side filter on start/end time
  close                         delete the cached token and pacing state

Output is JSON on stdout. Errors are JSON on stdout with "error" and a non-zero exit code.
"""
import json, os, shlex, subprocess, sys, tempfile, time, urllib.request, urllib.error, base64, urllib.parse

READ_GET = ("/extrahop", "/networks", "/applications", "/devices", "/detections", "/metrics/catalog",
            "/metrics/next", "/search/eql/records/schema", "/records/cursor")
READ_POST = ("/detections/search", "/records/search", "/search/eql/records", "/metrics",
             "/metrics/total", "/metrics/totalbyobject", "/devices/search", "/records/cursor")
RECORD_POST = ("/records/search", "/search/eql/records")
RECORD_GAP_S = int(os.environ.get("EH_RECORD_GAP_S", "10"))  # console default refresh period
RETRIES_429 = 3
OUTAGE_POLL_S = int(os.environ.get("EH_OUTAGE_POLL_S", "30"))
OUTAGE_MAX_S = 600
TOKEN_FILE = os.environ.get("EH_TOKEN_FILE") or os.path.join(tempfile.gettempdir(), "eh_token_%d" % os.getuid())
PACE_FILE = TOKEN_FILE + ".pace"


class Fail(Exception):
    def __init__(self, msg, **kw):
        super().__init__(msg)
        self.info = dict(error=msg, **kw)


def base():
    b = os.environ.get("EH_BASE_URL")
    if b:
        return b.rstrip("/")
    h = os.environ.get("EH_HOST")
    if not h:
        raise Fail("EH_HOST is not set")
    return "https://" + h.strip().rstrip("/")


def _secret(cmd_var):
    cmd = os.environ.get(cmd_var)
    if not cmd:
        raise Fail("%s is not set; ask the user for a credential-manager reference (not the secret)" % cmd_var)
    try:
        out = subprocess.run(shlex.split(cmd), capture_output=True, text=True, timeout=60)
    except Exception as e:  # never include output; it may contain a secret
        raise Fail("credential command could not run (%s)" % type(e).__name__)
    if out.returncode != 0 or not out.stdout.strip():
        raise Fail("credential command failed (exit %d); check the manager is unlocked" % out.returncode)
    return out.stdout.strip()


def _raw(method, path, body=None, headers=None, data=None, timeout=120):
    req = urllib.request.Request(base() + path, method=method, headers=headers or {},
                                 data=data if data is not None else (json.dumps(body).encode() if body is not None else None))
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, r.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode("utf-8", "replace")
    except Exception as e:
        raise Fail("connection failed (%s)" % type(e).__name__)


def renew_token():
    cid, sec = _secret("EH_CLIENT_ID_CMD"), _secret("EH_CLIENT_SECRET_CMD")
    basic = base64.b64encode(("%s:%s" % (cid, sec)).encode()).decode()
    del cid, sec
    st, txt = _raw("POST", "/oauth2/token", headers={"Authorization": "Basic " + basic,
                   "Content-Type": "application/x-www-form-urlencoded"}, data=b"grant_type=client_credentials")
    if st != 200:
        raise Fail("token request failed", status=st)
    try:  # never include the response text; it may contain a secret
        tok = json.loads(txt)["access_token"]
    except (ValueError, TypeError, KeyError):
        raise Fail("token response was not JSON with an access_token", status=st) from None
    if not isinstance(tok, str) or not tok.strip():
        raise Fail("token response had an empty or invalid access_token", status=st)
    fd = os.open(TOKEN_FILE, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        f.write(tok)
    os.chmod(TOKEN_FILE, 0o600)
    return tok


def token():
    try:
        with open(TOKEN_FILE) as f:
            t = f.read().strip()
        if t:
            return t
    except FileNotFoundError:
        pass
    return renew_token()


def _ints(o):
    """from/until must be integers (ms) or relative strings; coerce floats."""
    if isinstance(o, dict):
        return {k: (int(v) if k in ("from", "until", "start_time", "end_time") and isinstance(v, float) else _ints(v)) for k, v in o.items()}
    if isinstance(o, list):
        return [_ints(x) for x in o]
    return o


def _pace(method, path):
    """Space record queries (POST to exactly a RECORD_POST path); nothing else waits."""
    if method != "POST" or path not in RECORD_POST:
        return
    try:
        with open(PACE_FILE) as f:
            last = float(f.read())
    except Exception:
        last = 0.0
    wait = RECORD_GAP_S - (time.time() - last)
    if wait > 0:
        time.sleep(wait)
    fd = os.open(PACE_FILE, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        f.write(str(time.time()))


def wait_for_recovery():
    """Poll GET /extrahop every 30 s until 200. Returns seconds waited, or raises."""
    t0 = time.time()
    while time.time() - t0 < OUTAGE_MAX_S:
        time.sleep(OUTAGE_POLL_S)
        try:
            st, _ = _raw("GET", "/api/v1/extrahop", headers={"Authorization": "Bearer " + token()}, timeout=30)
            if st == 200:
                return int(time.time() - t0)
        except Fail:
            pass
    raise Fail("console did not recover within %d s" % OUTAGE_MAX_S)


def _get_ok(p):
    """A READ_GET entry itself or a path beneath it (whole segments only; call() rejects '..')."""
    return any(p == a or p.startswith(a + "/") for a in READ_GET)


def call(method, path, body=None):
    p = path.split("?")[0]
    if not p.startswith("/") or ".." in p or "//" in p or "\\" in p or "%" in p:
        raise Fail("path not on the read-only allow-list", path=p)
    if method == "GET" and not _get_ok(p):
        raise Fail("path not on the read-only allow-list", path=p)
    if method == "POST" and p not in READ_POST:
        raise Fail("path not on the read-only allow-list", path=p)
    body = _ints(body)
    renewed = False
    r429 = 0
    while True:
        _pace(method, p)
        st, txt = _raw(method, "/api/v1" + path, body=body,
                       headers={"Authorization": "Bearer " + token(), "Content-Type": "application/json",
                                "Accept": "application/json"})
        if st == 401 and not renewed:
            renewed = True
            renew_token()
            continue
        if st == 429 and r429 < RETRIES_429:
            r429 += 1
            time.sleep(RECORD_GAP_S + 1)
            continue
        if st == 429:
            raise Fail("rate-limited, not queried", status=429, coverage="rate-limited, not queried")
        if st >= 500:
            waited = wait_for_recovery()
            raise Fail("console returned %d; recovered after %d s. Narrow the query before retrying; do not read this as empty" % (st, waited),
                       status=st, outage_seconds=waited)
        try:
            j = json.loads(txt)
        except ValueError:
            j = txt[:300]
        return st, j


def _rows(j):
    if isinstance(j, list):
        return j
    if isinstance(j, dict):
        for k in ("detections", "records", "results"):
            if isinstance(j.get(k), list):
                return j[k]
    return []


def detections(body, cap=2000, page=200):
    """Paged detection search. from/until select on MODIFICATION time, so also filter on
    start_time/end_time client-side against the same window."""
    body = dict(body)
    f, u = body.get("from"), body.get("until")
    now = int(time.time() * 1000)
    def ms(v, default):
        if v is None:
            return default
        # ExtraHop convention: 0 = now; negative = relative to now (default unit ms, or a
        # unit suffix such as "-30m"); positive = absolute epoch ms.
        units = {"ms": 1, "s": 1000, "m": 60000, "h": 3600000, "d": 86400000, "w": 604800000}
        orig = v
        if isinstance(v, str):
            s = v.strip()
            unit = next((k for k in ("ms", "s", "m", "h", "d", "w") if s.endswith(k)), "")
            try:
                n = float(s[:len(s) - len(unit)])
            except ValueError:
                raise Fail("unsupported from/until value", value=v)
            if unit and n >= 0:
                raise Fail("unsupported from/until value", value=v)
            v = n * units[unit or "ms"]
        elif isinstance(v, bool) or not isinstance(v, (int, float)):
            raise Fail("unsupported from/until value", value=v)
        if v != v or v in (float("inf"), float("-inf")):
            raise Fail("unsupported from/until value", value=orig)
        return now if v == 0 else int(now + v if v < 0 else v)
    lo, hi = ms(f, 0), ms(u, now)
    out, offset, capped = [], 0, False
    while True:
        body.update(limit=page, offset=offset)
        st, j = call("POST", "/detections/search", body)
        if st != 200:
            raise Fail("detections search failed", status=st, detail=j)
        rows = _rows(j)
        out += rows
        if len(rows) < page:
            break
        offset += page
        if len(out) >= cap:
            capped = True
            break
    kept = [d for d in out if (d.get("end_time") or d.get("start_time") or 0) >= lo and (d.get("start_time") or 0) <= hi]
    return dict(window_ms=[lo, hi], fetched=len(out), in_window=len(kept), dropped_out_of_window=len(out) - len(kept),
                capped=capped, cap=cap, detections=kept)


def probe():
    now = int(time.time() * 1000)
    res = {}
    def t(name, method, path, body=None):
        try:
            st, j = call(method, path, body)
            res[name] = dict(status=st, ok=(st == 200), detail=None if st == 200 else (j if isinstance(j, str) else j.get("error_message") if isinstance(j, dict) else None))
            return j
        except Fail as e:
            res[name] = dict(ok=False, **e.info)
    j = None
    try:
        st, j = call("GET", "/extrahop")
        res["platform"] = dict(status=st, ok=st == 200, platform=j.get("platform") if isinstance(j, dict) else None,
                               version=j.get("version") if isinstance(j, dict) else None)
    except Fail as e:
        res["platform"] = dict(ok=False, **e.info)
    t("detections", "POST", "/detections/search", dict(**{"from": now - 86400000, "until": now}, limit=1))
    nets = None
    try:
        st, nets = call("GET", "/networks")
    except Fail:
        pass
    if isinstance(nets, list) and nets and isinstance(nets[0], dict) and nets[0].get("id") is not None:
        t("metrics", "POST", "/metrics/total", dict(cycle="auto", **{"from": "-1h"}, until=0, metric_category="net",
          metric_specs=[dict(name="bytes")], object_type="network", object_ids=[nets[0]["id"]]))
    elif isinstance(nets, list) and nets:
        res["metrics"] = dict(ok=False, error="networks response had no usable id")
    else:
        res["metrics"] = dict(ok=False, error="no networks returned")
    t("records_legacy", "POST", "/records/search", dict(types=["~http"], **{"from": -3600000}, limit=1))
    t("records_eql", "POST", "/search/eql/records", dict(eql='userAgent ~ "x" | limit 1', **{"from": "-1h"}, limit=1))
    return res


def _arg(args, i, what):
    if len(args) <= i or not args[i]:
        raise Fail("missing argument: %s" % what)
    return args[i]


def _body(raw):
    """Parse a JSON object from a string or @file."""
    if raw.startswith("@"):
        try:
            with open(raw[1:]) as f:
                body = json.load(f)
        except OSError as e:
            raise Fail("cannot read body file (%s)" % type(e).__name__, file=raw[1:]) from None
        except ValueError:
            raise Fail("body file is not valid JSON", file=raw[1:]) from None
    else:
        try:
            body = json.loads(raw)
        except ValueError:
            raise Fail("body is not valid JSON") from None
    if not isinstance(body, dict):
        raise Fail("body must be a JSON object")
    return body


def main(argv):
    if len(argv) < 2:
        print(__doc__)
        return 2
    cmd = argv[1]
    try:
        if cmd == "probe":
            out = probe()
        elif cmd == "get":
            st, j = call("GET", _arg(argv, 2, "PATH"))
            out = dict(status=st, body=j)
        elif cmd == "post":
            path, body = _arg(argv, 2, "PATH"), _body(_arg(argv, 3, "JSON"))
            st, j = call("POST", path, body)
            out = dict(status=st, body=j)
            lim = body.get("limit")
            if isinstance(j, dict) and isinstance(j.get("summary"), list) and isinstance(lim, (int, float)) and not isinstance(lim, bool) and lim > 0 and len(j["summary"]) >= lim:
                out["truncated"] = True
                out["note"] = "aggregation rows == limit; narrow the filter and mark truncated in Coverage"
        elif cmd == "detections":
            args, cap = list(argv), 2000
            if "--cap" in args:
                i = args.index("--cap")
                v = _arg(args, i + 1, "--cap N")
                try:
                    cap = int(v)
                except ValueError:
                    raise Fail("--cap must be a positive integer", value=v) from None
                if cap < 1:
                    raise Fail("--cap must be a positive integer", value=v)
                del args[i:i + 2]
            out = detections(_body(_arg(args, 2, "JSON")), cap=cap)
        elif cmd == "close":
            for p in (TOKEN_FILE, PACE_FILE):
                try:
                    os.remove(p)
                except FileNotFoundError:
                    pass
            out = dict(closed=True)
        else:
            print(__doc__)
            return 2
        print(json.dumps(out))
        return 0
    except Fail as e:
        print(json.dumps(e.info))
        return 1
    except Exception as e:  # last resort: class name only; the message could carry a token
        out = dict(error="internal error", type=type(e).__name__)
        if isinstance(e, OSError) and isinstance(e.filename, str):
            out["file"] = e.filename  # a local path, not a secret
        print(json.dumps(out))
        return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
