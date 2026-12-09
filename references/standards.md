# Establishing which standard is current

Contents: the problem; the three sources; reading the output; a worked case; citing;
errata; vocabularies; when a source is unreachable; what not to use.

## The problem

An IVOA document has a status, and the status decides how much weight a finding can carry.

| Status | Meaning for an assessment |
|---|---|
| REC, Recommendation | The standard. "must" and "shall" here are requirements. |
| PR, Proposed Recommendation | Under review. Usually close to final, can still change. Not binding. |
| WD, Working Draft | In development. Names, utypes and semantics change between drafts. Not binding. |
| EN, Endorsed Note | Agreed guidance or a lightweight specification. Best practice, sometimes a de facto standard. |
| PEN, Proposed Endorsed Note | A Note under review for endorsement. Not binding. |
| NOTE | An author's or group's document. Informative. Often the only written best practice. |

Every version ever published stays online at a dated URL. Web searches return whichever
version is best linked, which is often an old one. Services deployed years ago implement
whatever was current then, and early adopters implement drafts. So three different documents
can each look like "the standard" for one feature: the last published version, the working
source, and the draft a given service was built against.

Do not rely on memory for a version number, a status, a column name, a utype, or the wording
of a requirement. Do not rely on `standards-snapshot.md` either: it carries a "last
verified" date and exists to tell you what to look up, not what to cite.

## The three sources

`ivoa_standards.py status NAME` reads all three and prints them side by side.

1. **Documents index**, https://www.ivoa.net/documents/. One row per document: most stable
   version, version in progress, history. Hand-maintained HTML. It can lag, and rows can be
   wrong (duplicate rows for one document, a history entry pasted from another row).
2. **Document repository landing page**, `https://www.ivoa.net/documents/<Name>/` (Notes:
   `/documents/Notes/<Name>/`). Shows version, status and date of what the repository holds,
   links to the PDF, and names accepted errata. The undated URL does not always show the
   newest published version; the script fetches the newest dated page too when the index
   lists one, and prints it as `newer`.
3. **GitHub working source**, `https://github.com/ivoa-std/<Name>` (a few live under
   `ivoa`). The ivoatex `Makefile` carries `DOCVERSION`, `DOCDATE`, `DOCTYPE`. The commit
   feed shows whether the text is moving. This is where the next version is being written.

`ivoa_standards.py index PATTERN` finds a document's short name when you only know its
title. Repository names are case-sensitive and usually equal the short name.

## Reading the output

- **All three agree on a REC and the source has not moved for years**: settled. Cite the REC.
- **Landing page shows a REC, GitHub shows a WD of a higher version**: the REC is the
  standard; the WD is the future. Findings rest on the REC. Mention the WD only where it
  changes advice (for example, a fix that the next version would undo).
- **No REC; index shows PR or PEN; GitHub is ahead with recent commits**: the document is
  in flux. Read both the newest published version and the working source. Anything you say
  about it is an opportunity or an observation, never a violation.
- **Index rows disagree with each other or with the landing page**: trust the landing page
  and the source, and say in the report that the index is inconsistent if it affects a
  reader who will go looking.
- **Status changed type** (for example a document that was a PR on the Recommendation track
  and is now a PEN): say so plainly. It changes what adopting it means.

## A worked case (state on 2026-12-08; re-check, it will have moved)

The ObsCore extension for radio data, short name `ObsCoreExtensionForRadioData`:

- The index listed it twice: under Technical Specifications as PR 1.0 (2024-06-14), and
  under Endorsed Notes with an in-progress PEN 1.0 (2026-10-19).
- The undated landing page showed the 2024 PR. The dated page for 2026-10-19 showed a
  Proposed Endorsed Note.
- GitHub's Makefile said PEN 1.0 dated 2026-10-19, with commits in the preceding weeks.
- The working source named columns `instr_tel_number`, `s_largest_angular_scale` and gave
  the table utype `ivo://ivoa.net/std/obscore#radio-ext-1.0`.
- Two registered services (found with `vo_probe.py regtap utype radio`) served a table
  `ivoa.obscore_radio` with utype `ivo://ivoa.net/std/obsradio#table-1.0` and columns
  `instrument_ant_number`, `s_maximum_angular_scale`: an earlier draft.

The right report text for such a service is not "non-compliant". It is: implements an
earlier draft (name which, if you can match it to a dated version); the current draft
renamed these columns and changed the utype; the document is a Proposed Endorsed Note, so
nothing is binding; realign when it is endorsed, or now if clients are being written
against the new names. For an archive that has not adopted it: an opportunity, with the
caveat that names have changed before.

To make the comparison mechanical:

```bash
D texcols ObsCoreExtensionForRadioData        # writes a reference TSV from the working source
P colcheck BASE ivoa.obscore_radio --ref <that tsv>
```

`texcols` reads LaTeX tables and is only as good as the document's markup. Check surprising
rows against the PDF.

## Citing

Every finding carries: document short name and title, version, status, date, section (and
table) number, and which source you read (published PDF URL, or GitHub source with the
commit date). Example:

> ObsCore 1.1, IVOA Recommendation 2017-05-09, section 4.5 and Table 1
> (https://www.ivoa.net/documents/ObsCore/20170509/REC-ObsCore-v1.1-20170509.pdf)

Read the requirement in the document during this run:

```bash
D text ObsCore --grep 'obs_publisher_did' --context 6   # at most 12 blocks; --max N for more
D text TAP --quiet                                      # download and convert only
D text ObsCoreExtensionForRadioData --date 20261019      # a specific published version
D text ObsCoreExtensionForRadioData --github --grep utype  # the working source
```

`text` downloads the PDF and runs `pdftotext -layout` (falling back to HTML or TeX),
saves the text under the work directory, and prints an outline or the matching passages.
Read around a hit in the saved file before citing it: tables wrap, and a "must" in one
sentence is often qualified by the next. Distinguish "must"/"shall" (requirement) from
"should" (recommendation) from "may" (permission) exactly as the text has them. Appendices
and tables marked informative are not requirements.

If a fetched PDF yields no usable text and `pdftotext` is missing, download the file into
the work directory with `vo_probe.py get` and extract it with whatever is available
(`pdftotext`, `mutool`, Python `pypdf`), or read the HTML or TeX version instead.

## Errata

A REC can have accepted errata that amend its text. The landing page names them and links
to a page on the IVOA wiki that sorts them into accepted, rejected and proposed. Only
accepted errata change the standard. Read them before ranking a difference in a UCD,
utype, unit or definition as a violation: the service may be following the erratum.

```bash
D errata ObsCore                       # list them; save each accepted erratum as text
D errata ObsCore --grep 'dataproduct'  # and print matching lines
```

A concrete case: ObsCore 1.1 (REC 2017) gives `dataproduct_type` the UCD `meta.id`;
accepted Erratum 1 changes it to `meta.code.class`. A service with either value is
following the standard, and a mechanical diff against the REC text alone reports a false
difference. A rejected erratum matters too: it tells you the REC text stands (ObsCore 1.1
Erratum 3, to drop the not-null requirement on `obs_id`, was rejected).

The wiki can be slow. If it does not answer, the working source's change log sometimes
lists errata on the previous REC (`D text NAME --github --grep errat`; `--grep` is always
case-insensitive). If you could not read the errata, say so beside any finding they could
affect and lower its class accordingly.

## Vocabularies

Several columns and fields take values from IVOA vocabularies under
https://www.ivoa.net/rdf/. Fetch the vocabulary as served now rather than recalling it:

```bash
D vocab datalink/core       # DataLink semantics
D vocab product-type        # data product types
```

Vocabulary names are listed at https://www.ivoa.net/rdf/. Terms can be `preliminary` or `deprecated`; the output marks both. Check which document
ties a column to a vocabulary and in which version: a REC may define a closed list in its
own text while a later draft points at the vocabulary. Judge a service against the list in
the document it claims to implement.

## When a source is unreachable

Record it and work from the others. A finding that needed the unreachable source is stated
with that limitation or moved to open questions. Do not fill the gap from memory and
present it as checked.

## What not to use

- `https://www.ivoa.net/Documents/latest.xml`: stale by many years.
- Search-engine results as evidence of currency.
- Version numbers in a service's own `/capabilities` as evidence of what is current; they
  show what the service claims, which is itself useful evidence of what to judge it against.
