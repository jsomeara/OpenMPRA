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

    first_doi = normalized_doi(first.get("doi"))
    second_doi = normalized_doi(second.get("doi"))
    if first_doi and second_doi and first_doi == second_doi:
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


def process_text(value: Any) -> str:
    """Decode subprocess output consistently, including timeout partial output."""

    if isinstance(value, bytes):
        return value.decode("utf-8", errors="replace")
    return value if isinstance(value, str) else ""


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
