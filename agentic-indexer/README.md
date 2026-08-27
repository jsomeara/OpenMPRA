# Agentic Indexer

The agentic indexer discovers candidate studies through OpenAlex and evaluates
them for inclusion in OpenMPRA. It uses a conservative two-phase workflow:

1. A Codex agent checks whether the paper itself describes a qualifying,
   sequence-resolved massively parallel reporter assay.
2. Only a clear `MPRA` classification proceeds to package collection. The
   agent finds legally accessible full text and source-native result artifacts,
   creates the OpenMPRA package, and validates it before handoff.

Each agent runs in an isolated temporary workspace under `/tmp`. Validated
packages are moved into `agentic-indexer/db/<OPENMPRA_ID>/`. Attempt and summary
records are appended to `agentic-indexer/results.jsonl`, allowing later runs to
skip completed work or retry unavailable outcomes. The source package contract
and assay definition are in [FORMAT.md](FORMAT.md) and
[MPRA_DEFINITION.md](MPRA_DEFINITION.md); the agent prompt is in
[PROMPT.md](PROMPT.md).

## Requirements

- Python 3.12 or newer and [uv](https://docs.astral.sh/uv/)
- The `codex` and `bwrap` commands available on `PATH`
- Codex credentials in `~/.codex/auth.json` or the `OPENAI_API_KEY` environment
  variable
- Network access for OpenAlex, source retrieval, and agent research

The Python code uses only the standard library. `codex` and `bwrap` are runtime
tools rather than uv dependencies.

## Setup

Run these commands from the top-level `OpenMPRA` directory:

```bash
uv sync
```

To use the environment explicitly instead, activate it with
`source .venv/bin/activate` and run `python` commands normally.

## Usage

Inspect the available options:

```bash
uv run python agentic-indexer/find_mpra.py --help
```

Run the selector and evaluate its candidates with up to ten parallel agents:

```bash
uv run python agentic-indexer/find_mpra.py --format json --workers 10
```

The selected works are printed to standard output. Progress and failures are
reported on standard error. A typical run can be resumed with the same command;
completed works are skipped, equivalent publication versions are collapsed, and
supplementary-file/editorial OpenAlex records are excluded. To revisit prior
`Uncertain` or package-incomplete outcomes, add:

```bash
uv run python agentic-indexer/find_mpra.py --retry-unavailable
```

Useful controls include `--no-exception`, `--classification-timeout`,
`--collection-timeout`, `--max-package-gib`, `--max-file-mib`,
`--max-package-files`, `--max-agent-workspace-gib`, and
`--refresh-selector`. See `--help` for the defaults and full descriptions.

## Outputs

- `results.jsonl` — append-only per-attempt records and compact run summaries.
- `db/` — validated study packages, one directory per OpenMPRA ID.
- `results.poc.jsonl` — checked-in proof-of-concept results; it is separate from
  the runtime log.
- `usage_pause.json` — a small runtime state file written when Codex reports an
  account usage limit or transient request-rate limit, including its reason and
  reported retry time when available. A recovery probe is a cheap access check,
  so an unavailable account cannot create duplicate candidate records.
- `selected_works.json` — a validated cache of the OpenAlex selector so a
  resumed run does not repeatedly enumerate the same citation graph. Legacy
  caches are sanitized before use.

When `usage_pause.json` is written, the current run stops scheduling new agents
and exits with code 75. A persistent supervisor waits until the recorded retry
time (or a bounded fallback), runs one cheap authenticated Codex probe with web
search disabled, and resumes the full queue only after that probe succeeds.
Account exhaustion and transient 429/rate-limit responses are recorded
separately; model response text is never used to infer a pause. This prevents
quota errors from being recorded as thousands of ordinary candidate failures.

To audit or consolidate duplicate packages already present in `db/`, run the
maintenance tool from the project root. It is dry-run by default; `--apply`
moves removed directories and the pre-repair log into a timestamped adjacent
backup rather than deleting them:

```bash
uv run python agentic-indexer/deduplicate_db.py
uv run python agentic-indexer/deduplicate_db.py --apply
```

For a long-running host, launch `run_openmpra_supervised.sh` inside GNU screen
through `ensure_openmpra_screen.sh`. Running the latter from both `@reboot` and
a periodic cron entry restores the screen session after a reboot or an
unexpected supervisor crash. The worker count is configurable up to ten; set
`OPENMPRA_WORKERS` for one launch or put a persistent integer in
`agentic-indexer/.workers`. The latter is useful when upstream request-rate
limits make a smaller operational setting preferable without imposing a code
limit.

Runtime outputs in `db/` and `results.jsonl` are ignored by Git. The source
documents, code, and proof-of-concept log remain versionable.
