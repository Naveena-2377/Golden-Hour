"""Typed core errors. Each maps one-to-one to a code in contracts/v2 (apiErrorCode).

core_v2 must not import FastAPI. The gateway (M2) maps these to the HTTP envelope.
Owner: M1.
"""
from __future__ import annotations


class CoreError(Exception):
    """Base class. `code` is an apiErrorCode value; `retryable` follows the plan's error table."""

    code: str = "INTERNAL_ERROR"
    retryable: bool = False

    def __init__(self, message: str, *, details: dict | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.details = details or {}


class InvalidRequest(CoreError):
    code = "INVALID_REQUEST"


class HospitalNotFound(CoreError):
    code = "HOSPITAL_NOT_FOUND"


class AssetNotFound(CoreError):
    code = "ASSET_NOT_FOUND"


class DatasetVersionMismatch(CoreError):
    code = "DATASET_VERSION_MISMATCH"


class RulesVersionMismatch(CoreError):
    code = "RULES_VERSION_MISMATCH"


class RoutingUnavailable(CoreError):
    code = "ROUTING_UNAVAILABLE"
    retryable = True


class ProviderUnavailable(CoreError):
    code = "PROVIDER_UNAVAILABLE"
    retryable = True


class RequestTimeout(CoreError):
    code = "REQUEST_TIMEOUT"
    retryable = True


class VoiceProtocolError(CoreError):
    """A voice event broke the protocol (sequence, turn state, size, or order). Not retryable on the same session."""

    code = "INVALID_REQUEST"
