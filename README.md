# ivoa-doctor

A Claude skill that assesses an astronomy archive's Virtual Observatory (IVOA) services
and writes one report: the changes that matter most, a ranked table of non-compliances and
weaknesses judged against the current IVOA standards with suggested fixes, and short
context on the archive, its services and how its data is modelled.

## Install

```bash
git clone https://github.com/dangause/ivoa-doctor ~/.claude/skills/ivoa-doctor
```

Requires Python 3 (standard library only; tested on 3.14). Optional: `pdftotext` for reading
standards published as PDF, and [STILTS](https://www.star.bristol.ac.uk/mbt/stilts/) for
validating saved responses.

## Use

Ask Claude to assess an archive by name, TAP URL or IVOA identifier:

> Run ivoa-doctor on https://archive.example.org/tap

The report is written as a Markdown file in the working directory, with the evidence
(saved responses and a request log) beside it.

## Load on archives

Archives are shared production services. The skill's scripts space requests, cap them per
host, always send a row limit, refuse unfiltered scans, and identify themselves with a
generic client name. Hosts listed in `config/off-limits-hosts.txt` are never contacted;
tell Claude an archive is fragile or off limits and it is assessed from the IVOA registry
and documentation only.

## Layout

- `SKILL.md`: the workflow
- `references/`: guidance on standards currency, probing, archive profiles and the report
- `scripts/`: the probe, standards and offline-validator tools
- `evals/`: test cases (the scenarios in their prompts are fixtures, not statements about
  any archive)
