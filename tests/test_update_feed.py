"""Exercise the real request policy and streaming verification without a network."""

from __future__ import annotations

import hashlib
import io
import json
from dataclasses import replace
from http.client import HTTPMessage
from pathlib import Path
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.request import OpenerDirector, Request

import pytest

from jv_curve_analyzer.services import update_feed as feed
from jv_curve_analyzer.version import GITHUB_REPOSITORY

URL = f"https://github.com/{GITHUB_REPOSITORY}/releases"
API = f"https://api.github.com/repos/{GITHUB_REPOSITORY}/releases/latest"
VERSION = "1.10.0"
ARCHIVE = f"JV-Curve-Analyzer-v{VERSION}-Windows-x64.zip"
ASSET = f"{URL}/download/v{VERSION}/{ARCHIVE}"
DATA = b"PK" + b"z" * 200_000
HASH = hashlib.sha256(DATA).hexdigest()
RELEASE = feed.Release(VERSION, f"{URL}/tag/v{VERSION}", ASSET, len(DATA), HASH)


class Response(io.BytesIO):
    status = 200


@pytest.fixture(autouse=True)
def requests(monkeypatch: pytest.MonkeyPatch) -> dict[str, bytes | Exception]:
    # Fail closed on any attempt to contact a URL the individual test did not authorize.
    replies: dict[str, bytes | Exception] = {}
    monkeypatch.setattr(feed, "__version__", "1.9.9")

    def fake_open(self: OpenerDirector, req: Request, *, timeout: float) -> Response:
        assert timeout > 0 and req.get_method() == "GET"
        assert not req.has_header("Authorization")
        response = replies.pop(req.full_url)
        if isinstance(response, Exception):
            raise response
        return Response(response)

    monkeypatch.setattr(OpenerDirector, "open", fake_open)
    return replies


@pytest.fixture
def document() -> dict[str, Any]:
    return {
        "tag_name": "v" + VERSION,
        "prerelease": False,
        "draft": False,
        "html_url": RELEASE.page_url,
        "assets": [
            {
                "name": ARCHIVE,
                "size": len(DATA),
                "state": "uploaded",
                "browser_download_url": ASSET,
                "digest": "sha256:" + HASH,
            }
        ],
    }


def redirect(url: str) -> HTTPError:
    headers = HTTPMessage()
    headers["Location"] = url
    return HTTPError(ASSET, 302, "Redirect", headers, io.BytesIO())


def test_official_stable_check_and_verified_download(
    document: dict[str, Any], requests: dict[str, bytes | Exception], tmp_path: Path
) -> None:
    requests[API] = json.dumps(document).encode()
    assert feed.check_for_update() == RELEASE
    cdn = "https://release-assets.githubusercontent.com/github-production-release-asset/7?sig=abc"
    requests[ASSET] = redirect(cdn)
    requests[cdn] = DATA
    out = tmp_path / ARCHIVE
    assert feed.download_update(RELEASE, out) == out
    assert out.read_bytes() == DATA
    assert list(tmp_path.iterdir()) == [out]
    assert not requests


@pytest.mark.parametrize(
    "overrides",
    [
        {"draft": True},
        {"prerelease": True},
        {"tag_name": "v1.9.9"},
        {"tag_name": "v1.9.8"},
        {"tag_name": "v1.10.0-rc1"},
        {"tag_name": "v01.10.0"},
        {"tag_name": "v2.0.0/../main"},
    ],
)
def test_ignore_nonstable_or_nonnewer_release(
    document: dict[str, Any], requests: dict[str, bytes | Exception], overrides: dict[str, Any]
) -> None:
    document.update(overrides)
    requests[API] = json.dumps(document).encode()
    assert feed.check_for_update() is None


@pytest.mark.parametrize(
    "overrides",
    [
        {"size": -1},
        {"size": True},
        {"size": 2**31},
        {"digest": "sha256:bad"},
        {"digest": None},
        {"state": "starter"},
        {"browser_download_url": ASSET.replace("https:", "http:")},
        {"browser_download_url": "https://github.com/foreign/other/releases/download/v1/a.zip"},
        {"name": "jv-curve.exe"},
    ],
)
def test_reject_invalid_asset(
    document: dict[str, Any], requests: dict[str, bytes | Exception], overrides: dict[str, Any]
) -> None:
    document["assets"][0].update(overrides)
    requests[API] = json.dumps(document).encode()
    with pytest.raises(feed.UpdateError):
        feed.check_for_update()


@pytest.mark.parametrize("filename", [ARCHIVE, "bad.zip", ARCHIVE + "\n" + HASH])
def test_checksum_sidecar_is_bound_to_the_asset(
    document: dict[str, Any], requests: dict[str, bytes | Exception], filename: str
) -> None:
    del document["assets"][0]["digest"]
    sidecar = f"{HASH}  {filename}\r\n".encode()
    document["assets"].append(
        {
            "name": ARCHIVE + ".sha256",
            "size": len(sidecar),
            "state": "uploaded",
            "browser_download_url": ASSET + ".sha256",
        }
    )
    requests[API] = json.dumps(document).encode()
    requests[ASSET + ".sha256"] = sidecar
    if filename == ARCHIVE:
        assert feed.check_for_update() == RELEASE
    else:
        with pytest.raises(feed.UpdateError, match="checksum"):
            feed.check_for_update()


@pytest.mark.parametrize(
    "url",
    [
        "https://release-assets.githubusercontent.com.evil.test/asset",
        "https://objects.githubusercontent.com@evil.test/asset",
        "https://objects.githubusercontent.com:4321/asset",
        "http://release-assets.githubusercontent.com/file",
        "https://github.com/someone/else/releases/download/v1/a.zip",
        "file:///C:/insecure.zip",
    ],
)
def test_unsafe_redirect_never_followed(
    requests: dict[str, bytes | Exception], tmp_path: Path, url: str
) -> None:
    requests[ASSET] = redirect(url)
    with pytest.raises(feed.UpdateError, match="redirect"):
        feed.download_update(RELEASE, tmp_path / ARCHIVE)
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize(
    "reply",
    [
        b"not json",
        b"x" * (feed._MAX_METADATA + 1),
        URLError("network offline"),
        HTTPError(API, 403, "Rate limit", HTTPMessage(), io.BytesIO()),
        redirect("https://release-assets.githubusercontent.com/other"),
    ],
    ids=["json", "too-large", "offline", "http-error", "api-redirect"],
)
def test_failed_release_check(
    requests: dict[str, bytes | Exception], reply: bytes | Exception
) -> None:
    requests[API] = reply
    with pytest.raises(feed.UpdateError):
        feed.check_for_update()


@pytest.mark.parametrize(
    "reply",
    [DATA[:-1], DATA + b"+", b"XX" + DATA[2:], TimeoutError("timeout")],
    ids=["short", "long", "tampered", "timeout"],
)
def test_download_failure_leaves_no_files(
    requests: dict[str, bytes | Exception], tmp_path: Path, reply: bytes | Exception
) -> None:
    requests[ASSET] = reply
    with pytest.raises(feed.UpdateError):
        feed.download_update(RELEASE, tmp_path / ARCHIVE)
    assert not list(tmp_path.iterdir())


def test_cancel_mid_download_deletes_partial_file(
    requests: dict[str, bytes | Exception], tmp_path: Path
) -> None:
    requests[ASSET] = DATA

    def cancel() -> bool:
        return any(path.stat().st_size > 0 for path in tmp_path.glob("*.part"))

    with pytest.raises(feed.UpdateCancelled):
        feed.download_update(RELEASE, tmp_path / ARCHIVE, cancel_requested=cancel)
    assert not list(tmp_path.iterdir())


def test_refuse_existing_file_or_untrusted_release(tmp_path: Path) -> None:
    path = tmp_path / ARCHIVE
    path.write_bytes(b"original")
    with pytest.raises(feed.UpdateError, match="exists"):
        feed.download_update(RELEASE, path)
    assert path.read_bytes() == b"original"
    with pytest.raises(feed.UpdateError, match="Invalid"):
        feed.download_update(replace(RELEASE, asset_url="https://example.org/"), tmp_path / "x")


def test_redirect_handler_disables_urllib_automatic_following() -> None:
    req = Request(ASSET)
    assert (
        feed._NoRedirect().redirect_request(
            req, io.BytesIO(), 302, "Redirect", HTTPMessage(), "https://example.org/foreign"
        )
        is None
    )


def test_release_notes_are_bounded_and_plain_text(
    document: dict[str, Any], requests: dict[str, bytes | Exception]
) -> None:
    document["body"] = "<img src='https://example.org/unwanted'>\nFeatures " + "x" * 8000
    requests[API] = json.dumps(document).encode()
    result = feed.check_for_update()
    assert result and "Features" in result.notes
    assert "<" not in result.notes and len(result.notes) <= 500


def test_incomplete_metadata_must_not_trigger_a_successful_cooldown(
    requests: dict[str, bytes | Exception],
) -> None:
    requests[API] = b"{}"
    with pytest.raises(feed.UpdateError, match="Incomplete"):
        feed.check_for_update()
