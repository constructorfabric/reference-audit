# Technical Design — Reference Audit


<!-- toc -->

- [1. Architecture Overview](#1-architecture-overview)
  - [1.1 Architectural Vision](#11-architectural-vision)
  - [1.2 Architecture Drivers](#12-architecture-drivers)
  - [1.3 Architecture Layers](#13-architecture-layers)
- [2. Principles & Constraints](#2-principles--constraints)
  - [2.1 Design Principles](#21-design-principles)
  - [2.2 Constraints](#22-constraints)
- [3. Technical Architecture](#3-technical-architecture)
  - [3.1 Domain Model](#31-domain-model)
  - [3.2 Component Model](#32-component-model)
  - [3.3 API Contracts](#33-api-contracts)
  - [3.4 Internal Dependencies](#34-internal-dependencies)
  - [3.5 External Dependencies](#35-external-dependencies)
  - [3.6 Interactions & Sequences](#36-interactions--sequences)
  - [3.7 Database schemas & tables](#37-database-schemas--tables)
- [4. Additional context](#4-additional-context)
- [5. Traceability](#5-traceability)

<!-- /toc -->

- [ ] `p3` - **ID**: `cpt-referenceaudit-design-overview`
## 1. Architecture Overview

### 1.1 Architectural Vision

Reference Audit is a Python library plus CLI organized as a staged pipeline over a small set of
pydantic domain models. The offline parse path is synchronous: `build_parse_report` orchestrates
`.bib` parsing, `.tex` citation extraction, identifier normalization, and deterministic issue
collection into an `AuditReport`.

On top of that foundation, the networked pipeline (`AuditPipeline.run` / `run_audit`) is implemented
as concurrent async per-entry processing: modular database adapters (sources), feature scoring and a
SAME-OBJECT disambiguation rule (matching), an LLM adjudication funnel (llm), URL-only web and Open
Library book verification, and SQLite memoization (cache). The architecture isolates each concern
behind a package boundary so the offline parse slice stays dependency-light and the network/LLM
stages stay swappable. Each entry is audited in isolation: a failure on one reference leaves it
`unresolved` (retried next run) and never aborts the others.

The native Word front end (`parsing/docx.py`, `build_docx_parse_report`, `AuditPipeline.run_docx`,
`run_docx_audit`) reads OOXML ZIP/XML locally and maps sources through `entry_from_fields`.
Simple/complex `CITATION` fields (including grouped tags and split runs) share `sentence_span`
with the existing front ends. Bibliography field results and tracked deletions are excluded.
Source errors become logged `UnparsedEntry` records; invalid packages/XML/field structure fail
the input. `AuditReport.input_kind="docx"` carries provenance; absent native fields make linking
unavailable. All stored sources are audited, with missing/uncited bookkeeping by Tag.
Every Word CLI run prints a large structured-only warning to stderr, also retained in report notes:
free-form references are not checked and may be missed in mixed documents. Displayed references
are not cross-checked against source XML. XML parts have a 32 MiB limit and DTDs are rejected.
This extension is implemented and tested, including the actual AI4X template, but not yet
instruction-level `@cpt`-traced. Pipeline **0.29** invalidates verdicts before this new input path.

### 1.2 Architecture Drivers

Requirements that significantly influence architecture decisions.

#### Functional Drivers

| Requirement | Design Response |
|-------------|------------------|
| `cpt-referenceaudit-fr-parse-bib-tex` | The `parsing` package + `build_parse_report` orchestration produce a structured `AuditReport` offline. |
| `cpt-referenceaudit-fr-identify-artifact` | The `sources` package (modular DB adapters) returns candidate `SourceRecord`s, preferring DOI/ISBN/URL. |
| `cpt-referenceaudit-fr-three-way-verdict` | The `matching` package collapses candidates into a `none` / `exactly_one` / `multiple` / `contradiction` verdict. |
| `cpt-referenceaudit-fr-hallucination-screen` | `matching` + `llm` adjudication drive empty candidate sets to a confident `none`. |
| `cpt-referenceaudit-fr-best-version-canonical` | `matching` ranks versions (published > preprint, later editions) and `report` emits the canonical reference. |
| `cpt-referenceaudit-fr-citation-alignment` | The `alignment` component pairs each citing context (from `parsing`) with the matched artifact's abstract and classifies it via `llm`; advisory, never changing the verdict. |
| `cpt-referenceaudit-fr-audit-pdf` | The `pdf` component turns a PDF into the same `BibEntry` (and, through GROBID, `CitationContext`) records the `.bib`/`.tex` front end produces, so everything downstream is unchanged: by default a language model reads the printed list (`pdf/llm_refs.py` checks, `llm` reads), otherwise a thin GROBID HTTP client plus a pure TEI mapper. |
| `cpt-referenceaudit-fr-audit-word` | The offline Word parser reads native source records and fields, then reuses shared entry construction, sentence extraction and per-entry auditing; the CLI and report disclose structured-only coverage. |

#### NFR Allocation

| NFR ID | NFR Summary | Allocated To | Design Response | Verification Approach |
|--------|-------------|--------------|-----------------|----------------------|
| `cpt-referenceaudit-nfr-offline-deterministic` | Parse slice is offline + deterministic | `parsing`, `pipeline` | No network imports in the parse path; pure functions over file inputs. | Unit tests run with no network. |
| `cpt-referenceaudit-nfr-cached-calls` | Memoize DB/LLM calls | `cache` | SQLite-backed memoization wrapping source/LLM calls. | Integration test asserts cache hits on repeat. |
| `cpt-referenceaudit-nfr-extraction-fidelity` | PDF reference extraction meets pinned fidelity floors and fabricates no identifier | `pdf` | Positional (printed order) plus identifier / normalized-title matching against the very `.bib` the PDF was compiled from; a DOI cut short by a line break is extended only from the reference's own text, never guessed. | Live-gated pinned-threshold comparison over locally compiled PDFs (`tests/test_pdf_extraction.py`); the pure TEI mapping is verified offline from recorded TEI. |

### 1.3 Architecture Layers

```text
CLI / report  ->  pipeline (orchestration)  ->  parsing | sources | matching | llm
                                              \->  models (shared)   \-> cache
```

- [ ] `p3` - **ID**: `cpt-referenceaudit-tech-python`

| Layer | Responsibility | Technology |
|-------|---------------|------------|
| Presentation | CLI entry point and report rendering | `typer` CLI, `report.py` |
| Application | Pipeline orchestration (parse → route → query → score → adjudicate → cluster → verdict → enrich) | `pipeline.py` (async) |
| Domain | Bib/citation/source/feature models | `pydantic` models |
| Infrastructure | DB/web adapters, LLM client, PDF extraction, SQLite cache | `sources`, `llm`, `pdf`, `cache` |

## 2. Principles & Constraints

### 2.1 Design Principles

#### Offline-first parse slice

- [x] `p1` - **ID**: `cpt-referenceaudit-principle-offline-first`

The parse path must perform no network I/O and must be deterministic, so it can run in air-gapped CI
and forms a stable foundation for the networked stages.

#### Network I/O and format mapping are separate

- [ ] `p1` - **ID**: `cpt-referenceaudit-principle-pure-tei-mapping`

The GROBID HTTP call lives in one thin module and the TEI-to-model mapping is a pure function of the
TEI text, so extraction correctness is verifiable offline from recorded TEI XML — the same
recorded-response discipline the source adapters follow. It is also what makes the compiled-PDF oracle
possible: the same mapper runs over a live response and over a committed fixture. The language-model
reader follows the same split: `LLMClient.read_pdf` makes the call, and the schema, the list checks,
the DOI checks and the mapping to `BibEntry` (`pdf/llm_refs.py`) are pure functions of its answer.

#### Modular, swappable sources

- [x] `p2` - **ID**: `cpt-referenceaudit-principle-modular-sources`

Each bibliographic database is a self-contained adapter behind a common interface (`sources/base.py`),
so sources can be added, removed, or reordered without touching matching or pipeline code.

### 2.2 Constraints

#### Identifier preference order

- [x] `p1` - **ID**: `cpt-referenceaudit-constraint-id-preference`

Identification must prefer DOI for papers, ISBN for books, and URL for other artifacts; metadata
matching always runs alongside (to backfill missing identifiers and corroborate), but a strong
identifier match takes precedence.

#### No-network parse path

- [x] `p1` - **ID**: `cpt-referenceaudit-constraint-no-network-parse`

The `parsing` package, the pure mappers `pdf/tei.py` and `pdf/llm_refs.py`, and `build_parse_report`
must not import or invoke any networking code. Network access is confined to the `sources`, `llm`, and
`pdf/grobid` modules, and `parsing` must not import `pdf/grobid`.

A PDF input is the one case where assembling the entry list *itself* requires a network call — to the
OpenAI API that reads the PDF (default), or to a GROBID service that turns it into TEI. Those calls are
made only by `LLMClient.read_pdf` and `pdf/grobid.py`, and only from the async `AuditPipeline.run_pdf`,
never from the synchronous `build_parse_report`. So `--no-network`
keeps its literal meaning and is accepted only for `.bib` input (with or without its `.tex`) and for a PDF that embeds the
BibTeX records of its references (`pdf/embedded.py` reads the local file only); combining it with any
other `.pdf` is rejected rather than silently redefined as "no *remote* network", which would be a
promise the tool cannot keep once `grobid_url` may point anywhere.

#### GROBID is a local, opt-in service

- [ ] `p1` - **ID**: `cpt-referenceaudit-constraint-grobid-local-only`

With `--pdf-extractor grobid`, PDF extraction must talk only to an operator-supplied GROBID instance
(`grobid_url`, default `http://localhost:8070`), must be reached only when the audited input is a PDF,
and must request
`consolidateCitations=0` so GROBID performs no third-party lookups of its own — consolidation would let
it rewrite each reference from Crossref, repairing the very defects this tool exists to detect. No
public GROBID endpoint is ever a default. A PDF input with no reachable GROBID is an explicit, reported
failure, never a silently empty reference list.

#### A language-model reading is used only when complete

- [ ] `p1` - **ID**: `cpt-referenceaudit-constraint-llm-reading-complete`

With the default extractor, the PDF is sent to the configured OpenAI endpoint (the operator's privacy
decision; GROBID keeps it local). A reading is used only if it is complete by its own account: it names
its last printed entry before transcribing, ends with that entry, and reports full coverage — a model
can stop early inside a completed, schema-valid response. Every constrained field (DOI, arXiv id,
ISBN, URL, year) is nullable, because a decoding constraint without an escape hatch turns an unfitting
value into a well-formed wrong one. A DOI must occur in the PDF's own text and may not be shared by
two references with different titles. An unusable reading goes to the escalation model; when no
reading is usable the run fails with each model's reason, never with a partial list.

## 3. Technical Architecture

### 3.1 Domain Model

**Technology**: pydantic models

**Location**: [models.py](../src/reference_audit/models.py)

**Core Entities**:

| Entity | Description | Schema |
|--------|-------------|--------|
| BibEntry | A parsed `.bib` entry with normalized `Identifiers`. | [models.py](../src/reference_audit/models.py) |
| Identifiers | Normalized DOI / ISBN13 (set-valued: `all_isbn13()` carries print+electronic) / arXiv / OpenAlex Work id / Google Books volume id / URL / PMID. | [models.py](../src/reference_audit/models.py) |
| EntryAudit | A `BibEntry` plus its verdict, issue list, and the reasons a verdict could not be reached (`unresolved_reasons`). | [models.py](../src/reference_audit/models.py) |
| UnparsedEntry | A live `.bib` entry the BibTeX parser could not read (key, type, line, reason); reported, never audited. | [models.py](../src/reference_audit/models.py) |
| AuditReport | The aggregate report (entries + bookkeeping, including unparsed entries, + summary). | [models.py](../src/reference_audit/models.py) |
| SourceRecord | A candidate artifact returned by a database/web adapter. | [models.py](../src/reference_audit/models.py) |
| Verdict / MatchedArtifact | The four-way verdict and the clustered artifact(s) it resolves to. | [models.py](../src/reference_audit/models.py) |
| FieldFinding | A per-field correctness/formatting finding for an exactly-one match. | [models.py](../src/reference_audit/models.py) |
| CitationContext | One in-text citing occurrence of a key: the surrounding sentence(s) and location. | [models.py](../src/reference_audit/models.py) |
| AlignmentFinding | A per-citation alignment classification (supported / contradicted / not_in_abstract / unverifiable) with evidence. | [models.py](../src/reference_audit/models.py) |

**Relationships**:
- AuditReport → EntryAudit: contains one audit per parsed entry.
- EntryAudit → BibEntry → Identifiers: each audit wraps one entry, which owns its identifiers.

### 3.2 Component Model

```text
parsing -> models <- pipeline -> sources -> cache
                         |-> matching -> llm
                         |-> report / cli
```

> **Checkbox semantics:** `[x]` here means *implemented **and** traced to code* via `@cpt` markers.
> Today only `parsing`, `models`, and `report-cli` are `@cpt`-traced. The `sources`, `matching`,
> `llm`, and `cache` components are fully **implemented in code** but are not yet `@cpt`-traced, so
> they remain unchecked even though their scope notes below read *IMPLEMENTED*. Adding that
> traceability (and a `features/identification.md` spec) is the outstanding governance work.

#### parsing

- [x] `p1` - **ID**: `cpt-referenceaudit-component-parsing`

##### Why this component exists

To turn raw `.bib` and `.tex` text into clean structured data (entries, cited keys, normalized
identifiers) so every downstream stage works against models instead of LaTeX/BibTeX syntax.

##### Responsibility scope

Parse `.bib` into `BibEntry`s (`parsing/bib.py`: bibtexparser 2 splits the blocks; `@string`
references, `#` concatenation and month macros are resolved here, and LaTeX is decoded to Unicode by
`parsing/latex.py` on pylatexenc, keeping `%`, `&`, `~` and `--` literal), extract cited keys and
resolve includes from `.tex` (`parsing/tex.py`), and normalize
DOI/ISBN/arXiv/OpenAlex-Work-id/Google-Books-volume-id identifiers (`parsing/identifiers.py`).
Detect commented preprint twins. **IMPLEMENTED (M1).**

##### Responsibility boundaries

Does no network I/O, no database lookups, and no verdict computation; it only produces normalized
structured data.

##### Related components (by ID)

- `cpt-referenceaudit-component-models` — depends on (produces `BibEntry` / `Identifiers`)

#### models

- [x] `p1` - **ID**: `cpt-referenceaudit-component-models`

##### Why this component exists

To provide a single shared, validated domain vocabulary used by every other component.

##### Responsibility scope

Define pydantic models (`BibEntry`, `Identifiers`, `EntryAudit`, `AuditReport`, `SourceRecord`,
`FeatureVector`, `EntryType`) and the bib-type mapping. **IMPLEMENTED.**

##### Responsibility boundaries

Holds no behavior beyond validation and small derived helpers; performs no I/O.

##### Related components (by ID)

- `cpt-referenceaudit-component-parsing` — shares model with

#### sources

- [x] `p2` - **ID**: `cpt-referenceaudit-component-sources`

##### Why this component exists

To query external bibliographic databases and pages and return candidate artifacts for identification.

##### Responsibility scope

Modular adapters (Crossref, OpenAlex, Semantic Scholar, arXiv, DBLP, Open Library, Google Books, the
publisher citation export — by the DOI's landing page, or by a cited NeurIPS proceedings URL — and a
web page fetcher) producing `SourceRecord`s behind
a common interface, with per-entry routing by id vs. metadata. The web page fetcher additionally
detects JavaScript single-page-app shells (a served page with no readable content) and re-fetches
them through a headless browser (`render`) so the rendered page can be read; when no browser is
available the page is marked unrenderable rather than read as empty. **IMPLEMENTED.**

Semantic Scholar, OpenAlex and DBLP have two interchangeable backends, selected per run by
`source_backend`:
- their public APIs (DBLP through its SPARQL endpoint);
- a local ClickHouse mirror of the same databases (`sources/clickhouse.py`).

The local adapters keep the API adapters' names and normalizers. Title search uses a full-text index
on each table, with all words required and a leave-one-word-out retry when no hit is a near-exact
title. A preflight refuses a mirror that is unreachable or lacks a fully built index, and records how
far each snapshot reaches (`coverage_end`), which the pipeline cites next to a `none` verdict for a
recent entry. Cached responses are keyed per backend (`cache_source`). **IMPLEMENTED** (not yet
`@cpt`-traced).

##### Responsibility boundaries

Performs no scoring or verdict logic; returns raw candidates only. The publisher adapter is advisory
only (never an identity source), so a bot-walled publisher cannot mask a hallucinated DOI.

##### Related components (by ID)

- `cpt-referenceaudit-component-cache` — depends on (memoizes queries)
- `cpt-referenceaudit-component-matching` — publishes to (provides candidates)

#### matching

- [x] `p1` - **ID**: `cpt-referenceaudit-component-matching`

##### Why this component exists

To decide, from candidate records, whether a reference matches no artifact, exactly one, or multiple
— the heart of the audit — and to select the best version.

##### Responsibility scope

Candidate pooling, feature scoring (`FeatureVector`), the SAME-OBJECT clustering rule (`sameobject`),
the four-way verdict (`verdict`), URL-only web verification (`webcheck` — including the rule that a
JavaScript app shell that could not be rendered is left unresolved, never read as a wrong/`none`
URL), and version ranking. **IMPLEMENTED.**

Pooling joins records through a version relation only when their author lists are compatible person
by person (`names.authors_compatible`), across every record of both groups. A pooled record keeps its
member records (`SourceRecord.members`), so the field check (`fieldcheck`) can compare an entry with
the version it cites rather than a compilation of all versions. Authors are checked there as an
`author` field finding, person by person against every source (see the identification feature).

##### Responsibility boundaries

Does not call databases directly (consumes candidates from `sources`) and does not render output.

##### Related components (by ID)

- `cpt-referenceaudit-component-sources` — subscribes to (consumes candidates)
- `cpt-referenceaudit-component-llm` — calls (adjudication funnel)

#### llm

- [x] `p2` - **ID**: `cpt-referenceaudit-component-llm`

##### Why this component exists

To adjudicate ambiguous matches that feature scoring cannot resolve on its own.

##### Responsibility scope

OpenAI structured-output (pydantic-schema) adjudication invoked by `matching` for hard cases:
per-candidate "can this record correspond to the entry?", the SAME-OBJECT tie-break, web-page
confirmation, and per-field correctness. Decisions are cached by `(prompt, kind, model)`.
A refusal, or an answer cut off by the token limit or the content filter, fails the call with an
`LLMError` that names the reason. It is not retried and not cached, and the entry stays unresolved.
**IMPLEMENTED.**

##### Responsibility boundaries

Stateless with respect to the audit; returns structured judgments, never final report formatting.

##### Related components (by ID)

- `cpt-referenceaudit-component-cache` — depends on (memoizes LLM calls)

#### cache

- [x] `p2` - **ID**: `cpt-referenceaudit-component-cache`

##### Why this component exists

To bound cost and latency by memoizing slow, metered database and LLM calls.

##### Responsibility scope

SQLite-backed memoization of source queries, LLM decisions, whole-entry verdicts, and DOI
resolutions, gated by `pipeline_version`/`model`. Only successful results are stored — errors are
never cached, so an outage retries rather than being recorded as a miss. `--fresh` hides rows
stored before the run from reads (rows written during the run are served, and overwrite the old
ones) instead of deleting anything, so a cache DB shared by several bibliographies keeps the others'
results. **IMPLEMENTED.**

##### Responsibility boundaries

Stores and retrieves responses only; contains no audit logic.

##### Related components (by ID)

- `cpt-referenceaudit-component-sources` — owns data for (cached query results)

#### report-cli

- [x] `p1` - **ID**: `cpt-referenceaudit-component-report-cli`

##### Why this component exists

To present the `AuditReport` to humans and machines and to provide the program entry point.

##### Responsibility scope

`report.py` renders JSON/text (verdict-aware categories: capital offences, unable-to-verify, issues,
nits, clean); `cli.py` (Typer) parses arguments and runs either the parse-only or the full audit.
The options with a fixed set of values (`--format`, `--backend`, `--partial-authors`, `--fail-on`)
are checked before any input is read or any source is queried, so a typo fails fast instead of
after a full run. `--fail-on` with `--no-network` is rejected too: the parse-only report has no
verdicts, so the gate could never trip. `--fail-on unresolved` gates on entries left without a
verdict, so an outage or a skipped LLM step cannot pass a CI gate silently. **IMPLEMENTED.**

##### Responsibility boundaries

Contains no parsing, matching, or network logic; only formats results and wires the entry point.

##### Related components (by ID)

- `cpt-referenceaudit-component-parsing` — calls (via pipeline orchestration)

#### alignment

- [ ] `p2` - **ID**: `cpt-referenceaudit-component-alignment`

##### Why this component exists

To verify a resolved citation is *used faithfully* — that the reason it is cited matches what the
cited work actually claims — a check distinct from whether the work exists.

##### Responsibility scope

`alignmentcheck.py` pairs each citing context (`CitationContext`, extracted by `parsing/tex.py`) with
the matched artifact's abstract and classifies it into `supported` / `contradicted` /
`not_in_abstract` / `unverifiable`, escalating to the `llm` component with a strict pydantic schema and
caching each decision. **IMPLEMENTED (not yet @cpt-traced).**

##### Responsibility boundaries

Advisory only: it runs after identification on an `exactly_one` match and never changes the verdict.
A silent or absent abstract, a non-`exactly_one` verdict, or an LLM failure yields `unverifiable` —
never a false `contradicted`.

##### Related components (by ID)

- `cpt-referenceaudit-component-parsing` — depends on (citing contexts)
- `cpt-referenceaudit-component-llm` — calls (classification)

#### pdf

- [ ] `p1` - **ID**: `cpt-referenceaudit-component-pdf`

##### Why this component exists

For mass automated processing the available input is usually a PDF, with no `.bib` or `.tex` anywhere.
This component makes a PDF a whole input by producing exactly the records the authored-source front end
produces, so identification, matching, verdicts, alignment and reporting are untouched.

##### Responsibility scope

`pdf/llm_refs.py` holds the language-model reader's output schema and instructions and, purely, the
list checks (completeness against the named last entry), the DOI checks (present in the text layer,
not shared across titles), the mapping to `BibEntry`, and the pairing and comparison of two readings of
one reference; `AuditPipeline` orchestrates the reading, the escalation of an unusable list, the
pre-audit DOI re-reads and the post-audit re-reads, and `cache` stores usable readings by
(PDF hash, model, schema version). `pdf/grobid.py` is a thin client over one operator-supplied GROBID
instance (health check, one multipart upload, a named error per failure mode). `pdf/tei.py` is pure: it maps TEI `<biblStruct>`
elements to `BibEntry` (through `parsing.bib.entry_from_fields`, the shared construction seam) and
in-text `<ref type="bibr">` markers to `CitationContext` (through `parsing.context`, the shared
sentence definition). `pdf/embedded.py` reads a PDF that embeds the BibTeX records of its cited works
(the AI4X template's `cited-references.bib.hex` attachment) — those records are then parsed as a `.bib`
and GROBID is not called — and looks each record's title up in the printed reference list.
**IMPLEMENTED (the language-model reader partly `@cpt`-traced; the rest not yet).**

##### Responsibility boundaries

It does not manage the GROBID container, does not identify or score anything, and never repairs a
reference by consulting a third party; the language-model reader is instructed to transcribe, never to
complete, and a value it cannot read cleanly is left null with its doubt reported. Extraction gaps are reported per record rather than filled in:
a reference with no title and no identifier is passed on explicitly unresolved, and a DOI cut short by
a line break is extended only from that reference's own printed text — never guessed, and never
allowed to reach the matcher as a truncated prefix that would resolve to a different document.

##### Related components (by ID)

- `cpt-referenceaudit-component-parsing` — depends on (`entry_from_fields`, `parsing.context`)
- `cpt-referenceaudit-component-models` — produces (`BibEntry`, `CitationContext`, `AuditReport`)

### 3.3 API Contracts

The public surface is the `build_parse_report` library function and the `reference-audit` CLI.

This realizes the PRD public interface `cpt-referenceaudit-interface-parse-report`.

- [ ] `p2` - **ID**: `cpt-referenceaudit-interface-cli`

- **Implements (PRD)**: `cpt-referenceaudit-interface-parse-report`
- **Contracts**: `cpt-referenceaudit-contract-database-query`
- **Technology**: Python function call + CLI (Typer)
- **Location**: [pipeline.py](../src/reference_audit/pipeline.py), [cli.py](../src/reference_audit/cli.py)

**Endpoints Overview**:

| Method | Path | Description | Stability |
|--------|------|-------------|-----------|
| `CALL` | `build_parse_report(tex_path, bib_path)` | Parse-only audit returning an `AuditReport`. | unstable |
| `CALL` | `run_audit(tex_path, bib_path, ...)` | Full networked audit returning an `AuditReport` with verdicts. | unstable |
| `CLI` | `reference-audit audit` | Run the audit from the command line on `refs.bib`, `main.tex refs.bib` or `paper.pdf` (`--no-network`, `--no-llm`, `--fresh`, `--fail-on`, ...). | unstable |

**Optional Constructor Studio kit.** The repository root is also a Studio kit source
(`.cf-studio-kit.toml`). This realizes the PRD interface `cpt-referenceaudit-interface-studio-kit`.
Its only resource is the public skill `cf-reference-audit` (`kit/skills/reference-audit/SKILL.md`).
The skill drives the CLI above through its JSON report (`--format json` on stdout, with logs on
stderr) and adds no code path of its own. It therefore cannot change a verdict, and
`pipeline_version` is unaffected. The kit sits outside `src/reference_audit`. The wheel excludes it
and nothing at runtime reads it, so the package keeps working without Studio. Implemented, not
`@cpt`-traced (non-Python resources). `tests/test_studio_kit.py` keeps the skill consistent with the
CLI options and the report models.

### 3.4 Internal Dependencies

| Dependency Module | Interface Used | Purpose |
|-------------------|----------------|----------|
| models | pydantic models | Shared domain vocabulary for all components |
| parsing | `parse_bib`, `parse_cited_keys` | Produce entries + cited keys for the pipeline |

**Dependency Rules** (per project conventions):
- No circular dependencies.
- The parse path imports only `models` and `parsing`.

### 3.5 External Dependencies

External libraries and services this module interacts with.

#### Bibliographic databases & parsing libraries

| Dependency Module | Interface Used | Purpose |
|-------------------|---------------|---------|
| bibtexparser (2.x) | `parse_string(raw, parse_stack=[])` / `Library.blocks` | Split `.bib` source into entry, `@string` and failed blocks |
| pylatexenc | `LatexWalker` / `LatexNodes2Text` | Decode LaTeX markup in `.bib` values to Unicode |
| pydantic / pydantic-settings | `BaseModel` / `BaseSettings` | Validated domain models + config |
| httpx / curl-cffi | async HTTP clients | Source queries; bot-walled publisher fetch |
| beautifulsoup4 | HTML parsing | Web/publisher page metadata extraction |
| openai | structured-output chat | LLM adjudication |
| rapidfuzz / anyascii | fuzzy string / transliteration | Title/author similarity features |
| Crossref / OpenAlex / S2 / arXiv / Open Library / Google Books | HTTPS JSON APIs (optional keys: `s2_api_key` header, `openalex_api_key` / `google_books_api_key` query parameter) | Candidate identification |
| DBLP (`sparql.dblp.org`, QLever) | SPARQL 1.1 over HTTPS, JSON results | Candidate identification for CS/ML venues (the search API is behind a bot challenge) |
| Local ClickHouse (`s2ag`, `openalex`, `kb`) via `clickhouse-connect` | SQL over HTTP, full-text title indexes | `source_backend=clickhouse`: Semantic Scholar, OpenAlex and DBLP without rate limits |

**Dependency Rules** (per project conventions):
- Only the `sources` and `llm` components talk to external network services.
- The parse path has no external network dependencies.
- Each API adapter stays inside its source's published limits. Its limiter spaces request starts
  (`rate_per_sec`), and where the source also caps concurrent requests it bounds requests in flight
  (`max_in_flight`): Crossref 3 (its polite-pool limit), arXiv 1. arXiv's API terms allow one request
  every three seconds over a single connection, so it is also spaced at that rate. Every retry attempt
  passes the limiter again, and an in-flight slot is held across a retry's backoff.

### 3.6 Interactions & Sequences

#### Build parse report

- [x] `p1` - **ID**: `cpt-referenceaudit-seq-build-parse-report`

**Use cases**: `cpt-referenceaudit-usecase-parse-audit`

**Actors**: `cpt-referenceaudit-actor-author`

```mermaid
sequenceDiagram
    participant A as Author
    participant P as pipeline.build_parse_report
    participant B as parsing.bib
    participant T as parsing.tex
    A->>P: build_parse_report(tex, bib)
    P->>B: parse_bib(bib)
    B-->>P: entries, twins
    P->>T: parse_cited_keys(tex)
    T-->>P: cited keys, missing includes
    P->>P: mark cited, collect issues, assemble report
    P-->>A: AuditReport
```

**Description**: The implemented offline path that produces an `AuditReport` from `.bib` + `.tex`.

#### Audit a PDF

- [ ] `p1` - **ID**: `cpt-referenceaudit-seq-audit-pdf`

**Use cases**: `cpt-referenceaudit-usecase-audit-pdf`

**Actors**: `cpt-referenceaudit-actor-author`, `cpt-referenceaudit-actor-llm-reader`, `cpt-referenceaudit-actor-grobid`

Default extractor (language-model reader):

```mermaid
sequenceDiagram
    participant A as Author
    participant P as AuditPipeline.run_pdf
    participant C as cache
    participant L as llm.read_pdf
    participant R as pdf.llm_refs
    A->>P: run_pdf_audit(paper.pdf)
    P->>C: reading of (sha256, first model)?
    C-->>P: miss
    P->>L: read with the first model
    L-->>P: PrintedReferenceList
    P->>R: list_problems
    R-->>P: none (else: read with the escalation model; both unusable: exit 2)
    P->>R: to_entries + doi_problems
    R-->>P: entries (flagged DOIs re-read by the escalation model before any audit)
    P->>P: audit every entry
    P->>L: re-read with the escalation model (once, if any entry is flagged)
    P->>R: counterpart + reading_differences
    P->>P: audit each differently-read entry again
    P-->>A: AuditReport (input_kind=pdf, citedness unknown, pdf_reading summary)
```

With `--pdf-extractor grobid`:

```mermaid
sequenceDiagram
    participant A as Author
    participant P as pipeline.build_pdf_parse_report
    participant G as pdf.grobid
    participant S as GROBID service
    participant T as pdf.tei
    A->>P: run_pdf_audit(paper.pdf)
    P->>G: fulltext_tei(paper.pdf)
    G->>S: GET /api/isalive
    S-->>G: 200 (else: reported failure, exit 2)
    G->>S: POST /api/processFulltextDocument
    S-->>G: TEI XML
    G-->>P: TEI XML
    P->>T: parse_tei(xml)
    T-->>P: entries + citing contexts + extraction failures
    P->>P: assemble AuditReport (input_kind=pdf, citation_linking, notes)
    P-->>A: AuditReport (then identified exactly as a .bib run is)
```

**Description**: The language-model reader yields the reference list only; a list that is cut short,
inconsistent or that names no last entry is re-read by the escalation model, a 'no list' answer is
confirmed by it, and the run fails with both reasons when neither reading is usable. Each entry that
ends in 'no match', a contradiction or an error on its title, authors, year or DOI is compared with the
escalation model's reading of the same printed reference (one reading per document) and, if read
differently, audited again in its place. One GROBID request yields both the reference list and the
in-text citations. Zero
`<biblStruct>` raises `EmptyBibliographyError` (the existing exit-2 signal); an unreachable service,
a persistent 5xx, or an unparseable PDF each raise a distinct named error. Per-reference extraction
gaps become entry issues, so the run continues for every other reference.

#### Identify and adjudicate

- [x] `p2` - **ID**: `cpt-referenceaudit-seq-identify-adjudicate`

**Use cases**: `cpt-referenceaudit-usecase-parse-audit`

**Actors**: `cpt-referenceaudit-actor-database`

```mermaid
sequenceDiagram
    participant P as pipeline
    participant C as cache
    participant S as sources
    participant M as matching
    participant L as llm
    P->>C: get cached verdict?
    C-->>P: miss
    P->>S: query(ids + metadata, concurrent)
    S-->>M: candidate SourceRecords (pooled)
    M->>M: score + bucket
    M->>L: adjudicate non-clean cases (per-candidate, SAME-OBJECT, web, fields)
    L-->>M: structured judgment (cached)
    M-->>P: four-way verdict + canonical best version
    P->>C: store successful verdict
```

**Description**: The networked path layered on top of the parse slice. A clean formal `exactly_one`
short-circuits the LLM; books are confirmed against Open Library and URL-only `@misc` against their
own page. Each entry is isolated, and only successful results are cached.

#### Check citation alignment

- [ ] `p2` - **ID**: `cpt-referenceaudit-seq-citation-alignment`

**Use cases**: `cpt-referenceaudit-usecase-citation-alignment`

**Actors**: `cpt-referenceaudit-actor-database`

```mermaid
sequenceDiagram
    participant P as pipeline._check_alignment
    participant A as alignmentcheck
    participant L as llm
    P->>P: verdict is exactly_one? contexts extracted?
    P->>A: resolve_alignment_findings(contexts, artifact.abstract)
    A->>A: abstract available? else unverifiable
    A->>L: classify(context, abstract) [strict schema, cached]
    L-->>A: supported / contradicted / not_in_abstract / unverifiable
    A-->>P: AlignmentFindings (per citation)
    P->>P: attach findings; verdict unchanged
```

**Description**: The advisory alignment check, run after field checks on an `exactly_one` match. Each
citation is judged in isolation; a missing abstract or LLM failure yields `unverifiable`, never a
false `contradicted`, and never changes the verdict.

### 3.7 Database schemas & tables

The offline parse path uses no persistent database. The networked path memoizes calls in a local
SQLite cache (`cache/db.py`, `cache/store.py`) with four cache tables plus a `db_quirks` log. Only
successful results are stored; errors are never cached, so an outage retries.

- [x] `p3` - **ID**: `cpt-referenceaudit-db-cache`

#### Tables: SQLite response cache

**ID**: `cpt-referenceaudit-dbtable-response-cache`

**Schema**:

| Table | Primary key | Stores |
|-------|-------------|--------|
| `source_query_cache` | `(entry_hash, source, query_kind)` | Raw adapter responses (id / metadata / editions / web). |
| `llm_decision_cache` | `(prompt_hash, kind, model)` | LLM judgments — model in the key, so a model switch re-runs. |
| `entry_verdict_cache` | `entry_hash`, `backend` | Whole-entry verdict fast path, gated by `pipeline_version` + `model`; one verdict per source backend (`api` / `clickhouse`). |
| `doi_resolution_cache` | `doi` | doi.org's verdict on a DOI (a world-fact; model/version-independent). |
| `db_quirks` | — | Notes on database quirks encountered (design principle 2). |

**Constraints**: Only successful (`ok=1`) source results and definitive DOI resolutions are stored;
transient errors are never cached, preserving the error ≠ not-found invariant. Rows are never
deleted: `--fresh` filters reads to rows whose timestamp (`fetched_at` / `created_at` /
`checked_at`, fixed-width ISO-8601 UTC) is not earlier than the run's start.

**Example** (`source_query_cache`):

| entry_hash | source | query_kind | ok | fetched_at |
|------------|--------|------------|----|------------|
| 9f2a... | crossref | id | 1 | 2026-06-27T00:00:00Z |

The paper-ID consistency check (`matching/contradiction.py`) reads successful by-ID records
before pooling and compares supplied fields to each exact ID target with version-aware field
checks. It is traced by `cpt-referenceaudit-algo-identification-contradiction` and the audit flow's
`inst-id-consistency` instruction. Definitive errors produce `contradiction`, preserving the target
in `artifacts` and findings in `contradiction_findings`; metadata matches and ID overrides cannot
replace it. Books and chapters retain their edition-aware policy. Uncertain/failed checks do not
prove contradiction; failed ID lookups and inconclusive LLM comparisons are reported and prevent caching an unproven
consistency result. An independently proven contradiction remains conclusive.
The content hash includes entry type, pages, publisher, volume/issue and all hard identifiers.
Author omission severity is excluded from ID consistency (all named authors must belong to the
ID target), leaving `PARTIAL_AUTHORS` as an advisory reporting policy.
Only confirmed same-work versions contribute to comparison; the raw resolved ID target is retained.
A published DOI selects the published version absent an explicit venue, and PMID lookups are routed
through Semantic Scholar (bibcode resolution is not implemented by bundled adapters). These
routing/version/hash additions are implemented and tested, not separately `@cpt`-traced. Pipeline 0.28
invalidates old verdicts, while cached contradictions replay their evidence. Text/JSON reports and
`--fail-on contradiction` expose the new result. HALLMARK maps it to HALLUCINATED (`strict`) or
UNCERTAIN (`identity`). CLI/benchmark additions are implemented and tested, not separately
`@cpt`-traced.

## 4. Additional context

The public-corpus tests consume unchanged HALLMARK v1.2 JSONL under `tests/fixtures/hallmark/v1.2`.
`tests/hallmark_cases.py` validates separate label reviews and native expectations, rejects duplicate,
stale or orphaned reviews, and strips labels before auditing. Offline tests cover all 1,950 records
and twelve reviewed cases against DBLP/Crossref snapshots; nine malformed records remain unparsed.
Live tests assert native identity/metadata reporting invariants and independently grounded
expectations. Reasoned uncertainty, failure and multiple matches are legitimate results; unexplained
outcomes and unsupported venue errors fail. Binary differences remain visible in `diagnostics.json`.
The run cache is temporary unless `REFERENCE_AUDIT_HALLMARK_CACHE` selects an existing cache.
This test infrastructure is implemented but not separately `@cpt`-traced.

`venuecheck.py` provides bounded publication evidence. `fieldcheck.py` prefers publisher/Crossref
leaf records bound to the cited published DOI and blocks ungrounded LLM venue errors. Sources may
attach Pydantic `VenueCatalogue` inventories with declared count, year, track and coverage provenance;
incomplete, duplicate, mismatched-scope or possibly matching inventories cannot prove absence.
`FieldFinding.venue_evidence` retains the scope and URLs, and `_check_fields` reports the actual
unverifiable-venue reason while preserving identity. Default top-k adapters do not supply inventories;
automatic exhaustive proceedings retrieval is not implemented. Pipeline 0.27 invalidates whole-entry
verdicts produced under the previous policy. Implemented and tested, not separately `@cpt`-traced.

- PRD: [PRD.md](./PRD.md)
- Decomposition: [DECOMPOSITION.md](./DECOMPOSITION.md)
- **Measured accuracy (HALLMARK).** Verdict accuracy is measured on the external
  [HALLMARK](https://github.com/rpatrik96/hallmark) citation-hallucination benchmark by
  `benchmarks/hallmark_bench.py`. The harness feeds each blind record through the public `run_audit`
  entry point and maps the verdict and field findings to HALLMARK's labels with a fixed table.
  - `identity` scores the verdict alone.
  - `strict` also counts a confirmed metadata error on an `exactly_one` match as a hallucination.

  `submit` writes a full-split run as a HALLMARK submission file plus a manifest. It reads no labels,
  and HALLMARK's own validator must accept the file.

  The harness is a consumer only. It changes no verdict-producing code, so it does not bump
  `pipeline_version`. It sits outside the traced codebase (`src/reference_audit`), so it is **not**
  `@cpt`-traced. HALLMARK runs from its own checkout and environment, and the harness only calls its
  CLI.

## 5. Traceability

- **PRD**: [PRD.md](./PRD.md)
- **ADRs**: [ADR/](./ADR/)
- **Features**: [features/](./features/)
