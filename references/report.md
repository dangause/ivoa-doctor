# The report

One Markdown document. Readers are archive engineers and astronomy software developers:
people who will check the claims and then decide what to change. Most will read the summary
and the findings table and stop; a few will reproduce every query.

So the report is built around what to change. The findings and their fixes are the body.
The description of the archive and its services is context: enough for a reader to trust
the findings and place them, and no more. The operators already know what services they
run.

## Voice

Careful software documentation: plain, specific, concise. No sales tone, no padding, no
praise formulas, no hedging stacked on hedging.

- State what was observed and where. "`/capabilities` returns HTTP 404 with an HTML body
  (probed 2026-12-08)" rather than "there appear to be some issues with capabilities".
- Use the standards' own words for obligation: must, should, may. Do not upgrade a
  "should" to a requirement, or call divergence from a draft non-compliance.
- Numbers come with their basis: "20 of 20 sampled rows (one collection)".
- Name things exactly: URLs, table and column names in code font, document versions.
- Write for a reader who was not present: define a term the first time, write complete
  sentences, avoid labels invented during the investigation.
- Criticism is of the service, stated as fact plus consequence. The operators are
  colleagues who will read this.
- Say what works, briefly. A few concrete strengths are part of an honest assessment.

## Length and selection

A report on one archive is 3,500 to 5,000 words (roughly 250 to 350 lines of Markdown with
prose wrapped at 100 characters and one line per table row), appendices included. A data
centre with several unrelated services may reach 6,500 words. The summary and findings
together are about half of it. Count with `wc -w` before finishing.

The investigation produces far more than the report should carry. Most of what you learned
stays in the evidence directory. For each sentence about the archive, ask whether a reader
needs it to understand, trust or act on a finding. If not, leave it out or reduce it to a
table cell. In particular:

- Say each thing once. The summary names the top changes in a sentence each; the findings
  section carries the substance; sections 3 to 5 do not restate findings, they refer to
  them by number.
- Do not narrate the investigation (which query came first, what was tried). The method
  appendix states the load; the evidence list gives the queries.
- Do not list what a service declares when nothing is wrong with it. "TAP 1.1 with ADQL
  2.0, async and upload" is enough; the full capabilities are in the saved document.
- Things that were checked and found correct get one line in "What works" or one table
  row, not a paragraph each.
- Prefer a table to prose wherever the content is a list of like things.

Budgets, as a guide: summary 250 words; trees 40 lines; archive and services 350 words;
modelling 600; the three appendices 800 together. Table cells count: a cell of more than
about 40 words is a paragraph hiding in a table, so shorten it or move the point to prose.

## Evidence labels

Mark each factual statement, or each block of them, with its basis and date:

| Label | Meaning |
|---|---|
| **probed** | Observed in a live response during this run. Give the URL or query. |
| **registry** | From a registry record (name the RegTAP service queried). |
| **documentation** | Read on the archive's or a third party's pages. Give the URL. For published source code or configuration, write "documentation (source repository, commit of DATE)": it shows what the software is written to do, which may differ from what is deployed. |
| **inferred** | Reasoned from the above. Say from what. |
| **not determined** | Tried and could not establish (timeout, refused, unreachable), or deliberately not attempted (load, off limits). Give the reason. |

State the default once ("everything below was probed on 2026-12-08 unless labelled
otherwise") and label only the exceptions. In tables, use a column where bases differ.
Never present registry or documentation content as if it had been observed live, and never
present a sample as the table.

## Structure

Use these sections in this order.

```markdown
# IVOA assessment: <archive name>

<Two or three sentences: what was assessed, when, in which mode (live probes, or registry
and documentation only and why), and the single most important conclusion.>

| | |
|---|---|
| Target | <as given by the user, and how it was resolved> |
| Date and mode | <YYYY-MM-DD>; live, gentle probes / registry and documentation only (<reason>) |
| Services assessed | <base URLs; "probed" or "not contacted" for each> |
| Not contacted | <hosts, with reasons; "none" otherwise> |

## 1. Summary
## 2. Findings
## 3. Service structure
## 4. Archive and services
## 5. How the data is modelled
## Appendix A. Standards consulted
## Appendix B. Method and load
## Appendix C. Not determined
```

### 1. Summary

The part everyone reads. Three short blocks:

- **Assessment**: one paragraph. How the archive stands overall and where its weaknesses
  cluster.
- **Changes that matter most**: three to five, numbered, in order of benefit to users,
  each one sentence with its finding number. This order may differ from the table's, which
  is by class of rule; say so in a clause when it does.
- **What works**: three to five bullets of one short sentence each.

End with one sentence naming what could not be assessed (details in Appendix C).

### 2. Findings

One ranked table, an evidence list, then details.

| # | Severity | Impact | Finding | Judged against | Evidence | Suggested fix |
|---|---|---|---|---|---|---|

Keep cells short: the finding in at most 25 words, the fix in at most 20. A row that needs
more gets a detail paragraph.

- **Severity** is the class of the rule, in this order:
  - **S1 Requirement**: a "must"/"shall" or mandatory element of a full Recommendation.
  - **S2 Recommended**: "should" guidance in a Recommendation. Also the place for a
    service that contradicts something a Recommendation defines without a must, shall or
    should (a value used against its definition, a table of expected values): say in the
    row that the text carries no obligation keyword. Where the service satisfies the
    letter of such text and the weakness is one of usability, it is S3.
  - **S3 Best practice**: guidance in a Note or Endorsed Note, or established practice
    among mature peers. Name the peers and the sample; if none was sampled, do not claim
    common practice: say that the judgement is the assessor's and on what it rests.
  - **S4 Opportunity**: optional features; adoption of or alignment with a draft (PR, WD,
    PEN).
- **Impact** (high, medium, low) is the effect on users and client software. Sort by
  severity, then impact. A high-impact S3 item still goes below every S1 item in the table;
  the summary is where it gets its due.
- **Judged against**: document short name, version, status, date, section or table. For
  example "ObsCore 1.1, REC 2017-05-09, sect. 4.5". For S3 peer practice: the peers and
  sample.
- **Evidence**: an identifier (E1, E2, ...) pointing into the evidence list under the
  table.
- **Suggested fix**: concrete and proportionate. If the fix depends on a choice the
  operators must make, give the options in the detail paragraph.

**Evidence list.** One entry per identifier, two to four lines: the exact URL or query,
what came back (with sample size), its label if not the default, and the saved file. A
reader must be able to rerun it. Name the evidence directory once, above the list, and
refer to saved files by their path inside it (`tap/obs-id-sample.xml`), never by an
absolute path: the report will be read on other machines and should not carry anyone's
home directory. Do not paste responses.

Samples that several entries rest on (a sampled query, a links document) are defined once,
in a small table at the top of the list: identifier, query or URL with its row limit, rows
returned, saved file. Everything else refers to them by identifier. When samples overlap,
count distinct rows, and say "N of N distinct rows".

**Details.** A short paragraph (about 80 words, more only where the fix has options) for
each S1 and S2 finding and each high-impact finding: the requirement in the document's
words (a short quotation), what was observed, what it costs clients, the fix. S3 and S4
rows that are a single point need no detail; a row that merges several small items gets a
bullet list of them, one line each. Findings with one cause but different classes keep
separate rows, each in its class, and share one detail paragraph and one fix.

Rules for what enters the table:

- The cited sentence was read in the document during this run. If errata could change it
  and were not readable, say so in the row and do not classify it S1.
- A required element that is present but empty (an empty subject, a blank description) is
  judged by what the document says about content, not presence. If the schema requires
  only the element, it is S2 or S3 with the consequence stated, not S1.
- When the registry record and another source disagree and no live probe was possible, the
  finding is the disagreement, stated as such, not either side of it.
- A draft never yields S1 to S3. A service matching an older draft of a document still in
  flux is S4, phrased as information: which draft it matches, what changed, and the
  document's current status.
- Something not determined is not a finding. It goes in Appendix C.
- One finding per cause. Ten columns missing units for the same reason is one row. Merge
  small related items (housekeeping, version strings) into one row with a list in the
  detail; a table of more than about a dozen rows is a sign that causes have been split.
- Absence of a standard that does not fit the profile is not a finding.

### 3. Service structure

A directory-tree diagram per service, in a code block: endpoints, schemas, key tables, with
short comments aligned on the right. Show structure, not everything: the standard tables
and the tables that carry the archive's main holdings, with counts for the rest. A TAP
service gets a tree of 15 to 25 lines. Services with a flat interface (SIA, cone search,
DataLink) get three or four lines each, or share one block.

```text
https://archive.example.org/tap                  TAP 1.1; registered as ivo://example/tap
├── /capabilities                                TAP 1.1, ADQL 2.0; ObsCore 1.1 declared
├── /tables                                      4 schemas, 57 tables, 1.9 MB
├── /examples                                    404
├── /sync, /async                                60 s sync limit; job retention 7 d
└── schemas
    ├── tap_schema                               5 standard tables
    ├── ivoa
    │   └── ivoa.ObsCore                         view, 34 columns; one row per <unit>
    ├── survey                                   12 tables
    │   ├── survey.images                        image metadata, source of ObsCore rows
    │   └── survey.sources                       catalog; positions indexed
    └── (2 more schemas, 39 tables)
```

Where findings imply a change of structure, follow with a tree headed "Suggested" that
shows only the branches that change, with the same layout so the two can be compared:

```text
└── schemas
    └── ivoa
        ├── ivoa.ObsCore                         ~ one row per dataset; unique obs_publisher_did  (finding 1)
        └── ivoa.obscore_radio                   + optional; draft (PEN), names may change        (finding 9)
```

Use `+` for additions, `~` for changes, `-` for removals, and a one-line legend. Every
marked line carries a finding number. Suggest a structure only when a finding supports it;
if none does, say in a line that no structural change is suggested.

### 4. Archive and services

Context, kept short.

**Profile**: one paragraph. What the archive holds, by wavelength regime and kind of data,
with sources. Then one or two sentences on the consequence for this assessment: which
standards were treated as applicable, which were not and why, which draft extensions are
relevant.

**Inventory**: one table, one row per service found. Mirrors share a row.

| Service | Base URL | Declares | In IVOA registry | Found via |
|---|---|---|---|---|

"Declares" is a phrase: standard and version, plus the one or two capabilities that matter
for this archive (data models, notable limits). "In IVOA registry" gives the ivoid, or "no
(searched <RegTAP service> by host and name)". Include services found only in
documentation and registered services that did not respond. A discrepancy between the
registry and the live service is a finding; mention it here only by its number.

### 5. How the data is modelled

The facts the findings rest on, mostly as one table:

| Question | Answer | Basis |
|---|---|---|

Samples are defined in the evidence list of section 2, not again here. For an ObsCore
table the rows are: where the table is and what it declares; what one row
represents; whether identifiers are unique; which calibration levels and product types
occur; how a row links to data and what the link returns; value conventions (units,
spectral and time axes, regions); coverage of the archive's holdings. For catalog
services: table organisation, metadata completeness, positional access. "Basis" is the
sample: which collection or slice, how many rows, which evidence identifier.

Add prose only where a table cell cannot carry the point, such as the path from a row to a
file when it takes several steps. Show one representative row or link if it makes the
point faster. If collections differ, say so per collection. A peer comparison, if made, is
one small table with sample sizes. Where an answer is a finding, give the number and do
not repeat the argument.

### Appendix A. Standards consulted

| Document | Version | Status | Date | Currency and errata |
|---|---|---|---|---|

One row per document that a finding rests on, drafts included, with their status; this is
where a reader sees that a Recommendation and a draft were not treated alike. "Currency
and errata" records in a phrase what `ivoa_standards.py status` showed on the run date:
whether index, landing page and working source agree, any newer draft, and whether errata
exist and were read. Documents checked for status only go in one sentence under the table.
The texts read are in the evidence directory; give URLs only for drafts, where the exact
version matters.

### Appendix B. Method and load

Short: date and time span; the per-host request table from `vo_probe.py log`; one line on
the limits applied (row limits, spacing, timeouts); one line on what was deliberately not
run (whole-table counts, query-stage validators, downloads); requests made by other tools;
where the evidence directory is.

### Appendix C. Not determined

A list. Each item in one or two lines: what was wanted, why it was not established (timeout
after N s, HTTP error, off limits, would require a full scan), and how the operators or a
later run could settle it. Questions for the archive team go here too.

## Other people's details

Registry records and service documents contain names and e-mail addresses of archive
staff, and sometimes internal hostnames or private addresses. Leave personal names and
addresses out of the report; "the registry record's contact" is enough. If an internal
address leaking into a public document is itself the finding, describe it ("a private
10.x address appears in the `accessURL` of ...") without reproducing more than needed.
Nothing from the user's own environment (their name, project, paths) belongs in the
report.

## A registry-and-documentation-only report

Same structure. The lead sentence says so and the "Services assessed" row says "not
contacted" for each. Trees are built from the registered tableset and documentation and
say so in their first line; where the record has no tableset, draw the tree from
documentation or published source, mark such lines with their label, and leave out what no
source supports instead of drawing what is usual. Section 5 is limited to structure and
declared metadata. Findings about behaviour cannot be made; list what would be checked
with access in Appendix C. Appendix B still gives the request table (it shows the registry
and document hosts only, which is the point) and names every other tool used to read
documentation. Do not soften the limitation or imply probing that did not happen.
