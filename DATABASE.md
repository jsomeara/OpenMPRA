# OpenMPRA Database

OpenMPRA is a filesystem database of curated massively parallel reporter assay
(MPRA) studies. Each study is a self-contained directory. The database is
designed to preserve the paper-level source material, relevant raw inputs, and
one clean table for each experiment.


The HTTP copy is available for public read-only access on the local network at:

```text
http://192.168.4.101:22289/
```
A client on the same network can request
files directly by their database path, for example:

```bash
curl http://192.168.4.101:22289/S01W08WW3/metadata.json
curl http://192.168.4.101:22289/S01W08WW3/processed_data/experiments/E0BH5W6AR/table.csv
```

## Study layout

Every accepted study has this shape:

```text
db/
└── S########/
    ├── metadata.json
    ├── full_text.txt
    ├── raw_data/
    │   └── ... relevant supplemental or deposited MPRA inputs ...
    ├── processed_data/
    │   └── experiments/
    │       ├── E########/
    │       │   ├── metadata.json
    │       │   └── table.csv
    │       └── E########/
    │           ├── metadata.json
    │           └── table.csv
    └── finalized
```

The required invariants are:

- A study directory matches `^S[0-9][0-9A-Z]{7}$`: `S`, one digit, and seven
  uppercase alphanumeric characters, for exactly nine characters.
- `metadata.json` is a UTF-8 JSON object and its `study_id` equals the directory
  name.
- `full_text.txt` is a regular file containing the accessible paper text or
  equivalent full study text.
- `raw_data/` is a real directory for relevant supplemental files, deposited
  tables, code/data exports, or other MPRA inputs. Raw sequencing reads are
  normally omitted when they are not needed for curation.
- `processed_data/experiments/` is a real directory containing at least one
  experiment directory.
- Each experiment matches `^E[0-9][0-9A-Z]{7}$`: `E`, one digit, and seven
  uppercase alphanumeric characters, for exactly nine characters.
- Each experiment contains its own `metadata.json` and exactly one primary
  `table.csv` as the researcher-facing processed table.
- Each experiment's `metadata.json` repeats the parent `study_id` and has an
  `experiment_id` matching its directory name.
- `finalized` is a regular marker file, normally created with `touch finalized`.
- Symlinks, path traversal, device files, and other special files are not
  allowed anywhere in an accepted study.
- A complete study package must be no larger than 1 GiB.

## Study metadata: `metadata.json`

The study metadata is a JSON object with these fields. Values that cannot be
established from the available evidence are `null`; they should not be guessed.

| Field | Type | Meaning |
| --- | --- | --- |
| `study_id` | string | Generated nine-character study ID; must match the directory name. |
| `study_title` | string or `null` | Formal publication, preprint, or dataset title. |
| `study_abstract` | string or `null` | Complete publication abstract or summary. |
| `doi` | string or `null` | DOI without the `https://doi.org/` prefix. |
| `publication_date` | string or `null` | ISO-like date with the available precision, such as `2024-05-12`, `2024-05`, or `2024`. |
| `authors` | array of strings or `null` | Full author list. |
| `links` | array of strings or `null` | URLs for full text, publisher pages, repositories, supplements, and deposited data. |

## Experiment metadata: `metadata.json`

Each experiment metadata file is a JSON object with the following fields:

| Field | Type or values | Meaning |
| --- | --- | --- |
| `study_id` | string | Parent study ID. |
| `experiment_id` | string | Generated nine-character experiment ID; must match the directory name. |
| `experiment_title` | string or `null` | Short description of the experimental condition or run. |
| `experiment_description` | string or `null` | One- or two-sentence description of the library and condition. |
| `target_organism` | CURIE or `null` | NCBI Taxonomy CURIE, such as `NCBITaxon:9606`. |
| `biosample_id` | CURIE or `null` | Cell Ontology (`CL:`), Cellosaurus (`CVCL:`), UBERON (`UBERON:`), or `UNMAPPED:<Name>`. |
| `perturbation` | string or `null` | Treatment, trans-factor manipulation, or `Basal / Untreated`. |
| `design_focus` | controlled string or `null` | `Variant-focused`, `Region-focused`, `Synthetic / Motif-focused`, or `Other`. |
| `assay_type` | controlled string or `null` | Reporter assay paradigm; see the vocabulary below. |
| `assay_type_other_details` | string or `null` | Required explanation when `assay_type` is `Other`; otherwise `null`. |
| `assay_type_additional_details` | string or `null` | Extra construct, readout, gating, or biological details. |
| `reference_genome` | string or `null` | Assembly such as `GRCh38`, `hg19`, or `mm10`; `null` for fully synthetic libraries. |
| `region_of_interest` | string or `null` | Broad locus or loci, not a list of thousands of coordinates. |
| `quality_control_description` | string or `null` | Experimental and computational QC rules applied before producing the table. |
| `column_descriptions` | object or `null` | Map from every `table.csv` header to a concise definition. |
| `agent_comments` | string or `null` | Ambiguities, anomalies, batch details, or curation notes. |

### `assay_type` vocabulary

Use the most specific applicable value:

- `Episomal Plasmid MPRA`
- `Integrated lentiMPRA`
- `AAV-MPRA / in vivo MPRA`
- `Transposon-integrated MPRA`
- `Targeted Genomic Integration MPRA`
- `Standard STARR-seq`
- `Targeted / Cap-STARR-seq`
- `Whole-Genome STARR-seq (WHG-STARR-seq)`
- `ATAC-STARR-seq`
- `Integrated STARR-seq (iSTARR-seq / lentiSTARR)`
- `Single-Cell MPRA (scMPRA / sc-lentiMPRA)`
- `Single-Cell STARR-seq (scSTARR-seq)`
- `Sort-Seq / Flow-Seq MPRA`
- `3' UTR / RNA Stability MPRA (MPRAu)`
- `5' UTR / Translation Efficiency MPRA (MPTA)`
- `Massively Parallel Splicing Assay (MPSA / MaPSy)`
- `Promoter / Core Promoter MPRA`
- `Silencer / Repressor MPRA`
- `Deep Mutational Scanning MPRA (DMS-MPRA)`
- `Synthetic Regulatory Grammar MPRA`
- `Trans-Factor Perturbation MPRA`
- `Other`

For `region_of_interest`, use `*` for an unbiased whole-genome assay, broad
comma-separated coordinates for continuous loci, and `null` for scattered
genome-wide variants, synthetic designs, or no single continuous region.

## Processed tables

Each experiment has one researcher-facing `table.csv`. It must be a non-empty,
UTF-8 CSV with a non-empty header. The table should contain the useful
sequence-level or construct-level MPRA measurements: for example, element IDs,
alleles, sequences, genomic coordinates, barcode/DNA counts, reporter activity,
effect sizes, p-values, or FDR values.

The table should be clean and QC-filtered. If the paper supplies reasonable QC
rules, use them; otherwise define sensible filters and record them in
`quality_control_description`. Every header must be explained in
`column_descriptions`. The validator checks the file format and header, while
the scientific usefulness, column meaning, and QC decisions are part of the
curation contract.

## MPRA curation definition

A study qualifies as MPRA when the paper provides evidence that all of these are
true:

1. The study performed or generated the reporter-library experiment.
2. It tested many identifiable DNA or RNA sequence units.
3. Each unit was linked to reporter output, directly or through a validated
   barcode or construct identifier.
4. Many units were measured together as a pooled or genuinely multiplexed
   library. Approximately 100 or more distinct sequence units is strong
   practical evidence, but not an absolute biological threshold.
5. Reporter output was assigned to individual units by sequencing or an
   equivalent high-throughput molecular counting method.
6. The primary outcome was a cis-regulatory effect of the tested sequence, such
   as activation, repression, promoter activity, RNA stability, translation,
   splicing, or silencing.

Conventional small reporter panels, endogenous RNA-seq/ATAC-seq without a
sequence-linked reporter measurement, data-reuse papers, and papers that only
mention MPRA do not qualify unless the paper also contains a separate experiment
meeting all six requirements.