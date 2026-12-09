---
name: ivoa-doctor
description: Deep-dive assessment of an astronomy archive's Virtual Observatory (IVOA) services, producing one concise, evidence-backed report - the few changes that matter most, a ranked table of non-compliances and weaknesses judged against the current IVOA standards with suggested fixes, directory-tree diagrams of the services, the archive profile and service inventory, and how the data is modelled. Use this skill whenever the user asks to assess, audit, review, check, diagnose, validate or "doctor" an archive, data centre, TAP URL, or IVOA identifier (ivo://...) for IVOA/VO compliance or quality, asks what VO services an archive has or whether they are registered, wants an ObsCore, TAP, DataLink, SIA, SSA, cone search, SODA or HiPS implementation reviewed, asks which version of an IVOA standard is current or whether a service follows a draft, or wants one archive compared with others. Also use it for requests like "run ivoa-doctor on X", "how VO-compliant is X", "what should X fix in its TAP service", even when the word "IVOA" is not used.
---

# ivoa-doctor

Given an archive (a name, a TAP or other service URL, or an IVOA identifier), investigate it
and write one report for archive engineers and astronomy software developers. The report is
about what to change: where the archive departs from the standards, how much each departure
matters, and what to do first. What the archive holds, what VO services it runs and how its
data is modelled are there as context for those findings, kept short.

Three things make this hard, and the workflow is built around them:

1. **Standards currency.** IVOA documents exist as Recommendations, Proposed Recommendations,
   Working Drafts, Notes and Endorsed Notes; superseded versions stay online; searches
   surface old drafts; deployed services often follow a draft that has since changed. Your
   memory of a standard is one more unverified source. Establish what is current at run time
   from primary sources and read the text you cite.
2. **Shared, fragile services.** These are production archives used by working astronomers.
   Some fall over under modest automated load. One operator had to ask a well-meaning
   client to stop because routine probes were overloading their TAP service. A report is not
   worth an outage.
3. **Honest evidence.** A reader will act on the findings. They need to know what was
   observed, what was read in documentation, what was inferred, and from how small a sample.

## Tools

All network access goes through the bundled scripts. They enforce the gentleness rules in
code (rate limit per host, request budget, off-limits list, total timeouts, generic
`User-Agent: ivoa-doctor/1.0 (IVOA-test)`), save every response to disk, and print short
summaries, so large documents never enter the conversation. Do not use `curl`, `wget`, pyvo,
astroquery or ad hoc `requests` code against an archive: that traffic would bypass the
guards and the evidence log. A general web-fetch or search tool is acceptable for reading
an archive's human documentation pages and for finding them, never for service endpoints,
and never for a host that is off limits. The guards live in these scripts and nowhere else:
any other tool you use is unguarded, and keeping it away from the archive is up to you.

Set this up at the start of every shell command that uses the scripts (`SKILL` is the
directory containing this file; shell state does not carry over between commands, and the
functions are needed because a command stored in a variable does not run in zsh):

```bash
SKILL=<directory of this file>
export IVOA_DOCTOR_WORK="$PWD/ivoa-doctor-work/<archive-slug>"   # evidence for this run
mkdir -p "$IVOA_DOCTOR_WORK"
P() { python3 "$SKILL/scripts/vo_probe.py" "$@"; }        # service probes
D() { python3 "$SKILL/scripts/ivoa_standards.py" "$@"; }  # standards currency and spec text
```

The scripts print saved-file paths as `$IVOA_DOCTOR_WORK/...`; they can be pasted back into
a command as they are.

| Command | Use |
|---|---|
| `P regtap find\|authority\|host\|resource\|tables\|columns\|utype\|datamodel ARG` | registry lookups (RegTAP) |
| `P vosi BASE` | `/capabilities`, `/availability`, `/tables`, `/examples`, each summarised |
| `P tables FILE [--schema S \| --table T \| --grep RE \| --utypes \| --gaps]` | explore a saved `/tables` document; count metadata gaps |
| `P find-tables BASE REGEX` | find the real name of a table (case, schema) in TAP_SCHEMA |
| `P tap BASE "ADQL" [--maxrec N] [--profile] [--async]` | one guarded, row-limited query |
| `P colcheck BASE TABLE --ref REF.tsv` | diff a table's columns against a reference list (`--tables-file FILE` or `--registry IVOID` instead of querying) |
| `P datalink URL` | fetch and check a DataLink links response |
| `P head URL` | does a link resolve, without downloading it |
| `P get URL [--param K=V]` | any other GET (SIA, SSA, cone search, HiPS properties, docs) |
| `P log` | per-host request counts, as a Markdown table for the report's method section |
| `D status NAME...` | version, status, date of a document from three primary sources |
| `D index [PATTERN]` | the IVOA documents index, parsed |
| `D text NAME [--date YYYYMMDD \| --github] [--grep RE] [--max N] [--quiet]` | download a spec, extract text, search it |
| `D errata NAME [--grep RE]` | a Recommendation's accepted, rejected and proposed errata, saved as text |
| `D texcols NAME` | column tables of a draft's working source, as a `colcheck` reference |
| `D vocab NAME [--describe]` | an IVOA vocabulary as served now (e.g. `datalink/core`, `product-type`) |
| `D snapshot` | regenerate `references/standards-snapshot.md` |
| `python3 $SKILL/scripts/validator_rehearsal.py PREFIX --stages "..."` | run STILTS `taplint` on saved documents, offline (step 6) |

Each has `-h`. Exit code 3 means a guard refused the request (off limits or budget), 4 means
the query guard refused an unfiltered scan. Treat both as decisions, not obstacles.

## Reference files

Read these when you reach the step that needs them.

- `references/standards.md` - how to establish which document version is current, the traps,
  and how to cite. Read before step 2.
- `references/standards-snapshot.md` - a dated map of documents. A starting point only.
- `references/probing.md` - probe playbook by service type, the gentleness rules and why,
  known failure modes, registry recipes, STILTS validators. Read before step 3.
- `references/profiles.md` - what to examine for each kind of archive. Read at step 4.
- `references/report.md` - report structure and length, what to leave out, tree diagram
  style, severity ranking, evidence labels, voice. Read before writing.
- `references/data/obscore-1.1-mandatory.tsv` - ObsCore 1.1 mandatory columns as amended
  by the accepted errata, with its source and verification date in the header.

## Workflow

### 0. Scope and constraints

Work out what was given: a name, a service URL, or an `ivo://` identifier. Note anything the
user said about the archive's condition.

**If the user says the archive is fragile, paused, or off limits**, nothing may contact it:
not the scripts, not a validator, not a web-fetch tool. In this order:

1. Find its hostnames from the registry, which costs the archive nothing
   (`P regtap find NAME`, then `P regtap authority AUTH` or `P regtap host FRAGMENT`).
2. Write every hostname that serves its services or portal to
   `$IVOA_DOCTOR_WORK/off-limits-hosts.txt` (one per line, reason after `#`), before any
   other request. The scripts then refuse those hosts (exit 3), including on redirects.
3. Assess from the registry, published documentation and anything the user supplies
   (`references/probing.md` section 1 lists the fallbacks when the registry record has no
   tableset). Say at the top of the report that no live probe was made and why.

The list protects only against the skill's own scripts. Do not run STILTS against such an
archive in any form that could reach it, and do not fetch its pages with another tool
unless the user agrees. `config/off-limits-hosts.txt` in the skill holds standing entries
that apply to every run. If a script prints `OFF LIMITS`, do not look for another route to
that host (a mirror on a different host is fine only if the user agrees it is a separate
service). Remove a standing entry only when the user says the operator has lifted it.

If the request is ambiguous about which archive or which of several services is meant, pick
the most plausible reading and state it at the top of the report rather than stopping.

### 1. Discover the services

Start from the registry, because it costs the archive nothing:

```bash
P regtap find "<name or fragment>"        # by name, title, identifier, URL
P regtap host "<hostname fragment>"       # everything registered on that host
P regtap resource "ivo://authority/key"   # one record in full
```

Then look beyond it. Unregistered does not mean nonexistent: read the archive's own
documentation pages (`P get URL --head 4000`), look in `/capabilities` for sibling services, and try the
conventional sibling paths listed in `references/probing.md` once each. Record for every
service: base URL, standard, whether registered (and under which ivoid), and how you learned
of it. A service found only in documentation is a registry finding in itself.

### 2. Establish the current standards

Check the date at the top of `references/standards-snapshot.md`. If it is older than about
30 days, run `D snapshot` (a few minutes; it contacts only ivoa.net and GitHub).

For every document you will judge the archive against, run `D status NAME` during this run
and keep the output. It shows the documents index entry, the document repository's landing
page, and the GitHub working source with recent commit dates, and prints a NOTE where they
disagree. Follow `references/standards.md` for how to read disagreements.

Before a finding cites a requirement, read that requirement in the document itself
(`D text NAME --grep ...`, then read around the hit in the saved file). Quote or closely
paraphrase the sentence, with section number. For a Recommendation, run `D errata NAME`
too: accepted errata amend the text, and a service may be following one. If you cannot find the sentence, you do not
have a finding; you have a question, and it goes in the open questions list.

### 3. Read the metadata

For each TAP service: `P vosi BASE`. This is usually four requests and tells you most of
what you need: declared standards and versions, data models, ADQL features, output formats,
limits, schemas, tables, examples (five requests when the service lists columns only with
`?detail=max`; the script handles that and says which file has the columns). Explore the
saved tables document with `P tables`; never read it into context (they reach tens of MB). For other service types, fetch their
`/capabilities` and `/availability` the same way and see `references/probing.md`.

Validate what comes back rather than trusting the status line: an HTML error page can
arrive with HTTP 200, and a VOTable error can too. The scripts report the body's real
content; read those lines.

### 4. Profile the archive, then plan

From the registry record, table names and descriptions, documentation, and at most a few
small samples, write down what the archive holds: wavelength regimes, facilities, kinds of
product (raw, calibrated, visibilities, images, cubes, spectra, time series, event lists,
catalogs), approximate scale if metadata gives it, and access restrictions.

Then read `references/profiles.md` and write a short probe plan tailored to that profile:
which standards are relevant, which are not applicable and why, which draft extensions are
worth mentioning, and the specific queries you intend to run. A radio interferometry
archive, an X-ray mission archive and a catalog service must not get the same checklist. A
standard that does not apply is "not applicable" with a reason, never a finding.

Keep the plan small. A thorough assessment of one TAP service normally needs 4 metadata
requests and 15 to 30 sampled queries. The scripts print a note at 60 requests to one host:
at that point ask yourself what the remaining ones are for, drop any that a saved document
already answers, and continue only with those a finding depends on. (The registry host
reaches 60 sooner in a registry-only run; the same check applies.)

### 5. Sample how the data is modelled

Discover real names first (`P find-tables`, `P colcheck`): table and column names vary in
case and some services rename standard columns. Then sample with small, filtered queries.
The rules, which the `tap` command enforces where it can:

- every query has a row limit (the script always sends MAXREC; default 100);
- one first look without a WHERE is fine (`SELECT TOP 20 * FROM table`, nothing that
  forces a scan). Every query after it filters on something selective: an identifier taken
  from the first look, one collection, a small cone, a short time range, preferably on a
  column the metadata flags as indexed. A WHERE on a column with a handful of values is not
  selective;
- no whole-table `COUNT(*)`, `DISTINCT`, `GROUP BY` or `ORDER BY`. Get sizes from `/tables`
  `nrows`, the registry, or documentation; if none gives it, the size is "not determined".
  The script refuses these when there is no WHERE at all; it cannot judge whether a WHERE
  is selective, so that part is on you;
- one request at a time per host; the scripts space them;
- a timeout or a truncated response is "not determined (timed out after N s)". It is not
  "unsupported" and not "no rows". Retry once later at most, with a tighter filter.

For an ObsCore table, the questions are in `references/probing.md`: what one row
represents, whether `obs_publisher_did` is unique, which `calib_level` and
`dataproduct_type` values occur, how a row leads to data, and whether units and value
conventions match what the columns declare. Sample more than one collection where the
archive has several; behaviour often differs between them.

Follow the link to data: `P datalink` for a DataLink `access_url`, `P head` for a direct
link. Where the links document points at a further links document, follow one of those one
more level, so the report can say what a user must do to reach a file. The link may be on
a different host from the TAP service; it is still the archive. Never GET a data product,
and do not invoke cutout or other processing services.

### 6. Validators and comparisons, where they earn their cost

If STILTS is present (`stilts -version` works; do not install software without asking):

- run `votlint` and `datalinklint` on responses already saved; they send nothing;
- run the `taplint` document stages offline with `scripts/validator_rehearsal.py`, which
  serves the saved VOSI documents from a local stand-in and blocks all other traffic.

Do not give `taplint` the URL of a live service unless the user has asked for that in this
conversation, and never for an off-limits host. It bypasses every guard in this skill,
follows the access URLs in `/capabilities`, and several of its stages run queries (`EXA`
runs every example query the operator publishes). `references/probing.md` section 9 has
the stage tables and what to do if the user does ask. Treat validator messages as leads to
confirm in the standard's text. If STILTS is not present, say so in the report.

Compare with one to three mature archives of the same profile where a comparison makes a
finding concrete (for example how peers expose the same kind of product). Find peers through
the registry (`P regtap datamodel obscore`, `P regtap utype ...`), and keep each peer to
its `/capabilities` plus a handful of sampled rows. Peers are production services too.

### 7. Judge and rank

For each candidate finding, settle four things before it enters the table: the exact
document, version, status and date it rests on; the sentence in that document; the evidence
(URL or query, and what came back); and its class. Classes, in ranking order:

1. **Violation of a Recommendation** ("must"/"shall", or a mandatory element).
2. **Departure from "should" guidance** in a Recommendation.
3. **Departure from best practice** in a Note or Endorsed Note, or from common practice
   among mature peers (say which).
4. **Opportunity**: optional features, or adopting a draft (PR, WD, PEN). Divergence from a
   draft is never a violation. If a service implements an older draft of something still in
   flux, say which draft it matches and what changed since; that is information, and often
   the right advice is to wait for the document to settle.

Within a class, order by effect on users and clients. Also record what the archive does
well; an assessment that lists only faults misleads about overall quality.

### 8. Write the report

Follow `references/report.md`. The report leads with a summary and the ranked findings and
their fixes; the description of the archive and its services is short context after them.
Aim for 3,500 to 5,000 words for one archive: most of what the investigation turned up stays
in the evidence directory, and a long report gets its findings read less. Write it to
`ivoa-doctor-<archive-slug>-<YYYY-MM-DD>.md` in the working directory (not inside the
evidence directory), then tell the user where it is, the three or four headline results, and
anything not determined. Offer once, in a line, to publish it as a shareable page if the
environment supports that and the user has not ruled it out; do not publish unasked.

Before finishing, check the draft against this list:

- It is within the length in `references/report.md`, about half of it is findings, and no
  fact is stated twice.
- Every finding names document, version, status and date, and cites a section.
- Every finding's evidence is an exact URL or query plus what came back, with the date.
- Each statement of fact is marked as probed live, from documentation, from the registry, or
  inferred; samples give their size ("one collection, 12 rows").
- Nothing generalises from one table or one collection to the whole service without saying so.
- Timeouts and unreachable resources are listed as "not determined", with reasons.
- Draft-based observations are in the opportunities class.
- The method section gives per-host request counts (`P log`), counts separately any
  requests made by other tools, and states any host not contacted and why.
- No personal details, credentials, paths or internal hostnames from the user's
  environment, and no names or e-mail addresses of archive staff taken from registry
  records or service documents.
