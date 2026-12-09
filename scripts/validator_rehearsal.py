#!/usr/bin/env python3
"""Run STILTS taplint against a local stand-in built from saved VOSI documents.

    validator_rehearsal.py VOSI_PREFIX --stages "TMV TME CPV CAP AVV UUC" [--timeout 180]

Two uses:
  - validate an archive's VOSI documents offline (the document stages above), at no cost
    to the archive: the taplint output is a real check of the saved documents;
  - see what a stage would send before anyone points it at a live service.

VOSI_PREFIX is the common path prefix of the documents saved by `vo_probe.py vosi`, e.g.
  $IVOA_DOCTOR_WORK/vosi/archive.example.org_tap_
(the script appends capabilities.xml, tables.xml, availability.xml, examples.xml; if a
tables-detail-max.xml copy exists it is served for /tables, since it has the columns).

What it does:
  1. copies those documents, rewriting every accessURL and example link to point at
     127.0.0.1, so that taplint cannot follow them back to the real service;
  2. serves the copies from a local HTTP server that logs every request it receives;
  3. runs taplint against that server with all non-local traffic sent to a dead proxy,
     so nothing can reach the archive (or anywhere else) even if a URL was missed;
  4. prints the requests taplint made, per path, and any queries it tried to submit.

Nothing is sent to the archive. The stand-in answers metadata requests only; queries get
HTTP 404. So for metadata stages the request list is exact, and for query stages it shows
which endpoints are hit and the first queries attempted, not the full count (taplint gives
up on a stage when its first queries fail).

Why this exists: taplint does not pass through vo_net.py (no off-limits list, no rate limit,
its own User-Agent), it follows the access URLs it finds in /capabilities, and some stages
that sound like metadata checks submit queries (EXA runs every example query). Rehearse a
stage set here before pointing it at a production service.
"""
from __future__ import annotations

import argparse
import collections
import http.server
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import threading

DOCS = ("capabilities", "tables", "availability", "examples")


def free_port() -> int:
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


def rewrite(text: str, base: str, kind: str) -> tuple[str, int]:
    """Point service URLs at the stand-in. XML namespace and schema URLs are left alone."""
    n = 0

    def host_swap(url: str) -> str:
        nonlocal n
        n += 1
        return re.sub(r"^https?://[^/\s\"'<>]+", base, url)

    if kind == "capabilities":
        text = re.sub(r"(<accessURL[^>]*>)\s*(https?://[^<\s]+)\s*(</accessURL>)",
                      lambda m: m.group(1) + host_swap(m.group(2)) + m.group(3), text)
    elif kind == "examples":
        text = re.sub(r"((?:href|resource|src)\s*=\s*[\"'])(https?://[^\"']+)",
                      lambda m: m.group(1) + host_swap(m.group(2)), text)
    return text, n


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("prefix", help="path prefix of the saved VOSI documents")
    ap.add_argument("--stages", required=True, help='taplint stages, e.g. "TMV TME CPV CAP AVV UUC"')
    ap.add_argument("--timeout", type=int, default=180, help="seconds before taplint is stopped")
    ap.add_argument("--extra", default="", help="extra taplint parameters, e.g. 'tables=ivoa.obscore maxtable=1'")
    ap.add_argument("--out", help="directory for the taplint output and request log "
                                  "(default: $IVOA_DOCTOR_WORK/rehearsal or ./rehearsal)")
    a = ap.parse_args()
    a.prefix = os.path.expandvars(a.prefix)

    if not shutil.which("stilts"):
        print("stilts not found on PATH; nothing to rehearse.")
        return 2

    out = a.out or os.path.join(os.environ.get("IVOA_DOCTOR_WORK", "."), "rehearsal")
    os.makedirs(out, exist_ok=True)
    port = free_port()
    base = f"http://127.0.0.1:{port}"
    root = tempfile.mkdtemp(prefix="ivoa-doctor-standin-")
    served = {}
    for d in DOCS:
        src = f"{a.prefix}{d}.xml"
        if d == "tables" and os.path.exists(f"{a.prefix}tables-detail-max.xml"):
            src = f"{a.prefix}tables-detail-max.xml"
            print("  tables: serving the detail=max copy (it has the columns)")
        if not os.path.exists(src):
            print(f"  (no saved {d} document at {src}; the stand-in will answer 404 for it)")
            continue
        with open(src, encoding="utf-8", errors="replace") as fh:
            text, n = rewrite(fh.read(), base, d)
        dst = os.path.join(root, d)
        with open(dst, "w", encoding="utf-8") as fh:
            fh.write(text)
        served[d] = dst
        if n:
            print(f"  {d}: {n} URL(s) repointed at the stand-in")

    requests: list[tuple[str, str, str, str]] = []

    class Handler(http.server.BaseHTTPRequestHandler):
        def _which(self) -> str | None:
            seg = self.path.split("?")[0].rstrip("/").rsplit("/", 1)[-1].lower()
            for key, frag in (("capabilities", "capabilit"), ("tables", "table"),
                              ("availability", "availab"), ("examples", "example")):
                if frag in seg:
                    return key
            return None

        def _serve(self, body_text: str = "") -> None:
            requests.append((self.command, self.path, self.headers.get("User-Agent", ""), body_text))
            key = self._which() if self.command == "GET" else None
            if key and key in served:
                data = open(served[key], "rb").read()
                self.send_response(200)
                self.send_header("Content-Type", "text/html" if key == "examples" else "text/xml")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)
            else:
                self.send_error(404, "stand-in: not served")

        def do_GET(self) -> None:  # noqa: N802
            self._serve()

        def do_POST(self) -> None:  # noqa: N802
            n = int(self.headers.get("Content-Length") or 0)
            self._serve(self.rfile.read(n).decode("utf-8", "replace"))

        do_DELETE = do_GET  # noqa: N815
        do_HEAD = do_GET  # noqa: N815

        def log_message(self, *args) -> None:
            pass

    srv = http.server.ThreadingHTTPServer(("127.0.0.1", port), Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()

    # Port 9 (discard) on localhost: any non-local request fails at once. Java exempts
    # localhost and 127.* from proxying by default, so the stand-in stays reachable.
    cmd = ["stilts",
           "-Dhttp.proxyHost=127.0.0.1", "-Dhttp.proxyPort=9",
           "-Dhttps.proxyHost=127.0.0.1", "-Dhttps.proxyPort=9",
           "taplint", f"tapurl={base}/tap", f"stages={a.stages}", "report=EWISF", "maxrepeat=1000"]
    cmd += a.extra.split()
    log_path = os.path.join(out, "taplint-rehearsal-" + re.sub(r"\W+", "-", a.stages.strip()) + ".txt")
    print(f"rehearsing: taplint stages={a.stages!r} {a.extra}".rstrip())
    timed_out = False
    with open(log_path, "w") as fh:
        proc = subprocess.Popen(cmd, stdout=fh, stderr=subprocess.STDOUT)
        try:
            proc.wait(timeout=a.timeout)
        except subprocess.TimeoutExpired:
            timed_out = True
            proc.kill()
            proc.wait()
    srv.shutdown()
    shutil.rmtree(root, ignore_errors=True)

    by_path = collections.Counter((m, p.split("?")[0]) for m, p, _, _ in requests)
    print(f"requests taplint sent to the stand-in: {len(requests)}"
          + ("  (taplint was stopped at the timeout; the list is incomplete)" if timed_out else ""))
    for (m, p), n in sorted(by_path.items(), key=lambda kv: -kv[1]):
        print(f"  {n:4d}  {m} {p}")
    agents = sorted({ua for _, _, ua, _ in requests})
    if agents:
        print("User-Agent sent: " + "; ".join(agents))
    queries = []
    for m, p, _, body in requests:
        blob = (p.split("?", 1)[1] if "?" in p else "") + "&" + body
        hit = re.search(r"(?:^|&)QUERY=([^&]*)", blob, re.I)
        if hit:
            from urllib.parse import unquote_plus
            queries.append(" ".join(unquote_plus(hit.group(1)).split()))
    stage_q = 0
    try:
        with open(log_path, encoding="utf-8", errors="replace") as fh:
            stage_q = sum(1 for line in fh if re.match(r"I-[A-Z]{3}-QSUB", line))
    except OSError:
        pass
    if queries or stage_q:
        print(f"query submissions: {max(len(queries), stage_q)} seen "
              "(a lower bound: the stand-in cannot answer queries, so taplint stops early)")
        for q in queries[:15]:
            print("  | " + q[:200])
        print("  => this stage set queries the service. It is not metadata-only.")
    else:
        print("no query submissions seen: this stage set made metadata requests only.")
    try:
        with open(log_path, encoding="utf-8", errors="replace") as fh:
            lines = fh.read().split("\n")
        kinds = collections.Counter(re.sub(r"-\d+$", "", ln.split(" ", 1)[0]) for ln in lines if re.match(r"[EW]-[A-Z]{3}-", ln))
        if kinds:
            print("validator messages by code (leads to confirm in the standard's text, not findings):")
            for code, n in kinds.most_common(12):
                first = next(ln for ln in lines if ln.startswith(code))
                print(f"  {n:5d}  {code}  e.g. {first[:150]}")
        for ln in lines:
            if ln.startswith("Totals:"):
                print(ln)
    except OSError:
        pass
    work = os.environ.get("IVOA_DOCTOR_WORK", "")
    shown = log_path.replace(work, "$IVOA_DOCTOR_WORK", 1) if work and log_path.startswith(work) else log_path
    print(f"taplint output: {shown}")
    with open(os.path.join(out, "rehearsal-requests.txt"), "a") as fh:
        fh.write(f"# stages={a.stages} {a.extra}\n")
        for m, p, ua, body in requests:
            fh.write(f"{m} {p}  UA={ua}  {body[:300]}\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
