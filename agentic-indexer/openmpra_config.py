"""Shared configuration and format constants for the OpenMPRA runner."""

from __future__ import annotations

import os
import re
import string
from pathlib import Path


OPENALEX_WORKS_URL = "https://api.openalex.org/works"
PAGE_SIZE = 200
# Ten workers is the supported ceiling for the remote indexer.  Keep the
# limit explicit so accidental unbounded concurrency cannot exhaust the
# account or overwhelm the upstream services.
MAX_AGENTS = 10
USAGE_PAUSE_EXIT_CODE = 75
USAGE_RESUMED_EXIT_CODE = 76
CODEX_MODEL = "gpt-5.6-luna"
CODEX_REASONING_EFFORT = "high"
# A small launch gap prevents a ten-worker burst from being mistaken for an
# account-wide exhaustion event by the Codex service.  The worker ceiling is
# still ten; this only staggers request starts.
CODEX_START_SPACING_SECONDS = 2.0
CLASSIFICATION_TIMEOUT_SECONDS = 240
COLLECTION_TIMEOUT_SECONDS = 900
MAX_PACKAGE_REPAIR_ATTEMPTS = 2

PROJECT_ROOT = Path(__file__).resolve().parent
PROMPT_PATH = PROJECT_ROOT / "PROMPT.md"
DEFINITION_PATH = PROJECT_ROOT / "MPRA_DEFINITION.md"
FORMAT_PATH = PROJECT_ROOT / "FORMAT.md"
RESULTS_PATH = PROJECT_ROOT / "results.jsonl"
DB_ROOT = PROJECT_ROOT / "db"
USAGE_PAUSE_PATH = PROJECT_ROOT / "usage_pause.json"
SELECTOR_CACHE_PATH = PROJECT_ROOT / "selected_works.json"

HOST_HOME = Path.home()
HOST_CODEX_HOME = Path(
    os.environ.get("CODEX_HOME", str(HOST_HOME / ".codex"))
).expanduser()
CODEX_AUTH_PATH = HOST_CODEX_HOME / "auth.json"

OPENMPRA_ID_PREFIX = "OMPRA"
OPENMPRA_SUFFIX_LENGTH = 20
OPENMPRA_ID_ALPHABET = string.ascii_uppercase + string.digits
OPENMPRA_ID_RE = re.compile(
    rf"^{re.escape(OPENMPRA_ID_PREFIX)}\d"
    rf"[{re.escape(OPENMPRA_ID_ALPHABET)}]{{{OPENMPRA_SUFFIX_LENGTH - 1}}}$"
)

# These limits protect the final package and each temporary agent workspace.
# There is intentionally no total database-size limit: OpenMPRA may grow as
# the corpus grows, while each individual acquisition remains bounded.
DEFAULT_MAX_PACKAGE_BYTES = 1 * 1024**3
DEFAULT_MAX_SINGLE_FILE_BYTES = 512 * 1024**2
DEFAULT_MAX_PACKAGE_FILES = 500
DEFAULT_MAX_AGENT_WORKSPACE_BYTES = 2 * 1024**3

ATTEMPT_RECORD_TYPE = "agent_attempt"
SUMMARY_RECORD_TYPE = "final_status_summary"
LABELS = ("Not MPRA", "MPRA", "Uncertain")
LABEL_LINE_RE = re.compile(
    r"^\s*(?:[-*#>`]+\s*)?(Not MPRA|MPRA|Uncertain)"
    r"(?:\s*[`*_.,:;!?-]*)?\s*$",
    flags=re.IGNORECASE,
)
LABEL_FIELD_RE = re.compile(
    r"\b(?:final\s+)?(?:label|classification|answer)\s*[:=-]\s*"
    r"[`*_ ]*(Not MPRA|MPRA|Uncertain)\b",
    flags=re.IGNORECASE,
)
WITHDRAWN_TITLE_RE = re.compile(
    r"^\s*(?:\[\s*)?(?:withdrawn|retracted)(?:\s*\]|\s*[:\-]|\s*$)",
    flags=re.IGNORECASE,
)

PACKAGE_REQUIRED_FIELDS = (
    "format_version",
    "openmpra_id",
    "name",
    "authors",
    "description",
    "links",
    "openalex_ids",
    "study_date",
    "study_focus",
    "last_updated",
    "comments",
)
PACKAGE_ALLOWED_FIELDS = frozenset(PACKAGE_REQUIRED_FIELDS)
PACKAGE_STUDY_FOCUSES = frozenset(
    {"variant_focused", "region_or_section_focused"}
)
ISO_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
