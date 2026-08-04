"""Fetch 4Sale listing pages.

Uses only the standard library so the tool runs anywhere Python does, with no
install step. Requests are paced and retried politely; this walks public search
pages the same way a browser would.
"""

from __future__ import annotations

import gzip
import time
import urllib.error
import urllib.request
import zlib
from pathlib import Path
from typing import Iterator

BASE_URL = "https://www.q84sale.com"

# Search paths that list used Mercedes adverts. Several are tried because 4Sale
# has changed its URL scheme over time and not every path is live in every
# region; whichever returns listings is used.
SEARCH_PATHS = (
    "/en/automotive/used-cars/mercedes/{page}",
    "/ar/automotive/used-cars/mercedes/{page}",
    "/en/cars/mercedes/{page}",
)

_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/125.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "ar,en-US;q=0.9,en;q=0.8",
    "Accept-Encoding": "gzip, deflate",
}


class FetchError(RuntimeError):
    """Raised when a page cannot be retrieved after retries."""


def _decode(raw: bytes, encoding: str | None) -> str:
    if encoding == "gzip":
        raw = gzip.decompress(raw)
    elif encoding == "deflate":
        raw = zlib.decompress(raw, -zlib.MAX_WBITS)
    return raw.decode("utf-8", errors="replace")


def fetch_page(url: str, *, timeout: float = 30.0, retries: int = 3) -> str:
    """GET `url`, retrying transient failures with exponential backoff."""
    last_error: Exception | None = None
    for attempt in range(retries):
        try:
            request = urllib.request.Request(url, headers=_HEADERS)
            with urllib.request.urlopen(request, timeout=timeout) as response:
                return _decode(response.read(), response.headers.get("Content-Encoding"))
        except urllib.error.HTTPError as exc:
            # 4xx other than rate-limiting will not fix themselves.
            if exc.code not in (408, 429, 500, 502, 503, 504):
                raise FetchError(f"{url} returned HTTP {exc.code}") from exc
            last_error = exc
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            last_error = exc

        if attempt < retries - 1:
            time.sleep(2 ** attempt)

    raise FetchError(f"could not fetch {url}: {last_error}")


def iter_search_pages(
    *,
    pages: int = 5,
    delay: float = 1.5,
    base_url: str = BASE_URL,
    verbose: bool = True,
) -> Iterator[tuple[str, str]]:
    """Yield (url, html) for each search results page that loads.

    The first path template that returns a usable page wins; the rest are only
    tried if it fails outright, so a scheme change does not stop the run.
    """
    working_path: str | None = None

    for page in range(1, pages + 1):
        candidates = [working_path] if working_path else list(SEARCH_PATHS)
        for path in candidates:
            assert path is not None
            url = base_url.rstrip("/") + path.format(page=page)
            try:
                html = fetch_page(url)
            except FetchError as exc:
                if verbose:
                    print(f"  ! {exc}")
                continue

            working_path = path
            if verbose:
                print(f"  - fetched page {page}")
            yield url, html
            break
        else:
            if verbose:
                print(f"  ! no search path worked for page {page}; stopping")
            return

        if delay and page < pages:
            time.sleep(delay)


def iter_local_pages(directory: str | Path) -> Iterator[tuple[str, str]]:
    """Yield (path, html) for saved pages, for offline runs.

    Lets the tool work from pages saved out of a browser ("Save page as") when
    direct fetching is blocked by a network policy or bot protection.
    """
    folder = Path(directory)
    if not folder.is_dir():
        raise FetchError(f"{folder} is not a directory")

    files = sorted(
        p for p in folder.rglob("*") if p.suffix.lower() in {".html", ".htm", ".json", ".txt"}
    )
    if not files:
        raise FetchError(f"no .html/.json files found under {folder}")

    for path in files:
        yield str(path), path.read_text(encoding="utf-8", errors="replace")
