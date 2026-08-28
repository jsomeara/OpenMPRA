"""OpenAlex enumeration and publication deduplication for the selector."""

from __future__ import annotations

import json
import os
import re
import sys
import time
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from openmpra_config import OPENALEX_PAGE_SIZE, OPENALEX_WORKS_URL, WITHDRAWN_TITLE_RE
from openmpra_utils import (
    abstract_from_inverted_index,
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


def is_withdrawn_or_retracted(raw: dict[str, Any]) -> bool:
    """Exclude records that are not candidate research papers."""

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


def is_non_study_paratext(raw: dict[str, Any]) -> bool:
    """Backward-compatible name for the selector's non-paper filter."""

    return is_withdrawn_or_retracted(raw)


def _location_key(location: dict[str, Any]) -> str:
    """Build a stable identity for one OpenAlex location record."""

    pdf_url = str(location.get("pdf_url") or "").strip()
    landing_url = str(location.get("landing_page_url") or "").strip()
    source = location.get("source") or {}
    source_id = str(source.get("id") or "").strip() if isinstance(source, dict) else ""
    if pdf_url or landing_url or source_id:
        return "|".join((pdf_url, landing_url, source_id))
    return json.dumps(location, sort_keys=True, ensure_ascii=False)


def _location_score(location: dict[str, Any]) -> tuple[int, int, int]:
    """Prefer open-access direct PDFs, then landing pages."""

    return (
        1 if location.get("pdf_url") else 0,
        1 if location.get("is_oa") else 0,
        1 if location.get("landing_page_url") else 0,
    )


def _location_records(raw: dict[str, Any]) -> list[dict[str, Any]]:
    locations: list[dict[str, Any]] = []
    for value in (
        raw.get("best_oa_location"),
        raw.get("primary_location"),
        *(raw.get("locations") or []),
    ):
        if isinstance(value, dict):
            locations.append(value)
    return locations


def _deduplicate_locations(locations: list[dict[str, Any]]) -> list[dict[str, Any]]:
    unique: dict[str, dict[str, Any]] = {}
    for location in locations:
        unique.setdefault(_location_key(location), location)
    return list(unique.values())


def _abstract_from_record(raw: dict[str, Any]) -> str:
    direct = str(raw.get("abstract") or "").strip()
    reconstructed = abstract_from_inverted_index(raw.get("abstract_inverted_index"))
    return reconstructed if len(reconstructed) > len(direct) else direct


def merge_work(
    index: dict[str, dict[str, Any]],
    raw: dict[str, Any],
    matched_by: str,
) -> None:
    """Insert or merge one work, retaining full-text locations across versions."""

    if is_withdrawn_or_retracted(raw):
        return

    work_id = normalize_work_id(raw.get("openalex_id") or raw.get("id"))
    if not work_id:
        return

    title = raw.get("title") or raw.get("display_name") or "Untitled"
    authors = author_names(raw)
    locations = _location_records(raw)
    abstract = _abstract_from_record(raw)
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
            "ids": dict(raw.get("ids") or {}),
            "open_access": dict(raw.get("open_access") or {}),
            "abstract": abstract,
            "locations": _deduplicate_locations(locations),
            "best_oa_location": (
                max(locations, key=_location_score) if locations else None
            ),
            "primary_location": raw.get("primary_location"),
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
    if len(abstract) > len(str(row.get("abstract") or "")):
        row["abstract"] = abstract

    row["locations"] = _deduplicate_locations(
        list(row.get("locations") or []) + locations
    )
    current_best = row.get("best_oa_location")
    candidates = list(row["locations"])
    if candidates and (
        not isinstance(current_best, dict)
        or max(candidates, key=_location_score) is not current_best
    ):
        row["best_oa_location"] = max(candidates, key=_location_score)
    if not isinstance(row.get("primary_location"), dict) and isinstance(
        raw.get("primary_location"), dict
    ):
        row["primary_location"] = raw["primary_location"]
    if isinstance(raw.get("ids"), dict):
        row["ids"] = {**row.get("ids", {}), **raw["ids"]}
    if isinstance(raw.get("open_access"), dict):
        row["open_access"] = {**row.get("open_access", {}), **raw["open_access"]}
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


def _merge_version_fields(
    canonical: dict[str, Any], versions: list[dict[str, Any]]
) -> None:
    """Carry useful abstract and access metadata from every merged version."""

    locations: list[dict[str, Any]] = []
    for version in versions:
        locations.extend(version.get("locations") or [])
        abstract = str(version.get("abstract") or "")
        if len(abstract) > len(str(canonical.get("abstract") or "")):
            canonical["abstract"] = abstract
        if isinstance(version.get("ids"), dict):
            canonical["ids"] = {**canonical.get("ids", {}), **version["ids"]}
        if isinstance(version.get("open_access"), dict):
            canonical["open_access"] = {
                **canonical.get("open_access", {}),
                **version["open_access"],
            }
        if not isinstance(canonical.get("primary_location"), dict) and isinstance(
            version.get("primary_location"), dict
        ):
            canonical["primary_location"] = version["primary_location"]

    canonical["locations"] = _deduplicate_locations(locations)
    if canonical["locations"]:
        canonical["best_oa_location"] = max(
            canonical["locations"], key=_location_score
        )


def deduplicate_publications(works: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Collapse DOI duplicates and matching preprint/journal versions."""

    works = [work for work in works if not is_withdrawn_or_retracted(work)]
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
        versions = [works[index] for index in indices]
        canonical = dict(max(versions, key=canonical_publication_rank))
        _merge_version_fields(canonical, versions)
        all_ids = sorted({work["openalex_id"] for work in versions})
        all_matched_by = sorted(
            {
                anchor
                for work in versions
                for anchor in work.get("matched_by", [])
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


def _request_json(url: str) -> dict[str, Any]:
    """Fetch one OpenAlex page with bounded retries for transient failures."""

    headers = {
        "Accept": "application/json",
        "User-Agent": "OpenMPRA/find_mpra.py",
    }
    api_key = os.environ.get("OPENALEX_API_KEY", "").strip()
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"
    request = Request(url, headers=headers)
    last_error: Exception | None = None
    for attempt in range(5):
        try:
            with urlopen(request, timeout=90) as response:
                return json.load(response)
        except HTTPError as exc:
            last_error = exc
            if exc.code not in {429, 500, 502, 503, 504}:
                raise
            if exc.code == 429:
                detail = ""
                try:
                    payload = json.loads(exc.read(4096).decode("utf-8", "replace"))
                    if isinstance(payload, dict):
                        detail = str(payload.get("message") or "")
                        remaining = payload.get("dailyRemainingUsd")
                        if remaining is None:
                            remaining = payload.get("daily_remaining_usd")
                        rate_limit = payload.get("rate_limit")
                        if remaining is None and isinstance(rate_limit, dict):
                            remaining = rate_limit.get("daily_remaining_usd")
                        if remaining is not None and float(remaining) <= 0:
                            raise RuntimeError(
                                "OpenAlex daily budget is exhausted"
                                + (f": {detail}" if detail else "")
                            ) from exc
                except RuntimeError:
                    raise
                except (OSError, UnicodeError, ValueError, TypeError):
                    pass
            retry_after = exc.headers.get("Retry-After")
            try:
                delay = float(retry_after) if retry_after else 2**attempt
            except ValueError:
                delay = 2**attempt
            time.sleep(min(30.0, max(0.5, delay)))
        except URLError as exc:
            last_error = exc
            time.sleep(min(30.0, 2**attempt))
    raise RuntimeError(f"OpenAlex request failed after retries: {url}") from last_error


def openalex_page(anchor: str, cursor: str) -> dict[str, Any]:
    """Retrieve one cursor page for the citation selector."""

    params = {
        "filter": f"cites:{anchor}",
        "per_page": OPENALEX_PAGE_SIZE,
        "cursor": cursor,
        "select": (
            "id,display_name,authorships,publication_year,publication_date,type,"
            "doi,cited_by_count,is_retracted,is_paratext,ids,open_access,"
            "abstract_inverted_index,locations,best_oa_location,primary_location"
        ),
    }
    mailto = os.environ.get("OPENALEX_MAILTO", "").strip()
    if mailto:
        params["mailto"] = mailto
    return _request_json(f"{OPENALEX_WORKS_URL}?{urlencode(params)}")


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
                if isinstance(raw, dict):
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
    """Print selected works for selector-only runs."""

    if output_format == "json":
        json.dump(works, sys.stdout, ensure_ascii=False, indent=2)
        sys.stdout.write("\n")
        return

    for row in works:
        year = row.get("publication_year") or ""
        matched_by = ",".join(row.get("matched_by", []))
        print(f"{row['openalex_id']}\t{year}\t{row.get('title', '')} [{matched_by}]")
