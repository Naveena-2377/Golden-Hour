"""Release manifest adapter: a published release manifest.json -> contract datasetManifest. Owner: M2.

The release folder data/statewide/releases/<version>/manifest.json uses the importer's shape (name, bytes,
dataset_version, counts, sqlite_row_counts). The contract datasetManifest (domain.schema.json) uses
version, hospital_count, district_count, assets[filename, url, sha256, size_bytes, content_type].
to_dataset_manifest() is the only conversion. Its output is checked against api.v2.models.DatasetManifest.

Fields that the release does not provide are null where the contract allows null (source_cutoff). No
contract field is missing from statewide-001. Nothing here reads the database or the asset bytes.

A release folder that exists but cannot be converted raises ReleaseManifestError. install() treats that as
a startup failure. The synthetic fixture is never served in its place.
"""
from __future__ import annotations

import copy
import json
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from api.v2.models import DatasetManifest

REPO_ROOT = Path(__file__).resolve().parents[2]
RELEASES_ROOT = REPO_ROOT / "data" / "statewide" / "releases"
MANIFEST_NAME = "manifest.json"
ASSET_URL_PREFIX = "/v2/assets"

# Same mapping as the asset route, so the advertised content_type matches what the route serves.
_CONTENT_TYPES = {
    ".json": "application/json",
    ".csv": "text/csv; charset=utf-8",
    ".md": "text/markdown; charset=utf-8",
    ".gz": "application/gzip",
    ".db": "application/octet-stream",
}


class ReleaseManifestError(ValueError):
    """A release folder is present but its manifest cannot be served as the contract shape."""


def content_type_for(filename: str) -> str:
    return _CONTENT_TYPES.get(Path(filename).suffix.lower(), "application/octet-stream")


def _required(doc: Mapping[str, Any], key: str) -> Any:
    if key not in doc or doc[key] is None:
        raise ReleaseManifestError(f"release manifest has no {key}")
    return doc[key]


def to_dataset_manifest(release: Mapping[str, Any]) -> dict[str, Any]:
    """Convert one release manifest (importer shape) to the contract datasetManifest shape."""
    version = _required(release, "dataset_version")
    counts = _required(release, "counts")
    row_counts = _required(release, "sqlite_row_counts")
    assets: list[dict[str, Any]] = []
    for item in _required(release, "assets"):
        name = item.get("name")
        assets.append({
            "filename": name,
            "url": f"{ASSET_URL_PREFIX}/{version}/{name}",
            "sha256": item.get("sha256"),
            "size_bytes": item.get("bytes"),
            "content_type": content_type_for(str(name)),
        })
    converted = {
        "version": version,
        "schema_version": _required(release, "schema_version"),
        "generated_at": _required(release, "generated_at"),
        "source_cutoff": release.get("source_cutoff"),
        "hospital_count": counts.get("hospitals"),
        "district_count": row_counts.get("v2_district"),
        "synthetic": release.get("synthetic"),
        "demo": release.get("demo"),
        "assets": assets,
    }
    try:
        DatasetManifest.model_validate(converted)
    except ValidationError as exc:
        raise ReleaseManifestError(f"release manifest does not convert to the contract: {exc.error_count()} errors") from exc
    return converted


def load_release_manifest(dataset_dir: Path | str, version: str) -> dict[str, Any] | None:
    """Contract datasetManifest for <dataset_dir>/<version>/manifest.json, or None when no release is present."""
    path = Path(dataset_dir) / version / MANIFEST_NAME
    if not path.is_file():
        return None
    if path.is_symlink():
        raise ReleaseManifestError("release manifest must not be a symbolic link")
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ReleaseManifestError("release manifest is not readable JSON") from exc
    if not isinstance(doc, Mapping) or doc.get("dataset_version") != version:
        raise ReleaseManifestError("release manifest dataset_version does not match its folder")
    return to_dataset_manifest(doc)


class ManifestOverlayRepository:
    """Serves the release manifest for get_manifest. Every other call goes to the wrapped repository."""

    def __init__(self, inner: Any, manifest: Mapping[str, Any]) -> None:
        self._inner = inner
        self._manifest = dict(manifest)

    def get_manifest(self) -> dict[str, Any]:
        return copy.deepcopy(self._manifest)

    def __getattr__(self, name: str) -> Any:
        return getattr(self._inner, name)


__all__ = [
    "RELEASES_ROOT",
    "ManifestOverlayRepository",
    "ReleaseManifestError",
    "content_type_for",
    "load_release_manifest",
    "to_dataset_manifest",
]
