"""/v2 REST route modules, one per area (M2-03). Owner: M2.

Routes validate input with api.v2.models, call one injected service through api.v2.dependencies, and
return the result through the response model. Errors are CoreError subclasses mapped by api.v2.errors.
No business logic lives here. Shared helpers below only read the active dataset version.
"""
from __future__ import annotations

from typing import Annotated, Any

from fastapi import Depends

from api.v2.dependencies import get_hospital_repository
from core_v2.errors import DatasetVersionMismatch

# Injected repository, typed loosely because the real and mock repositories share one protocol.
RepositoryDep = Annotated[Any, Depends(get_hospital_repository)]


def active_dataset_version(repo: Any) -> str:
    """The version of the active immutable release, as reported by the repository."""
    return str(repo.get_manifest()["version"])


def require_dataset_version(repo: Any, requested: str | None) -> str:
    """Return the active version. A requested version that differs raises DATASET_VERSION_MISMATCH (409)."""
    active = active_dataset_version(repo)
    if requested is not None and requested != active:
        raise DatasetVersionMismatch(f"release {requested} is not active", details={"active": active})
    return active


__all__ = ["RepositoryDep", "active_dataset_version", "require_dataset_version"]
