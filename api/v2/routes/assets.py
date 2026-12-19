"""GET /v2/dataset/manifest and GET /v2/assets/{version}/{filename}. Owner: M2.

Assets are immutable. Only names listed in the release manifest.json are served, from the active release
folder. Anything that is not a plain, non-symlink file inside that folder is not served. In mock mode the
folder is data/statewide/releases/<version>. Real mode has no release folder wired yet, so it returns 404.
"""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, Request
from fastapi import Path as PathParam
from fastapi.responses import FileResponse
from starlette.responses import Response

from api.v2.errors import envelope
from api.v2.models import DatasetManifest
from api.v2.routes import RepositoryDep
from core_v2.errors import AssetNotFound

router = APIRouter(tags=["dataset"])

REPO_ROOT = Path(__file__).resolve().parents[3]
RELEASES_ROOT = REPO_ROOT / "data" / "statewide" / "releases"
MANIFEST_NAME = "manifest.json"

# fullmatch on purpose: a trailing newline must not pass a $-anchored pattern.
_VERSION_RE = re.compile(r"[a-z0-9][a-z0-9._-]{0,63}")
_FILENAME_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}")
_SHA256_RE = re.compile(r"[a-f0-9]{64}")

_CONTENT_TYPES = {
    ".json": "application/json",
    ".csv": "text/csv; charset=utf-8",
    ".md": "text/markdown; charset=utf-8",
    ".gz": "application/gzip",
    ".db": "application/octet-stream",
}
_IMMUTABLE_CACHE = "public, max-age=31536000, immutable"

# (resolved path, size, mtime) -> sha256. Re-hashing a 99 MB file on every request is wasteful.
_sha_cache: dict[tuple[str, int, int], str] = {}


def _release_root(request: Request) -> Path | None:
    """Release folder root for this app, or None when no release is served (real mode)."""
    settings = request.app.state.v2_settings
    if not settings.is_mock:
        return None
    return getattr(request.app.state, "v2_release_root", RELEASES_ROOT)


def _active_release_dir(request: Request, version: str) -> Path | None:
    root = _release_root(request)
    if root is None or version != request.app.state.v2_settings.dataset_version:
        return None
    folder = root / version
    if folder.is_symlink() or not folder.is_dir():
        return None
    return folder


def _allowlist(folder: Path, version: str) -> dict[str, dict] | None:
    """Assets listed in the release manifest for this version. None when there is no usable manifest."""
    manifest_path = folder / MANIFEST_NAME
    if manifest_path.is_symlink() or not manifest_path.is_file():
        return None
    try:
        doc = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(doc, dict) or doc.get("dataset_version", doc.get("version")) != version:
        return None
    raw_assets = doc.get("assets")
    if not isinstance(raw_assets, list):
        return None
    allowed: dict[str, dict] = {}
    for item in raw_assets:
        if not isinstance(item, dict):
            continue
        # The release manifest uses name/bytes. The domain manifest uses filename/size_bytes. Accept both.
        name = item.get("name", item.get("filename"))
        size = item.get("bytes", item.get("size_bytes"))
        sha = item.get("sha256")
        if (isinstance(name, str) and _FILENAME_RE.fullmatch(name) and isinstance(sha, str)
                and _SHA256_RE.fullmatch(sha) and isinstance(size, int) and not isinstance(size, bool)):
            allowed[name] = {"sha256": sha, "size": size}
    return allowed


def _verified(path: Path, size: int, expected_sha: str) -> bool:
    """True when the file has the manifest size and sha256. The hash is cached per file state."""
    stat = path.stat()
    if stat.st_size != size:
        return False
    key = (str(path.resolve()), stat.st_size, stat.st_mtime_ns)
    actual = _sha_cache.get(key)
    if actual is None:
        digest = hashlib.sha256()
        with path.open("rb") as handle:
            for chunk in iter(lambda: handle.read(1 << 20), b""):
                digest.update(chunk)
        actual = digest.hexdigest()
        _sha_cache[key] = actual
    return actual == expected_sha


@router.get(
    "/v2/dataset/manifest",
    response_model=DatasetManifest,
    operation_id="getDatasetManifest",
    summary="Active immutable release metadata",
    responses={404: {"description": "ASSET_NOT_FOUND"}},
)
def get_dataset_manifest(repo: RepositoryDep) -> dict:
    return repo.get_manifest()


@router.get(
    "/v2/assets/{version}/{filename:path}",
    operation_id="getAsset",
    summary="Immutable versioned asset",
    responses={
        200: {"content": {"application/octet-stream": {}, "application/json": {}, "application/gzip": {}}},
        400: {"description": "INVALID_REQUEST. Invalid version or filename."},
        404: {"description": "ASSET_NOT_FOUND. Retain the last valid pack."},
    },
)
def get_asset(
    request: Request,
    version: Annotated[str, PathParam(description="Dataset version")],
    filename: Annotated[str, PathParam(description="File name from the release manifest")],
) -> Response:
    # Anything with a slash, a backslash, a colon, a leading dot or a leading slash fails here.
    # That covers ../, %2e%2e, encoded separators and absolute paths.
    if not _VERSION_RE.fullmatch(version) or not _FILENAME_RE.fullmatch(filename):
        return envelope(request, "INVALID_REQUEST", status=400, message="Invalid asset version or file name.")

    folder = _active_release_dir(request, version)
    if folder is None:
        raise AssetNotFound("asset not found")
    allowed = _allowlist(folder, version)
    if allowed is None or filename not in allowed:
        raise AssetNotFound("asset not found")

    path = folder / filename
    if path.is_symlink() or not path.is_file() or path.resolve().parent != folder.resolve():
        raise AssetNotFound("asset not found")
    entry = allowed[filename]
    if not _verified(path, entry["size"], entry["sha256"]):
        # A file that does not match its manifest is never served.
        raise AssetNotFound("asset not found")

    content_type = _CONTENT_TYPES.get(Path(filename).suffix.lower(), "application/octet-stream")
    return FileResponse(
        path,
        media_type=content_type,
        headers={
            "X-Content-SHA256": entry["sha256"],
            "ETag": f'"{entry["sha256"]}"',
            "Cache-Control": _IMMUTABLE_CACHE,
        },
    )
