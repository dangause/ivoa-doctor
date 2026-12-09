"""Shared HTTP layer for ivoa-doctor. Deliberately gentle.

Every request made by the ivoa-doctor scripts goes through fetch(), which:

- refuses hosts listed as off limits (config/off-limits-hosts.txt in the skill,
  off-limits-hosts.txt in the work directory, IVOA_DOCTOR_OFF_LIMITS in the
  environment), including when a redirect leads to one;
- waits so that requests to one host are at least MIN_INTERVAL seconds apart,
  across separate script invocations (state is kept in the work directory);
- enforces a per-host request budget for the run;
- sends a generic User-Agent carrying the IVOA "(IVOA-test)" operational marker
  (IVOA Note "Operational Identification of Software Components", softid 1.0),
  so operators can filter this traffic out of their usage statistics;
- enforces a total deadline, not just a socket timeout;
- streams the body to disk and appends one line to requests.jsonl, which is the
  evidence trail the report cites.

Standard library only.
"""

from __future__ import annotations

import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path

USER_AGENT = "ivoa-doctor/1.0 (IVOA-test)"
DEFAULT_TIMEOUT = 60.0
MIN_INTERVAL = float(os.environ.get("IVOA_DOCTOR_MIN_INTERVAL", "2.0"))
HOST_BUDGET = int(os.environ.get("IVOA_DOCTOR_HOST_BUDGET", "150"))
HOST_BUDGET_WARN = 60
# Document servers, not archives: still rate limited, but a standards check legitimately
# needs a few requests per document, so the budget is larger.
DOC_HOSTS = {"www.ivoa.net", "ivoa.net", "wiki.ivoa.net", "github.com", "raw.githubusercontent.com"}
DOC_HOST_BUDGET = 800
MAX_BYTES = 300 * 1024 * 1024

SKILL_DIR = Path(__file__).resolve().parent.parent


class OffLimits(Exception):
    pass


class BudgetExceeded(Exception):
    pass


def work_dir() -> Path:
    d = Path(os.environ.get("IVOA_DOCTOR_WORK", "ivoa-doctor-work")).expanduser().resolve()
    d.mkdir(parents=True, exist_ok=True)
    return d


def _read_host_list(path: Path) -> dict[str, str]:
    out: dict[str, str] = {}
    if not path.is_file():
        return out
    for line in path.read_text(encoding="utf-8").splitlines():
        entry, _, reason = line.partition("#")
        entry = entry.strip().lower()
        if entry:
            out[entry] = reason.strip()
    return out


def off_limits() -> dict[str, str]:
    """host -> reason, merged from the skill config, the work dir and the environment."""
    hosts = _read_host_list(SKILL_DIR / "config" / "off-limits-hosts.txt")
    hosts.update(_read_host_list(work_dir() / "off-limits-hosts.txt"))
    for h in os.environ.get("IVOA_DOCTOR_OFF_LIMITS", "").split(","):
        if h.strip():
            hosts[h.strip().lower()] = "set in IVOA_DOCTOR_OFF_LIMITS for this run"
    return hosts


def check_host(url: str) -> str:
    host = (urllib.parse.urlparse(url).hostname or "").lower()
    if not host:
        raise ValueError(f"no host in URL: {url!r}")
    for entry, reason in off_limits().items():
        if host == entry or host.endswith("." + entry):
            raise OffLimits(
                f"OFF LIMITS: {host} is listed as not to be contacted ({reason or 'no reason recorded'}). "
                "Work from the registry and documentation only, and say so in the report."
            )
    return host


class _GuardedRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        check_host(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _state_path() -> Path:
    return work_dir() / ".host-state.json"


def _load_state() -> dict:
    try:
        return json.loads(_state_path().read_text())
    except Exception:
        return {}


def _save_state(state: dict) -> None:
    tmp = _state_path().with_suffix(".tmp")
    tmp.write_text(json.dumps(state))
    tmp.replace(_state_path())


def _throttle(host: str) -> int:
    """Sleep if needed; return the running request count for this host."""
    state = _load_state()
    rec = state.get(host, {"last": 0.0, "count": 0})
    budget = DOC_HOST_BUDGET if host in DOC_HOSTS else HOST_BUDGET
    if rec["count"] >= budget:
        raise BudgetExceeded(
            f"request budget for {host} reached ({budget} requests in this work directory). "
            "Stop and write up what you have; if more probes are truly needed, explain why to the "
            "user and raise IVOA_DOCTOR_HOST_BUDGET."
        )
    wait = rec["last"] + MIN_INTERVAL - time.time()
    if wait > 0:
        time.sleep(wait)
    rec["last"] = time.time()
    rec["count"] += 1
    state[host] = rec
    _save_state(state)
    if rec["count"] == HOST_BUDGET_WARN and host not in DOC_HOSTS:
        print(
            f"[vo_net] note: {HOST_BUDGET_WARN} requests sent to {host} so far in this run. "
            "Check that the remaining probes are needed.",
            file=sys.stderr,
        )
    return rec["count"]


@dataclass
class Result:
    url: str
    method: str
    status: int | None = None
    headers: dict = field(default_factory=dict)
    path: Path | None = None
    nbytes: int = 0
    elapsed: float = 0.0
    error_kind: str | None = None  # timeout | connection | http | too_large | None
    error: str | None = None
    final_url: str | None = None
    seq: int = 0

    @property
    def ok(self) -> bool:
        return self.error_kind is None and self.status is not None and 200 <= self.status < 300

    @property
    def content_type(self) -> str:
        return self.headers.get("content-type", "")

    def text(self, limit: int | None = None) -> str:
        if not self.path or not self.path.is_file():
            return ""
        with open(self.path, "rb") as fh:
            data = fh.read() if limit is None else fh.read(limit)
        return data.decode("utf-8", errors="replace")

    def describe(self) -> str:
        if self.error_kind == "timeout":
            return f"TIMEOUT after {self.elapsed:.0f}s (not a negative result: record as 'not determined')"
        if self.error_kind == "connection":
            return f"CONNECTION ERROR: {self.error}"
        if self.error_kind == "too_large":
            return f"ABORTED: body exceeded {MAX_BYTES} bytes"
        return f"HTTP {self.status} {self.content_type or '(no content-type)'} {self.nbytes} bytes in {self.elapsed:.1f}s"


def shown(path) -> str:
    """A path as printed and logged: relative to the work directory, so that reports and
    logs carry no home-directory names. Paste it into a shell as is ($IVOA_DOCTOR_WORK is set)."""
    if path is None:
        return ""
    try:
        return "$IVOA_DOCTOR_WORK/" + str(Path(path).resolve().relative_to(work_dir().resolve()))
    except (ValueError, OSError):
        return str(path)


def log_request(entry: dict) -> None:
    with open(work_dir() / "requests.jsonl", "a", encoding="utf-8") as fh:
        fh.write(json.dumps(entry, ensure_ascii=False) + "\n")


def fetch(
    url: str,
    *,
    data: dict | bytes | None = None,
    method: str | None = None,
    headers: dict | None = None,
    timeout: float = DEFAULT_TIMEOUT,
    out: Path | None = None,
    follow_redirects: bool = True,
    note: str = "",
) -> Result:
    """One HTTP request. Never raises for HTTP or network errors; returns a Result.

    Raises OffLimits or BudgetExceeded, which callers should let end the program.
    """
    host = check_host(url)
    seq = _throttle(host)
    body = None
    if isinstance(data, dict):
        body = urllib.parse.urlencode(data).encode()
    elif data is not None:
        body = data
    method = method or ("POST" if body is not None else "GET")
    hdrs = {"User-Agent": USER_AGENT, "Accept": "*/*"}
    if body is not None and isinstance(data, dict):
        hdrs["Content-Type"] = "application/x-www-form-urlencoded"
    hdrs.update(headers or {})
    req = urllib.request.Request(url, data=body, method=method, headers=hdrs)
    opener = urllib.request.build_opener(_GuardedRedirect() if follow_redirects else _NoRedirect())
    res = Result(url=url, method=method, seq=seq)
    if out is None:
        out = work_dir() / "raw" / f"{int(time.time() * 1000)}-{host}.bin"
    out.parent.mkdir(parents=True, exist_ok=True)
    start = time.time()
    deadline = start + timeout
    resp = None
    try:
        try:
            resp = opener.open(req, timeout=min(timeout, 60))
        except urllib.error.HTTPError as e:  # non-2xx still has a body worth keeping
            resp = e
        res.status = getattr(resp, "status", None) or resp.getcode()
        res.headers = {k.lower(): v for k, v in resp.headers.items()}
        res.final_url = resp.geturl() if hasattr(resp, "geturl") else url
        with open(out, "wb") as fh:
            while True:
                if time.time() > deadline:
                    res.error_kind = "timeout"
                    res.error = f"total deadline of {timeout:.0f}s exceeded while reading body"
                    break
                chunk = resp.read(65536)
                if not chunk:
                    break
                fh.write(chunk)
                res.nbytes += len(chunk)
                if res.nbytes > MAX_BYTES:
                    res.error_kind = "too_large"
                    break
        res.path = out
        if res.error_kind is None and not (200 <= res.status < 400):
            res.error_kind = "http"
            res.error = f"HTTP {res.status}"
    except OffLimits:
        raise
    except Exception as e:  # timeouts, DNS, TLS, resets
        text = f"{type(e).__name__}: {e}"
        res.error = text
        res.error_kind = "timeout" if "timed out" in text.lower() or "timeout" in text.lower() else "connection"
    finally:
        try:
            if resp is not None:
                resp.close()
        except Exception:
            pass
    res.elapsed = time.time() - start
    log_request(
        {
            "ts": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(start)),
            "host": host,
            "seq": seq,
            "method": method,
            "url": url,
            "params": data if isinstance(data, dict) else None,
            "status": res.status,
            "content_type": res.content_type,
            "bytes": res.nbytes,
            "elapsed_s": round(res.elapsed, 2),
            "error_kind": res.error_kind,
            "error": res.error,
            "saved": (shown(res.path).replace("$IVOA_DOCTOR_WORK/", "", 1) if res.path else None),
            "note": note,
        }
    )
    return res


def die_on_guard(fn):
    """Decorator for CLI mains: print guard refusals plainly and exit 3."""

    def wrapper(*a, **kw):
        try:
            return fn(*a, **kw)
        except (OffLimits, BudgetExceeded) as e:
            print(str(e), file=sys.stderr)
            sys.exit(3)

    return wrapper
