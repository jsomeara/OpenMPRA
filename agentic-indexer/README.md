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
completed works are skipped. To revisit prior `Uncertain` or package-incomplete
outcomes, add:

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
  exhausted usage limit, including its reported retry time when available.
- `selected_works.json` — a validated cache of the OpenAlex selector so a
  resumed run does not repeatedly enumerate the same citation graph.

When `usage_pause.json` is written, the current run stops scheduling new agents
and exits with code 75. A persistent supervisor can wait until the recorded
retry time and invoke the resumable command again. This prevents quota errors
from being recorded as thousands of ordinary candidate failures.

For a long-running host, launch `run_openmpra_supervised.sh` inside GNU screen
through `ensure_openmpra_screen.sh`. Running the latter from both `@reboot` and
a periodic cron entry restores the screen session after a reboot or an
unexpected supervisor crash.

Runtime outputs in `db/` and `results.jsonl` are ignored by Git. The source
documents, code, and proof-of-concept log remain versionable.
