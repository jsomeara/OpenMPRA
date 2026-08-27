"""Small, dependency-free helpers shared by the OpenMPRA components."""

from __future__ import annotations

from datetime import datetime, timezone
import os
import re
import secrets
from pathlib import Path
from typing import Any
import unicodedata

from openmpra_config import (
    ISO_DATE_RE,
    LABELS,
    LABEL_FIELD_RE,
    LABEL_LINE_RE,
    OPENMPRA_ID_ALPHABET,
    OPENMPRA_ID_PREFIX,
    OPENMPRA_ID_RE,
    OPENMPRA_SUFFIX_LENGTH,
)


ANSI_ESCAPE_RE = re.compile(r"\x1b(?:[@-Z\\-_]|\[[0-?]*[ -/]*[@-~])")
ACCOUNT_USAGE_LIMIT_PATTERNS = (
    re.compile(
        r"(?:you(?:'ve| have)?\s+)?(?:hit|reached|exceeded|exhausted|ran\s+out\s+of)"
        r".{0,100}(?:usage|credit|quota)\s+limit",
        flags=re.IGNORECASE | re.DOTALL,
    ),
    re.compile(
        r"(?:usage|credit|quota)\s+(?:limit|balance).{0,100}"
        r"(?:reached|exhausted|exceeded|try\s+again|purchase)",
        flags=re.IGNORECASE | re.DOTALL,
    ),
    re.compile(r"codex/settings/usage|purchase\s+more\s+credits", flags=re.IGNORECASE),
)
RATE_LIMIT_PATTERNS = (
    re.compile(
        r"\b(?:HTTP\s*)?429\b|too\s+many\s+requests|rate\s+limit|retry-after",
        flags=re.IGNORECASE,
    ),
)
NON_CODEX_HTTP_ERROR_RE = re.compile(
    r"^\s*(?:curl|wget):\s*"
    r"|^\s*HTTP(?:/\S+)?\s+429\b"
    r"|(?:requests|urllib).*(?:HTTPError|\b429\b)"
    r"|requested\s+URL\s+returned\s+error",
    flags=re.IGNORECASE,
)
CODEX_RATE_CONTEXT_RE = re.compile(
    r"^\s*(?:(?:error|fatal):\s*)?(?:api|openai|codex|provider)\b.*"
    r"(?:429|too\s+many\s+requests|rate\s+limit|retry-after)"
    r"|^\s*(?:(?:error|fatal):\s*)?HTTP(?:/\S+)?\s+429\b.*"
    r"(?:openai|codex|api)\b"
    r"|^\s*(?:rate\s+limit(?:\s+reached)?|too\s+many\s+requests|"
    r"retry-after(?:\s*[:=]|\s*$))",
    flags=re.IGNORECASE,
)
USAGE_RETRY_AT_RE = re.compile(
    r"try\s+again\s+at\s+([A-Za-z]{3,9}\s+\d{1,2}(?:st|nd|rd|th)?,\s+\d{4}\s+"
    r"\d{1,2}:\d{2}\s*[AP]M)",
    flags=re.IGNORECASE,
)


def normalize_work_id(value: Any) -> str:
    """Return the bare OpenAlex work ID from an ID or OpenAlex URL."""

    if not value:
        return ""
    text = str(value).strip().rstrip("/")
    return text.rsplit("/", 1)[-1]


def openmpra_id_for_work(work: dict[str, Any]) -> str:
    """Return the safe study ID assigned by the orchestrator for this work."""

    candidate = str(work.get("openmpra_id") or "").strip()
    if not OPENMPRA_ID_RE.fullmatch(candidate):
        raise ValueError(
            "Missing or invalid orchestrator-assigned OpenMPRA ID: "
            f"{candidate!r}"
        )
    return candidate


def generate_openmpra_id() -> str:
    """Generate OMPRA plus a 20-character suffix beginning with a digit."""

    suffix = secrets.choice("0123456789") + "".join(
        secrets.choice(OPENMPRA_ID_ALPHABET)
        for _ in range(OPENMPRA_SUFFIX_LENGTH - 1)
    )
    return OPENMPRA_ID_PREFIX + suffix


def unique_nonempty(values: list[str]) -> list[str]:
    """Deduplicate non-empty strings while preserving their first-seen order."""

    result: list[str] = []
    seen: set[str] = set()
    for value in values:
        cleaned = str(value).strip()
        if cleaned and cleaned not in seen:
            result.append(cleaned)
            seen.add(cleaned)
    return result


def author_names(raw: dict[str, Any]) -> list[str]:
    """Extract author display names from an OpenAlex record."""

    direct_authors = raw.get("authors")
    if isinstance(direct_authors, list):
        direct_names = [str(value) for value in direct_authors if value]
        if direct_names:
            return unique_nonempty(direct_names)

    names: list[str] = []
    for authorship in raw.get("authorships") or []:
        if not isinstance(authorship, dict):
            continue
        author = authorship.get("author") or {}
        if isinstance(author, dict) and author.get("display_name"):
            names.append(str(author["display_name"]))
    return unique_nonempty(names)


def normalized_doi(value: Any) -> str:
    """Normalize DOI URLs and DOI-prefixed strings for identity matching."""

    if not value:
        return ""
    doi = str(value).strip().casefold()
    doi = re.sub(r"^https?://(?:dx\.)?doi\.org/", "", doi)
    doi = re.sub(r"^doi:\s*", "", doi)
    return doi.rstrip(" .,;)")


def normalized_title(value: Any) -> str:
    """Normalize punctuation, accents, and case for title matching."""

    if not value:
        return ""
    text = unicodedata.normalize("NFKD", str(value)).casefold()
    text = "".join(
        character for character in text if not unicodedata.combining(character)
    )
    return re.sub(r"[^a-z0-9]+", "", text)


def author_surnames(authors: list[Any]) -> set[str]:
    """Return normalized surnames used to protect title-based deduplication."""

    surnames: set[str] = set()
    for author in authors:
        if isinstance(author, dict):
            author = author.get("name", "")
        if not isinstance(author, str):
            continue
        text = unicodedata.normalize("NFKD", author).casefold()
        text = "".join(
            character for character in text if not unicodedata.combining(character)
        )
        parts = re.findall(r"[a-z0-9]+", text)
        if parts:
            surnames.add(parts[-1])
    return surnames


def same_publication(first: dict[str, Any], second: dict[str, Any]) -> bool:
    """Identify duplicate publication versions conservatively."""

    first_dois = {normalized_doi(first.get("doi"))}
    first_dois.update(normalized_doi(value) for value in first.get("dois") or [])
    second_dois = {normalized_doi(second.get("doi"))}
    second_dois.update(
        normalized_doi(value) for value in second.get("dois") or []
    )
    first_dois.discard("")
    second_dois.discard("")
    if first_dois & second_dois:
        return True

    first_title = normalized_title(first.get("title"))
    second_title = normalized_title(second.get("title"))
    if not first_title or first_title != second_title:
        return False

    first_authors = author_surnames(first.get("authors") or [])
    second_authors = author_surnames(second.get("authors") or [])
    if not first_authors or not second_authors:
        return False

    shared_authors = len(first_authors & second_authors)
    smaller_author_set = min(len(first_authors), len(second_authors))
    return shared_authors >= max(1, (smaller_author_set + 1) // 2)


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def valid_iso_date(value: Any) -> bool:
    if not isinstance(value, str) or not ISO_DATE_RE.fullmatch(value):
        return False
    try:
        datetime.strptime(value, "%Y-%m-%d")
    except ValueError:
        return False
    return True


def valid_iso_timestamp(value: Any) -> bool:
    if not isinstance(value, str) or not value.strip():
        return False
    try:
        parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except ValueError:
        return False
    return parsed.tzinfo is not None


def directory_size_bytes(path: Path) -> int:
    """Return the size of regular files below *path* without following links."""

    if not path.is_dir() or path.is_symlink():
        return 0
    total = 0
    for root, directories, filenames in os.walk(path, followlinks=False):
        root_path = Path(root)
        directories[:] = [
            name for name in directories if not (root_path / name).is_symlink()
        ]
        for filename in filenames:
            file_path = root_path / filename
            if file_path.is_symlink() or not file_path.is_file():
                continue
            try:
                total += file_path.stat().st_size
            except OSError:
                continue
    return total


def format_bytes(value: int) -> str:
    """Format a byte count for actionable validation errors."""

    units = ("B", "KiB", "MiB", "GiB", "TiB")
    amount = float(value)
    for unit in units:
        if amount < 1024 or unit == units[-1]:
            return f"{amount:.1f} {unit}"
        amount /= 1024
    return f"{value} B"


def tail(text: str, limit: int = 4000) -> str:
    text = (text or "").strip()
    if len(text) <= limit:
        return text
    return text[-limit:]


def strip_ansi(text: Any) -> str:
    """Remove terminal control sequences before persisting diagnostics."""

    return ANSI_ESCAPE_RE.sub("", process_text(text))


def process_text(value: Any) -> str:
    """Decode subprocess output consistently, including timeout partial output."""

    if isinstance(value, bytes):
        return value.decode("utf-8", errors="replace")
    return value if isinstance(value, str) else ""


def account_usage_limit_detected(*outputs: Any) -> bool:
    """Return whether Codex reported account usage exhaustion."""

    combined = _codex_diagnostic_text(*outputs)
    return any(pattern.search(combined) for pattern in ACCOUNT_USAGE_LIMIT_PATTERNS)


def rate_limit_detected(*outputs: Any) -> bool:
    """Return whether Codex reported a transient request-rate limit."""

    combined = _codex_diagnostic_text(*outputs)
    return any(
        CODEX_RATE_CONTEXT_RE.search(line)
        and any(pattern.search(line) for pattern in RATE_LIMIT_PATTERNS)
        for line in combined.splitlines()
    )


def _codex_diagnostic_text(*outputs: Any) -> str:
    """Keep Codex diagnostics while excluding HTTP errors from agent tools."""

    lines: list[str] = []
    for output in outputs:
        if not output:
            continue
        for line in strip_ansi(output).splitlines():
            # Agents commonly use curl/wget to retrieve source material. A
            # source returning HTTP 429 is a per-work retrieval failure, not a
            # Codex account or API rate limit for the whole queue.
            if NON_CODEX_HTTP_ERROR_RE.match(line):
                continue
            lines.append(line)
    return "\n".join(lines)


def usage_limit_detected(*outputs: Any) -> bool:
    """Backward-compatible alias for account usage exhaustion detection."""

    return account_usage_limit_detected(*outputs)


def codex_pause_reason(*outputs: Any) -> str | None:
    """Classify Codex diagnostics without inspecting the model's answer text."""

    if account_usage_limit_detected(*outputs):
        return "account_usage"
    if rate_limit_detected(*outputs):
        return "rate_limit"
    return None


def usage_resume_at_utc(*outputs: Any) -> str | None:
    """Parse Codex's optional human-readable retry time into UTC ISO format."""

    combined = "\n".join(strip_ansi(output) for output in outputs if output)
    match = USAGE_RETRY_AT_RE.search(combined)
    if not match:
        return None

    value = re.sub(r"(\d{1,2})(?:st|nd|rd|th)", r"\1", match.group(1), flags=re.IGNORECASE)
    parsed = None
    for pattern in ("%b %d, %Y %I:%M %p", "%B %d, %Y %I:%M %p"):
        try:
            parsed = datetime.strptime(value, pattern)
            break
        except ValueError:
            continue
    if parsed is None:
        return None

    local_zone = datetime.now().astimezone().tzinfo or timezone.utc
    return parsed.replace(tzinfo=local_zone).astimezone(timezone.utc).isoformat()


def subprocess_diagnostic(
    stderr: Any,
    stdout: Any,
    response: Any = "",
    returncode: int | None = None,
    limit: int = 1200,
) -> str:
    """Choose a short useful failure diagnostic without persisting prompts."""

    clean_stderr = strip_ansi(stderr)
    clean_stdout = strip_ansi(stdout)
    clean_response = strip_ansi(response)
    diagnostic_markers = (
        "error",
        "failed",
        "exception",
        "traceback",
        "timed out",
        "timeout",
        "killed",
        "denied",
        "permission",
        "429",
        "rate limit",
        "usage limit",
        "quota",
    )

    def useful_lines(value: str) -> list[str]:
        lines = []
        for line in value.splitlines():
            line = line.strip()
            if not line:
                continue
            lowered = line.casefold()
            if any(marker in lowered for marker in diagnostic_markers):
                lines.append(line)
        return lines

    lines = useful_lines(clean_stderr) or useful_lines(clean_stdout)
    if not lines:
        lines = useful_lines(clean_response)
    if lines:
        return tail("\n".join(lines[-12:]), limit)
    if returncode is not None:
        return f"Codex exited with return code {returncode} without a diagnostic."
    return "Codex ended without a diagnostic."


def extract_label(response: str) -> str | None:
    """Extract one of the labels requested by PROMPT.md."""

    for line in response.splitlines():
        match = LABEL_LINE_RE.match(line)
        if match:
            candidate = match.group(1)
            return next(
                label for label in LABELS if label.casefold() == candidate.casefold()
            )

    match = LABEL_FIELD_RE.search(response)
    if match:
        candidate = match.group(1)
        return next(
            label for label in LABELS if label.casefold() == candidate.casefold()
        )
    return None
