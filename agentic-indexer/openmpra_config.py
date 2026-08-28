"""Configuration for the OpenMPRA candidate-classification pipeline."""

from __future__ import annotations

import re
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parent
REPOSITORY_ROOT = PROJECT_ROOT.parent

OPENALEX_WORKS_URL = "https://api.openalex.org/works"
OPENALEX_PAGE_SIZE = 100

OPENAI_MODEL = "gpt-5.6-luna"
OPENAI_REASONING_EFFORT = "high"
DEFAULT_WORKERS = 1
DEFAULT_FULL_TEXT_TIMEOUT_SECONDS = 45
DEFAULT_API_TIMEOUT_SECONDS = 180
DEFAULT_MAX_DOWNLOAD_BYTES = 30 * 1024**2
DEFAULT_MAX_EVIDENCE_CHARS = 600_000
DEFAULT_API_RETRIES = 5

DEFINITION_PATH = PROJECT_ROOT / "MPRA_DEFINITION.md"
RESULTS_PATH = PROJECT_ROOT / "classifications.jsonl"
CANDIDATES_PATH = PROJECT_ROOT / "candidates.json"
FULL_TEXT_CACHE_PATH = PROJECT_ROOT / "full_text_cache"
ENV_PATH = REPOSITORY_ROOT / ".env"

WITHDRAWN_TITLE_RE = re.compile(
    r"^\s*(?:\[\s*)?(?:withdrawn|retracted)(?:\s*\]|\s*[:\-]|\s*$)",
    flags=re.IGNORECASE,
)

CLASSIFICATIONS = ("MPRA", "Not MPRA")
CONFIDENCE_LEVELS = ("high", "medium", "low")
