# OpenMPRA study package format

## Summary

OpenMPRA uses a deliberately small, source-preserving package. Each study is a
folder named with its immutable OpenMPRA ID:

OpenMPRA IDs have the form `OMPRA` followed by a 20-character uppercase
alphanumeric suffix whose first character is a digit (25 characters total).

```text
<OPENMPRA_ID>/
  metadata.json
  full_text.txt
  raw_data/
    <source-native data files>
```

There is no global index and no required processed-data schema. The package
preserves the study's original data while making it easy for later systems to
locate and interpret those files.

## Required structure

The following invariant is mandatory:

```text
basename(study_directory) == metadata.json.openmpra_id
```

Every completed package contains:

- `metadata.json` — study metadata;
- `full_text.txt` — the full text of the best legally accessible study version;
  and
- `raw_data/` — source-native MPRA data artifacts.

The only generated files are `metadata.json` and the explicitly requested
`full_text.txt`. Files under `raw_data/` are never rewritten by OpenMPRA.

## Non-negotiable rules

1. The study directory name must equal `metadata.json.openmpra_id`.
2. Files under `raw_data/` must remain source-native and unmodified.
3. The agent may inspect data, but must not clean, normalize, merge, filter,
   annotate, reformat, or rewrite it.
4. The agent must verify that at least one collected result artifact is genuine
   MPRA data rather than merely a paper mention, sequence library, barcode
   design, or figure.
5. Figures-only assets are not required.

“Raw” means untouched by OpenMPRA. A source may already contain author-processed
counts or normalized values; those values are stored unchanged.

## `metadata.json`

`metadata.json` is UTF-8 JSON. It contains study identity, a human-readable
description, links, the linked OpenAlex works, the study focus, the study date,
and freshness information.

The required top-level fields are `format_version`, `openmpra_id`, `name`,
`authors`, `description`, `links`, `openalex_ids`, `study_date`,
`study_focus`, `last_updated`, and `comments`.

### Example

```json
{
  "format_version": "1.0.0",
  "openmpra_id": "OMPRA7ABCDEFGHIJKLMNOPQRS",
  "name": "Example massively parallel reporter study",
  "authors": ["A. Author", "B. Author"],
  "description": "AI-generated factual description of the study, its biological context, reporter design, and collected data.",
  "links": [
    "https://doi.org/10.0000/example",
    "https://example.org/preprint",
    "https://openalex.org/W0000000000",
    "https://example.org/supplement",
    "https://github.com/example/repo/tree/abc123"
  ],
  "openalex_ids": ["W0000000000", "W0000000001"],
  "study_date": "2023-04-17",
  "study_focus": "variant_focused",
  "last_updated": "2026-08-26T00:00:00Z",
  "comments": ""
}
```

## Metadata field definitions

### `name`

The canonical name of the study, normally the title of its primary associated
work.

### `authors`

An ordered array of author names. Preserve the spelling and order of the
canonical associated work when known. Objects with optional fields such as ORCID
are also allowed.

### `description`

A concise, factual, AI-generated description for database users. It should
summarize the biological context, tested library, reporter design, main readout,
and available data artifacts. It must not imply that missing data or details
were recovered.

### `links`

An array of URLs. Include links to the DOI, best full-text source, OpenAlex,
PubMed/PMC, supplementary material, data repositories, accessions, and code
when available. Repository URLs should include a commit, tag, release, or
archive version when possible.

### `openalex_ids`

An array of bare OpenAlex work IDs associated with the same underlying study.
Include relevant preprint and journal-version IDs, but do not include papers
that merely cite the study. IDs should use the normalized `W...` form.

### `study_date`

A single ISO-8601 date equal to the earliest valid OpenAlex `publication_date`
among `openalex_ids`. This intentionally makes a preprint date win over a later
journal date when both describe the same study. If OpenAlex provides only a
publication year, use January 1 of that year.

### `last_updated`

The UTC timestamp of the most recent change to the package or its metadata, in
ISO-8601 format. This is the only package-freshness field required.

### `comments`

Free-text collection notes that should not be part of the study description.
Use this field for source-access limitations, incomplete data, ambiguities,
problems encountered during collection, or other curator notes. Use an empty
string when there are no comments. The field should not summarize what the
study does; that belongs in `description`.

### `study_focus`

`study_focus` is required and has exactly one of these values:

- `variant_focused` — the primary goal is to compare alleles or sequence
  perturbations, estimate allelic effects, or identify causal regulatory
  variants;
- `region_or_section_focused` — the primary goal is to characterize activity
  across regions or sequence sections, such as locating enhancer boundaries or
  identifying functional portions of a regulatory element.

If a study does both, choose the value matching its primary scientific question
and explain the secondary goal in `description`. This field describes study
intent, not the file format or the number of variants tested.

## `full_text.txt`

`full_text.txt` is a UTF-8 plain-text extraction of the full text of the best
legally accessible version of the study. A preprint or accepted manuscript may
be used when the journal version is paywalled.

The text should include the article's ordinary textual content, such as the
title, abstract, methods, results, discussion, references, and table or figure
captions when available. Figure images do not need to be included. Do not use an
AI-generated summary as a substitute for the full text.

The source used for extraction should be included as a URL in `links`. Temporary
PDFs, HTML downloads, and conversion files may be used during extraction but do
not belong in the completed study folder.

If no legally accessible full text can be obtained, do not fabricate or fill
the file with an abstract. The package is incomplete until the full text can be
supplied.

## `raw_data/`

### What belongs there

Store the original data-bearing artifacts needed to access the MPRA results,
including:

- MPRA read, count, or per-construct/per-barcode result tables;
- reporter and input measurements;
- tested sequence or library-design files;
- barcode maps;
- sample, replicate, condition, and library metadata;
- source analysis parameters needed to interpret the tables; and
- logfc results.

Figures-only files are not required. Ordinary paper PDFs are not required in
`raw_data/` because the study text belongs in `full_text.txt`.

### Source-native preservation

Files under `raw_data/` must be copied exactly as obtained. Do not:

- convert Excel, HDF5, CSV, TSV, or other formats;
- rename or standardize columns;
- change encodings, values, row order, workbook sheets, or archive contents;
- merge several source files;
- remove controls, failed rows, or missing values; or
- calculate normalized scores, effects, or other derived data.

If a workbook contains relevant and irrelevant sheets, retain the complete
workbook. If a source is an archive, retaining the original archive is preferred.

## Agent responsibilities

The agent is responsible for acquisition and verification, not data engineering.
Before a package is accepted, it should:

1. Find the best legally accessible full text and data source, including a
   preprint, supplementary material, repository, or versioned data repository.
2. Determine that the study performed a qualifying MPRA using
   `MPRA_DEFINITION.md`.
3. Confirm that at least one collected artifact contains actual
   sequence-/construct-resolved reporter measurements, rather than only a
   library design, barcode map, citation, or figure.
4. Copy the source-native artifacts into `raw_data/` without modification.
5. Extract `full_text.txt` and write the metadata description.
6. Set `last_updated`.

The agent may inspect or temporarily parse files, decompress archives for
inspection, and use temporary scripts. It must not save cleaned, parsed,
normalized, merged, OCR-derived, or agent-generated data under `raw_data/`.
Temporary artifacts should be deleted after collection. Only unchanged source
artifacts, `full_text.txt`, and `metadata.json` belong in the final package.

## Edge cases

### Multiple data files or tables

Keep each source file separately. Do not combine a reads table, library table,
and barcode table into a new integrated CSV. The package is integrated through
the folder contents and source links, not by rewriting source data.

### Multiple study versions

List relevant preprint, journal, supplement, methods, and data-repository links
in `links`, and include all corresponding OpenAlex IDs in `openalex_ids`. Group
versions of the same underlying study in one folder.

### Git repositories

Record the repository URL and commit, tag, or release in `links`. Copy only
relevant data-bearing files, unchanged. Do not regenerate files using repository
code.

### Archives

Preserve the original archive bytes when possible. Metadata may identify useful
internal members without producing a replacement table. If exact extracted
members are also stored, they must be byte-for-byte copies of the archive
contents and must be listed separately.

### No machine-readable data

If the only available evidence is a figure or a PDF table, do not transcribe it
into a new table. Record the source link in `links` and the limitation in
`comments`. A candidate package may be incomplete, but it must not claim to
contain raw MPRA data that were not collected.

### Shared source file

If one source file supports more than one study, each study package should
remain independently understandable. Exact duplicate source bytes are allowed.

## Validation rules

A completed package is valid when:

1. The folder name equals `metadata.json.openmpra_id`.
2. `metadata.json` is valid JSON and contains all required top-level fields.
3. `full_text.txt` exists, is UTF-8 plain text, and contains study text rather
   than an AI summary.
4. `raw_data/` contains at least one source artifact with actual MPRA results.
5. Files under `raw_data/` are source-native and unmodified.
6. The package contains no processed or agent-generated data table under
   `raw_data/`.
7. `study_focus` is either `variant_focused` or
   `region_or_section_focused`.
8. `study_date` is the earliest date among the linked OpenAlex works.

## Minimal package

```text
OMPRA7ABCDEFGHIJKLMNOPQRS/
  metadata.json
  full_text.txt
  raw_data/
    source_native_mpra_results.xlsx
```

The package may contain multiple source files, nested directories, archives, or
logfc results, but its required shape remains `metadata.json`,
`full_text.txt`, and unchanged source artifacts under `raw_data/`.
