# OpenMPRA candidate classifier

This project finds the approximately 2,500 papers returned by the existing
OpenMPRA selector and classifies each paper as `MPRA` or `Not MPRA`.

The workflow is deliberately small:

1. Enumerate works citing the nine established OpenMPRA anchor papers through
   OpenAlex and deduplicate preprint/journal versions.
2. Save the selected candidate metadata to `candidates.json`.
3. Save the OpenAlex abstract and send only that abstract to `gpt-5.6-luna`
   through the OpenAI Responses API for an initial triage pass.
4. Download and extract full text only when the model explicitly requests it,
   then run final inference with both the abstract and full text.
5. Append one structured result per paper to `classifications.jsonl`.

There is no database, package-collection phase, or source-data download. The
evidence cache contains only saved abstracts and requested full text, and can
be deleted at any time; failed papers are retried on the next run.

## Setup

Use Python 3.12 or newer and `uv`:

```bash
uv sync
```

Create `.env` in the repository root:

```dotenv
OPENAI_API_KEY=your_api_key_here
# Optional but recommended for OpenAlex's daily request budget.
OPENALEX_API_KEY=your_openalex_key_here
```

The file is ignored by Git. An exported `OPENAI_API_KEY` takes precedence over
`.env`. Create the free OpenAlex key at
`https://openalex.org/settings/api`; the script sends it as a bearer token.
The API key is used by the classifier only. The separate packaging runner does
not load `.env` and strips `OPENAI_API_KEY` from the environment passed to
`codex exec`, which therefore uses the authenticated Codex account.

## Run

Run the complete selector and classification pipeline:

```bash
uv run python agentic-indexer/find_mpra.py
```

The default is one worker, so only one paper is downloading or calling the API
at a time. An explicit `--workers N` can be used later if desired.

Run a small smoke test before starting the full queue:

```bash
uv run python agentic-indexer/find_mpra.py --limit 3 --workers 1
```

Inspect only the selector output, without using the OpenAI API:

```bash
uv run python agentic-indexer/find_mpra.py --select-only --format json
```

The run is resumable: `candidates.json` is reused on later runs, completed
classification records are skipped, abstracts are written to the cache before
inference, and requested full text is cached before the second pass. Failed
records remain retryable. Use
`--refresh-candidates` to query OpenAlex again, or `--rerun-completed --fresh`
to deliberately start the classification output over. Useful controls include
`--output`, `--candidates-output`, `--cache-dir`, `--full-text-timeout`,
`--max-download-mib`, `--max-evidence-chars`, `--reasoning-effort`, and
`--no-cache`.

## Result records

Each line in `classifications.jsonl` contains the OpenAlex identifiers,
bibliographic metadata, the binary classification, confidence, all six
definition criteria, a short evidence summary, evidence locations, full-text
retrieval status/source, API usage, and any error. A failed record has
`"status": "failed"` and is eligible for retry; it is not treated as a
biological classification.

The authoritative curation standard remains
[MPRA_DEFINITION.md](MPRA_DEFINITION.md).

## Agent packaging

After classification, run the packaging queue with one Codex task at a time:

```bash
uv run python agentic-indexer/run_mpra_packaging.py
```

The runner reads completed `MPRA` records from `classifications.jsonl` and
invokes `codex exec` with `gpt-5.6-luna` and maximum reasoning. When bubblewrap
is available, it gives the child a read-only view of the host filesystem and
binds only `agentic-workspace` (plus `/tmp`) writable; this outer boundary
allows the inner Codex shell tools to run without a conflicting nested
sandbox. It records resumable state in
`agentic-workspace/packaging_state.json` and saves each final Codex message
under `agentic-workspace/codex_outputs/`. It never creates, edits, or deletes
contents of a finalized study under `agentic-workspace/db`; at the beginning of
every real run it removes direct study directories that do not contain the
agent-created `finalized` marker. A successful `codex exec` process exit is the
runner's completion signal; the marker is not used for task completion. Each
study receives at most one Codex invocation per runner process. Failed
invocations are saved in state and skipped until a later `--retry-failed` run.

Use `--dry-run` to inspect the queue, `--limit N` for a bounded run, and
`--retry-failed` to remove previously failed task state and transcript files
before retrying them. Use
`--retry-completed` only when an already completed task must be rerun after a
runner change.
