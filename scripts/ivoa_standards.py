#!/usr/bin/env python3
"""Establish which IVOA documents are current, from primary sources, at run time.

Three sources are combined because none is sufficient alone:

  index    https://www.ivoa.net/documents/  The official list: current Recommendation
           and "in progress" version of each document. Hand-maintained HTML; it can lag
           behind work that is happening on GitHub.
  landing  https://www.ivoa.net/documents/<Name>/  Title block of the latest version in
           the document repository: version, status, date, errata, links to PDF/HTML.
  github   github.com/ivoa-std/<Name> (and github.com/ivoa/<Name>)  The working source.
           The ivoatex Makefile carries DOCVERSION, DOCDATE and DOCTYPE; the commit feed
           shows how recently the text moved.

Commands
  index [PATTERN]        list documents from the index (optionally filtered, case-insensitive)
  status NAME [NAME...]  full currency picture for a document: index + landing + github
  repo NAME              github view only (Makefile fields, recent commits, tags)
  text NAME [--date YYYYMMDD | --github] [--grep REGEX]
                         download the spec text (PDF -> text, or the .tex source) into the
                         work directory and print where it is, with an outline of headings
  errata NAME [--grep REGEX]
                         list a Recommendation's errata (accepted, rejected, proposed) from the
                         wiki page its landing page links to, and save each accepted one as text
  vocab NAME             list an IVOA vocabulary (e.g. datalink/core, product-type) with
                         preliminary/deprecated flags, from https://www.ivoa.net/rdf/
  snapshot [NAME...]     rewrite references/standards-snapshot.md with today's date

Standard library only (plus the `pdftotext` program for PDFs, if installed).
"""

from __future__ import annotations

import argparse
import html
import json
import os
import re
import shutil
import subprocess
import sys
import time
import urllib.parse
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import vo_net  # noqa: E402

INDEX_URL = "https://www.ivoa.net/documents/"
DOC_BASE = "https://www.ivoa.net/documents/"
RDF_BASE = "https://www.ivoa.net/rdf/"
GITHUB_ORGS = ("ivoa-std", "ivoa")

STATUS_NAMES = {
    "rec": "REC",
    "pr": "PR",
    "wd": "WD",
    "note": "NOTE",
    "pen": "PEN",
    "en": "EN",
    "ucd-en": "EN",
    "ucd-pen": "PEN",
    "rfc": "RFC-page",
}
STATUS_LONG = {
    "REC": "Recommendation",
    "PR": "Proposed Recommendation",
    "WD": "Working Draft",
    "NOTE": "Note",
    "PEN": "Proposed Endorsed Note",
    "EN": "Endorsed Note",
}

# Documents that usually matter when assessing an archive's services. This is only a
# list of names to look up; versions and statuses are never stored here.
SNAPSHOT_DEFAULT = [
    "TAP", "ADQL", "TAPRegExt", "UWS", "VOSI", "DALI", "VOTable",
    "ObsCore", "ObsCoreExtensionForRadioData", "ObsCoreTimeExtension", "HighEnergyObsCoreExt", "CAOM",
    "DataLink", "SODA", "SIA", "SSA", "SLAP", "ConeSearch", "SCS2", "HiPS", "MOC",
    "EPNTAP", "ObsLocTAP", "ObjObsSAP",
    "RegTAP", "VOResource", "VODataService", "SimpleDALRegExt", "RegistryInterface",
    "IVOAIdentifiers", "StandardsRegExt",
    "UCD", "VOUnits", "Vocabularies", "SSO", "AuthVO", "MIVOT", "ProvenanceDM",
    "softid", "TableReg", "DataLinkImp", "RadioVOImp", "caproles", "discovercollections",
    "udf-catalogue", "DataOrigin",
]


def cache_dir() -> Path:
    d = vo_net.work_dir() / "standards"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _clean(s: str) -> str:
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", s))).strip()


# ----------------------------------------------------------------------------- index


def fetch_index(refresh: bool = False) -> str:
    path = cache_dir() / "documents-index.html"
    if refresh or not path.is_file() or time.time() - path.stat().st_mtime > 6 * 3600:
        r = vo_net.fetch(INDEX_URL, out=path, timeout=90, note="IVOA documents index")
        if not r.ok:
            sys.exit(f"could not fetch {INDEX_URL}: {r.describe()}")
    return path.read_text(encoding="utf-8", errors="replace")


def _doc_key_from_href(href: str) -> tuple[str, str]:
    """(document short name, yyyymmdd or '') guessed from a link in the index."""
    h = href.split("#")[0].split("?")[0]
    date = ""
    m = re.search(r"(?<!\d)((?:19|20)\d{6})(?!\d)", h)
    if m:
        date = m.group(1)
    parts = [p for p in h.strip("/").split("/") if p and p not in ("index.html", "..", ".")]
    parts = [p for p in parts if p.lower() not in ("documents", "docroot", "notes", "cover", "latest")
             and not p.lower().startswith(("http:", "https:", "www.ivoa.net"))]
    name = ""
    for p in parts:
        if re.fullmatch(r"(?:19|20)\d{6}", p):
            continue
        cand = re.sub(r"\.(html?|pdf)$", "", p)
        cand = re.sub(r"-?(?:19|20)\d{6}$", "", cand)
        cand = re.sub(r"^(REC|PR|WD|NOTE|PEN|EN)-", "", cand)
        if cand:
            name = cand
            break
    return name, date


def parse_index(text: str) -> list[dict]:
    """One dict per document row. Tolerant of the index's irregular HTML."""
    sections = [(m.start(), _clean(m.group(1))) for m in re.finditer(r"<h[23][^>]*>(.*?)</h[23]>", text, re.S)]
    starts = [m.start() for m in re.finditer(r'<td[^>]*class="doctitle"', text)]
    docs = []
    for i, pos in enumerate(starts):
        end = starts[i + 1] if i + 1 < len(starts) else len(text)
        nxt = re.search(r"<h[23]\b", text[pos:end])
        if nxt:
            end = pos + nxt.start()
        chunk = text[pos:end]
        section = ""
        for spos, sname in sections:
            if spos < pos and sname:
                section = sname
        cells = {"doctitle": "", "versionstable": "", "versionnew": "", "versionold": ""}
        marks = [(m.start(), m.group(1)) for m in re.finditer(r'<td[^>]*class="(doctitle|versionstable|versionnew|versionold)"', chunk)]
        for j, (cpos, cname) in enumerate(marks):
            cend = marks[j + 1][0] if j + 1 < len(marks) else len(chunk)
            if not cells[cname]:
                cells[cname] = chunk[cpos:cend]
        title = _clean(cells["doctitle"])
        tm = re.search(r'href="([^"]*)"', cells["doctitle"])
        title_href = tm.group(1) if tm else ""

        def versions(cell: str) -> list[dict]:
            out = []
            for attrs, label in re.findall(r"<a\s+([^>]*)>(.*?)</a>", cell, re.S):
                href = (re.search(r'href="([^"]*)"', attrs) or [None, ""])[1].strip()
                cls = (re.search(r'class="([^"]*)"', attrs) or [None, ""])[1].strip().lower()
                label = _clean(label)
                if not href or not label:
                    continue
                name, date = _doc_key_from_href(href)
                status = STATUS_NAMES.get(cls, cls.upper())
                if not status:  # some index links carry no status class; the file name often does
                    hm = re.search(r"(?:^|/)(REC|PR|WD|NOTE|PEN|EN)-", href)
                    status = hm.group(1) if hm else "status-not-labelled"
                out.append({"status": status, "version": label, "date": date,
                            "href": href, "name": name})
            return out

        name = _doc_key_from_href(title_href)[0]
        doc = {
            "title": title,
            "name": name,
            "section": section,
            "href": title_href,
            "stable": versions(cells["versionstable"]),
            "in_progress": versions(cells["versionnew"]),
            "history": versions(cells["versionold"]),
        }
        if title:
            docs.append(doc)
    return docs


def _abs(href: str) -> str:
    if href.startswith("http"):
        return href
    if href.startswith("/"):
        return "https://www.ivoa.net" + href
    return DOC_BASE + href


def _fmt_versions(vs: list[dict]) -> str:
    if not vs:
        return "-"
    return ", ".join(f"{v['status']} {v['version']}" + (f" ({v['date'][:4]}-{v['date'][4:6]}-{v['date'][6:]})" if v["date"] else "")
                     for v in vs)


def find_docs(docs: list[dict], pattern: str) -> list[dict]:
    p = pattern.lower()
    exact = [d for d in docs if d["name"].lower() == p]
    if exact:
        return exact
    return [d for d in docs if p in d["name"].lower() or p in d["title"].lower()
            or any(p == v["name"].lower() for v in d["stable"] + d["in_progress"] + d["history"])]


def cmd_index(args) -> None:
    docs = parse_index(fetch_index(args.refresh))
    if args.pattern:
        docs = find_docs(docs, args.pattern)
    if args.json:
        print(json.dumps(docs, indent=1))
        return
    print(f"# IVOA documents index, {INDEX_URL} (fetched {time.strftime('%Y-%m-%d')})")
    print("# name | title | most stable | in progress | section")
    for d in docs:
        print(f"{d['name'] or '?'} | {d['title'][:70]} | {_fmt_versions(d['stable'])} | {_fmt_versions(d['in_progress'])} | {d['section']}")
    print(f"# {len(docs)} rows. The index is hand-maintained: confirm anything you cite with `status NAME`.")


# ----------------------------------------------------------------------------- landing


def fetch_landing(name: str, date: str = "") -> dict | None:
    """Parse the title block of a document landing page in the IVOA doc repository."""
    for base in (DOC_BASE, DOC_BASE + "Notes/"):
        url = f"{base}{name}/" + (f"{date}/" if date else "")
        path = cache_dir() / f"landing-{name}{'-' + date if date else ''}.html"
        r = vo_net.fetch(url, out=path, timeout=45, note=f"landing page {name}")
        if not r.ok:
            continue
        raw = r.text()
        flat = _clean(re.sub(r"<(script|style).*?</\1>", " ", raw, flags=re.S))
        m = re.search(r"Version\s+([\w.\-]+)\s+IVOA\s+(.+?)\s+(\d{1,2}\s+\w+\s+\d{4}|\d{4}-\d{2}-\d{2})", flat)
        if not m:
            continue
        links = {}
        for href, label in re.findall(r'<a[^>]*href="([^"]+)"[^>]*>(.*?)</a>', raw, re.S):
            label = _clean(label).lower()
            if label in ("pdf", "html", "tex") or href.lower().endswith((".pdf", ".tex")):
                key = "pdf" if href.lower().endswith(".pdf") else "tex" if href.lower().endswith(".tex") else label or "html"
                links.setdefault(key, href if href.startswith("http") else (r.final_url or url).rsplit("/", 1)[0] + "/" + href)
        em = re.search(r"Errata\s+(.{0,120}?)\s+Abstract", flat)
        errata_href = re.search(r'href="([^"]*[Ee]rrata[^"]*)"', raw)
        return {
            "url": r.final_url or url,
            "version": m.group(1),
            "status": m.group(2).strip(),
            "date": m.group(3),
            "errata": em.group(1).strip() if em else "",
            "errata_url": errata_href.group(1) if errata_href else "",
            "links": links,
        }
    return None


# ----------------------------------------------------------------------------- github


def _raw(org: str, repo: str, path: str, out: Path):
    return vo_net.fetch(f"https://raw.githubusercontent.com/{org}/{repo}/HEAD/{path}", out=out, timeout=45,
                        note=f"github raw {org}/{repo}/{path}")


def github_view(name: str) -> dict | None:
    """Makefile fields and recent commits, without the rate-limited API."""
    for org in GITHUB_ORGS:
        mk = _raw(org, name, "Makefile", cache_dir() / f"github-{org}-{name}-Makefile")
        if not mk.ok:
            continue
        fields = {}
        for line in mk.text().splitlines():
            m = re.match(r"\s*(DOCNAME|DOCVERSION|DOCDATE|DOCTYPE)\s*=\s*(.*?)\s*$", line)
            if m:
                fields[m.group(1)] = m.group(2)
        feed = vo_net.fetch(f"https://github.com/{org}/{name}/commits.atom", out=cache_dir() / f"github-{org}-{name}-commits.atom",
                            timeout=45, note=f"github commits feed {org}/{name}")
        commits = []
        if feed.ok:
            for upd, title in re.findall(r"<entry>.*?<updated>(.*?)</updated>.*?<title>\s*(.*?)\s*</title>", feed.text(), re.S):
                commits.append((upd, html.unescape(re.sub(r"\s+", " ", title))))
        tags = []
        tg = vo_net.fetch(f"https://github.com/{org}/{name}/tags.atom", out=cache_dir() / f"github-{org}-{name}-tags.atom",
                          timeout=45, note=f"github tags feed {org}/{name}")
        if tg.ok:
            for upd, title in re.findall(r"<entry>.*?<updated>(.*?)</updated>.*?<title>\s*(.*?)\s*</title>", tg.text(), re.S):
                tags.append((upd, html.unescape(title)))
        return {"org": org, "repo": name, "url": f"https://github.com/{org}/{name}", "makefile": fields,
                "commits": commits, "tags": tags}
    return None


def cmd_repo(args) -> None:
    g = github_view(args.name)
    if not g:
        print(f"No ivoatex repository named {args.name!r} found under {', '.join(GITHUB_ORGS)} "
              "(repository names are case-sensitive and usually equal the document short name; "
              "browse https://github.com/orgs/ivoa-std/repositories to find it).")
        return
    _print_github(g)


def _print_github(g: dict, ncommits: int = 6) -> None:
    mk = g["makefile"]
    print(f"github   {g['url']}")
    print(f"         Makefile on default branch: DOCVERSION={mk.get('DOCVERSION', '?')} DOCDATE={mk.get('DOCDATE', '?')} "
          f"DOCTYPE={mk.get('DOCTYPE', '?')}"
          + (f" ({STATUS_LONG.get(mk.get('DOCTYPE', ''), '')})" if mk.get("DOCTYPE") in STATUS_LONG else ""))
    if g["commits"]:
        print(f"         last commit {g['commits'][0][0]}; recent commits:")
        for upd, title in g["commits"][:ncommits]:
            print(f"           {upd[:10]}  {title[:90]}")
    if g["tags"]:
        print("         tags: " + ", ".join(f"{t} ({u[:10]})" for u, t in g["tags"][:6]))


# ----------------------------------------------------------------------------- status


MONTHS = {m: i for i, m in enumerate(["january", "february", "march", "april", "may", "june", "july", "august", "september",
                                      "october", "november", "december"], 1)}


def _ymd(date: str) -> str:
    """'14 June 2024' or '2024-06-14' -> '20240614' ('' if unparseable)."""
    m = re.match(r"(\d{4})-(\d{2})-(\d{2})", date or "")
    if m:
        return "".join(m.groups())
    m = re.match(r"(\d{1,2})\s+(\w+)\s+(\d{4})", date or "")
    if m and m.group(2).lower() in MONTHS:
        return f"{m.group(3)}{MONTHS[m.group(2).lower()]:02d}{int(m.group(1)):02d}"
    return ""


def status_one(name: str, docs: list[dict]) -> dict:
    hits = find_docs(docs, name)
    real = hits[0]["name"] if hits and hits[0]["name"] else name
    landing = fetch_landing(real)
    # The undated landing URL does not always show the newest published version (the index
    # can list a later dated one). When it does not, fetch that dated page as well.
    newer = None
    if landing:
        have = _ymd(landing["date"])
        cands = [v for d in hits for v in d["stable"] + d["in_progress"] + d["history"] if v["date"] and v["name"].lower() == real.lower()]
        best = max(cands, key=lambda v: v["date"]) if cands else None
        if best and have and best["date"] > have:
            newer = fetch_landing(real, best["date"])
            if newer:
                newer["index_entry"] = best
    gh = github_view(real) or (github_view(name) if hits and real != name else None)
    return {"query": name, "index": hits, "landing": landing, "newer": newer, "github": gh}


def _newest(vs: list[dict]) -> dict | None:
    dated = [v for v in vs if v["date"]]
    return max(dated, key=lambda v: v["date"]) if dated else (vs[0] if vs else None)


def print_status(s: dict) -> None:
    print(f"== {s['query']}")
    if not s["index"]:
        print("index    not found in the documents index (try `index PATTERN`; Notes are listed by title)")
    for d in s["index"][:3]:
        print(f"index    {d['title'][:90]}  [{d['section']}]")
        print(f"         most stable: {_fmt_versions(d['stable'])}")
        print(f"         in progress: {_fmt_versions(d['in_progress'])}")
        newest = _newest(d["history"])
        if newest:
            print(f"         newest entry in version history: {_fmt_versions([newest])}  {_abs(newest['href'])}")
    L = s["landing"]
    if L:
        print(f"landing  {L['url']}")
        print(f"         latest in doc repository: version {L['version']}, IVOA {L['status']}, {L['date']}")
        if L["errata"]:
            print(f"         errata: {L['errata']}  {L['errata_url']}")
        if L["links"]:
            print("         formats: " + ", ".join(f"{k}={v}" for k, v in L["links"].items()))
    else:
        print("landing  no landing page found under /documents/<Name>/ or /documents/Notes/<Name>/")
    N = s.get("newer")
    if N:
        print(f"newer    {N['url']}")
        print(f"         version {N['version']}, IVOA {N['status']}, {N['date']}  (listed in the index; newer than the undated landing page)")
        if N["links"]:
            print("         formats: " + ", ".join(f"{k}={v}" for k, v in N["links"].items()))
    if s["github"]:
        _print_github(s["github"])
    else:
        print("github   no repository found by that name under ivoa-std or ivoa")
    # Flag disagreement between the sources, which is where audits go wrong.
    notes = []
    g = s["github"]
    if N and L:
        notes.append(f"The undated landing page shows {L['status']} {L['version']} ({L['date']}) but a later version exists: "
                     f"{N['status']} {N['version']} ({N['date']}). Read the later one with `text NAME --date {_ymd(N['date'])}`.")
    if g and L:
        gv, gt, gd = g["makefile"].get("DOCVERSION"), g["makefile"].get("DOCTYPE"), g["makefile"].get("DOCDATE", "")
        P = N or L
        lt = next((k for k, v in STATUS_LONG.items() if v.lower() == P["status"].lower()), P["status"])
        if gv and (gv != P["version"] or gt != lt or (gd and _ymd(gd) and _ymd(gd) != _ymd(P["date"]))):
            last = g["commits"][0][0][:10] if g["commits"] else "?"
            notes.append(f"GitHub working source says {gt} {gv} ({gd}), last commit {last}; the newest published version is {lt} "
                         f"{P['version']} ({P['date']}). The working source may be ahead of anything published, and deployed services "
                         "often implement an older draft still. Compare a service against each version it could be following, and "
                         "cite the one you read by name, version, status and date.")
    names = {d["section"] for d in s["index"]}
    if len(s["index"]) > 1:
        notes.append(f"The index has {len(s['index'])} rows matching this name (sections: {', '.join(sorted(names))}). "
                     "Index rows are hand-edited and can be inconsistent; trust the landing page and the source over the row.")
    for n in notes:
        print(f"NOTE     {n}")
    print()


def cmd_status(args) -> None:
    docs = parse_index(fetch_index(args.refresh))
    for name in args.names:
        print_status(status_one(name, docs))


# ----------------------------------------------------------------------------- text


def _outline(text: str, limit: int = 120) -> list[str]:
    out = []
    for i, line in enumerate(text.split("\n"), 1):
        s = line.strip()
        if re.search(r"(\. ?){4,}|\s\d+$", s):  # table-of-contents lines
            continue
        if re.match(r"^(\d+(\.\d+){0,3}|[A-Z](\.\d+){0,2}|Appendix [A-Z])[.:]?\s+[A-Za-z][^.]{2,90}$", s) and len(s.split()) <= 14:
            out.append(f"{i}: {re.sub(r'\s+', ' ', s)}")
        elif re.match(r"\\(sub)*section\*?\{", s):
            out.append(f"{i}: {s[:100]}")
    return out[:limit]


def cmd_text(args) -> None:
    name = args.name
    tdir = cache_dir() / "text"
    tdir.mkdir(exist_ok=True)
    if args.github:
        for org in GITHUB_ORGS:
            out = tdir / f"{name}-github-{time.strftime('%Y%m%d')}.tex"
            r = _raw(org, name, f"{name}.tex", out)
            if r.ok:
                text = r.text()
                print(f"source   https://github.com/{org}/{name}/blob/HEAD/{name}.tex (working source, fetched {time.strftime('%Y-%m-%d')})")
                print(f"saved    {vo_net.shown(out)}  ({len(text.split(chr(10)))} lines)")
                break
        else:
            sys.exit(f"no {name}.tex found under {', '.join(GITHUB_ORGS)}; the main file may have another name, check the repository")
    else:
        L = fetch_landing(name, args.date or "")
        if not L:
            sys.exit(f"no landing page for {name} {args.date or ''}; try `status {name}` to see what exists")
        print(f"document {name} version {L['version']}, IVOA {L['status']}, {L['date']}  {L['url']}")
        if L["errata"]:
            print(f"errata   {L['errata']}  {L['errata_url']}  (read these too: accepted errata amend the text)")
        stem = f"{name}-{L['version']}-{re.sub(r'[^0-9A-Za-z]', '', L['date'])}"
        text, out = None, None
        if "pdf" in L["links"] and shutil.which("pdftotext"):
            pdf = tdir / f"{stem}.pdf"
            r = vo_net.fetch(L["links"]["pdf"], out=pdf, timeout=120, note=f"spec PDF {name}")
            if r.ok:
                out = tdir / f"{stem}.txt"
                subprocess.run(["pdftotext", "-layout", str(pdf), str(out)], check=False)
                if out.is_file() and out.stat().st_size > 2000:
                    text = out.read_text(encoding="utf-8", errors="replace")
                    print(f"source   {L['links']['pdf']}")
        if text is None:
            for key in ("html", "tex"):
                if key in L["links"]:
                    out = tdir / f"{stem}.{key}"
                    r = vo_net.fetch(L["links"][key], out=out, timeout=120, note=f"spec {key} {name}")
                    if r.ok:
                        raw = r.text()
                        text = raw if key == "tex" else _clean(raw)
                        if key == "html":
                            out = tdir / f"{stem}.txt"
                            body = re.sub(r"<(script|style).*?</\1>", " ", raw, flags=re.S)
                            body = re.sub(r"</(p|div|h\d|tr|li|pre)>|<br\s*/?>", "\n", body)
                            text = "\n".join(_clean(l) for l in body.splitlines() if _clean(l))
                            out.write_text(text, encoding="utf-8")
                        print(f"source   {L['links'][key]}")
                        break
        if text is None:
            sys.exit("could not obtain readable text (no pdftotext, or no usable format). Formats offered: "
                     + ", ".join(L["links"]) + ". Download one manually into the work directory and read it there.")
        print(f"saved    {vo_net.shown(out)}  ({len(text.split(chr(10)))} lines)")
    if args.grep:
        rx = re.compile(args.grep, re.I)  # always case-insensitive
        lines = text.split("\n")  # newline only: line numbers then match the saved file in an editor
        hits = [i for i, line in enumerate(lines) if rx.search(line)]
        if not hits:
            print(f"no line matches /{args.grep}/")
        last_hi, shown = -1, 0
        for i in hits:
            if shown >= args.max:
                print(f"... {len(hits)} matching lines in all, {args.max} blocks shown; refine the pattern, raise --max, or read the saved file")
                break
            lo, hi = max(0, i - args.context, last_hi), min(len(lines), i + args.context + 1)
            if lo >= hi:
                continue
            if lo > last_hi:
                print(f"--- line {lo + 1}")
                shown += 1
            print("\n".join(lines[lo:hi]))
            last_hi = hi
    elif not args.quiet:
        print("outline  (line: heading) read the relevant section in the saved file before citing it")
        for o in _outline(text):
            print("  " + o)


# ----------------------------------------------------------------------------- errata


def _page_text(raw: str) -> str:
    import html as _html
    m = re.search(r'<div class="patternTopic">(.*?)<div class="patternInfo', raw, re.S)
    body = m.group(1) if m else raw
    body = re.sub(r"<(script|style)\b.*?</\1>|<!--.*?-->", " ", body, flags=re.S | re.I)
    body = re.sub(r"</(p|div|h\d|tr|li|pre|table)>|<br\s*/?>", "\n", body, flags=re.I)
    lines = [re.sub(r"\s+", " ", _html.unescape(re.sub(r"<[^>]+>", " ", l))).strip() for l in body.split("\n")]
    return "\n".join(l for l in lines if l)


def cmd_errata(args) -> None:
    """List a Recommendation's errata and save the text of each accepted one."""
    L = fetch_landing(args.name, args.date or "")
    if not L:
        sys.exit(f"no landing page for {args.name}; try `status {args.name}`")
    print(f"document {args.name} version {L['version']}, IVOA {L['status']}, {L['date']}")
    if not L["errata_url"]:
        print("errata   the landing page links to no errata page. Either there are none, or the link has another form: look at the page.")
        return
    url = L["errata_url"]
    print(f"errata   landing page says: {L['errata'] or '(link only)'}  {url}")
    edir = cache_dir() / "errata"
    edir.mkdir(exist_ok=True)
    out = edir / f"{args.name}-errata-index.html"
    r = vo_net.fetch(url, out=out, timeout=args.timeout, note=f"errata index {args.name}")
    if not r.ok:
        print(f"         {r.describe()}")
        print("NOT READ: the errata page did not answer. Until it is read, do not rank a difference in a detail that errata "
              "commonly amend (UCDs, utypes, units, examples) as a violation; say in the report that the errata were not read.")
        return
    raw = r.text()
    text = _page_text(raw)
    (edir / f"{args.name}-errata-index.txt").write_text(text, encoding="utf-8")
    print("index    (as on the page; sections are Accepted, Rejected, Proposed)")
    for line in text.split("\n")[:40]:
        print("  " + line[:200])
    # Links to individual errata, in page order, with the section each sits in.
    pos = {k: raw.find(k) for k in ("Accepted Errata", "Rejected Errata", "Proposed Errata")}
    seen = []
    for m in re.finditer(r'href="([^"]*Errat(?:um|a)[-_]?\d+[^"]*)"', raw):
        href = m.group(1)
        sect = max((k for k, v in pos.items() if 0 <= v < m.start()), key=lambda k: pos[k], default="?")
        full = urllib.parse.urljoin(r.final_url or url, href).split("?")[0].split("#")[0]
        if full not in [s[0] for s in seen]:
            seen.append((full, sect))
    for full, sect in seen:
        if not sect.startswith("Accepted") and not args.all:
            print(f"skipped  {full}  ({sect}; not part of the standard. Use --all to fetch it anyway)")
            continue
        name = re.sub(r"[^A-Za-z0-9_.-]+", "-", full.rsplit("/", 1)[-1])
        e = vo_net.fetch(full, out=edir / f"{name}.html", timeout=args.timeout, note=f"erratum {name}")
        if not e.ok:
            print(f"NOT READ {full}: {e.describe()}")
            continue
        etext = _page_text(e.text())
        (edir / f"{name}.txt").write_text(etext, encoding="utf-8")
        print(f"read     {full}  ({sect})  saved {vo_net.shown(edir / (name + '.txt'))}")
        if args.grep:
            rx = re.compile(args.grep, re.I)
            for line in etext.split("\n"):
                if rx.search(line):
                    print("    | " + line[:240])
    print("Accepted errata amend the Recommendation; rejected and proposed ones do not. Read the saved text of each accepted "
          "erratum that touches what you are about to cite.")


# ----------------------------------------------------------------------------- texcols


def _detex(cell: str) -> str:
    c = re.sub(r"(?<!\\)%.*", "", cell)
    c = re.sub(r"\\(newline|cr|hline|sptablerule)\b", " ", c)
    c = c.replace("\\\\", " ")
    for _ in range(4):
        c = re.sub(r"\\(texttt|textbf|textit|emph|nolinkurl|hbox|ucd|small)\s*\{([^{}]*)\}", r"\2", c)
    c = c.replace("\\_", "_").replace("\\#", "#").replace("\\&", "&").replace("$", "")
    c = re.sub(r"[{}]", "", c)
    c = re.sub(r"\s+", " ", c).strip()
    return c


def cmd_texcols(args) -> None:
    """Column tables of a document's working source, as a reference list for `vo_probe.py colcheck`."""
    name = args.name
    g = github_view(name)
    if not g:
        sys.exit(f"no repository {name!r} under {', '.join(GITHUB_ORGS)}")
    tdir = cache_dir() / "text"
    tdir.mkdir(exist_ok=True)
    tex = tdir / f"{name}-github-{time.strftime('%Y%m%d')}.tex"
    r = _raw(g["org"], name, f"{name}.tex", tex)
    if not r.ok:
        sys.exit(f"no {name}.tex in {g['url']}; look at the repository for the main file")
    header, rows = None, []
    for line in r.text().splitlines():
        if line.lstrip().startswith("%"):
            continue
        cells = [_detex(c) for c in re.split(r"(?<!\\)&", line)]
        if len(cells) >= 3 and re.fullmatch(r"column name|name|column", cells[0], re.I):
            header = [h.lower().replace(" ", "_") for h in cells]
            continue
        if header and len(cells) >= 3 and re.fullmatch(r"[a-z][a-z0-9_]{2,40}", cells[0]):
            row = dict(zip(header, cells))
            utype = re.sub(r"\s+", "", row.get("utype", ""))
            # joining a wrapped UCD must not eat the space-free separators
            ucd = re.sub(r"\s+", "", row.get("ucd", ""))
            unit = row.get("unit", "")
            rows.append((cells[0], "" if unit.lower() == "null" else unit, ucd, utype))
    mk = g["makefile"]
    out = Path(args.out) if args.out else cache_dir() / f"cols-{name}-github-{time.strftime('%Y%m%d')}.tsv"
    last = g["commits"][0][0][:10] if g["commits"] else "?"
    lines = [
        f"# source: {g['url']}/blob/HEAD/{name}.tex (working source on the default branch, last commit {last})",
        f"# version: {mk.get('DOCVERSION', '?')} dated {mk.get('DOCDATE', '?')}",
        f"# status: {mk.get('DOCTYPE', '?')} ({STATUS_LONG.get(mk.get('DOCTYPE', ''), 'see Makefile')}); not a Recommendation unless that says REC",
        f"# verified: {time.strftime('%Y-%m-%d')} (extracted mechanically from LaTeX tables; check odd rows against the PDF)",
        "name\tunit\tucd\tutype",
    ] + ["\t".join(r) for r in rows]
    out.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines[:4]))
    print(f"{len(rows)} columns: {', '.join(r[0] for r in rows)}")
    print(f"wrote {out}")
    table_utypes = sorted(set(re.findall(r"ivo://ivoa\.net/std/[\w\-]+#[\w.\-]+", re.sub(r"(?m)^\s*%.*$", "", r.text().replace("\\#", "#")))))
    if table_utypes:
        print("identifiers mentioned in uncommented text: " + ", ".join(table_utypes))


# ----------------------------------------------------------------------------- vocab


def cmd_vocab(args) -> None:
    name = args.name.strip("/")
    out = cache_dir() / f"vocab-{name.replace('/', '_')}.json"
    r = vo_net.fetch(RDF_BASE + name, headers={"Accept": "application/x-desise+json"}, out=out, timeout=45,
                     note=f"vocabulary {name}")
    if not r.ok or "json" not in r.content_type:
        sys.exit(f"could not fetch vocabulary {name}: {r.describe()} (list of vocabularies: {RDF_BASE})")
    j = json.loads(r.text())
    terms = j.get("terms", {})
    print(f"# {j.get('uri')} ({j.get('flavour')}), {len(terms)} terms, fetched {time.strftime('%Y-%m-%d')}")
    for t, d in terms.items():
        flags = [f for f in ("preliminary", "deprecated") if f in d]
        wider = ("  < " + ",".join(d["wider"])) if d.get("wider") else ""
        desc = d.get("description", "")
        print(f"{t}{' [' + ','.join(flags) + ']' if flags else ''}{wider}" + (f"  -- {desc[:110]}" if args.describe else ""))


# ----------------------------------------------------------------------------- snapshot


def cmd_snapshot(args) -> None:
    names = args.names or SNAPSHOT_DEFAULT
    docs = parse_index(fetch_index(True))
    today = time.strftime("%Y-%m-%d")
    rows = []
    for n in names:
        s = status_one(n, docs)
        d = s["index"][0] if s["index"] else None
        L, g = s.get("newer") or s["landing"], s["github"]
        rows.append("| {} | {} | {} | {} | {} |".format(
            n,
            _fmt_versions(d["stable"]) if d else "not in index",
            _fmt_versions(d["in_progress"]) if d else "-",
            f"{L['status']} {L['version']}, {L['date']}" + (f"; errata: {L['errata']}" if L and L["errata"] else "") if L else "-",
            (f"{g['makefile'].get('DOCTYPE', '?')} {g['makefile'].get('DOCVERSION', '?')} dated {g['makefile'].get('DOCDATE', '?')}; "
             f"last commit {g['commits'][0][0][:10] if g['commits'] else '?'}") if g else "no repository of this name",
        ))
        print(f"  {n}: done", file=sys.stderr)
    body = f"""# Standards snapshot

**Last verified: {today}** (generated by `scripts/ivoa_standards.py snapshot`).

This table is a starting map, not an authority. It goes stale. Before a report relies on
any row, re-check that document with `python3 scripts/ivoa_standards.py status NAME` and
cite what that returns. If this file is more than about 30 days old, regenerate it
(`ivoa_standards.py snapshot`) at the start of the run.

Columns: what the IVOA documents index lists as most stable and as in progress; what the
document repository landing page shows as its latest version; and what the GitHub working
source says (ivoatex Makefile fields and last commit date). Where the last two columns
disagree with the first two, the index is behind; read `references/standards.md`.

| Document | Index: most stable | Index: in progress | Doc repository latest | GitHub working source |
|---|---|---|---|---|
{chr(10).join(rows)}

Reading notes:

- "status-not-labelled" means the index link carries no status marker; the doc repository
  column has the status.
- "RFC-page" is a link to a Request for Comments page: a document is in review.
- "no repository of this name" means only that `ivoa-std/<Name>` and `ivoa/<Name>` do not
  exist; the source may live under another repository name.
- A row whose index columns look wrong for that document (for example an Endorsed Note
  version dated years before the document existed) is an error in the index. The landing
  page and the GitHub source are the better witnesses.
"""
    out = vo_net.SKILL_DIR / "references" / "standards-snapshot.md"
    if args.stdout:
        print(body)
    else:
        out.write_text(body, encoding="utf-8")
        print(f"wrote {out}")


@vo_net.die_on_guard
def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("index"); p.add_argument("pattern", nargs="?"); p.add_argument("--json", action="store_true")
    p.add_argument("--refresh", action="store_true"); p.set_defaults(fn=cmd_index)
    p = sub.add_parser("status"); p.add_argument("names", nargs="+"); p.add_argument("--refresh", action="store_true")
    p.set_defaults(fn=cmd_status)
    p = sub.add_parser("repo"); p.add_argument("name"); p.set_defaults(fn=cmd_repo)
    p = sub.add_parser("text"); p.add_argument("name"); p.add_argument("--date", help="YYYYMMDD of a specific published version")
    p.add_argument("--github", action="store_true", help="fetch the working .tex source instead of the published document")
    p.add_argument("--grep", help="regex, matched case-insensitively"); p.add_argument("--context", type=int, default=4, help="lines of context")
    p.add_argument("--max", type=int, default=12, help="matching blocks to print (default 12)")
    p.add_argument("--quiet", action="store_true", help="download and save only; print no outline")
    p.set_defaults(fn=cmd_text)
    p = sub.add_parser("errata", help="list a Recommendation's errata and save each accepted one as text")
    p.add_argument("name"); p.add_argument("--date"); p.add_argument("--grep", help="print matching lines of each erratum")
    p.add_argument("--all", action="store_true", help="also fetch rejected and proposed errata")
    p.add_argument("--timeout", type=float, default=60); p.set_defaults(fn=cmd_errata)
    p = sub.add_parser("texcols", help="column tables from a document's GitHub .tex, as a colcheck reference")
    p.add_argument("name"); p.add_argument("--out"); p.set_defaults(fn=cmd_texcols)
    p = sub.add_parser("vocab"); p.add_argument("name"); p.add_argument("--describe", action="store_true"); p.set_defaults(fn=cmd_vocab)
    p = sub.add_parser("snapshot"); p.add_argument("names", nargs="*"); p.add_argument("--stdout", action="store_true")
    p.set_defaults(fn=cmd_snapshot)
    args = ap.parse_args()
    args.fn(args)


if __name__ == "__main__":
    main()
