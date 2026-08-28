"""Retrieve accessible paper text for classification."""

from __future__ import annotations

from dataclasses import dataclass
from io import BytesIO
from html.parser import HTMLParser
import hashlib
import json
from pathlib import Path
import re
import tempfile
import time
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import urlparse
from urllib.request import Request, urlopen

from openmpra_utils import normalized_doi, normalize_work_id


MIN_USABLE_TEXT_CHARS = 800
MIN_USABLE_TEXT_WORDS = 100


@dataclass(frozen=True)
class FullTextResult:
    """The best text found for one candidate and the attempts made to find it."""

    text: str
    source_url: str
    source_kind: str
    cached: bool
    attempts: list[dict[str, Any]]
    cache_path: str = ""


class _HTMLTextExtractor(HTMLParser):
    """Extract readable text from HTML, XML, or XHTML without extra dependencies."""

    _SKIP_TAGS = {"script", "style", "noscript", "svg", "template", "head"}
    _BLOCK_TAGS = {
        "address",
        "article",
        "aside",
        "blockquote",
        "br",
        "dd",
        "div",
        "dl",
        "dt",
        "figcaption",
        "figure",
        "footer",
        "h1",
        "h2",
        "h3",
        "h4",
        "h5",
        "h6",
        "header",
        "li",
        "main",
        "nav",
        "ol",
        "p",
        "pre",
        "section",
        "table",
        "td",
        "th",
        "tr",
        "ul",
    }

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self._skip_depth = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        tag = tag.casefold()
        if tag in self._SKIP_TAGS:
            self._skip_depth += 1
            return
        if not self._skip_depth and tag in self._BLOCK_TAGS:
            self.parts.append("\n")

    def handle_startendtag(
        self, tag: str, attrs: list[tuple[str, str | None]]
    ) -> None:
        if not self._skip_depth and tag.casefold() in self._BLOCK_TAGS:
            self.parts.append("\n")

    def handle_endtag(self, tag: str) -> None:
        tag = tag.casefold()
        if tag in self._SKIP_TAGS and self._skip_depth:
            self._skip_depth -= 1
        elif not self._skip_depth and tag in self._BLOCK_TAGS:
            self.parts.append("\n")

    def handle_data(self, data: str) -> None:
        if not self._skip_depth:
            self.parts.append(data)


def clean_text(text: str) -> str:
    """Normalize extracted text while retaining paragraph and section breaks."""

    text = text.replace("\x00", " ")
    text = re.sub(r"[ \t\f\v]+", " ", text)
    text = re.sub(r" *\n *", "\n", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def extract_html_text(payload: bytes, charset: str | None = None) -> str:
    """Extract text from an HTML/XML response."""

    encoding = charset or "utf-8"
    decoded = payload.decode(encoding, errors="replace")
    parser = _HTMLTextExtractor()
    parser.feed(decoded)
    parser.close()
    return clean_text("".join(parser.parts))


def extract_pdf_text(payload: bytes) -> str:
    """Extract text from a PDF using pypdf."""

    from pypdf import PdfReader

    reader = PdfReader(BytesIO(payload), strict=False)
    pages: list[str] = []
    for page in reader.pages:
        try:
            pages.append(page.extract_text() or "")
        except Exception:
            pages.append("")
    return clean_text("\n\n".join(pages))


def _is_usable(text: str) -> bool:
    return len(text) >= MIN_USABLE_TEXT_CHARS and len(text.split()) >= MIN_USABLE_TEXT_WORDS


def _location_urls(work: dict[str, Any]) -> list[str]:
    """Return likely full-text URLs in best-first order."""

    locations: list[dict[str, Any]] = []
    for value in (
        work.get("best_oa_location"),
        work.get("primary_location"),
        *(work.get("locations") or []),
    ):
        if isinstance(value, dict):
            locations.append(value)

    urls: list[str] = []
    for key in ("pdf_url", "landing_page_url"):
        for location in locations:
            value = str(location.get(key) or "").strip()
            if value:
                urls.append(value)

    doi = normalized_doi(work.get("doi"))
    if doi:
        urls.append(f"https://doi.org/{doi}")

    ids = work.get("ids") or {}
    if isinstance(ids, dict):
        pmcid = str(ids.get("pmcid") or "").strip()
        if pmcid:
            pmcid = pmcid.rsplit("/", 1)[-1]
            if not pmcid.upper().startswith("PMC"):
                pmcid = f"PMC{pmcid}"
            urls.append(f"https://pmc.ncbi.nlm.nih.gov/articles/{pmcid}/")

        pmid = str(ids.get("pmid") or "").strip()
        if pmid:
            pmid = pmid.rsplit("/", 1)[-1]
            urls.append(f"https://pubmed.ncbi.nlm.nih.gov/{pmid}/")

    unique: list[str] = []
    seen: set[str] = set()
    for value in urls:
        parsed = urlparse(value)
        normalized = value.strip()
        if parsed.scheme not in {"http", "https"} or not parsed.netloc:
            continue
        if normalized not in seen:
            unique.append(normalized)
            seen.add(normalized)
    return unique


def _read_limited(response: Any, max_bytes: int) -> bytes:
    content_length = response.headers.get("Content-Length")
    if content_length:
        try:
            if int(content_length) > max_bytes:
                raise ValueError(
                    f"response is larger than the {max_bytes} byte download limit"
                )
        except ValueError as exc:
            if "download limit" in str(exc):
                raise

    chunks: list[bytes] = []
    total = 0
    while True:
        chunk = response.read(64 * 1024)
        if not chunk:
            break
        total += len(chunk)
        if total > max_bytes:
            raise ValueError(
                f"response exceeded the {max_bytes} byte download limit"
            )
        chunks.append(chunk)
    return b"".join(chunks)


def _fetch_url(url: str, timeout_seconds: int, max_download_bytes: int) -> tuple[str, str, str]:
    """Fetch and parse one URL, returning text, kind, and final URL."""

    request = Request(
        url,
        headers={
            "Accept": (
                "application/pdf, application/xhtml+xml, text/html, "
                "application/xml, text/plain;q=0.8, */*;q=0.1"
            ),
            "User-Agent": "OpenMPRA/full-text-retriever",
        },
    )
    with urlopen(request, timeout=timeout_seconds) as response:
        payload = _read_limited(response, max_download_bytes)
        content_type = response.headers.get_content_type().casefold()
        charset = response.headers.get_content_charset()
        final_url = response.geturl()

    is_pdf = payload.startswith(b"%PDF") or content_type == "application/pdf"
    if is_pdf:
        return extract_pdf_text(payload), "pdf", final_url

    decoded_prefix = payload[:2048].lstrip().lower()
    is_markup = (
        "html" in content_type
        or "xml" in content_type
        or decoded_prefix.startswith((b"<!doctype html", b"<html", b"<?xml"))
    )
    if is_markup:
        return extract_html_text(payload, charset), "html", final_url

    encoding = charset or "utf-8"
    return clean_text(payload.decode(encoding, errors="replace")), "text", final_url


def _cache_stem(work: dict[str, Any]) -> str:
    work_id = normalize_work_id(work.get("openalex_id"))
    if not work_id:
        work_id = hashlib.sha256(
            str(work.get("title") or "untitled").encode("utf-8")
        ).hexdigest()
    return work_id


def _cache_paths(work: dict[str, Any], cache_dir: Path) -> tuple[Path, Path]:
    stem = _cache_stem(work)
    return cache_dir / f"{stem}.txt", cache_dir / f"{stem}.json"


def _abstract_cache_paths(work: dict[str, Any], cache_dir: Path) -> tuple[Path, Path]:
    stem = _cache_stem(work)
    return (
        cache_dir / f"{stem}.abstract.txt",
        cache_dir / f"{stem}.abstract.json",
    )


def _atomic_write_text(path: Path, text: str) -> None:
    """Write a cache file atomically so interruption cannot leave a partial file."""

    path.parent.mkdir(parents=True, exist_ok=True)
    temporary_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=path.parent,
            prefix=f".{path.name}.",
            suffix=".tmp",
            delete=False,
        ) as handle:
            temporary_path = Path(handle.name)
            handle.write(text)
        temporary_path.replace(path)
        temporary_path = None
    finally:
        if temporary_path is not None:
            try:
                temporary_path.unlink()
            except FileNotFoundError:
                pass


def _cached_result(
    text_path: Path, metadata_path: Path
) -> FullTextResult | None:
    try:
        text = clean_text(text_path.read_text(encoding="utf-8"))
    except (FileNotFoundError, OSError, UnicodeError):
        return None
    if not _is_usable(text):
        return None

    source_url = ""
    source_kind = "cached"
    try:
        metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
        source_url = str(metadata.get("source_url") or "")
        source_kind = str(metadata.get("source_kind") or "cached")
    except (FileNotFoundError, OSError, ValueError, TypeError):
        pass
    return FullTextResult(
        text=text,
        source_url=source_url,
        source_kind=source_kind,
        cached=True,
        attempts=[],
        cache_path=str(text_path),
    )


def _cached_abstract_result(
    text_path: Path, metadata_path: Path
) -> FullTextResult | None:
    """Read a previously saved abstract, which has no full-text length threshold."""

    try:
        text = clean_text(text_path.read_text(encoding="utf-8"))
    except (FileNotFoundError, OSError, UnicodeError):
        return None
    if not text:
        return None

    source_url = ""
    try:
        metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
        source_url = str(metadata.get("source_url") or "")
    except (FileNotFoundError, OSError, ValueError, TypeError):
        pass
    return FullTextResult(
        text=text,
        source_url=source_url,
        source_kind="abstract",
        cached=True,
        attempts=[],
        cache_path=str(text_path),
    )


def _save_abstract(
    work: dict[str, Any],
    abstract_text: str,
    cache_dir: Path,
    attempts: list[dict[str, Any]],
) -> FullTextResult:
    text_path, metadata_path = _abstract_cache_paths(work, cache_dir)
    abstract = clean_text(abstract_text)
    cached = _cached_abstract_result(text_path, metadata_path)
    if cached is not None:
        return FullTextResult(
            text=cached.text,
            source_url=cached.source_url,
            source_kind="abstract",
            cached=True,
            attempts=attempts,
            cache_path=cached.cache_path,
        )

    _atomic_write_text(text_path, abstract)
    _atomic_write_text(
        metadata_path,
        json.dumps(
            {"source_url": "", "source_kind": "abstract"},
            ensure_ascii=False,
        )
        + "\n",
    )
    return FullTextResult(
        text=abstract,
        source_url="",
        source_kind="abstract",
        cached=False,
        attempts=attempts,
        cache_path=str(text_path),
    )


def save_abstract(
    work: dict[str, Any],
    abstract_text: str,
    cache_dir: Path | None,
) -> FullTextResult:
    """Persist the abstract before inference and return the cached evidence."""

    abstract = clean_text(abstract_text)
    if cache_dir is not None:
        text_path, metadata_path = _abstract_cache_paths(work, cache_dir)
        cached = _cached_abstract_result(text_path, metadata_path)
        if cached is not None:
            return cached
        if abstract:
            return _save_abstract(work, abstract, cache_dir, [])
    if abstract:
        return FullTextResult(
            text=abstract,
            source_url="",
            source_kind="abstract",
            cached=False,
            attempts=[],
        )
    return FullTextResult(
        text="",
        source_url="",
        source_kind="abstract_unavailable",
        cached=False,
        attempts=[],
    )


def retrieve_full_text(
    work: dict[str, Any],
    cache_dir: Path | None,
    timeout_seconds: int,
    max_download_bytes: int,
    abstract_text: str = "",
) -> FullTextResult:
    """Try full-text locations, then persist and return the abstract as fallback."""

    if cache_dir is not None:
        text_path, metadata_path = _cache_paths(work, cache_dir)
        cached = _cached_result(text_path, metadata_path)
        if cached is not None:
            return cached
    else:
        text_path = metadata_path = None

    attempts: list[dict[str, Any]] = []
    urls = _location_urls(work)
    for url in urls:
        started = time.monotonic()
        try:
            text, source_kind, final_url = _fetch_url(
                url, timeout_seconds, max_download_bytes
            )
            if not _is_usable(text):
                raise ValueError("response did not contain enough readable paper text")
            attempts.append(
                {
                    "url": url,
                    "status": "success",
                    "source_kind": source_kind,
                    "elapsed_seconds": round(time.monotonic() - started, 3),
                }
            )
            if text_path is not None and metadata_path is not None:
                _atomic_write_text(text_path, text)
                _atomic_write_text(
                    metadata_path,
                    json.dumps(
                        {"source_url": final_url, "source_kind": source_kind},
                        ensure_ascii=False,
                    )
                    + "\n",
                )
            return FullTextResult(
                text=text,
                source_url=final_url,
                source_kind=source_kind,
                cached=False,
                attempts=attempts,
                cache_path=str(text_path) if text_path is not None else "",
            )
        except (HTTPError, URLError, TimeoutError, ValueError, OSError) as exc:
            attempts.append(
                {
                    "url": url,
                    "status": "failed",
                    "error": f"{type(exc).__name__}: {str(exc)[:240]}",
                    "elapsed_seconds": round(time.monotonic() - started, 3),
                }
            )
        except Exception as exc:
            attempts.append(
                {
                    "url": url,
                    "status": "failed",
                    "error": f"{type(exc).__name__}: {str(exc)[:240]}",
                    "elapsed_seconds": round(time.monotonic() - started, 3),
                }
            )

    abstract = clean_text(abstract_text)
    if not abstract and cache_dir is not None:
        cached_abstract = _cached_abstract_result(
            *_abstract_cache_paths(work, cache_dir)
        )
        if cached_abstract is not None:
            abstract = cached_abstract.text
    if abstract:
        if cache_dir is not None:
            return _save_abstract(work, abstract, cache_dir, attempts)
        return FullTextResult(
            text=abstract,
            source_url="",
            source_kind="abstract",
            cached=False,
            attempts=attempts,
        )

    return FullTextResult(
        text="",
        source_url="",
        source_kind="unavailable",
        cached=False,
        attempts=attempts,
    )
