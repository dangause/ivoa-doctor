# Probing playbook

Contents
1. Gentleness rules, and where they are enforced
2. Discovery: registry and beyond
3. TAP: metadata
4. TAP: sampling a data table
5. ObsCore questions and query shapes
6. DataLink and links to data
7. Other service types
8. Failure modes to expect
9. STILTS validators
10. Comparing with peers
11. Field notes on particular archives

`P` and `D` are the shell functions defined in SKILL.md for `scripts/vo_probe.py` and
`scripts/ivoa_standards.py`.
Request shapes below are starting points. Confirm parameter names and required behaviour in
the text of the version the service declares before a finding depends on them.

## 1. Gentleness rules, and where they are enforced

These archives are shared production services and some are fragile. A full-table scan that
a test database shrugs off can hold a connection pool on a 100-million-row ObsCore view for
half an hour and lock out real users. The rules exist to keep the assessment invisible to
the people using the archive.

| Rule | Enforced by |
|---|---|
| Prefer metadata endpoints (`/capabilities`, `/tables`, `tap_schema`, registry) to data queries | workflow order; you |
| Every query carries a row limit | `tap` always sends MAXREC (100 by default on data tables, refuses above 2000) |
| No unfiltered aggregate, DISTINCT, GROUP BY, ORDER BY, JOIN on data tables | `tap` refuses (exit 4) when there is no WHERE at all, unless every table is `tap_schema.*` or `rr.*` |
| Selective filters | you. The guard only checks that a WHERE exists. It cannot tell `WHERE calib_level >= 0` from a real filter, and it lets `DISTINCT` or `ORDER BY` through once any WHERE is present. Choosing a filter that is selective, on an indexed column, is your job |
| Timeouts | every request has a total deadline (60 s default; `/tables` 300 s) |
| One request at a time per host, spaced | 2 s minimum gap per host, kept across script runs |
| Bounded total load | 150 requests per host per work directory; a note at 60 (the registry host counts too: at the note, check that the remaining lookups are needed, then carry on) |
| Generic client identity, no personal details | `User-Agent: ivoa-doctor/1.0 (IVOA-test)`; nothing else is sent |
| Off-limits hosts are not contacted | checked before every request and on every redirect (exit 3). This covers the skill's scripts only: STILTS, a web-fetch tool, `curl` and client libraries know nothing about the list, so you must keep them away from those hosts yourself |
| Never download data products | you: use `head`, never `get`, on `access_url` values that are not DataLink |
| Clean up | `tap --async` deletes its job when done or abandoned |

`(IVOA-test)` in the User-Agent follows the IVOA Note on operational identification of
software components (softid): operators can filter such traffic out of usage statistics.

`--allow-unfiltered "reason"` overrides the scan guard. Use it only when metadata shows the
table is small (thousands of rows) and say so in the reason; it is logged. Never use it
because a filtered query was inconvenient to write.

Do not run things in parallel against one host, do not loop over collections or tables with
a query each when a metadata document already answers the question, and do not retry a
timeout more than once. If the archive's documentation states a usage policy or rate limit,
follow it and cite it in the method section. If responses slow down markedly during the run,
stop probing that host and report what you have.

If the user has said the archive is fragile or off limits: registry and documentation only.
The registry record often includes the full tableset (`P regtap tables IVOID`,
`P regtap columns IVOID TABLE`, `P colcheck - TABLE --registry IVOID --ref ...`), which
supports a real assessment of structure and metadata without touching the service. Say in
the report what could not be assessed without live access (behaviour, data values, link
resolution).

When the record has no tableset (common, and itself a finding about discoverability), the
remaining sources are, in order of weight: the archive's published documentation; its
public source code or deployment configuration, if the operators publish it (label this
"documentation (source repository, commit of DATE)": it shows what the software is written
to do, not what the deployed service does); and papers or IVOA talks by the archive team.
Where the registry and one of these disagree, report both and do not pick a winner: only a
live probe could. Read documentation hosted on an off-limits host only if the user agrees;
otherwise use copies elsewhere (the registry's `reference_url` target is often on a
different host) or leave it out and say so. Off-limits entries should name every hostname
that serves the archive's services and portal, which you learn from the registry
(`regtap authority`, `regtap host`) before writing the list. Sibling domains of the same
organisation that host unrelated services need not be listed; when unsure, list them.

## 2. Discovery: registry and beyond

```bash
P regtap find "alma"                  # name, title, ivoid or access URL contains this
                                      # (identifier order, 200 rows; warns when truncated)
P regtap authority jao.alma           # every record under ivo://jao.alma/, with interfaces
P regtap host "almascience"           # all registered interfaces on matching hosts
P regtap resource ivo://jao.alma/tap_na   # full record: capabilities, interfaces, details,
                                          # declared data models, schemas, table utypes
P regtap tables IVOID [fragment]      # tableset as registered
P regtap columns IVOID TABLE          # columns as registered
P regtap utype radio                  # who registers tables with a matching utype
P regtap datamodel obscore            # TAP services declaring a matching data model
P regtap datamodel obscore cadc       # the same, restricted to matching ivoids or URLs
```

`find` on a short name matches many unrelated records (every catalogue with the word in its
title). Use it to learn the authority and hostnames, then switch to `authority` and `host`,
which are exact. `host` matches a substring of the access URL, so give it part of the real
hostname. `resource` costs seven small queries per record; use it on the records that
matter, not on every mirror.

Notes:

- In RegTAP, `rr.table_column` has no table name. Columns are tied to tables through
  `(ivoid, table_index)` in `rr.res_table`; the `columns` preset does the join.
- `ivoid` values are stored lower-cased; string matching elsewhere uses `ivo_nocasematch`.
- The default RegTAP endpoint is GAVO's (https://dc.g-vo.org/tap). Others exist and are
  listed by `P regtap datamodel regtap`; pass one with `--regtap URL` if the default is down
  or to cross-check a surprising absence. Registries harvest on their own schedules, so a
  record changed in the last day or two may differ between them.
- Compare the registry record with the live `/capabilities`: version numbers, declared data
  models, access URLs (http vs https, old hostnames), and tables present in one but not the
  other. Stale registry records are a common, cheap-to-fix finding.
- Mirrors: an archive may register several equivalent services (regional mirrors). Probe
  one, list the others, and say which was probed.

Unregistered does not mean nonexistent. Also:

- Read the archive's own documentation and "VO services" pages (`P get URL --head 4000`).
- In a TAP `/capabilities`, look for sibling capabilities and for hints in `/examples`.
- Try conventional sibling paths once each, on the same host, where the profile suggests
  they might exist: `/tap`, `/sia2`, `/sia`, `/ssa`, `/scs` or `/conesearch`, `/datalink`,
  `/soda`, `/hips`. A 404 is an answer; do not crawl.
- DataLink and SODA services are frequently reachable only through `access_url` values and
  service descriptors, and are often unregistered. That is normal for DataLink.

Record how each service was found. "In documentation and live, not in the registry" is a
finding about discoverability.

## 3. TAP: metadata

`P vosi BASE` fetches and summarises four documents. What to take from each:

- **capabilities**: TAP version on the interface; `dataModel` entries (ObsCore, RegTAP,
  EPN-TAP, ...) with their `ivo-id`; ADQL versions; declared language features (geometry
  functions, string functions, UDFs); output formats; upload methods; retention, execution
  and output limits; security methods. Missing or empty sections are informative.
- **availability**: up or down, plus any note.
- **tables**: schemas, tables, columns with units, UCDs, utypes, datatypes, flags
  (indexed, primary), descriptions, foreign keys. Can be tens of MB. The script saves it
  and prints counts plus tables that look like standard data models. Some services list
  only table names unless asked for `/tables?detail=max`; when no columns come back the
  script asks once for full detail, saves that separately, and tells you which file to use.
  Then:
  ```bash
  P tables FILE --schema ivoa
  P tables FILE --table ivoa.obscore      # every column: unit, UCD, utype, flags, description
  P tables FILE --grep 'radio|visib'
  P tables FILE --utypes
  P tables FILE --gaps                    # columns and tables lacking description, UCD, unit
  ```
  Local analysis of a saved file costs the archive nothing, so prefer it to queries.
- **examples**: whether it exists and how many queries it offers. Example queries are also
  the operator's own statement of how the tables are meant to be used.

Then cross-check with TAP_SCHEMA, which is what clients actually query:

```bash
P find-tables BASE 'obscore|siav2|ssa'    # real table names, with case and utype
P colcheck BASE ivoa.ObsCore --ref $SKILL/references/data/obscore-1.1-mandatory.tsv
```

`colcheck` normally reads `tap_schema.columns` (two metadata queries). With
`P colcheck - TABLE --tables-file FILE --ref ...` it reads a saved `/tables` document and
makes no request; with `--registry IVOID` it reads the registered columns, for archives
that are off limits. The three sources can disagree with each other; that is worth
noticing. `colcheck` finds the table case-insensitively, lists missing columns, case differences,
metadata differences, extra columns, and which columns are flagged indexed (use those in
WHERE clauses). Its output is a mechanical diff, not a list of violations: read what the
document requires of each attribute, and read the reference file's header for its own
source, date and caveats (the ObsCore file records which errata were read and accepts
either the Recommendation's or the erratum's UCD where an accepted erratum changed one).

Queries against `tap_schema` are metadata queries and cheap; the guard allows them without a
filter. They are also the safe way to test language features:

```bash
P tap BASE "SELECT TOP 1 LOWER(table_name) FROM tap_schema.tables"     # is LOWER accepted?
P tap BASE "SELECT TOP 3 table_name FROM tap_schema.tables WHERE table_name ILIKE '%obs%'"
```

Test a feature only if its presence or absence matters to a finding (declared but failing,
or missing where clients of this profile need it).

## 4. TAP: sampling a data table

Order of preference for learning something about a table:

1. `/tables` and `tap_schema` (descriptions, `nrows` if present, indexes).
2. The registry record and the archive's documentation.
3. A bounded sample.

Shapes of safe samples:

```sql
-- a first look, once: no WHERE, but also nothing that forces a scan (no ORDER BY, no
-- DISTINCT, no aggregate), so a database returns the first rows it finds and stops.
-- This is the one acceptable unfiltered query; use it to learn real values to filter on.
SELECT TOP 20 * FROM ivoa.obscore

-- one collection (name taken from documentation or from a previous sample)
SELECT TOP 100 obs_collection, dataproduct_type, calib_level, obs_id, obs_publisher_did,
       access_format FROM ivoa.obscore WHERE obs_collection = 'XYZ'

-- a small cone around a position this archive certainly observed
SELECT TOP 100 ... FROM ivoa.obscore
WHERE 1 = CONTAINS(POINT('ICRS', s_ra, s_dec), CIRCLE('ICRS', 83.633, 22.014, 0.05))

-- the same without geometry functions
... WHERE s_ra BETWEEN 83.58 AND 83.68 AND s_dec BETWEEN 21.96 AND 22.06

-- everything sharing one identifier, to see what a row is
SELECT TOP 200 ... FROM ivoa.obscore WHERE obs_id = '<value from a sample>'
```

Every later sample filters on something selective and, where the metadata says so,
indexed: an identifier taken from the first look, one collection, a small cone, a short
time range. A WHERE on a low-cardinality column (`calib_level = 2`, `dataproduct_type =
'cube'`) is a filter in name only and can still scan; combine it with a selective one. The
service operator's own `/examples` queries show which filters they expect to be cheap, but
they are written for people, not for automated use: several archives publish examples that
sort or cross-match large tables. Read them; run at most one or two of the cheap ones.

Use `--profile` to get non-null and distinct counts per column over the returned rows. It
prints one line per column, so select the columns you care about instead of `*`. Those
numbers describe the sample. Write them as such: "in 100 rows of collection XYZ, ...".

To learn which values a column takes without `DISTINCT` over the table: sample several
contrasting slices (different collections, positions, epochs) and union the values you saw,
and say that the list is from samples and may be incomplete. If the documentation lists the
values, cite that and compare.

To learn a table's size: `/tables` `nrows`, registry, documentation, or the operator. If
none has it, write "row count not determined (no metadata source; whole-table count not run
by policy)". That sentence is a better outcome than a count that degrades the service.

If a small filtered query times out, record it as not determined with the timeout used. One
later retry with a tighter filter or `--async` is reasonable. A filtered query that times
out on a column flagged as indexed is itself worth a line in the report, as an observation,
with the caveat that one slow response does not characterise the service.

Use `--format votable/td` if a response cannot be decoded (binary serialisation without
astropy). Do not ask for CSV: some services ignore the format parameter, and the script
parses VOTable, which also carries the status INFO and column metadata.

## 5. ObsCore questions and query shapes

Establish the document first (`D status ObsCore`), read the sections you will cite, and
check what the service declares (`dataModel` in capabilities; table utype). Then answer:

- **Where is it and what is it called?** `find-tables`. The REC names the table; a table
  elsewhere (another schema, another name) is a finding only if the REC requires the name,
  so read that sentence.
- **Mandatory columns present, with the declared units, UCDs, utypes?** `colcheck`.
- **What does one row represent?** Take an `obs_id` from a sample and fetch all its rows.
  See what varies between them: spectral window, target, polarisation, product type, file.
  State the granularity in the archive's own terms (per file, per scan, per execution, per
  spectral window, per combined product).
- **Is `obs_publisher_did` unique per row?** In a sample of N rows, how many distinct
  values (`--profile`)? Then pick one value and query for it: more than one row back shows
  non-uniqueness directly. Report sample size; uniqueness over the whole table cannot be
  shown by sampling, only non-uniqueness can.
- **Which `calib_level` and `dataproduct_type` values occur?** From several slices. Compare
  with the values the document allows, and with the product-type vocabulary only if the
  document version in force points to it.
- **How does a row lead to data?** `access_format` and `access_url` in a sample: direct
  file, DataLink document, landing page, or empty. Follow one (section 6). Are there
  `access_estsize` values, and in which unit do they appear to be?
- **Do values follow the declared conventions?** Spot-check in a sample: spectral bounds in
  the declared unit and `em_min <= em_max`; times in the declared unit and scale;
  `s_region` present and parseable; `pol_states` form; `access_format` a media type. A
  radio archive storing frequency in a column declared as wavelength in metres is a classic.
- **Nulls in columns the REC says must not be null?** Within the sample only.
- **Proprietary data?** Is there `obs_release_date` or `data_rights`, and do protected rows
  appear with working or failing links? Do not try to authenticate.

Related tables: SIA2 and ObsCore usually share a backing table; an `ivoa.obscore_radio` or
similar extension table should be compared against the draft it claims (its utype) and the
current draft (`D texcols`, `colcheck`), as described in `standards.md`.

## 6. DataLink and links to data

```bash
P datalink "<access_url or links endpoint>?ID=<identifier>"
```

The script checks the response media type, the fields against DataLink 1.1 Table 1 (confirm
it is still the current REC), the exactly-one-of rule for
`access_url`/`service_def`/`error_message`, `semantics` values against the vocabulary as
served at that moment, and lists service descriptors with their `standardID`, access URL
and input parameters (this is how SODA cutout services are usually discovered).

The script also prints the DataLink standardID and VOTable version declared inside the
response, FIELD UCDs, how many distinct descriptions the links of each semantics term
carry, and a summary of service descriptors (count per standardID and access URL, how many
have no `inputParams`, a few examples; the rest stay in the saved file).

Things the response shape will not tell you, to check deliberately when relevant:

- `access_url` may sit on a different host from the TAP service. That host is part of the
  archive: it counts toward the same care, and must be checked against the off-limits list
  (the script does this) before anything else is used on it.
- Links can be nested: a descriptor whose standardID is DataLink points at a second links
  document (for example the contents of a tar file). Follow one, one level down, to
  describe what a user has to do to reach an individual file. Do not walk the tree.
- Error behaviour: one call with no `ID` and one with an unknown `ID`, if a finding might
  rest on it. Read the DataLink text on the required response for each case first.
- The version the response declares against the one in `/capabilities` and in the registry.

Check which DataLink version the service registers or declares before judging: fields that
are optional in 1.1 did not exist in 1.0. Look at whether `#this` is present, whether
`content_type` and `content_length` are filled, whether descriptions are useful, and
whether related products (calibration, previews, auxiliary files, progenitors) are linked.

For the links themselves: `P head URL` on one `#this` link and one other. A 401 or 403 on
proprietary data is normal. Servers that reject HEAD are common; record "not determined"
and move on. Do not GET data products, and do not invoke SODA or other processing services
(reading their descriptor is enough to report what they offer).

## 7. Other service types

Fetch `/capabilities` and `/availability` for each, then at most one or two small queries.
`P vosi BASE --skip tables --skip examples` works for any DAL service that follows VOSI
(it parses the capabilities; the TAP-specific parts are simply absent). Note that the VOSI
endpoints of a sibling service are not always beside the query endpoint: take their URLs
from the registry record or from the capabilities document when `BASE/capabilities` is 404.
Typical shapes:

```bash
# SIA 2: ObsCore-shaped response
P get "BASE/query" --param "POS=CIRCLE 83.633 22.014 0.05" --param MAXREC=5 --show 3
# SIA 1 / SSA metadata-only queries
P get "BASE" --param FORMAT=METADATA                       # SIA 1
P get "BASE" --param REQUEST=queryData --param FORMAT=METADATA   # SSA
# Simple cone search, small radius
P get "BASE" --param RA=83.633 --param DEC=22.014 --param SR=0.02 --show 3
# HiPS: the properties file is small text; never fetch tiles or the MOC
P get "BASE/properties" --head 3000
P head "BASE/Moc.fits"
```

For each, compare what the response declares with what the registry record says, and check
the error behaviour once with a deliberately malformed parameter only if a finding needs it.

Services for which a registry record exists but the endpoint fails are findings (stale
registration). Services of types that do not fit the archive's profile are not expected and
their absence is not a finding (see `profiles.md`).

## 8. Failure modes to expect

| What happens | What to do |
|---|---|
| HTTP 200 with a VOTable whose `QUERY_STATUS` is `ERROR` | The scripts read the body and report the error. Never judge by status line. Whether a 200 for an error is itself a defect depends on the TAP/DALI text for sync errors: read it. |
| HTTP 200 or 404 with an HTML page (servlet container error, login page, portal) where XML was expected | Reported as "not a VOSI document" with the page title. A missing `/capabilities` is a significant finding; cite the VOSI/TAP requirement. |
| Service ignores `FORMAT=csv`/`RESPONSEFORMAT` | Do not depend on formats; parse VOTable. Mention only if the format is declared in capabilities. |
| `/tables` is very large | Saved to disk, summarised; explore with `P tables`. Note the size in the report: clients feel it too. |
| Table or column names differ in case, or are quoted mixed-case identifiers, or standard columns are renamed | Discover names with `find-tables` / `colcheck` first. Use names exactly as listed. |
| Timeout | "Not determined", with the timeout. Slow is not unsupported. One retry at most. |
| A function is rejected | Distinguish "not declared and not supported" (may be an optional feature: read ADQL and TAPRegExt) from "declared but failing" (a defect). |
| Sync kills long queries with an error after a fixed time | Record the observed limit; compare with `executionDuration` in capabilities if declared. |
| Geometry predicates fail on rows with null regions, or only in sync or only in async | Record exactly which form worked; do not generalise to "geometry unsupported". |
| Registry record points to an old host or http URL that redirects | Note it; redirects to an off-limits host are refused by the scripts. |
| Async job stuck in QUEUED/EXECUTING | The script aborts and deletes it after the deadline. "Not determined". |
| Authentication required | Do not attempt it. Report what is visible anonymously and say so. |

A probe that fails because of a bug or assumption on the client side (wrong parameter name,
wrong table name) is not evidence about the service. Re-read the error message before
recording anything.

## 9. STILTS validators

Use them if `stilts -version` works (STILTS bundles or finds its own Java; `java -version`
failing does not mean STILTS cannot run). Do not install software without asking the user.
If unavailable, say in the method section that validators were not run.

The validators are a different kind of client from the skill's scripts, and that shapes how
they may be used:

- `taplint` does not pass through `vo_net.py`. The off-limits list, the rate limit, the
  request budget and the request log do not apply to it.
- It takes one `tapurl`, then reads `/capabilities` and **follows the access URLs it finds
  there**. Pointing it at a copy of a service's documents on another host does not keep it
  away from the real service unless those URLs are rewritten.
- Some stages that sound like document checks submit queries. `EXA` fetches the examples
  document and every continuation document it links to, then **runs every example query**
  through sync. Operators write examples for people: they include cross-matches and sorted
  scans of large tables.
- Requests seen on 2026-12-08 from STILTS 3.5-4 carried `User-Agent: STILTS/3.5-4
  Java/11.0.26`, with no `(IVOA-test)` marker.

This was learned the hard way while building the skill: a run intended to be offline
reached a production service and executed its example queries for three minutes. Hence
the rule below.

**Rule: never give `taplint` the URL of a live service unless the user has asked for that
in this conversation. Never run any STILTS command against a host that is off limits.**

### What to run by default: document checks, offline

`scripts/validator_rehearsal.py` runs `taplint` against a local stand-in that serves the
VOSI documents already saved by `P vosi`. It rewrites every access URL in them to
`127.0.0.1` and routes all other traffic to a dead proxy, so nothing can reach the archive.
For the stages that only read documents, the output is a real validation of the archive's
documents at no cost to the archive:

```bash
python3 "$SKILL/scripts/validator_rehearsal.py" \
    "$IVOA_DOCTOR_WORK/vosi/<host>_tap_" --stages "TMV TME CPV CAP AVV UUC"
```

| Stages | What they check | Requests (STILTS 3.5-4, measured on the stand-in) |
|---|---|---|
| `TMV TME` | `/tables` against the XML schema; table metadata content | `/tables` twice, one of them `?detail=max` |
| `CPV CAP` | `/capabilities` against the schema; TAP and TAPRegExt content | `/capabilities` three times |
| `AVV` | `/availability` against the schema | once |
| `UUC` | units and UCDs in the metadata already fetched | none |

Six GETs in all and no queries. The script prints the requests it saw, so re-measure with
the installed STILTS version instead of trusting this table. If `P vosi` saved a `tables-detail-max`
copy (the default document had no columns), the stand-in serves that one. What this offline run cannot cover: HTTP headers and
status codes of the real service (the stand-in sets its own), and anything requiring a
query. Say so in the method section: "taplint document stages run on saved copies".

`votlint votable=FILE` and `datalinklint votable=FILE` work on saved responses and send
nothing. Give `datalinklint` the version the service declares (`version=1.0` or `1.1`),
since it otherwise reports 1.1-only expectations against a 1.0 service. Check parameter
names with `-help` for the installed version.

### Query stages: only on request

| Stages | What they do |
|---|---|
| `EXA` | runs every example query (see above) |
| `TMS TMC` | read TAP_SCHEMA by query and compare with `/tables`; large result sets on big schemas |
| `QGE QPO QAS UWS` | submit test queries in sync GET, sync POST and async modes; create and control UWS jobs |
| `MDQ` | one query per table, comparing result columns with declared metadata |
| `OBS` `LOC` `EPN` | data-model checks by querying the model's table, which may be the largest in the archive |
| `UPL` | queries with table uploads |

Their load cannot be measured offline: the stand-in cannot answer queries, so a rehearsal
shows only which endpoints are hit and the first queries attempted (a lower bound). The
default `taplint` run includes all of them. So:

- Do not run them unless the user asks, and never on an archive described as fragile.
- If asked: rehearse the stage first to see its first queries; run one stage at a time,
  restricted with `tables=<one table>` and `maxtable=1` where the stage accepts them; leave
  `EXA` out unless the user names it; save the output and count the `I-...-QSUB` lines, and
  report that count and the STILTS User-Agent in the method section, since these requests
  are not in the skill's log.

### Reading validator output

Validator messages are leads, not findings. An `E` line means the validator's expectation
was not met; the expectation may come from a schema version or a document version other
than the one the service declares (a `/tables` document with elements from a newer
VODataService than the validator's schema produces thousands of identical `E` lines).
Group identical messages, confirm the requirement in the current text of the document the
message names, and only then decide whether there is a finding and of which class. Report
the STILTS version used.

## 10. Comparing with peers

A comparison earns its place when it turns an abstract point into a concrete one ("the
three peers sampled all link rows through DataLink with `#this`") or shows what adopting a
draft looks like in practice. Choose one to three archives of the same profile, found via
the registry (`P regtap datamodel obscore`, `P regtap utype ...`) or the user's suggestion.
Per peer: `/capabilities` and 5 to 20 sampled rows. State the sample ("one collection, 12
rows") in the table itself. Do not rank peers or draw conclusions about them beyond what
the sample shows; they are context, not subjects.

A compact comparison table works well: archive, ObsCore table name, whether ObsCore is
declared in capabilities, notable ADQL features, what one row is, how a row links to data,
sample size.

## 11. Field notes on particular archives

Hints recorded on 2026-12-08 from one user's working notes. They are leads to confirm, not
evidence, and they will age.

- ALMA: three regional mirrors register TAP, SIA2 and DataLink separately. ObsCore rows are
  per target and spectral window within a Member OUS; `obs_publisher_did` is shared across
  such rows; `access_url` points at DataLink. Seen in a test run of this skill on
  2026-12-08: `/tables` lists columns only with `?detail=max`; DataLink documents are large
  (hundreds to over a thousand links) and nest a second level for tar contents.
- CADC: the TAP service lives at a path other than `/tap`; both `ivoa.ObsCore` and the
  native `caom2` tables are exposed. Mixed-case table names.
- Some services place ObsCore outside the `ivoa` schema, return HTML for `/capabilities`,
  or answer sync timeouts with HTTP 200 and an error VOTable.
- `data-query.nrao.edu` is listed in `config/off-limits-hosts.txt`.
