#!/usr/bin/env python3
"""Gentle probes of Virtual Observatory services. One request at a time, always logged.

All requests go through vo_net.fetch (rate limit per host, request budget, off-limits list,
generic User-Agent, total deadline). Bodies are saved under the work directory
($IVOA_DOCTOR_WORK, default ./ivoa-doctor-work) and only summaries are printed, so large
documents never land in the conversation.

Commands
  get URL [--param K=V ...]     any GET; summarises VOTable / XML / HTML / text responses
  head URL                      HEAD only; use this, never get, on links to data products
  vosi BASE                     /capabilities, /availability, /tables, /examples of a service
  tables FILE                   summarise a saved VOSI tables document (can be tens of MB)
  tap BASE "ADQL"               sync (or --async) TAP query with MAXREC and a load guard
  find-tables BASE PATTERN      case-insensitive table lookup in TAP_SCHEMA
  colcheck BASE TABLE --ref F   compare a table's columns with a reference column list
  regtap SUB ...                registry lookups: find, host, resource, tables, columns,
                                utype, datamodel
  datalink URL                  fetch and check a DataLink {links} response
  log                           per-host summary of every request made in this work directory

Run `vo_probe.py COMMAND -h` for options. Standard library only; astropy is used, if
installed, to decode VOTables that are not TABLEDATA-serialised.
"""

from __future__ import annotations

import argparse
import collections
import json
import os
import re
import sys
import time
import urllib.parse
import xml.etree.ElementTree as ET
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import vo_net  # noqa: E402

DEFAULT_REGTAP = "https://dc.g-vo.org/tap"
DATALINK_VOCAB = "https://www.ivoa.net/rdf/datalink/core"
# Fields of a {links} response. Source: DataLink 1.1, IVOA Recommendation 2023-12-15,
# section 3.2 and Table 1 "Fields for Links Output", read 2026-12-08. The first eight have
# "field required: yes"; the last four (new in 1.1) have "field required: no".
DATALINK_FIELDS_REQUIRED = ["ID", "access_url", "service_def", "error_message", "description", "semantics",
                            "content_type", "content_length"]
DATALINK_FIELDS_OPTIONAL = ["content_qualifier", "local_semantics", "link_auth", "link_authorized"]


def local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def out_path(kind: str, label: str, ext: str = "xml") -> Path:
    d = vo_net.work_dir() / kind
    d.mkdir(parents=True, exist_ok=True)
    safe = re.sub(r"[^A-Za-z0-9_.-]+", "-", label).strip("-")[:80] or "response"
    p = d / f"{safe}.{ext}"
    n = 2
    while p.exists():
        p = d / f"{safe}-{n}.{ext}"
        n += 1
    return p


# ----------------------------------------------------------------------------- VOTable


def sniff(path: Path, n: int = 4096) -> str:
    with open(path, "rb") as fh:
        return fh.read(n).decode("utf-8", errors="replace")


def is_votable(path: Path) -> bool:
    return bool(re.search(r"<(\w+:)?VOTABLE\b", sniff(path)))


def votable_status(path: Path) -> dict:
    """QUERY_STATUS and friends, by streaming, so it works on any size and serialisation."""
    st = {"status": None, "message": "", "overflow": False, "infos": []}
    try:
        for _, el in ET.iterparse(path, events=("end",)):
            t = local(el.tag)
            if t == "INFO":
                name, value = el.get("name", ""), el.get("value", "")
                text = (el.text or "").strip()
                if name == "QUERY_STATUS":
                    if value.upper() == "OVERFLOW":
                        st["overflow"] = True
                    else:
                        st["status"] = value.upper()
                        if value.upper() == "ERROR":
                            st["message"] = text
                elif len(st["infos"]) < 12:
                    st["infos"].append((name, value[:120] or text[:120]))
            elif t in ("TR", "TD", "STREAM"):
                el.clear()
    except ET.ParseError as e:
        st["parse_error"] = str(e)
    return st


def parse_votable(path: Path) -> tuple[list[dict], list[list]]:
    """(fields, rows) of the first results table. Values are strings or None."""
    head = sniff(path, 200000)
    if "<TABLEDATA" in head or "TABLEDATA>" in head or not re.search(r"<(\w+:)?(BINARY2?|FITS)\b", path.read_text(errors="replace")):
        fields, rows = [], []
        depth_table = 0
        done = False
        for ev, el in ET.iterparse(path, events=("start", "end")):
            t = local(el.tag)
            if ev == "start":
                if t == "TABLE":
                    depth_table += 1
                continue
            if t == "FIELD" and depth_table == 1 and not done:
                fields.append({k: el.get(k, "") for k in ("name", "datatype", "arraysize", "xtype", "unit", "ucd", "utype", "ID")})
            elif t == "TR" and depth_table == 1 and not done:
                rows.append([(td.text if td.text not in (None, "") else None) for td in el if local(td.tag) == "TD"])
                el.clear()
            elif t == "TABLE":
                depth_table -= 1
                if fields:
                    done = True
        return fields, rows
    try:
        import warnings

        from astropy.io.votable import parse as vparse
    except ImportError:
        raise RuntimeError("VOTable is BINARY-serialised and astropy is not installed. Re-run the query with "
                           "--format votable/td (or application/x-votable+xml;serialization=tabledata).")
    import numpy as np

    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        vot = vparse(str(path), verify="ignore")
        table = vot.get_first_table()
        fields = [{"name": f.name or "", "datatype": f.datatype or "", "arraysize": f.arraysize or "", "xtype": getattr(f, "xtype", "") or "",
                   "unit": str(f.unit or ""), "ucd": f.ucd or "", "utype": f.utype or "", "ID": f.ID or ""} for f in table.fields]
        arr = table.array
        rows = []
        for rec in arr:
            row = []
            for i in range(len(fields)):
                v = rec[i]
                if np.ma.is_masked(v):
                    row.append(None)
                elif isinstance(v, bytes):
                    row.append(v.decode("utf-8", "replace"))
                elif isinstance(v, np.ndarray):
                    row.append(" ".join(str(x) for x in v.tolist()) if v.size else None)
                else:
                    s = str(v)
                    row.append(None if s in ("", "nan") and fields[i]["datatype"] in ("char", "unicodeChar") else s)
            rows.append(row)
    return fields, rows


def show_rows(fields: list[dict], rows: list[list], show: int, maxcell: int) -> None:
    if not fields:
        return
    print("  columns: " + ", ".join(f["name"] for f in fields))
    for r in rows[:show]:
        print("  | " + " | ".join("NULL" if v is None else (v if len(v) <= maxcell else v[: maxcell - 1] + "…") for v in r))
    if len(rows) > show:
        print(f"  ... {len(rows) - show} more rows in the saved file")


def profile_rows(fields: list[dict], rows: list[list]) -> None:
    n = len(rows)
    print(f"  profile of the {n} returned rows (a sample, not the table):")
    for i, f in enumerate(fields):
        vals = [r[i] for r in rows if i < len(r)]
        nn = [v for v in vals if v is not None]
        c = collections.Counter(nn)
        top = "; ".join(f"{(k if len(k) <= 40 else k[:39] + '…')!r}×{v}" for k, v in c.most_common(4))
        print(f"    {f['name']}: non-null {len(nn)}/{n}, distinct {len(c)}" + (f"  [{top}]" if c else ""))


def summarise_body(res: vo_net.Result, show: int = 0, maxcell: int = 60, profile: bool = False) -> dict:
    """Print what came back. Returns {'kind', 'status', 'rows', ...} for callers."""
    info: dict = {"kind": "none"}
    print(f"  {res.describe()}")
    if res.final_url and res.final_url != res.url:
        print(f"  redirected to {res.final_url}")
    if not res.path or not res.path.is_file() or res.nbytes == 0:
        return info
    print(f"  saved {vo_net.shown(res.path)}")
    if is_votable(res.path):
        info["kind"] = "votable"
        st = votable_status(res.path)
        info.update(st)
        if st.get("parse_error"):
            print(f"  VOTable did not parse as XML: {st['parse_error']}")
        if st["status"] == "ERROR":
            print(f"  QUERY_STATUS=ERROR (HTTP status was {res.status}; the error is in the body)")
            print(f"  message: {st['message'][:600]}")
            return info
        try:
            fields, rows = parse_votable(res.path)
        except Exception as e:
            print(f"  could not decode table: {e}")
            return info
        info["rows"], info["fields"], info["data"] = len(rows), fields, rows
        over = ""
        if st["overflow"] and rows:
            over = "  OVERFLOW (truncated at the row limit: there are more rows than these)"
        elif st["overflow"]:
            over = "  (the service set an OVERFLOW flag on an empty result; that is not a truncation)"
            info["overflow"] = False
        print(f"  VOTable QUERY_STATUS={st['status'] or '(none)'} rows={len(rows)} columns={len(fields)}" + over)
        if show:
            show_rows(fields, rows, show, maxcell)
        if profile and rows:
            profile_rows(fields, rows)
        return info
    head = sniff(res.path, 3000)
    if head.lstrip().startswith("<"):
        m = re.search(r"<title[^>]*>(.*?)</title>", head, re.S | re.I)
        root = re.search(r"<([A-Za-z_][\w:.-]*)[\s>]", re.sub(r"<\?.*?\?>|<!--.*?-->|<!DOCTYPE[^>]*>", "", head, flags=re.S))
        info["kind"] = "html" if re.search(r"<html\b", head, re.I) else "xml"
        print(f"  {info['kind'].upper()} document, root <{root.group(1) if root else '?'}>" + (f", title {m.group(1).strip()[:80]!r}" if m else ""))
    else:
        info["kind"] = "text"
        print("  first lines: " + " ⏎ ".join(head.splitlines()[:6])[:500])
    return info


# ----------------------------------------------------------------------------- get


def cmd_get(args) -> None:
    url = args.url
    if args.param:
        bad = [p for p in args.param if "=" not in p]
        if bad:
            sys.exit(f"--param takes KEY=VALUE; got {bad[0]!r}")
        pairs = [tuple(p.split("=", 1)) for p in args.param]
        url += ("&" if "?" in url else "?") + urllib.parse.urlencode(pairs, quote_via=urllib.parse.quote)
    headers = {"Accept": args.accept} if args.accept else None
    print(f"GET {url}")
    res = vo_net.fetch(url, headers=headers, timeout=args.timeout, out=out_path("get", args.label or urllib.parse.urlparse(url).path.strip("/").replace("/", "_") or "root", "dat"),
                       note=args.label or "")
    info = summarise_body(res, args.show, args.maxcell, args.profile)
    if args.head and info["kind"] == "html":
        body = re.sub(r"<(script|style|nav|header|footer)\b.*?</\1>|<!--.*?-->", " ", res.text(), flags=re.S | re.I)
        body = re.sub(r"</(p|div|h\d|tr|li|pre|table)>|<br\s*/?>", "\n", body, flags=re.I)
        import html as _html
        lines = [re.sub(r"\s+", " ", _html.unescape(re.sub(r"<[^>]+>", " ", l))).strip() for l in body.splitlines()]
        print("  page text (markup removed):")
        print("\n".join(l for l in lines if l)[: args.head])
    elif args.head and info["kind"] in ("xml", "text"):
        print(res.text(args.head))


def cmd_head(args) -> None:
    """HEAD only: learn whether a link resolves, and to what, without downloading the data."""
    print(f"HEAD {args.url}")
    res = vo_net.fetch(args.url, method="HEAD", timeout=args.timeout, follow_redirects=not args.no_follow, note=args.label or "head")
    if res.error_kind in ("timeout", "connection"):
        print(f"  {res.describe()}")
        return
    h = res.headers
    print(f"  HTTP {res.status} in {res.elapsed:.1f}s; content-type={h.get('content-type', '-')}; content-length={h.get('content-length', '-')}; "
          f"content-disposition={h.get('content-disposition', '-')}; location={h.get('location', '-')}; www-authenticate={h.get('www-authenticate', '-')}")
    if res.final_url and res.final_url != args.url:
        print(f"  redirected to {res.final_url}")
    if res.status in (405, 501):
        print("  the server does not answer HEAD here. That is not evidence the link is broken; record 'not determined' "
              "rather than fetching the data product.")
    if res.status in (401, 403):
        print("  authentication or authorisation required (proprietary data is normal; note it, it is not a defect by itself)")


# ----------------------------------------------------------------------------- VOSI


def parse_capabilities(path: Path) -> None:
    try:
        root = ET.parse(path).getroot()
    except ET.ParseError as e:
        print(f"  not well-formed XML: {e}")
        return
    caps = [el for el in root.iter() if local(el.tag) == "capability"]
    print(f"  {len(caps)} capability elements")
    xsi = "{http://www.w3.org/2001/XMLSchema-instance}type"
    for cap in caps:
        print(f"  capability standardID={cap.get('standardID', '(none)')}" + (f" type={cap.get(xsi)}" if cap.get(xsi) else ""))
        for el in cap:
            t = local(el.tag)
            if t == "interface":
                urls = [f"{(u.text or '').strip()} (use={u.get('use', '')})" for u in el if local(u.tag) == "accessURL"]
                sec = [s.get("standardID", "") or "(anonymous)" for s in el if local(s.tag) == "securityMethod"]
                print(f"    interface type={el.get(xsi, '')} role={el.get('role', '')} version={el.get('version', '')} {'; '.join(urls)}"
                      + (f" security=[{', '.join(sec)}]" if sec else ""))
            elif t == "dataModel":
                print(f"    dataModel ivo-id={el.get('ivo-id', '')} text={(el.text or '').strip()!r}")
            elif t == "language":
                name = "".join((c.text or "") for c in el if local(c.tag) == "name")
                vers = [f"{(c.text or '').strip()}" + (f"<{c.get('ivo-id')}>" if c.get("ivo-id") else "") for c in el if local(c.tag) == "version"]
                print(f"    language {name} versions: {', '.join(vers)}")
                for lf in el:
                    if local(lf.tag) == "languageFeatures":
                        forms = ["".join((x.text or "") for x in f if local(x.tag) == "form").strip() for f in lf if local(f.tag) == "feature"]
                        shown = ", ".join(x[:60] for x in forms[:14]) + (f", … ({len(forms)} in all)" if len(forms) > 14 else "")
                        print(f"      features {lf.get('type', '')}: {shown or '(empty)'}")
            elif t == "outputFormat":
                mime = "".join((c.text or "") for c in el if local(c.tag) == "mime").strip()
                alias = [(c.text or "").strip() for c in el if local(c.tag) == "alias"]
                print(f"    outputFormat {mime}" + (f" alias {','.join(alias)}" if alias else ""))
            elif t == "uploadMethod":
                print(f"    uploadMethod {el.get('ivo-id', '')}")
            elif t in ("retentionPeriod", "executionDuration", "outputLimit", "uploadLimit"):
                parts = [f"{local(c.tag)}={(c.text or '').strip()}{(' ' + c.get('unit')) if c.get('unit') else ''}" for c in el]
                print(f"    {t}: {', '.join(parts)}")
            elif t in ("maxRecords", "maxSR", "maxImageSize", "maxFileSize", "testQuery", "imageServiceType", "complianceLevel", "verbosity"):
                txt = " ".join((x.text or "").strip() for x in el.iter() if (x.text or "").strip())
                print(f"    {t}: {txt[:120]}")


def cmd_vosi(args) -> None:
    base = args.base.rstrip("/")
    host = urllib.parse.urlparse(base).hostname or "service"
    stem = f"{host}{urllib.parse.urlparse(base).path}".replace("/", "_")
    wanted = [e for e in ("capabilities", "availability", "tables", "examples") if e not in (args.skip or [])]
    for ep in wanted:
        url = f"{base}/{ep}"
        print(f"GET {url}")
        res = vo_net.fetch(url, timeout=args.tables_timeout if ep == "tables" else args.timeout,
                           out=out_path("vosi", f"{stem}_{ep}", "xml"), note=f"VOSI {ep}")
        print(f"  {res.describe()}")
        if not res.path or res.nbytes == 0:
            continue
        print(f"  saved {vo_net.shown(res.path)}")
        head = sniff(res.path, 2000)
        if res.error_kind == "http" or not head.lstrip().startswith("<") or re.search(r"<html\b", head, re.I) and ep != "examples":
            m = re.search(r"<title[^>]*>(.*?)</title>", head, re.S | re.I)
            print(f"  not a VOSI document" + (f" (HTML page titled {m.group(1).strip()[:80]!r})" if m else f": {head[:160]!r}"))
            if ep != "examples":
                continue
        if ep == "capabilities":
            parse_capabilities(res.path)
        elif ep == "availability":
            txt = res.text(20000)
            av = re.search(r"<(?:\w+:)?available>\s*(\w+)", txt)
            notes = re.findall(r"<(?:\w+:)?note>(.*?)</", txt, re.S)
            print(f"  available={av.group(1) if av else '?'}" + (f" notes={[n.strip()[:100] for n in notes[:3]]}" if notes else ""))
        elif ep == "tables":
            ntab, ncol = summarise_tables(res.path, brief=True)
            best = res.path
            if ntab and not ncol:
                # Some services list tables only unless asked for full detail (VOSI 1.1 "detail" parameter).
                url2 = url + "?detail=max"
                print(f"GET {url2}   (no columns in the default response; asking once for full detail)")
                res2 = vo_net.fetch(url2, timeout=args.tables_timeout, out=out_path("vosi", f"{stem}_tables-detail-max", "xml"),
                                    note="VOSI tables detail=max")
                print(f"  {res2.describe()}")
                if res2.ok and res2.nbytes:
                    print(f"  saved {vo_net.shown(res2.path)}")
                    n2, c2 = summarise_tables(res2.path, brief=True)
                    if c2:
                        best = res2.path
                        print("  NOTE: columns are served only with ?detail=max. Clients that read plain /tables see no columns; "
                              "check what VOSI says about the default before calling this a finding.")
            print(f"  dig further with: vo_probe.py tables {vo_net.shown(best)} [--schema S | --table T | --grep REGEX | --utypes | --gaps]")
        elif ep == "examples":
            txt = res.text()
            names = re.findall(r'property="name"[^>]*>(.*?)<', txt, re.S)
            nq = len(re.findall(r'property="query"', txt))
            print(f"  {nq} example queries (DALI-examples RDFa property=\"query\"), {len(names)} named"
                  + (": " + "; ".join(n.strip()[:50] for n in names[:8]) if names else ""))


def iter_tableset(path: Path):
    """Yield (schema_name, table_dict) from a VOSI tables document, streaming."""
    schema = None
    stack: list[str] = []
    table = None
    col = None
    for ev, el in ET.iterparse(path, events=("start", "end")):
        t = local(el.tag)
        if ev == "start":
            stack.append(t)
            if t == "schema":
                schema = {"name": "", "ntables": 0}
            elif t == "table":
                table = {"name": "", "type": el.get("type", ""), "utype": "", "description": "", "columns": [], "fkeys": 0, "nrows": ""}
            elif t == "column" and table is not None:
                col = {"name": "", "unit": "", "ucd": "", "utype": "", "datatype": "", "arraysize": "", "xtype": "", "flags": [],
                       "std": el.get("std", ""), "description": ""}
            continue
        stack.pop()
        parent = stack[-1] if stack else ""
        text = (el.text or "").strip()
        if t == "name":
            if parent == "column" and col is not None:
                col["name"] = text
            elif parent == "table" and table is not None:
                table["name"] = text
            elif parent == "schema" and schema is not None:
                schema["name"] = text
        elif parent == "column" and col is not None:
            if t in ("unit", "ucd", "utype", "description"):
                col[t] = text
            elif t == "dataType":
                col["datatype"], col["arraysize"], col["xtype"] = text, el.get("arraysize", ""), el.get("extendedType", "") or el.get("xtype", "")
            elif t == "flag":
                col["flags"].append(text)
        elif parent == "table" and table is not None:
            if t in ("utype", "description", "nrows"):
                table[t] = text
            elif t == "column" and col is not None:
                table["columns"].append(col)
                col = None
            elif t == "foreignKey":
                table["fkeys"] += 1
        elif t == "table" and table is not None:
            yield (schema["name"] if schema else ""), table
            table = None
            el.clear()


def summarise_tables(path: Path, brief: bool = False, schema_f: str | None = None, table_f: str | None = None,
                     grep: str | None = None, utypes: bool = False, gaps: bool = False, maxcell: int = 70) -> tuple[int, int]:
    by_schema: dict[str, list[dict]] = collections.OrderedDict()
    try:
        for sname, tab in iter_tableset(path):
            by_schema.setdefault(sname, []).append(tab)
    except ET.ParseError as e:
        print(f"  tables document is not well-formed XML ({e}); it may have been cut off by a timeout")
        if not by_schema:
            return 0, 0
    ntab = sum(len(v) for v in by_schema.values())
    ncol = sum(len(t["columns"]) for v in by_schema.values() for t in v)
    if (gaps or table_f) and ntab and not ncol:
        print("  this document lists tables but no columns (a detail=min style response). Fetch BASE/tables?detail=max "
              "(`vosi` does this by itself) and use that file; nothing about columns can be concluded from this one.")
        return ntab, ncol
    if gaps:
        # Metadata completeness, counted from the saved document: no query needed.
        print(f"  metadata completeness over {ntab} tables and {ncol} columns in this document:")
        t_nodesc = [t["name"] for v in by_schema.values() for t in v if not t["description"]]
        print(f"    tables without a description: {len(t_nodesc)}" + (f"  e.g. {', '.join(t_nodesc[:8])}" if t_nodesc else ""))
        tot = collections.Counter()
        per = []
        for s, v in by_schema.items():
            for t in v:
                c = collections.Counter()
                for col in t["columns"]:
                    for key in ("description", "ucd", "unit", "datatype"):
                        if not col[key]:
                            c[key] += 1
                tot.update(c)
                per.append((t["name"], len(t["columns"]), c))
        for key in ("description", "ucd", "datatype"):
            print(f"    columns without {key}: {tot[key]} of {ncol}")
        print(f"    columns without unit: {tot['unit']} of {ncol}  (many columns are rightly unitless: identifiers, strings, flags; "
              "look at which ones before counting this as a gap)")
        worst = sorted((x for x in per if x[1]), key=lambda x: -(x[2]["description"] + x[2]["ucd"]))[:15]
        print("    tables with the most columns lacking description or UCD (table: columns, no description, no UCD, no unit):")
        for name, n, c in worst:
            if c["description"] + c["ucd"] == 0:
                break
            print(f"      {name}: {n}, {c['description']}, {c['ucd']}, {c['unit']}")
        return ntab, ncol
    if table_f:
        hits = [(s, t) for s, v in by_schema.items() for t in v if t["name"].lower() == table_f.lower()
                or t["name"].lower().endswith("." + table_f.lower())]
        if not hits:
            print(f"  no table named {table_f!r} (matching is case-insensitive); try --grep")
        for s, t in hits:
            print(f"  table {t['name']} (schema {s}, type={t['type'] or '-'}, utype={t['utype'] or '-'}, nrows={t['nrows'] or '-'}, "
                  f"{len(t['columns'])} columns, {t['fkeys']} foreign keys)")
            print(f"    description: {t['description'][:300]}")
            print("    name | datatype | unit | ucd | utype | flags/std | description")
            for c in t["columns"]:
                dt = c["datatype"] + (f"[{c['arraysize']}]" if c["arraysize"] else "") + (f" xtype={c['xtype']}" if c["xtype"] else "")
                d = re.sub(r"\s+", " ", c["description"])
                d = d if len(d) <= maxcell else d[: maxcell - 1] + "…"
                print(f"    {c['name']} | {dt} | {c['unit']} | {c['ucd']} | {c['utype']} | {','.join(c['flags'])}{' std=' + c['std'] if c['std'] else ''} | {d}")
            nd = sum(1 for c in t["columns"] if not c["description"]); nu = sum(1 for c in t["columns"] if not c["ucd"])
            print(f"    {nd} columns without description, {nu} without UCD")
        return ntab, ncol
    if grep:
        rx = re.compile(grep, re.I)
        n = 0
        for s, v in by_schema.items():
            for t in v:
                cols = [c["name"] for c in t["columns"] if rx.search(c["name"])]
                if rx.search(t["name"]) or rx.search(t["utype"]) or rx.search(t["description"]) or cols:
                    n += 1
                    if n <= 80:
                        print(f"  {t['name']} (schema {s}, utype={t['utype'] or '-'}, {len(t['columns'])} cols)"
                              + (f" matching columns: {', '.join(cols[:12])}" if cols else "") + f"  {t['description'][:80]}")
        print(f"  {n} tables match /{grep}/")
        return ntab, ncol
    if utypes:
        for s, v in by_schema.items():
            for t in v:
                if t["utype"]:
                    print(f"  {t['name']}  utype={t['utype']}")
        return ntab, ncol
    if schema_f:
        for s, v in by_schema.items():
            if s.lower() == schema_f.lower():
                print(f"  schema {s}: {len(v)} tables")
                for t in v:
                    print(f"    {t['name']} | type={t['type'] or '-'} | {len(t['columns'])} cols | utype={t['utype'] or '-'} | {t['description'][:90]}")
        return ntab, ncol
    print(f"  {len(by_schema)} schemas, {ntab} tables, {ncol} columns" + (" (no columns listed: this may be a detail=min response)" if ntab and not ncol else ""))
    for s, v in list(by_schema.items())[: 25 if brief else 400]:
        names = ", ".join(t["name"] for t in v[:6]) + (f", … (+{len(v) - 6})" if len(v) > 6 else "")
        print(f"    {s}: {len(v)} tables: {names}")
    if brief and len(by_schema) > 25:
        print(f"    … {len(by_schema) - 25} more schemas")
    std = [(s, t) for s, v in by_schema.items() for t in v if re.search(r"obscore|obs_?radio|epn_?core|obsplan|siav?2|ssa|caom", t["name"] + " " + t["utype"], re.I)]
    if std:
        print("  tables that look like standard data models (by name or utype):")
        for s, t in std[:30]:
            print(f"    {t['name']}  utype={t['utype'] or '-'}  {len(t['columns'])} cols")
    return ntab, ncol


def cmd_tables(args) -> None:
    summarise_tables(Path(os.path.expandvars(args.file)), schema_f=args.schema, table_f=args.table, grep=args.grep, utypes=args.utypes,
                     gaps=args.gaps, maxcell=args.maxcell)


# ----------------------------------------------------------------------------- TAP


class QueryRefused(Exception):
    pass


META_SCHEMAS = ("tap_schema.", "rr.")


def lint_query(adql: str, allow_reason: str | None) -> bool:
    """Refuse queries likely to scan a whole data table. Returns True for metadata-only queries."""
    q = re.sub(r"'(?:[^']|'')*'", "''", adql)
    q = re.sub(r"--[^\n]*", " ", q)
    up = " " + re.sub(r"\s+", " ", q).upper() + " "
    tables = re.findall(r"\b(?:FROM|JOIN)\s+([A-Za-z0-9_.\"]+)", q, re.I)
    tables += [t.strip() for grp in re.findall(r"\bFROM\s+([^()]*?)(?:\bWHERE\b|\bGROUP\b|\bORDER\b|$)", q, re.I | re.S)
               for t in grp.split(",")[1:] if t.strip()]
    meta_only = bool(tables) and all(t.replace('"', "").lower().startswith(META_SCHEMAS) for t in tables)
    if meta_only or allow_reason:
        return meta_only
    has_where = " WHERE " in up
    heavy = re.search(r"\b(COUNT|SUM|AVG|MIN|MAX)\s*\(|\bDISTINCT\b|\bGROUP BY\b|\bORDER BY\b|\bJOIN\b|\bUNION\b", up)
    if not has_where and heavy:
        raise QueryRefused(
            "REFUSED: this query has no WHERE clause but uses " + heavy.group(0).strip().rstrip("(") +
            ", so the service would have to read the whole table. On a shared production archive that is the "
            "kind of query that causes outages. Add a selective filter (a small cone, one collection, a short "
            "time range, an indexed identifier), or read the value from metadata (/tables nrows, RegTAP, the "
            "archive's documentation). If a full scan is truly safe here (a table known to be small), re-run with "
            "--allow-unfiltered \"reason\".")
    return False


def tap_sync(base: str, adql: str, maxrec: int, timeout: float, fmt: str | None, label: str, note: str = "") -> vo_net.Result:
    params = {"REQUEST": "doQuery", "LANG": "ADQL", "QUERY": adql, "MAXREC": str(maxrec)}
    if fmt:
        params["RESPONSEFORMAT"] = fmt
        params["FORMAT"] = fmt
    return vo_net.fetch(base.rstrip("/") + "/sync", data=params, timeout=timeout, out=out_path("tap", label), note=note or adql[:200])


def tap_async(base: str, adql: str, maxrec: int, timeout: float, fmt: str | None, label: str) -> vo_net.Result | None:
    params = {"REQUEST": "doQuery", "LANG": "ADQL", "QUERY": adql, "MAXREC": str(maxrec)}
    if fmt:
        params["RESPONSEFORMAT"] = fmt
        params["FORMAT"] = fmt
    start = time.time()
    r = vo_net.fetch(base.rstrip("/") + "/async", data=params, timeout=60, follow_redirects=False, note="async create: " + adql[:160])
    job = r.headers.get("location")
    if not job:
        print(f"  async job creation failed: {r.describe()}")
        if r.path:
            summarise_body(r)
        return None
    job = urllib.parse.urljoin(base.rstrip("/") + "/async", job)
    print(f"  job {job}")
    phase = "PENDING"
    try:
        vo_net.fetch(job + "/phase", data={"PHASE": "RUN"}, timeout=60, follow_redirects=False, note="async run")
        waits = [3, 5, 8, 10, 15, 20, 30]
        i = 0
        while time.time() - start < timeout:
            time.sleep(waits[min(i, len(waits) - 1)])
            i += 1
            p = vo_net.fetch(job + "/phase", timeout=60, note="async poll")
            phase = p.text(200).strip() if p.ok else phase
            if phase in ("COMPLETED", "ERROR", "ABORTED"):
                break
        print(f"  phase {phase} after {time.time() - start:.0f}s")
        if phase == "COMPLETED":
            return vo_net.fetch(job + "/results/result", timeout=120, out=out_path("tap", label), note="async result")
        if phase == "ERROR":
            e = vo_net.fetch(job + "/error", timeout=60, out=out_path("tap", label + "-error"), note="async error")
            return e
        print(f"  NOT DETERMINED: job did not finish within {timeout:.0f}s (phase {phase}); it was aborted. "
              "This says the service was slow for this query now, not that the feature is unsupported.")
        vo_net.fetch(job + "/phase", data={"PHASE": "ABORT"}, timeout=60, follow_redirects=False, note="async abort")
        return None
    finally:
        vo_net.fetch(job, method="DELETE", timeout=60, follow_redirects=False, note="async delete (clean up)")


def run_tap(base: str, adql: str, *, maxrec: int | None = None, timeout: float = 60, use_async: bool = False, fmt: str | None = None,
            label: str = "", show: int = 10, maxcell: int = 60, profile: bool = False, allow: str | None = None, quiet: bool = False) -> dict:
    meta_only = lint_query(adql, allow)
    if maxrec is None:
        maxrec = 20000 if meta_only else 100
    if not meta_only and maxrec > 2000 and not allow:
        raise QueryRefused("REFUSED: MAXREC above 2000 on a data table. Sample smaller, or pass --allow-unfiltered \"reason\".")
    label = label or re.sub(r"\W+", "-", adql)[:50]
    if not quiet:
        print(f"TAP {'async' if use_async else 'sync'} {base}  MAXREC={maxrec}" + (f"  [guard overridden: {allow}]" if allow else ""))
        print(f"  ADQL: {adql}")
    res = tap_async(base, adql, maxrec, timeout, fmt, label) if use_async else tap_sync(base, adql, maxrec, timeout, fmt, label)
    if res is None:
        return {"kind": "none"}
    if res.error_kind == "timeout" and not quiet:
        print("  NOT DETERMINED: the request timed out. Report it as such, with the timeout used; do not record it as "
              "'unsupported' or 'no rows'.")
    if quiet:
        if res.path and res.nbytes and is_votable(res.path):
            st = votable_status(res.path)
            if st["status"] == "ERROR":
                return {"kind": "votable", **st}
            fields, rows = parse_votable(res.path)
            if not rows:
                st["overflow"] = False  # some services flag OVERFLOW on an empty result
            return {"kind": "votable", **st, "fields": fields, "data": rows, "rows": len(rows)}
        return {"kind": "none", "describe": res.describe(), "text": res.text(300) if res.path else ""}
    return summarise_body(res, show, maxcell, profile)


def cmd_tap(args) -> None:
    try:
        run_tap(args.base, args.adql, maxrec=args.maxrec, timeout=args.timeout, use_async=args.use_async, fmt=args.format,
                label=args.label or "", show=args.show, maxcell=args.maxcell, profile=args.profile, allow=args.allow_unfiltered)
    except QueryRefused as e:
        print(str(e))
        sys.exit(4)


def tap_meta(base: str, adql: str, timeout: float = 90) -> tuple[list[str], list[list]]:
    info = run_tap(base, adql, timeout=timeout, quiet=True)
    if info.get("status") == "ERROR":
        raise RuntimeError(f"service returned an error for metadata query: {info.get('message', '')[:300]}\n  ADQL: {adql}")
    if "data" not in info:
        raise RuntimeError(f"no table returned for metadata query ({info.get('describe', '')} {info.get('text', '')[:200]})\n  ADQL: {adql}")
    return [f["name"].lower() for f in info["fields"]], info["data"]


def cmd_find_tables(args) -> None:
    print(f"TAP_SCHEMA table lookup on {args.base} for /{args.pattern}/ (matched client-side, case-insensitive)")
    try:
        cols, rows = tap_meta(args.base, "SELECT * FROM tap_schema.tables")
    except RuntimeError as e:
        print(f"  {e}")
        return
    rx = re.compile(args.pattern, re.I)
    idx = {c: i for i, c in enumerate(cols)}
    n = 0
    for r in rows:
        name = r[idx["table_name"]] or ""
        utype = r[idx["utype"]] if "utype" in idx else ""
        if rx.search(name) or rx.search(utype or ""):
            n += 1
            desc = re.sub(r"\s+", " ", (r[idx["description"]] or "") if "description" in idx else "")
            print(f"  {name} | schema={r[idx.get('schema_name', 0)]} | type={r[idx['table_type']] if 'table_type' in idx else ''} | utype={utype or '-'} | {desc[:90]}")
    print(f"  {n} of {len(rows)} tables match. Use the name exactly as printed (case and schema prefix) in queries.")


def load_ref(path: Path) -> tuple[dict, list[dict]]:
    meta, rows, header = {}, [], None
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.startswith("#"):
            m = re.match(r"#\s*([\w-]+):\s*(.*)", line)
            if m:
                meta[m.group(1)] = m.group(2)
            continue
        if not line.strip():
            continue
        cells = [c.strip() for c in line.split("\t")]
        if header is None:
            header = cells
            continue
        rows.append(dict(zip(header, cells + [""] * (len(header) - len(cells)))))
    return meta, rows


def cmd_colcheck(args) -> None:
    meta, ref = load_ref(Path(args.ref))
    print(f"Column check of {args.table}" + ("" if args.tables_file or args.registry else f" on {args.base}"))
    print(f"  reference: {Path(args.ref).name}")
    for k in ("source", "version", "status", "verified", "note"):
        if k in meta:
            print(f"    {k}: {meta[k]}")
    have: dict[str, dict] = {}
    if args.tables_file:
        # Offline: columns as listed in a saved VOSI tables document. No request is made.
        src = "the saved tables document"
        tname = None
        for _, tab in iter_tableset(Path(os.path.expandvars(args.tables_file))):
            if tab["name"].lower() == args.table.lower() or tab["name"].lower().endswith("." + args.table.lower().split(".")[-1]):
                tname = tab["name"]
                for c in tab["columns"]:
                    have[c["name"]] = {"datatype": c["datatype"], "unit": c["unit"], "ucd": c["ucd"], "utype": c["utype"],
                                       "indexed": "1" if "indexed" in c["flags"] else ""}
                break
        if tname is None:
            print(f"  table {args.table!r} is not in {args.tables_file}")
            return
        if not have:
            print(f"  {tname} is listed without columns in that document (a detail=min style response). Use the file saved from "
                  "BASE/tables?detail=max. Nothing to compare; this is NOT evidence that columns are missing.")
            return
    elif args.registry:
        # Registry-only: columns as registered. The record may lag behind the live service; say so when citing this.
        src = f"the registry record {args.registry} (via {args.regtap})"
        tname = args.table
        iv, tn = esc(args.registry.lower()), esc(args.table.lower())
        info = run_tap(args.regtap, "SELECT col.name, col.datatype, col.unit, col.ucd, col.utype, col.flag "
                       "FROM rr.table_column AS col JOIN rr.res_table AS t ON (col.ivoid = t.ivoid AND col.table_index = t.table_index) "
                       f"WHERE t.ivoid = '{iv}' AND 1 = ivo_nocasematch(t.table_name, '{tn}')", timeout=90, quiet=True,
                       label=f"colcheck-registry-{args.table}")
        if "data" not in info or not info["data"]:
            print(f"  no columns registered for table {args.table!r} under {args.registry} "
                  "(no tableset in the record, or a different table name; try `regtap tables IVOID`). Nothing to compare.")
            return
        for r in info["data"]:
            have[r[0]] = {"datatype": r[1] or "", "unit": r[2] or "", "ucd": r[3] or "", "utype": r[4] or "",
                          "indexed": "1" if "indexed" in (r[5] or "") else ""}
    else:
        src = "tap_schema.columns"
        try:
            tcols, trows = tap_meta(args.base, "SELECT * FROM tap_schema.tables")
            ti = tcols.index("table_name")
            names = [r[ti] for r in trows if r[ti]]
            match = [n for n in names if n == args.table] or [n for n in names if n.lower() == args.table.lower()] \
                or [n for n in names if n.lower().endswith("." + args.table.lower().split(".")[-1])]
            if not match:
                print(f"  table {args.table!r} is not listed in tap_schema.tables (checked {len(names)} names, case-insensitively)")
                return
            tname = match[0]
            cols, rows = tap_meta(args.base, f"SELECT * FROM tap_schema.columns WHERE table_name = '{tname}'")
        except RuntimeError as e:
            print(f"  {e}")
            return
        ci = {c: i for i, c in enumerate(cols)}
        for r in rows:
            have[r[ci["column_name"]]] = {k: (r[ci[k]] or "") for k in ("datatype", "unit", "ucd", "utype", "arraysize", "size", "xtype", "indexed", "principal", "std") if k in ci}
    if tname != args.table:
        print(f"  table is listed as {tname!r} (asked for {args.table!r})")
    if not have:
        print(f"  no columns found for {tname} in {src}. Nothing to compare; this is NOT evidence that columns are missing.")
        return
    print(f"  {len(have)} columns in {src} for {tname}; reference lists {len(ref)}")
    lower = {k.lower(): k for k in have}
    missing, case_diff, diffs = [], [], []
    for rc in ref:
        n = rc["name"]
        if n in have:
            actual = n
        elif n.lower() in lower:
            actual = lower[n.lower()]
            case_diff.append(f"{n} (served as {actual})")
        else:
            missing.append(n)
            continue
        h = have[actual]
        for key in ("unit", "ucd", "utype", "datatype"):
            want = rc.get(key, "")
            if not want or want == "-":
                continue
            got = h.get(key, "")
            norm = lambda s: re.sub(r"^(obscore:|adql:)", "", s.strip(), flags=re.I).lower().replace(" ", "")
            if norm(got) not in [norm(w) for w in want.split("||")] and not (want.upper() == "NULL" and got == ""):
                diffs.append(f"{actual}: {key} is {got!r}, reference has {' or '.join(repr(w.strip()) for w in want.split('||'))}")
    extra = [k for k in have if k.lower() not in {rc['name'].lower() for rc in ref}]
    print(f"  missing from the table ({len(missing)}): {', '.join(missing) or 'none'}")
    if case_diff:
        print(f"  present with different letter case ({len(case_diff)}): {', '.join(case_diff)}")
    print(f"  metadata differences ({len(diffs)}):")
    for d in diffs:
        print(f"    {d}")
    print(f"  columns not in the reference ({len(extra)}): {', '.join(extra[:60])}" + (" …" if len(extra) > 60 else ""))
    idx = [k for k, v in have.items() if str(v.get("indexed", "")) in ("1", "true", "True")]
    print(f"  columns flagged indexed ({len(idx)}): {', '.join(idx) or 'none flagged'}  (filter on these when sampling)")
    print("  This is a mechanical diff. Whether a difference is a violation depends on what the cited document "
          "requires of that attribute; read the section before ranking it.")


# ----------------------------------------------------------------------------- RegTAP


def esc(s: str) -> str:
    return s.replace("'", "''")


def regtap_print(regtap: str, title: str, adql: str, show: int = 60, maxcell: int = 90, label: str = "") -> dict:
    print(f"-- {title}")
    info = run_tap(regtap, adql, timeout=90, quiet=True, label=label)
    if info.get("status") == "ERROR":
        print(f"  RegTAP error: {info.get('message', '')[:300]}\n  ADQL: {adql}")
    elif "data" in info:
        top = re.search(r"\bTOP\s+(\d+)", adql, re.I)
        cut = info.get("overflow") or (top and info["rows"] >= int(top.group(1)))
        print(f"  {info['rows']} rows" + ("  TRUNCATED at the row limit: there are more matches; narrow the search or raise --limit" if cut else ""))
        show_rows(info["fields"], info["data"], show, maxcell)
    else:
        print(f"  no result: {info.get('describe', '')}  (RegTAP services elsewhere: see references/probing.md)")
    return info


def cmd_regtap(args) -> None:
    rt = args.regtap
    print(f"RegTAP service: {rt}")
    sub = args.sub
    a = args.arg
    lim, show, mc = args.limit, args.show, args.maxcell
    lab = lambda s: f"regtap-{sub}-{re.sub(r'[^A-Za-z0-9]+', '-', a[0])[:40]}" + (f"-{s}" if s else "")
    if sub == "find":
        p = esc(a[0])
        regtap_print(rt, f"resources whose name, title, identifier or access URL contains {a[0]!r}",
                     f"SELECT TOP {lim} r.ivoid, r.res_type, r.short_name, r.res_title, c.standard_id, i.intf_role, i.access_url "
                     "FROM rr.resource AS r LEFT OUTER JOIN rr.capability AS c ON (r.ivoid = c.ivoid) "
                     "LEFT OUTER JOIN rr.interface AS i ON (c.ivoid = i.ivoid AND c.cap_index = i.cap_index) "
                     f"WHERE 1 = ivo_nocasematch(r.short_name, '%{p}%') OR 1 = ivo_nocasematch(r.res_title, '%{p}%') "
                     f"OR 1 = ivo_nocasematch(r.ivoid, '%{p}%') OR 1 = ivo_nocasematch(i.access_url, '%{p}%') ORDER BY r.ivoid",
                     show=show or lim, maxcell=mc or 90, label=lab(""))
        print("  Rows are in identifier order, not relevance order. A short or common fragment matches many unrelated records; "
              "prefer `regtap authority` or `regtap host` once you know the authority or hostname.")
    elif sub == "authority":
        p = esc(a[0].lower().replace("ivo://", "").strip("/"))
        regtap_print(rt, f"every resource under the authority ivo://{p}/",
                     f"SELECT TOP {max(lim, 500)} r.ivoid, r.res_type, r.short_name, r.updated, c.standard_id, i.access_url "
                     "FROM rr.resource AS r LEFT OUTER JOIN rr.capability AS c ON (r.ivoid = c.ivoid) "
                     "LEFT OUTER JOIN rr.interface AS i ON (c.ivoid = i.ivoid AND c.cap_index = i.cap_index AND i.intf_role = 'std') "
                     f"WHERE r.ivoid LIKE 'ivo://{p}/%' ORDER BY r.ivoid, c.standard_id",
                     show=show or max(lim, 500), maxcell=mc or 90, label=lab(""))
    elif sub == "host":
        p = esc(a[0])
        regtap_print(rt, f"every registered interface whose access URL is on {a[0]}",
                     "SELECT r.ivoid, r.res_type, r.short_name, c.standard_id, i.intf_type, i.intf_role, i.std_version, i.access_url "
                     "FROM rr.interface AS i JOIN rr.capability AS c ON (c.ivoid = i.ivoid AND c.cap_index = i.cap_index) "
                     "JOIN rr.resource AS r ON (r.ivoid = i.ivoid) "
                     f"WHERE 1 = ivo_nocasematch(i.access_url, '%{p}%') ORDER BY r.ivoid, c.standard_id", show=show or 200, maxcell=mc or 90,
                     label=lab("interfaces"))
        print("  The fragment is matched as a substring of the access URL: use part of the real hostname "
              "(an organisation's short domain may not appear in its service hostnames).")
        regtap_print(rt, f"resources whose reference URL is on {a[0]} (may have no interface on that host)",
                     f"SELECT TOP 100 ivoid, res_type, short_name, reference_url FROM rr.resource WHERE 1 = ivo_nocasematch(reference_url, '%{p}%')",
                     label=lab("reference-url"))
    elif sub == "resource":
        iv = esc(a[0].lower())
        regtap_print(rt, f"resource record {a[0]}",
                     "SELECT ivoid, res_type, created, updated, short_name, res_title, content_level, waveband, content_type, "
                     f"source_value, reference_url, rights, res_description FROM rr.resource WHERE ivoid = '{iv}'", maxcell=mc or 1500,
                     label=lab("record"))
        regtap_print(rt, "capabilities and interfaces",
                     "SELECT c.cap_index, c.cap_type, c.standard_id, i.intf_type, i.intf_role, i.std_version, i.url_use, i.access_url "
                     "FROM rr.capability AS c LEFT OUTER JOIN rr.interface AS i ON (c.ivoid = i.ivoid AND c.cap_index = i.cap_index) "
                     f"WHERE c.ivoid = '{iv}' ORDER BY c.cap_index", label=lab("capabilities"))
        regtap_print(rt, "res_detail (declared data models, languages, formats, limits, ...)",
                     f"SELECT cap_index, detail_xpath, detail_value FROM rr.res_detail WHERE ivoid = '{iv}' ORDER BY cap_index, detail_xpath", show=120, maxcell=mc or 90, label=lab("detail"))
        regtap_print(rt, "roles (names of people in a registry record are public there; leave them out of the report unless they matter)",
                     f"SELECT base_role, role_name, role_ivoid FROM rr.res_role WHERE ivoid = '{iv}'", show=20, label=lab("roles"))
        regtap_print(rt, "relationships", f"SELECT relationship_type, related_id, related_name FROM rr.relationship WHERE ivoid = '{iv}'", show=40, label=lab("relationships"))
        regtap_print(rt, "schemas listed in the registry record",
                     "SELECT s.schema_name, COUNT(*) AS n_tables FROM rr.res_schema AS s JOIN rr.res_table AS t "
                     f"ON (s.ivoid = t.ivoid AND s.schema_index = t.schema_index) WHERE s.ivoid = '{iv}' GROUP BY s.schema_name ORDER BY s.schema_name", show=80, label=lab("schemas"))
        regtap_print(rt, "tables carrying a table utype",
                     f"SELECT table_name, table_utype, table_type FROM rr.res_table WHERE ivoid = '{iv}' AND table_utype IS NOT NULL", show=60, label=lab("table-utypes"))
        print("  A record with no schemas has no registered tableset: registry clients cannot see its tables or columns. "
              "Seven RegTAP queries were used for this record.")
    elif sub == "tables":
        iv = esc(a[0].lower())
        like = f" AND 1 = ivo_nocasematch(table_name, '%{esc(a[1])}%')" if len(a) > 1 else ""
        regtap_print(rt, f"tables in the registry record of {a[0]}",
                     f"SELECT table_name, table_type, table_utype, table_title FROM rr.res_table WHERE ivoid = '{iv}'{like} ORDER BY table_name", show=200)
    elif sub == "columns":
        if len(a) < 2:
            sys.exit("usage: regtap columns IVOID TABLE_NAME")
        iv, tn = esc(a[0].lower()), esc(a[1].lower())
        # rr.table_column has no table name: it must be joined to rr.res_table on (ivoid, table_index).
        regtap_print(rt, f"columns of {a[1]} as registered for {a[0]}",
                     "SELECT col.name, col.datatype, col.arraysize, col.unit, col.ucd, col.utype, col.std, col.flag "
                     "FROM rr.table_column AS col JOIN rr.res_table AS t ON (col.ivoid = t.ivoid AND col.table_index = t.table_index) "
                     f"WHERE t.ivoid = '{iv}' AND 1 = ivo_nocasematch(t.table_name, '{tn}') ORDER BY col.column_index", show=300)
    elif sub == "utype":
        p = esc(a[0].lower())
        regtap_print(rt, f"registered tables whose table utype contains {a[0]!r} (who else implements this)",
                     f"SELECT ivoid, table_name, table_utype FROM rr.res_table WHERE table_utype LIKE '%{p}%' ORDER BY ivoid", show=200)
    elif sub == "datamodel":
        p = esc(a[0])
        only = (f" AND (1 = ivo_nocasematch(d.ivoid, '%{esc(a[1])}%') OR 1 = ivo_nocasematch(i.access_url, '%{esc(a[1])}%'))"
                if len(a) > 1 else "")
        regtap_print(rt, f"TAP services declaring a data model matching {a[0]!r}" + (f", restricted to {a[1]!r}" if len(a) > 1 else ""),
                     "SELECT d.ivoid, d.detail_value, i.access_url FROM rr.res_detail AS d JOIN rr.interface AS i "
                     "ON (d.ivoid = i.ivoid AND d.cap_index = i.cap_index) "
                     f"WHERE d.detail_xpath = '/capability/dataModel/@ivo-id' AND 1 = ivo_nocasematch(d.detail_value, '%{p}%') "
                     f"AND i.intf_role = 'std'{only} ORDER BY d.ivoid", show=show or 200, maxcell=mc or 90, label=lab(""))


# ----------------------------------------------------------------------------- DataLink


def cmd_datalink(args) -> None:
    print(f"DataLink GET {args.url}")
    res = vo_net.fetch(args.url, headers={"Accept": "application/x-votable+xml"}, timeout=args.timeout,
                       out=out_path("datalink", args.label or "links"), note="datalink links")
    print(f"  {res.describe()}")
    if not res.path or not res.nbytes:
        return
    print(f"  saved {vo_net.shown(res.path)}")
    ct = res.content_type.replace(" ", "").lower()
    print(f"  Content-Type {'carries' if 'content=datalink' in ct else 'DOES NOT carry'} content=datalink ({res.content_type!r})")
    if not is_votable(res.path):
        print(f"  not a VOTable: {sniff(res.path, 300)!r}")
        return
    st = votable_status(res.path)
    if st["status"] == "ERROR":
        print(f"  QUERY_STATUS=ERROR: {st['message'][:400]}")
        return
    try:
        fields, rows = parse_votable(res.path)
    except Exception as e:
        print(f"  could not decode: {e}")
        return
    names = [f["name"] for f in fields]
    print(f"  {len(rows)} links; fields: {', '.join(names)}")
    head = sniff(res.path, 20000)
    declared = sorted(set(re.findall(r"ivo://ivoa\.net/std/DataLink#links-[0-9.]+", head, re.I)))
    vot = re.search(r"<(?:\w+:)?VOTABLE[^>]*\bversion=[\"']([0-9.]+)", head)
    ctver = re.search(r"content=datalink[^;]*", ct)
    print(f"  version declared in the response: standardID {', '.join(declared) or '(none found in the header)'}; "
          f"VOTable {vot.group(1) if vot else '?'}. Compare with the standardID in the service's /capabilities and in the registry; "
          "a mismatch between them is worth a line in the report.")
    noucd = [f["name"] for f in fields if not f["ucd"]]
    print("  field UCDs: " + ", ".join(f"{f['name']}={f['ucd'] or '-'}" for f in fields)
          + (f"   ({len(noucd)} without UCD; check the DataLink field table before judging)" if noucd else ""))
    miss = [f for f in DATALINK_FIELDS_REQUIRED if f not in names]
    opt = [f for f in DATALINK_FIELDS_OPTIONAL if f in names]
    print(f"  required fields missing (DataLink 1.1 REC, Table 1; confirm it is still the current REC): {', '.join(miss) or 'none'}")
    print(f"  optional 1.1 fields present: {', '.join(opt) or 'none'}  (their absence is not a violation)")
    idx = {n: i for i, n in enumerate(names)}
    vocab = {}
    v = vo_net.fetch(DATALINK_VOCAB, headers={"Accept": "application/x-desise+json"}, timeout=45,
                     out=vo_net.work_dir() / "standards" / "vocab-datalink_core.json", note="datalink core vocabulary")
    if v.ok:
        try:
            vocab = json.loads(v.text()).get("terms", {})
        except Exception:
            vocab = {}
    print(f"  semantics checked against {DATALINK_VOCAB} fetched now ({len(vocab)} terms)" if vocab else
          "  vocabulary could not be fetched; semantics not checked")
    bad_excl, sem_count, unknown = 0, collections.Counter(), collections.Counter()
    desc_by_sem: dict[str, set] = collections.defaultdict(set)
    for r in rows:
        if "description" in idx and "semantics" in idx:
            desc_by_sem[r[idx["semantics"]] or "NULL"].add(r[idx["description"]] or "")
        present = [k for k in ("access_url", "service_def", "error_message") if k in idx and r[idx[k]]]
        if len(present) != 1:
            bad_excl += 1
        s = r[idx["semantics"]] if "semantics" in idx else None
        sem_count[s or "NULL"] += 1
        if vocab and s:
            term = s.split("#", 1)[1] if "#" in s else s
            if s.startswith("#") or s.startswith(("http://www.ivoa.net/rdf/datalink/core", "https://www.ivoa.net/rdf/datalink/core")):
                if term not in vocab:
                    unknown[s] += 1
                elif "deprecated" in vocab[term]:
                    unknown[s + " (deprecated)"] += 1
            else:
                unknown[s + " (not from the core vocabulary)"] += 1
    print(f"  rows not having exactly one of access_url/service_def/error_message: {bad_excl}")
    print("  semantics: " + ", ".join(f"{k}×{n}" for k, n in sem_count.most_common(20)))
    if unknown:
        print("  semantics to look at: " + ", ".join(f"{k}×{n}" for k, n in unknown.items()))
    for s, n in sem_count.most_common(6):
        d = desc_by_sem.get(s, set())
        if n >= 5:
            empty = " (some empty)" if "" in d else ""
            print(f"  {s}: {n} links share {len(d)} distinct description(s){empty}"
                  + ("  <- many links a client cannot tell apart by semantics and description alone" if n >= 20 and len(d) <= max(2, n // 20) else ""))
    if len(rows) >= 200:
        print(f"  {len(rows)} links for one ID is a large response; note how a client is expected to pick the science product.")
    for col in ("content_type", "link_auth", "content_qualifier"):
        if col in idx:
            c = collections.Counter((r[idx[col]] or "NULL") for r in rows)
            print(f"  {col}: " + ", ".join(f"{k}×{n}" for k, n in c.most_common(10)))
    show_rows(fields, rows, args.show, args.maxcell)
    try:
        root = ET.parse(res.path).getroot()
    except ET.ParseError:
        return
    descs = []
    for rsrc in root.iter():
        if local(rsrc.tag) == "RESOURCE" and rsrc.get("type") == "meta":
            params = {p.get("name"): p.get("value") for p in rsrc.iter() if local(p.tag) == "PARAM"}
            inputs = [p.get("name") for g in rsrc.iter() if local(g.tag) == "GROUP" and g.get("name") == "inputParams" for p in g if local(p.tag) == "PARAM"]
            has_group = any(local(g.tag) == "GROUP" and g.get("name") == "inputParams" for g in rsrc.iter())
            descs.append({"id": rsrc.get("ID", ""), "utype": rsrc.get("utype", ""), "std": params.get("standardID") or "-",
                          "url": params.get("accessURL") or "-", "inputs": inputs, "has_group": has_group})
    if not descs:
        print("  no service descriptors (RESOURCE type=\"meta\") in the response")
        return
    used = {r[idx["service_def"]] for r in rows if "service_def" in idx and r[idx["service_def"]]}
    print(f"  {len(descs)} service descriptors; {len(used)} referenced from service_def in the links table")
    kinds = collections.Counter((d["std"], urllib.parse.urlparse(d["url"]).netloc + urllib.parse.urlparse(d["url"]).path) for d in descs)
    for (std, where), n in kinds.most_common(8):
        print(f"    {n} × standardID={std} accessURL={where}")
    empty = [d for d in descs if not d["inputs"]]
    if empty:
        print(f"    {len(empty)} descriptor(s) have no inputParams PARAM ({sum(1 for d in empty if not d['has_group'])} lack the group itself): "
              "a client cannot build a call from the descriptor. Read what DataLink says about inputParams before ranking this.")
    dangling = used - {d["id"] for d in descs}
    if dangling:
        print(f"    service_def values with no matching descriptor ID: {', '.join(sorted(dangling)[:6])}")
    for d in descs[:4]:
        print(f"    e.g. ID={d['id']} utype={d['utype']} standardID={d['std']} accessURL={d['url']} inputParams=[{', '.join(i or '' for i in d['inputs'])}]")
    if len(descs) > 4:
        print(f"    … {len(descs) - 4} more in the saved file")
    nested = [d for d in descs if "datalink" in d["std"].lower()]
    if nested:
        print(f"    {len(nested)} descriptor(s) point at another DataLink service: links are nested. Follow ONE of them one level "
              "down (build the URL from accessURL and the ID input) to see what the second level holds, and stop there.")


# ----------------------------------------------------------------------------- log


def cmd_log(args) -> None:
    path = vo_net.work_dir() / "requests.jsonl"
    if not path.is_file():
        print("no requests logged in this work directory")
        return
    per: dict[str, dict] = collections.OrderedDict()
    for line in path.read_text(encoding="utf-8").splitlines():
        try:
            e = json.loads(line)
        except Exception:
            continue
        h = per.setdefault(e["host"], {"n": 0, "errors": 0, "timeouts": 0, "bytes": 0, "first": e["ts"], "last": e["ts"], "slowest": 0.0})
        h["n"] += 1
        h["bytes"] += e.get("bytes") or 0
        h["last"] = e["ts"]
        h["slowest"] = max(h["slowest"], e.get("elapsed_s") or 0)
        if e.get("error_kind") == "timeout":
            h["timeouts"] += 1
        elif e.get("error_kind"):
            h["errors"] += 1
    print(f"request log {vo_net.shown(path)}  (the table below is Markdown; paste it into Appendix B)")
    print()
    print("| Host | Requests | HTTP/connection errors | Timeouts | Bytes | First (UTC) | Last (UTC) | Slowest (s) |")
    print("|---|---|---|---|---|---|---|---|")
    for host, h in per.items():
        print(f"| {host} | {h['n']} | {h['errors']} | {h['timeouts']} | {h['bytes']} | {h['first']} | {h['last']} | {h['slowest']:.1f} |")
    print()
    print("Requests made by other tools (a STILTS validator, a web-fetch tool) are not in this log; count and report them separately.")
    print(f"minimum spacing between requests to one host: {vo_net.MIN_INTERVAL:.0f}s; User-Agent: {vo_net.USER_AGENT}")


@vo_net.die_on_guard
def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)

    def common(p, show=10):
        p.add_argument("--timeout", type=float, default=60, help="total seconds before giving up (default 60)")
        p.add_argument("--show", type=int, default=show, help="rows to print")
        p.add_argument("--maxcell", type=int, default=60, help="characters per cell before truncation")
        p.add_argument("--label", help="name for the saved file and the log entry")

    p = sub.add_parser("get", help="GET any URL")
    p.add_argument("url"); p.add_argument("--param", action="append", help="K=V query parameter (repeatable; values are URL-encoded)")
    p.add_argument("--accept"); p.add_argument("--profile", action="store_true"); p.add_argument("--head", type=int, default=0, help="print the first N bytes of a non-VOTable body")
    common(p, show=5); p.set_defaults(fn=cmd_get)

    p = sub.add_parser("head", help="HEAD request: does a link resolve, without downloading it")
    p.add_argument("url"); p.add_argument("--timeout", type=float, default=45); p.add_argument("--no-follow", action="store_true")
    p.add_argument("--label"); p.set_defaults(fn=cmd_head)

    p = sub.add_parser("vosi", help="VOSI endpoints of a service base URL")
    p.add_argument("base"); p.add_argument("--skip", action="append", choices=["capabilities", "availability", "tables", "examples"])
    p.add_argument("--timeout", type=float, default=60); p.add_argument("--tables-timeout", type=float, default=300)
    p.set_defaults(fn=cmd_vosi)

    p = sub.add_parser("tables", help="summarise a saved VOSI tables document")
    p.add_argument("file"); p.add_argument("--schema"); p.add_argument("--table"); p.add_argument("--grep"); p.add_argument("--utypes", action="store_true")
    p.add_argument("--gaps", action="store_true", help="count tables and columns lacking description, UCD, unit, datatype")
    p.add_argument("--maxcell", type=int, default=70, help="characters of each column description to print with --table")
    p.set_defaults(fn=cmd_tables)

    p = sub.add_parser("tap", help="run one ADQL query")
    p.add_argument("base"); p.add_argument("adql")
    p.add_argument("--maxrec", type=int, help="row limit sent as MAXREC (default 100 for data tables)")
    p.add_argument("--async", dest="use_async", action="store_true", help="use /async (the job is deleted afterwards)")
    p.add_argument("--format", help="RESPONSEFORMAT/FORMAT to request, e.g. votable/td")
    p.add_argument("--profile", action="store_true", help="per-column non-null and distinct counts over the returned rows")
    p.add_argument("--allow-unfiltered", metavar="REASON", help="override the full-scan guard, with the reason it is safe")
    common(p); p.set_defaults(fn=cmd_tap)

    p = sub.add_parser("find-tables", help="look tables up in TAP_SCHEMA by regex")
    p.add_argument("base"); p.add_argument("pattern"); p.set_defaults(fn=cmd_find_tables)

    p = sub.add_parser("colcheck", help="diff a table's TAP_SCHEMA columns against a reference list")
    p.add_argument("base", help="TAP base URL; write - with --tables-file or --registry"); p.add_argument("table")
    p.add_argument("--tables-file", help="take the columns from a saved VOSI tables document instead of querying (no request made)")
    p.add_argument("--registry", metavar="IVOID", help="take the columns from the registry record of IVOID (for archives that are off limits)")
    p.add_argument("--regtap", default=DEFAULT_REGTAP)
    p.add_argument("--ref", required=True, help="TSV with columns name, unit, ucd, utype; a cell may hold alternatives separated by || (see references/data/)")
    p.set_defaults(fn=cmd_colcheck)

    p = sub.add_parser("regtap", help="registry lookups")
    p.add_argument("sub", choices=["find", "authority", "host", "resource", "tables", "columns", "utype", "datamodel"])
    p.add_argument("--limit", type=int, default=200, help="row limit for find/authority (default 200; a warning is printed when it is hit)")
    p.add_argument("--show", type=int, default=0, help="rows to print (default: all returned)")
    p.add_argument("--maxcell", type=int, default=0, help="characters per cell before truncation")
    p.add_argument("arg", nargs="+"); p.add_argument("--regtap", default=DEFAULT_REGTAP, help=f"RegTAP endpoint (default {DEFAULT_REGTAP})")
    p.set_defaults(fn=cmd_regtap)

    p = sub.add_parser("datalink", help="check a {links} response")
    p.add_argument("url"); common(p, show=12); p.set_defaults(fn=cmd_datalink)

    p = sub.add_parser("log", help="summarise requests made so far"); p.set_defaults(fn=cmd_log)

    args = ap.parse_args()
    args.fn(args)


if __name__ == "__main__":
    main()
