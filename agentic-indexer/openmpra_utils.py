"""Small helpers shared by the selector and classifier."""

from __future__ import annotations

from datetime import datetime, timezone
import os
import re
import shlex
from typing import Any
import unicodedata


def normalize_work_id(value: Any) -> str:
    """Return the bare OpenAlex work ID from an ID or OpenAlex URL."""

    if not value:
        return ""
    return str(value).strip().rstrip("/").rsplit("/", 1)[-1]


def unique_nonempty(values: list[Any]) -> list[str]:
    """Deduplicate non-empty values while preserving their first-seen order."""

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
        names = unique_nonempty(direct_authors)
        if names:
            return names

    names = []
    for authorship in raw.get("authorships") or []:
        if not isinstance(authorship, dict):
            continue
        author = authorship.get("author") or {}
        if isinstance(author, dict) and author.get("display_name"):
            names.append(author["display_name"])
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


def abstract_from_inverted_index(value: Any) -> str:
    """Reconstruct an OpenAlex abstract from its positional word index."""

    if not isinstance(value, dict):
        return ""
    words: dict[int, str] = {}
    for word, positions in value.items():
        if not isinstance(positions, list):
            continue
        for position in positions:
            try:
                words[int(position)] = str(word)
            except (TypeError, ValueError):
                continue
    return " ".join(words[position] for position in sorted(words))


def utc_now() -> str:
    """Return a timezone-aware ISO-8601 timestamp."""

    return datetime.now(timezone.utc).isoformat()


def load_env_file(path: Any) -> None:
    """Load simple KEY=value entries without overriding real environment vars."""

    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except FileNotFoundError:
        return
    except OSError as exc:
        raise RuntimeError(f"Could not read environment file {path}: {exc}") from exc

    for line_number, raw_line in enumerate(lines, start=1):
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[7:].lstrip()
        if "=" not in line:
            raise ValueError(f"Invalid .env entry on line {line_number} of {path}")
        key, raw_value = line.split("=", 1)
        key = key.strip()
        if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", key):
            raise ValueError(
                f"Invalid .env variable name {key!r} on line {line_number}"
            )
        if key in os.environ:
            continue
        raw_value = raw_value.strip()
        if raw_value and raw_value[0] in {'"', "'"}:
            try:
                parsed = shlex.split(raw_value, comments=True, posix=True)
            except ValueError as exc:
                raise ValueError(
                    f"Invalid quoted .env value on line {line_number} of {path}"
                ) from exc
            value = parsed[0] if parsed else ""
        else:
            value = raw_value.split(" #", 1)[0].rstrip()
        os.environ[key] = value
