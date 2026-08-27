"""OpenAlex enumeration and publication deduplication for the selector."""

from __future__ import annotations

import json
import re
import sys
import time
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from openmpra_config import OPENALEX_WORKS_URL, PAGE_SIZE, WITHDRAWN_TITLE_RE
from openmpra_utils import (
    author_names,
    normalized_doi,
    normalized_title,
    normalize_work_id,
    same_publication,
)


PARATEXT_TITLE_RE = re.compile(
    r"^\s*(?:additional|supplementary|supplemental|supporting)\s+"
    r"(?:file|table|data|dataset|information)\b"
    r"|^\s*faculty\s+opinions?\s+recommendation\b",
    flags=re.IGNORECASE,
)


def is_non_study_paratext(raw: dict[str, Any]) -> bool:
    """Exclude OpenAlex supplementary/editorial records, including old caches."""

    if raw.get("is_retracted") is True or raw.get("type") == "retraction":
        return True
    if raw.get("is_paratext") is True:
        return True
    title = raw.get("title") or raw.get("display_name") or ""
    title_text = str(title)
    return bool(
        WITHDRAWN_TITLE_RE.match(title_text)
        or PARATEXT_TITLE_RE.match(title_text)
    )


def is_withdrawn_or_retracted(raw: dict[str, Any]) -> bool:
    """Backward-compatible name for the selector's non-study filter."""

    return is_non_study_paratext(raw)


def merge_work(
    index: dict[str, dict[str, Any]],
    raw: dict[str, Any],
    matched_by: str,
) -> None:
    """Insert or merge one work, using its OpenAlex ID as the unique key."""

    if is_non_study_paratext(raw):
        return

    work_id = normalize_work_id(raw.get("openalex_id") or raw.get("id"))
    if not work_id:
        return

    title = raw.get("title") or raw.get("display_name") or "Untitled"
    authors = author_names(raw)
    row = index.setdefault(
        work_id,
        {
            "openalex_id": work_id,
            "title": title,
            "authors": authors,
            "publication_year": raw.get("publication_year"),
            "publication_date": raw.get("publication_date", ""),
            "type": raw.get("type", ""),
            "doi": raw.get("doi", ""),
            "cited_by_count": raw.get("cited_by_count"),
            "is_retracted": raw.get("is_retracted", False),
            "is_paratext": raw.get("is_paratext", False),
            "matched_by": [],
        },
    )
    if not row.get("title") or row.get("title") == "Untitled":
        row["title"] = title
    if not row.get("authors") and authors:
        row["authors"] = authors
    for field in (
        "publication_year",
        "publication_date",
        "type",
        "doi",
        "cited_by_count",
        "is_retracted",
        "is_paratext",
    ):
        if row.get(field) in (None, "") and raw.get(field) not in (None, ""):
            row[field] = raw[field]
    if matched_by:
        row["matched_by"] = sorted(set(row.get("matched_by", [])) | {matched_by})


def add_exception(
    index: dict[str, dict[str, Any]],
    exception_id: str,
    title: str,
    authors: list[str],
    doi: str,
    year: int,
) -> None:
    """Add the explicit selector exception supplied by the executable."""

    merge_work(
        index,
        {
            "openalex_id": exception_id,
            "title": title,
            "authors": authors,
            "doi": doi,
            "publication_year": year,
            "type": "article",
        },
        "EXCEPTION:DS0135",
    )


def canonical_publication_rank(
    work: dict[str, Any],
) -> tuple[int, int, int, int, str, int]:
    """Prefer a published article over a preprint when merging versions."""

    work_type = str(work.get("type") or "").casefold()
    doi = normalized_doi(work.get("doi"))
    return (
        1 if work_type == "article" else 0,
        1 if work_type not in {"preprint", "retraction"} else 0,
        1 if doi and not doi.startswith("10.1101/") else 0,
        int(work.get("cited_by_count") or 0),
        str(work.get("publication_date") or ""),
        len(work.get("authors") or []),
    )


def deduplicate_publications(works: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Collapse DOI duplicates and matching preprint/journal versions."""

    works = [work for work in works if not is_non_study_paratext(work)]
    if not works:
        return []

    parents = list(range(len(works)))

    def find(index: int) -> int:
        while parents[index] != index:
            parents[index] = parents[parents[index]]
            index = parents[index]
        return index

    def union(first: int, second: int) -> None:
        first_root, second_root = find(first), find(second)
        if first_root != second_root:
            parents[second_root] = first_root

    buckets: dict[tuple[str, str], list[int]] = {}
    for index, work in enumerate(works):
        keys: list[tuple[str, str]] = []
        doi = normalized_doi(work.get("doi"))
        title = normalized_title(work.get("title"))
        if doi:
            keys.append(("doi", doi))
        if title:
            keys.append(("title", title))

        for key in keys:
            for previous_index in buckets.get(key, []):
                if same_publication(work, works[previous_index]):
                    union(index, previous_index)
            buckets.setdefault(key, []).append(index)

    groups: dict[int, list[int]] = {}
    for index in range(len(works)):
        groups.setdefault(find(index), []).append(index)

    deduplicated: list[dict[str, Any]] = []
    for indices in groups.values():
        canonical = dict(
            max((works[index] for index in indices), key=canonical_publication_rank)
        )
        all_ids = sorted({works[index]["openalex_id"] for index in indices})
        all_matched_by = sorted(
            {
                anchor
                for index in indices
                for anchor in works[index].get("matched_by", [])
            }
        )
        canonical["matched_by"] = all_matched_by
        if len(all_ids) > 1:
            canonical["merged_openalex_ids"] = all_ids
        deduplicated.append(canonical)

    return sorted(
        deduplicated,
        key=lambda row: (row.get("title", "").casefold(), row["openalex_id"]),
    )


def openalex_page(anchor: str, cursor: str) -> dict[str, Any]:
    params = {
        "filter": f"cites:{anchor}",
        "per-page": PAGE_SIZE,
        "cursor": cursor,
        "select": (
            "id,display_name,authorships,publication_year,publication_date,"
            "type,doi,cited_by_count,is_retracted,is_paratext"
        ),
    }
    request = Request(
        f"{OPENALEX_WORKS_URL}?{urlencode(params)}",
        headers={"User-Agent": "OpenMPRA/find_mpra.py"},
    )
    for attempt in range(5):
        try:
            with urlopen(request, timeout=90) as response:
                return json.load(response)
        except HTTPError as exc:
            retryable = exc.code in {429, 500, 502, 503, 504}
            if not retryable or attempt == 4:
                raise
            retry_after = exc.headers.get("Retry-After")
            try:
                delay = max(1.0, min(300.0, float(retry_after)))
            except (TypeError, ValueError):
                delay = min(300.0, 2.0 ** (attempt + 1))
            print(
                f"OpenAlex returned HTTP {exc.code}; retrying in {delay:.0f}s.",
                file=sys.stderr,
            )
            time.sleep(delay)
        except (TimeoutError, URLError):
            if attempt == 4:
                raise
            delay = min(300.0, 2.0 ** (attempt + 1))
            print(
                f"OpenAlex request failed; retrying in {delay:.0f}s.",
                file=sys.stderr,
            )
            time.sleep(delay)
    raise RuntimeError("OpenAlex request retry loop exited unexpectedly")


def selected_works(
    core_ids: list[str],
    exception_id: str,
    exception_title: str,
    exception_authors: list[str],
    exception_doi: str,
    exception_year: int,
    include_exception: bool,
) -> list[dict[str, Any]]:
    """Enumerate OpenAlex results and deduplicate across selector anchors."""

    index: dict[str, dict[str, Any]] = {}
    for anchor in core_ids:
        cursor = "*"
        while cursor:
            page = openalex_page(anchor, cursor)
            results = page.get("results", [])
            for raw in results:
                merge_work(index, raw, anchor)
            if not results:
                break
            cursor = (page.get("meta") or {}).get("next_cursor") or ""
            if cursor:
                time.sleep(0.05)
    if include_exception:
        add_exception(
            index,
            exception_id,
            exception_title,
            exception_authors,
            exception_doi,
            exception_year,
        )
    return deduplicate_publications(list(index.values()))


def print_works(works: list[dict[str, Any]], output_format: str) -> None:
    """Print the deduplicated selected works to stdout."""

    if output_format == "json":
        json.dump(works, sys.stdout, ensure_ascii=False, indent=2)
        sys.stdout.write("\n")
        return

    for row in works:
        year = row.get("publication_year") or ""
        matched_by = ",".join(row.get("matched_by", []))
        print(f"{row['openalex_id']}\t{year}\t{row.get('title', '')} [{matched_by}]")
