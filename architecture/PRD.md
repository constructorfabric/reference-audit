# PRD — Reference Audit

<!-- toc -->

- [1. Overview](#1-overview)
  - [1.1 Purpose](#11-purpose)
  - [1.2 Background / Problem Statement](#12-background--problem-statement)
  - [1.3 Goals (Business Outcomes)](#13-goals-business-outcomes)
  - [1.4 Glossary](#14-glossary)
- [2. Actors](#2-actors)
  - [2.1 Human Actors](#21-human-actors)
  - [2.2 System Actors](#22-system-actors)
- [3. Operational Concept & Environment](#3-operational-concept--environment)
  - [3.1 Module-Specific Environment Constraints](#31-module-specific-environment-constraints)
- [4. Scope](#4-scope)
  - [4.1 In Scope](#41-in-scope)
  - [4.2 Out of Scope](#42-out-of-scope)
- [5. Functional Requirements](#5-functional-requirements)
  - [5.1 Parsing & Bookkeeping (implemented)](#51-parsing--bookkeeping-implemented)
  - [5.2 Identification & Verdict (implemented)](#52-identification--verdict-implemented)
  - [5.3 Citation Alignment](#53-citation-alignment)
  - [5.4 PDF Input](#54-pdf-input)
  - [5.5 Word Input](#55-word-input)
- [6. Non-Functional Requirements](#6-non-functional-requirements)
  - [6.1 NFR Inclusions](#61-nfr-inclusions)
  - [6.2 NFR Exclusions](#62-nfr-exclusions)
- [7. Public Library Interfaces](#7-public-library-interfaces)
  - [7.1 Public API Surface](#71-public-api-surface)
  - [7.2 External Integration Contracts](#72-external-integration-contracts)
- [8. Use Cases](#8-use-cases)
- [9. Acceptance Criteria](#9-acceptance-criteria)
- [10. Dependencies](#10-dependencies)
- [11. Assumptions](#11-assumptions)
- [12. Risks](#12-risks)

<!-- /toc -->

## 1. Overview

### 1.1 Purpose

Reference Audit is a library and CLI that audits a paper's bibliography (`.bib`) against its
manuscript (`.tex`). For each reference it (1) identifies the exact artifact the reference points
to and returns a four-way verdict — no real match (hallucinated) / exactly one / multiple / identifier contradiction — preferring
DOI for papers, ISBN for books, and URL for other artifacts; (2) finds a better version of the same
work (published over preprint, later editions); and (3) emits the canonical best reference.

It is used by authors checking their own bibliographies, by automated hallucination-screening
pipelines, and by AI agents writing papers that need to verify the references they cite are real.

### 1.2 Background / Problem Statement

LLM-assisted writing has made fabricated ("hallucinated") references a routine failure mode:
plausible-looking entries with invented DOIs, wrong years, or nonexistent venues slip into
bibliographies. Manual verification is slow and error-prone, and existing linters only catch
formatting issues, not whether the cited work actually exists.

At the same time, even genuine references are frequently sub-optimal: a preprint is cited when a
peer-reviewed version exists, or an older edition is cited when a newer one supersedes it. Authors
and downstream tools need a single component that both screens for hallucinations and upgrades each
reference to its canonical best form, working from the same `.bib` + `.tex` inputs that already
exist in every LaTeX project.

The foundation is a fully offline, no-network parse-only slice: parse the `.bib`, extract `.tex`
citations, normalize identifiers, and report bookkeeping (cited/uncited/missing) plus deterministic
metadata issues. Layered on top, the networked pipeline is now implemented: it queries the scholarly
sources, scores and clusters candidates (the SAME-OBJECT rule with an LLM tie-break), screens for
hallucinations, verifies URL-only `@misc` references against their own pages, resolves books and
editions against Open Library, backfills missing DOIs/ISBNs, and reports the canonical best version
— with all database/LLM calls memoized in a local SQLite cache.

### 1.3 Goals (Business Outcomes)

- Reliably flag fabricated references so that hallucinated entries are caught before submission.
- Reduce the manual effort of bibliography verification to a single command or library call.
- Improve citation quality by emitting the canonical best version of each genuine reference.

### 1.4 Glossary

| Term | Definition |
|------|------------|
| reference | A single bibliography entry (`@article`, `@book`, ...) in the `.bib` file. |
| artifact | The real-world scholarly object (paper, book, dataset) a reference points to. |
| verdict | The four-way identification result: `none` / `exactly_one` / `multiple` / `contradiction`. |
| hallucination | A reference with no real matching artifact in any source. |
| canonical reference | The single best version of a work (published over preprint, latest edition). |
| cited / uncited | Whether a `.bib` key appears in a `\cite`-family command in the `.tex`. |
| commented twin | A `%`-commented `.bib` entry that is the preprint twin of a live entry; informational. |

## 2. Actors

> **Note**: Stakeholder needs are managed at project/task level by steering committee. Document **actors** (users, systems) that interact with this module.

### 2.1 Human Actors

#### Author

**ID**: `cpt-referenceaudit-actor-author`

**Role**: A researcher auditing their own `.bib` + `.tex` before submission.
**Needs**: A fast verdict on which references are real, which are uncited, and which can be upgraded.

#### Reviewer / Screener

**ID**: `cpt-referenceaudit-actor-reviewer`

**Role**: A person or team running hallucination screening over submitted manuscripts.
**Needs**: A reliable `none` verdict for invented entries and a machine-readable report.

### 2.2 System Actors

#### AI Writing Agent

**ID**: `cpt-referenceaudit-actor-ai-agent`

**Role**: An automated agent that writes papers and calls Reference Audit to verify the references it has produced are real before committing them. In a Constructor Studio project it can be given the optional `cf-reference-audit` skill (`cpt-referenceaudit-interface-studio-kit`), which tells it how to run the CLI and report the result.

#### Bibliographic Database

**ID**: `cpt-referenceaudit-actor-database`

**Role**: An external scholarly source (Crossref, OpenAlex, Semantic Scholar, arXiv, Open Library, Google Books, the DOI landing-page citation export, and the cited web page itself) queried to identify and compare artifacts. Not contacted on the `--no-network` parse-only path.

#### GROBID Extraction Service

**ID**: `cpt-referenceaudit-actor-grobid`

**Role**: An operator-supplied [GROBID](https://github.com/grobidOrg/grobid) instance (a local container by default) that converts a PDF into TEI XML, from which both the printed reference list and the in-text citation markers are read. Contacted only when the audited input is a PDF and the GROBID extractor is chosen (`--pdf-extractor grobid`), and asked to perform no third-party lookups of its own. Not managed by this system: if it is not reachable, the run fails with the command to start it rather than producing a partial bibliography.

#### Language-Model Reference Reader

**ID**: `cpt-referenceaudit-actor-llm-reader`

**Role**: An OpenAI language model, reached through the configured OpenAI endpoint, that reads a PDF (its text layer and page images) and returns its printed reference list as structured records. The default PDF extractor: a fast model reads every PDF, and a stronger one re-reads a list that fails its checks and the entries the audit flags. It does not read in-text citations. Contacted only when the audited input is a PDF that embeds no BibTeX records; the PDF leaves the machine.

## 3. Operational Concept & Environment

> **Note**: Project-wide runtime, OS, architecture, lifecycle policy, and integration patterns defined in root PRD. Document only module-specific deviations here.

### 3.1 Module-Specific Environment Constraints

- The parse-only path (`--no-network`) MUST run with no network access.
- The full audit requires outbound HTTPS access to scholarly databases and (optionally) an OpenAI API key for LLM adjudication; `--no-llm` runs the deterministic, formal-only path.
- Python 3.14+ with `pydantic`, `bibtexparser`, `httpx`, `openai`, and `typer` as core dependencies.

## 4. Scope

### 4.1 In Scope

- Parsing `.bib` entries into structured records and extracting `.tex` citations.
- Normalizing DOI / ISBN / arXiv / OpenAlex Work id / Google Books volume id identifiers and detecting commented preprint twins.
- Reporting cited / uncited keys, missing `\input`/`\include` files, and citation-vs-bib mismatches.
- Flagging deterministic metadata issues visible from the `.bib` alone.
- Identifying artifacts against databases, the four-way verdict, hallucination screening, URL-only web verification, book/edition resolution, best-version selection, and canonical field output.
- Citation-alignment checking: comparing each citing context against the cited work's abstract (advisory; implemented, not yet @cpt-traced).
- An optional Constructor Studio kit that gives an AI coding assistant a skill for running the CLI and reading its report (implemented as kit files outside the governed Python codebase, so not @cpt-traced).

### 4.2 Out of Scope

- Rewriting or re-typesetting the manuscript body.
- Generating new references or filling in missing citations.
- Validating non-bibliographic LaTeX (math, figures, formatting).
- Full-text claim verification: citation-alignment checking compares against the cited work's **abstract** only (v1), never its full text.

## 5. Functional Requirements

> **Testing strategy**: All requirements verified via automated tests (unit, integration, e2e) targeting 90%+ code coverage unless otherwise specified.

The regression suite vendors all 1,950 HALLMARK v1.2 public dev/test examples with original labels,
MIT license, attribution and checksum provenance. Offline tests cover every record's parsing and
independently recorded sources for twelve reviewed cases. Nine malformed inputs remain explicit
non-measurements. Full-pipeline checks, gated by `REFERENCE_AUDIT_HALLMARK_LIVE=1`, use native
identity/metadata expectations and reporting invariants; reasoned unresolved, failed, multiple and
unverified outcomes are legitimate. Missing LLM configuration, unexplained outcomes, unsupported
venue errors and violations of independent expectations fail. Binary labels and disputed labels
are diagnostic only. This test infrastructure is implemented but not separately `@cpt`-traced.

Venue mistakes require scoped evidence tied to the cited published artifact or an explicitly
complete venue/year/track catalogue. Lack of corroboration must remain unverified, with a reason,
and must never change the already-established identity verdict.

Functional requirements define WHAT the system must do.

### 5.1 Parsing & Bookkeeping (implemented)

#### Parse bib and tex with identifier normalization

- [x] `p1` - **ID**: `cpt-referenceaudit-fr-parse-bib-tex`

The system **MUST** parse `.bib` entries and `.tex` citations, normalize DOI/ISBN/arXiv/OpenAlex-Work-id/Google-Books-volume-id identifiers,
report cited / uncited keys and missing `\input`/`\include` files, and flag deterministic metadata
issues — all with no network access.

**Rationale**: A correct structured view of the bibliography and citations is the foundation every later audit step builds on.

**Actors**: `cpt-referenceaudit-actor-author`

### 5.2 Identification & Verdict (implemented)

> **Checkbox semantics:** a checked box marks a requirement that is implemented **and** traced to
> code via `@cpt` markers. The requirements below are governed by the
> [Identification & Verdict feature](features/identification.md), which traces them into
> `pipeline.py`, `matching/`, and `cache/`.

#### Identify the artifact behind a reference

- [x] `p1` - **ID**: `cpt-referenceaudit-fr-identify-artifact`

The system **MUST** query bibliographic databases and return the artifact(s) matching a reference,
preferring DOI (papers), ISBN (books), and URL (other artifacts).

**Rationale**: Identification is the core capability that distinguishes real references from fabricated ones.

**Actors**: `cpt-referenceaudit-actor-author`, `cpt-referenceaudit-actor-database`

#### Four-way identification verdict

- [x] `p1` - **ID**: `cpt-referenceaudit-fr-three-way-verdict`

The system **MUST** return one of four verdicts per reference: `none`, `exactly_one`, `multiple`, or `contradiction`.


A resolved hard paper identifier with definitively conflicting citation fields **MUST** yield
`contradiction`, retaining the resolved ID target and supporting field findings. This takes
precedence over metadata-inferred matches and ambiguity. Missing/placeholder metadata, formatting variants,
uncertain judgments and lookup failures are not contradictions. The consistency check remains
active when optional field reporting is disabled. Books/chapters retain edition-aware identification.
Omitted co-authors remain field-completeness findings regardless of partial-author severity.
Confirmed related versions must be compared against the cited version. Inconclusive LLM
comparisons and failed ID lookups are reported and prevent caching an unproven result; editing a decisive
citation field invalidates the entry hash. The legacy `three-way-verdict` traceability ID is retained
for reference stability.

**Rationale**: A discrete verdict lets authors and tools act deterministically on each reference.

**Actors**: `cpt-referenceaudit-actor-author`

#### Hallucination screening

- [x] `p1` - **ID**: `cpt-referenceaudit-fr-hallucination-screen`

The system **MUST** reliably return `none` for invented / fabricated entries.

**Rationale**: Catching hallucinated references before submission is the primary screening use case.

**Actors**: `cpt-referenceaudit-actor-reviewer`, `cpt-referenceaudit-actor-ai-agent`

#### Best version and canonical output

- [x] `p2` - **ID**: `cpt-referenceaudit-fr-best-version-canonical`

The system **MUST** select a better version of a matched work (published over preprint, later
editions) and emit the canonical best reference.

**Rationale**: Upgrading references to their canonical form improves citation quality and reproducibility.

**Actors**: `cpt-referenceaudit-actor-author`

### 5.3 Citation Alignment

> **Checkbox semantics:** a checked box marks a requirement implemented **and** traced to code. The
> requirement below is `[ ]` — implemented and covered by tests, but instruction-level `@cpt` tracing
> to code is follow-on work (see the [Citation Alignment feature](features/citation-alignment.md)).

#### Check a citation is used faithfully

- [ ] `p2` - **ID**: `cpt-referenceaudit-fr-citation-alignment`

The system **MUST**, for each in-text citation of an `exactly_one`-resolved reference, compare the
citing context (the reason the work is cited) against the cited work's abstract and classify the usage
as `supported`, `contradicted`, `not_in_abstract`, or `unverifiable` — never reporting a misalignment
when the abstract is silent or absent, and never altering the identification verdict.

**Rationale**: A reference can be real yet cited for a claim its source does not make; catching that is the citation-integrity use case beyond hallucination screening.

**Actors**: `cpt-referenceaudit-actor-reviewer`, `cpt-referenceaudit-actor-ai-agent`

### 5.4 PDF Input

> **Checkbox semantics:** a checked box marks a requirement implemented **and** traced to code. The
> requirement below is `[ ]` — implemented and covered by tests, but instruction-level `@cpt` tracing
> to code is follow-on work (see the [PDF Input feature](features/pdf-input.md)).

#### Audit a PDF with no authored sources

- [ ] `p1` - **ID**: `cpt-referenceaudit-fr-audit-pdf`

The system **MUST** accept a PDF as the whole audited input (`reference-audit audit paper.pdf`),
extracting from it the printed reference list as `BibEntry` records — and, with an extractor that
reads them, the in-text citation occurrences as `CitationContext` records — so a paper with no
available `.tex`/`.bib` is audited by the same pipeline. A reference list **MUST NOT** be audited unless
the extraction is complete by its own account; an unusable reading **MUST** be retried with a stronger
reader, and the run **MUST** fail with each reader's reason when no reading is usable. Bookkeeping that
has no meaning for a PDF **MUST** be reported as inapplicable or unknown rather than as zero — in
particular, when no in-text citation marker can be linked to a bibliography entry, or the extractor
reads none, no reference may be reported as uncited. A PDF that embeds the BibTeX records of
its cited works (as the AI4X template makes it do) **MUST** be audited from those records, each checked
against the printed reference list, unless the user asks for extraction.

**Rationale**: For mass automated processing the available artifact is a PDF; requiring authored LaTeX sources would exclude most real inputs.

**Actors**: `cpt-referenceaudit-actor-author`, `cpt-referenceaudit-actor-ai-agent`, `cpt-referenceaudit-actor-grobid`, `cpt-referenceaudit-actor-llm-reader`

### 5.5 Word Input

#### Audit native Word bibliography sources

- [ ] `p1` - **ID**: `cpt-referenceaudit-fr-audit-word`

The system **MUST** accept standalone `.docx` input containing native Word bibliography sources,
map structured metadata and native `CITATION` fields to the shared entry/context models offline,
and reuse ordinary per-record auditing. All stored sources are audited, including uncited ones.
Missing/duplicate Tags and unreadable source records **MUST** be logged and reported independently;
unreadable packages/XML/field structure and absent structured sources **MUST** fail explicitly.
Citedness **MUST** be unknown when no native citation fields exist. Every Word run **MUST** print
a prominent stderr warning that only structured bibliography is processed and free-form references
are not checked and may be missed even in mixed documents; report notes **MUST** retain the scope.
Formatted bibliography text and third-party citation manager fields are unsupported.

**Status**: IMPLEMENTED with offline tests, including the original AI4X Word template; not yet
instruction-level `@cpt`-traced. See [Word Input](features/word-input.md).

**Rationale**: Word-authored papers can expose reliable metadata without text extraction or services.

**Actors**: `cpt-referenceaudit-actor-author`, `cpt-referenceaudit-actor-ai-agent`

## 6. Non-Functional Requirements

### 6.1 NFR Inclusions

#### Offline determinism of the parse slice

- [x] `p1` - **ID**: `cpt-referenceaudit-nfr-offline-deterministic`

The parse-only path **MUST** be deterministic and perform no network I/O, so results are
reproducible and the slice can run in air-gapped CI.

**Threshold**: Zero network calls in the parse path; identical output for identical inputs.

**Rationale**: Reproducibility and the ability to run in restricted environments are required for screening pipelines.

#### Caching of database and LLM calls

- [x] `p2` - **ID**: `cpt-referenceaudit-nfr-cached-calls`

The networked path **MUST** memoize database and LLM responses to bound cost and latency on repeated audits. Only successful results are cached; transient errors are never stored, so an outage retries rather than being recorded as a miss.

**Threshold**: Repeated audits of the same inputs reuse cached responses rather than re-querying.

**Rationale**: Database and LLM calls are slow and metered; caching keeps repeated audits cheap.

#### Fidelity of PDF reference extraction

- [ ] `p1` - **ID**: `cpt-referenceaudit-nfr-extraction-fidelity`

Reference extraction from a PDF **MUST** meet pinned fidelity floors measured against ground truth, and
**MUST NOT** fabricate an identifier it did not read: a DOI broken across a line may be completed only
from that reference's own printed text, never inferred.

**Threshold**: Measured against documents compiled from a known `.bib` (so the `.bib` is ground truth):
at least the pinned fraction of printed entries matched by identifier or normalized title, and zero
DOIs that disagree with the printed one beyond the per-document allowance recorded with its reason.
Pinned values are **regression floors for the recorded GROBID image and bibliography styles, not
fidelity guarantees for arbitrary third-party PDFs** — the oracle's bibliographies are BibTeX-typeset
from clean data, which is materially easier than the PDFs found in the wild. The language-model reader
is measured on the same oracle and on hand-transcribed third-party PDFs
(`docs/archive/llm-pdf-references.md`), and every DOI it returns must occur in the PDF's own text.

**Rationale**: Extraction quality determines everything downstream; a silently truncated identifier would send the auditor to the wrong document and be reported with full confidence.

### 6.2 NFR Exclusions

- (none)

## 7. Public Library Interfaces

Define the public API surface and integration contracts provided by this library.

### 7.1 Public API Surface

#### Parse report API

- [x] `p1` - **ID**: `cpt-referenceaudit-interface-parse-report`

**Type**: Python function (`reference_audit.pipeline.build_parse_report`) returning an `AuditReport`.

**Stability**: unstable

**Description**: Given a `.tex` path (optional) and a `.bib` path, returns a structured `AuditReport` with per-entry identifiers, issues, and bookkeeping. The full networked audit is exposed by the companion `reference_audit.pipeline.run_audit(...)` (and the async `AuditPipeline.run(...)`), which returns the same `AuditReport` enriched with verdicts, candidates, and field findings.

**Breaking Change Policy**: Pre-1.0; signatures may change between releases.

#### Constructor Studio agent skill

- [ ] `p3` - **ID**: `cpt-referenceaudit-interface-studio-kit`

**Type**: Constructor Studio kit (`.cf-studio-kit.toml` at the repository root) with one public skill, `cf-reference-audit` (`kit/skills/reference-audit/SKILL.md`).

**Stability**: unstable

**Description**: Optional. Installed into a Studio project with `cfs kit install constructorfabric/reference-audit`, it tells the project's AI assistant (`cpt-referenceaudit-actor-ai-agent`) how to run `reference-audit audit --format json`, how to read each verdict, and what to report. An unresolved entry is reported as unable to verify, never as a pass or a hallucination. Bibliography edits use only values the report supplies. The kit does not change the Python package: the wheel does not contain it and the CLI does not read it, so standalone use needs no Studio. Implemented; not `@cpt`-traced, because the kit is Markdown/TOML outside the governed `src/reference_audit` codebase. `tests/test_studio_kit.py` checks that the kit version equals the package version and that the skill names only real CLI options and report fields.

**Breaking Change Policy**: The kit version equals the package version. Renaming a CLI option or a JSON report field the skill names requires updating the skill in the same change.

### 7.2 External Integration Contracts

Contracts this library expects from external systems.

#### Scholarly database query contract

- [x] `p2` - **ID**: `cpt-referenceaudit-contract-database-query`

**Direction**: required from client (database adapters)

**Protocol/Format**: HTTPS / JSON over each provider's public API (and HTML for the web/publisher page fetch).

**Compatibility**: Provider-specific; isolated behind source adapters in `sources/`.

## 8. Use Cases

#### Audit a bib + tex parse-only

- [x] `p1` - **ID**: `cpt-referenceaudit-usecase-parse-audit`

**Actor**: `cpt-referenceaudit-actor-author`

**Preconditions**:
- A `.bib` file exists; a `.tex` file optionally exists.

**Main Flow**:
1. The author runs the parse-only audit on their `.bib` (and optional `.tex`).
2. The system parses entries, normalizes identifiers, and extracts citations.
3. The system reports cited/uncited keys, missing includes, commented twins, and metadata issues.

**Postconditions**:
- The author has a structured report of bibliography bookkeeping and metadata issues.

**Alternative Flows**:
- **No `.tex` provided** (`reference-audit audit refs.bib`): citedness is unknown rather than "nothing is
  cited". The report sets `citation_linking` to `not_applicable` and states in an input note that
  nothing is reported as uncited and citations missing from the `.bib` are not checked; with
  `--check-citations` it also states that alignment was not checked. Identification is unaffected:
  it reads the `.bib` alone.

#### Audit references against bibliographic databases

- [x] `p1` - **ID**: `cpt-referenceaudit-usecase-networked-audit`

**Actor**: `cpt-referenceaudit-actor-author`

**Preconditions**:
- A `.bib` file exists; the relevant bibliographic sources are reachable.

**Main Flow**:
1. The author (or AI agent) runs the full audit on their `.bib` (and optional `.tex`).
2. For each entry the system queries the routed sources, scores and clusters candidates, and
   adjudicates residual ambiguity with the LLM.
3. The system returns a four-way verdict per reference and, for an `exactly_one` match, the canonical
   best version; successful results are cached.

**Postconditions**:
- The author has a per-reference verdict and the canonical best reference for each match.

**Alternative Flows**:
- **Source/LLM failure**: The affected entry is left `unresolved` (never `none`) and retried next run.
  The report names the cause: the failed source, the failed LLM call, or the undecided candidates.
- **Unreadable `.bib` entry**: An entry the BibTeX parser cannot read is listed as unparseable, with
  its line and reason, and is not checked.

#### Check citations are used faithfully

- [ ] `p2` - **ID**: `cpt-referenceaudit-usecase-citation-alignment`

**Actor**: `cpt-referenceaudit-actor-reviewer`

**Preconditions**:
- A `.bib` + `.tex` exist; references resolve against the databases; the LLM is enabled.

**Main Flow**:
1. The reviewer (or AI agent) runs the full audit with citation-alignment checking enabled.
2. For each in-text citation of an `exactly_one`-resolved reference, the system pairs the citing
   context with the cited work's abstract and classifies the usage.
3. The system reports `contradicted` citations loudly and `not_in_abstract` / `unverifiable` as
   advisory notes, without changing any identification verdict.

**Postconditions**:
- The reviewer has, per citation, an alignment finding with an evidence quote from the abstract.

**Alternative Flows**:
- **No abstract available / not `exactly_one`**: the citation is `unverifiable` with the reason stated, never `contradicted`.

#### Audit a PDF

- [ ] `p1` - **ID**: `cpt-referenceaudit-usecase-audit-pdf`

**Actor**: `cpt-referenceaudit-actor-author`

**Preconditions**:
- A PDF with a bibliography exists; the OpenAI API is configured (default extractor), or a GROBID
  instance is reachable (`--pdf-extractor grobid`).

**Main Flow**:
1. The author runs the audit on the PDF alone, with no `.bib` and no `.tex`.
2. The system has the language-model reader transcribe the printed reference list, checks that the
   list is complete and that its DOIs occur in the PDF, and has a stronger reader re-read it when not
   (with GROBID: sends the PDF once and maps the returned TEI into reference records and in-text
   citing contexts).
3. Each reference is identified and screened exactly as a `.bib`-derived one is. A reference whose
   outcome a misreading can cause ('no match', a contradiction, an error on its title, authors, year
   or DOI) is re-read by the stronger reader and, if read differently, audited again.
4. The report states that the references were extracted rather than authored, which reader read each
   one, and flags any reference that could not be read well enough to check.

**Postconditions**:
- The author has the same audit they would get from authored sources, plus explicit notes on what the
  extraction could and could not recover.

**Alternative Flows**:
- **No usable reading** (both readers cut short, inconsistent or failing): the run stops with each reader's reason; no partial bibliography is reported.
- **GROBID unreachable / failing / the PDF unparseable**: the run stops with the specific reason and the command to start the service; no partial bibliography is reported.
- **No reference list found in the TEI**: the run stops with "nothing to audit" rather than reporting a clean bill of health.
- **No in-text marker links to a bibliography entry**: citedness is reported as unknown and no reference is listed as uncited.

#### Audit a Word document

- [ ] `p1` - **ID**: `cpt-referenceaudit-usecase-audit-word`

**Actor**: `cpt-referenceaudit-actor-author`

**Preconditions**: A `.docx` containing native Word structured bibliography sources is available.

**Main Flow**:
1. The author runs `reference-audit audit paper.docx`, optionally with `--no-network`.
2. The CLI prints the structured-only scope warning to stderr before reading the file.
3. The system reads source records and native citation fields and reports parse failures per source.
4. The system returns the parse-only or full shared audit report with scope notes.

**Postconditions**: Structured sources are accounted for without claiming coverage of free-form text.

**Alternative Flows**:
- No structured sources, corrupt XML or broken fields: explicit input error, no guessed extraction.
- No native citation fields: citedness unknown; uncited claims suppressed.
- A malformed source: reported as unparsed while other sources continue.

## 9. Acceptance Criteria

- [x] Parse-only audit returns correct cited/uncited/missing-include counts for a known fixture.
- [x] DOI, ISBN, arXiv, OpenAlex Work id, and Google Books volume id identifiers are normalized to canonical forms.
- [x] Commented preprint twins are routed to an informational list, never the audited list.
- [x] A fabricated reference with no real match returns a `none` verdict; transient errors leave the entry `unresolved`, never `none`.
- [x] Repeated audits of the same inputs reuse the SQLite cache instead of re-querying.

## 10. Dependencies

| Dependency | Description | Criticality |
|------------|-------------|-------------|
| bibtexparser (2.x) | `.bib` parsing | p1 |
| pylatexenc | LaTeX → Unicode for `.bib` values | p1 |
| pydantic | Data models | p1 |
| Scholarly databases | Identification (Crossref, OpenAlex, S2, arXiv, Open Library, Google Books) | p2 |
| openai | LLM adjudication of ambiguous matches | p2 |
| httpx / curl-cffi / beautifulsoup4 | Source HTTP queries and web/publisher page parsing | p2 |
| Headless Chromium/Chrome (system binary) | Rendering JavaScript single-page-app pages for URL-only `@misc` verification; optional — absent it, such pages are left unresolved, never misjudged | p3 |

## 11. Assumptions

- Inputs are well-formed enough for `bibtexparser` to load (malformed entries are tolerated best-effort).
- For the networked audit, the relevant databases are reachable; an unreachable source leaves the affected entry `unresolved` rather than mis-judged.

## 12. Risks

| Risk | Impact | Mitigation |
|------|--------|------------|
| Database coverage gaps | A real reference may be misjudged `none` | Query multiple sources; reserve LLM adjudication |
| Identifier ambiguity | Wrong artifact matched | Prefer DOI/ISBN/URL; apply the SAME-OBJECT disambiguation rule with an LLM tie-break |
| Abstract coverage gaps / abstract silent on the claim | A faithful citation could be misread as unsupported | Classify silence as `not_in_abstract` / `unverifiable`, never `contradicted`; abstract-only limitation stated in scope |
