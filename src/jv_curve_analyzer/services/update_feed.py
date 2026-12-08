"""Read stable GitHub releases and verify portable packages before installation.

Call these blocking functions on a worker thread. No GitHub credentials, local file names,
measurement data or device identifiers are sent.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import tempfile
import time
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from http.client import HTTPException, HTTPMessage, HTTPResponse
from pathlib import Path
from typing import IO, cast
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

from jv_curve_analyzer.version import GITHUB_REPOSITORY, __version__

_API = f"https://api.github.com/repos/{GITHUB_REPOSITORY}/releases/latest"
_RELEASES = f"https://github.com/{GITHUB_REPOSITORY}/releases"
_CDN_HOSTS = frozenset({"release-assets.githubusercontent.com", "objects.githubusercontent.com"})
_MAX_ARCHIVE = 512 * 1024 * 1024
_MAX_METADATA = 2 * 1024 * 1024
_MAX_CHECKSUM = 1024
_VERSION = re.compile(r"(?:0|[1-9][0-9]{0,4})(?:\.(?:0|[1-9][0-9]{0,4})){2}")
_SHA256 = re.compile(r"[a-fA-F0-9]{64}")
CancelRequested = Callable[[], bool]


class UpdateError(RuntimeError):
    """The update was unavailable, untrusted, or could not be written."""


class UpdateCancelled(UpdateError):
    """The caller cancelled a download before it was published."""


@dataclass(frozen=True, slots=True)
class Release:
    version: str
    page_url: str
    asset_url: str
    size: int
    sha256: str
    notes: str = ""


def _check_cancel(cancel_requested: CancelRequested | None) -> None:
    if cancel_requested is not None and cancel_requested():
        raise UpdateCancelled("Update cancelled.")


class _NoRedirect(HTTPRedirectHandler):
    """Handle redirects explicitly so a rejected hop cannot receive a request."""

    def redirect_request(
        self, req: Request, fp: IO[bytes], code: int, msg: str, headers: HTTPMessage, newurl: str
    ) -> None:
        return None


def _chunks(
    url: str, limit: int, cancel_requested: CancelRequested | None = None
) -> Iterator[bytes]:
    """Use TLS verification, bounded reads, a socket timeout and an overall time budget."""
    api = url == _API
    headers = {
        "User-Agent": f"JV-Curve-Analyzer/{__version__}",
        "Accept": "application/vnd.github+json" if api else "application/octet-stream",
    }
    opener = build_opener(_NoRedirect())
    deadline = time.monotonic() + (30 if limit <= _MAX_METADATA else 900)
    received = 0
    try:
        for hop in range(4):
            _check_cancel(cancel_requested)
            if time.monotonic() >= deadline:
                raise UpdateError("The update request timed out.")
            try:
                response = cast(
                    HTTPResponse, opener.open(Request(url, headers=headers), timeout=15)
                )
            except HTTPError as exc:
                with exc:
                    if not api and exc.code in {301, 302, 303, 307, 308} and hop < 3:
                        url = exc.headers.get("Location", "")
                        parts = urlsplit(url)
                        if parts.scheme != "https" or parts.netloc not in _CDN_HOSTS:
                            raise UpdateError("Untrusted release download redirect.") from exc
                        continue
                    raise UpdateError(f"GitHub returned HTTP {exc.code}. Try again later.") from exc
            with response:
                if response.status != 200:
                    raise UpdateError("GitHub returned an unexpected response.")
                while True:
                    _check_cancel(cancel_requested)
                    block = response.read1(min(128 * 1024, limit + 1 - received))
                    if time.monotonic() >= deadline:
                        raise UpdateError("The update request timed out.")
                    if not block:
                        return
                    received += len(block)
                    if received > limit:
                        raise UpdateError("The update response exceeds its size limit.")
                    yield block
    except (OSError, HTTPException, ValueError) as exc:
        raise UpdateError("Cannot reach GitHub. Check your internet connection and retry.") from exc


def _version_key(value: str) -> tuple[int, ...]:
    if not _VERSION.fullmatch(value):
        raise UpdateError("Invalid release version.")
    return tuple(map(int, value.split(".")))


def _filename(version: str) -> str:
    return f"JV-Curve-Analyzer-v{version}-Windows-x64.zip"


def _asset(
    assets: list[object], version: str, filename: str, limit: int
) -> tuple[str, int, object]:
    expected = f"{_RELEASES}/download/v{version}/{filename}"
    matches = [a for a in assets if isinstance(a, dict) and a.get("name") == filename]
    if len(matches) != 1:
        raise UpdateError(f"Missing or ambiguous release asset: {filename}")
    item = matches[0]
    size = item.get("size")
    if (
        item.get("state") != "uploaded"
        or item.get("browser_download_url") != expected
        or type(size) is not int
        or not 0 < size <= limit
    ):
        raise UpdateError("Invalid GitHub release asset metadata.")
    return expected, size, item.get("digest")


def _checksum(assets: list[object], version: str, filename: str, digest: object) -> str:
    # Never downgrade to a sidecar if an API digest was supplied but malformed.
    if digest is not None:
        if (
            isinstance(digest, str)
            and digest.startswith("sha256:")
            and _SHA256.fullmatch(digest[7:])
        ):
            return digest[7:].lower()
        raise UpdateError("GitHub supplied an invalid SHA-256 digest.")
    url, size, _ = _asset(assets, version, filename + ".sha256", _MAX_CHECKSUM)
    data = b"".join(_chunks(url, size))
    if len(data) == size and data.isascii():
        match = re.fullmatch(
            rf"({_SHA256.pattern})(?:[ \t]+\*?{re.escape(filename)})?(?:\r?\n)?",
            data.decode("ascii"),
        )
        if match:
            return match[1].lower()
    raise UpdateError("Invalid release checksum file.")


def check_for_update() -> Release | None:
    """Return the latest stable portable release only if newer than this application."""
    data = b"".join(_chunks(_API, _MAX_METADATA))
    try:
        document = json.loads(data)
    except (ValueError, RecursionError) as exc:
        raise UpdateError("Invalid release information from GitHub.") from exc
    if not isinstance(document, dict):
        raise UpdateError("Invalid GitHub release.")
    if any(type(document.get(flag)) is not bool for flag in ("draft", "prerelease")):
        raise UpdateError("Incomplete GitHub release metadata.")
    if document.get("draft") is not False or document.get("prerelease") is not False:
        return None
    tag = document.get("tag_name")
    if not isinstance(tag, str) or not tag.startswith("v"):
        return None
    version = tag[1:]
    if not _VERSION.fullmatch(version) or _version_key(version) <= _version_key(__version__):
        return None
    assets = document.get("assets")
    page = f"{_RELEASES}/tag/{tag}"
    if not isinstance(assets, list) or document.get("html_url") != page:
        raise UpdateError("Invalid GitHub release location.")
    filename = _filename(version)
    url, size, digest = _asset(assets, version, filename, _MAX_ARCHIVE)
    body = document.get("body")
    notes = body.strip() if isinstance(body, str) else ""
    # Keep untrusted release text out of Qt's rich-text parser and bound the prompt size.
    notes = " ".join(notes.split()).replace("<", "‹").replace(">", "›")
    if len(notes) > 500:
        notes = notes[:497] + "…"
    return Release(version, page, url, size, _checksum(assets, version, filename, digest), notes)


def download_update(
    release: Release, destination: Path, *, cancel_requested: CancelRequested | None = None
) -> Path:
    """Publish a new verified ZIP in a caller-owned directory. Never replace an existing file."""
    _check_cancel(cancel_requested)
    if (
        _version_key(release.version) <= _version_key(__version__)
        or release.asset_url
        != f"{_RELEASES}/download/v{release.version}/{_filename(release.version)}"
        or release.page_url != f"{_RELEASES}/tag/v{release.version}"
        or type(release.size) is not int
        or not 0 < release.size <= _MAX_ARCHIVE
        or not _SHA256.fullmatch(release.sha256)
    ):
        raise UpdateError("Invalid update request.")
    temporary: Path | None = None
    try:
        if destination.exists():
            raise UpdateError("The update destination already exists.")
        digest = hashlib.sha256()
        with tempfile.NamedTemporaryFile(
            mode="wb", prefix="jv-update-", suffix=".part", dir=destination.parent, delete=False
        ) as output:
            temporary = Path(output.name)
            for block in _chunks(release.asset_url, release.size, cancel_requested):
                output.write(block)
                digest.update(block)
            if output.tell() != release.size or digest.hexdigest() != release.sha256.lower():
                raise UpdateError("Package size or SHA-256 verification failed.")
            output.flush()
            os.fsync(output.fileno())
        _check_cancel(cancel_requested)
        # Windows rename fails if another file appeared during download.
        if os.name == "nt":
            os.rename(temporary, destination)
        else:
            os.link(temporary, destination)
        return destination
    except OSError as exc:
        raise UpdateError("Could not save the update. Check disk space and permissions.") from exc
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)
