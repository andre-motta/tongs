"""Stable, redacted errors for the application service boundary."""

from __future__ import annotations

import ssl
from dataclasses import dataclass
from enum import Enum

from tongs.errors import (
    AuthError,
    ConfigError,
    ConfigFileError,
    ConflictError,
    ForgePermissionError,
    NetworkError,
    NotFoundError,
    RateLimitError,
    ValidationError,
    redact_credentials,
)

#: The longest configuration message copied to the service boundary.
MAX_CONFIGURATION_MESSAGE = 1000


class ServiceErrorCode(str, Enum):
    """Machine-readable service failure categories."""

    NOT_STARTED = "not_started"
    CLOSED = "closed"
    INVALID_INPUT = "invalid_input"
    RESOURCE_NOT_ISSUED = "resource_not_issued"
    REVISION_UNAVAILABLE = "revision_unavailable"
    REVISION_CHANGED = "revision_changed"
    UNSUPPORTED = "unsupported"
    INVALID_RESPONSE = "invalid_response"
    AUTHENTICATION_FAILED = "authentication_failed"
    PERMISSION_DENIED = "permission_denied"
    NOT_FOUND = "not_found"
    CONFLICT = "conflict"
    RATE_LIMITED = "rate_limited"
    NETWORK_UNAVAILABLE = "network_unavailable"
    CONFIGURATION_INVALID = "configuration_invalid"
    SHUTDOWN_FAILED = "shutdown_failed"
    CAPACITY_EXHAUSTED = "capacity_exhausted"
    INTERNAL = "internal"


@dataclass(frozen=True, slots=True)
class ServiceError(Exception):
    """Safe exception suitable for service and transport adapters."""

    code: ServiceErrorCode
    message: str
    retryable: bool = False
    details: tuple[tuple[str, str], ...] = ()

    def __str__(self) -> str:
        return self.message


def translate_error(
    error: Exception,
    *,
    operation: str,
    hostname: str | None = None,
) -> ServiceError:
    """Map an internal failure without copying its text or response body.

    The one exception is ``ConfigFileError``: tongs writes its message itself,
    naming the config file, section and key but never a value, so the message
    is kept and both apps can say what to fix.
    """
    if isinstance(error, ServiceError):
        return error

    details = (("operation", operation),)
    if hostname is not None:
        details += (("hostname", hostname),)

    if isinstance(error, RateLimitError):
        if error.retry_after is not None:
            details += (("retry_after_seconds", str(error.retry_after)),)
        return ServiceError(
            ServiceErrorCode.RATE_LIMITED,
            "The forge rate limit was reached.",
            retryable=True,
            details=details,
        )
    if isinstance(error, AuthError):
        return ServiceError(
            ServiceErrorCode.AUTHENTICATION_FAILED,
            "Forge authentication is unavailable.",
            details=details,
        )
    if isinstance(error, ForgePermissionError):
        return ServiceError(
            ServiceErrorCode.PERMISSION_DENIED,
            "The forge denied access to this resource.",
            details=details,
        )
    if isinstance(error, NotFoundError):
        return ServiceError(
            ServiceErrorCode.NOT_FOUND,
            "The requested forge resource was not found.",
            details=details,
        )
    if isinstance(error, ConflictError):
        return ServiceError(
            ServiceErrorCode.CONFLICT,
            "The forge resource changed remotely or conflicts with this request. Refresh it and check for conflicts.",
            retryable=True,
            details=details,
        )
    if isinstance(error, ValidationError):
        return ServiceError(
            ServiceErrorCode.INVALID_INPUT,
            "The forge rejected this request as invalid.",
            details=details,
        )
    if isinstance(error, NetworkError) and _caused_by_certificate_failure(error):
        return ServiceError(
            ServiceErrorCode.NETWORK_UNAVAILABLE,
            "The forge's TLS certificate could not be verified. Install its "
            "certificate authority in the system trust store or set SSL_CERT_FILE.",
            details=details,
        )
    if isinstance(error, NetworkError):
        return ServiceError(
            ServiceErrorCode.NETWORK_UNAVAILABLE,
            "The forge could not be reached.",
            retryable=True,
            details=details,
        )
    if isinstance(error, ConfigFileError):
        message = redact_credentials(str(error))[:MAX_CONFIGURATION_MESSAGE]
        return ServiceError(
            ServiceErrorCode.CONFIGURATION_INVALID,
            message,
            details=details,
        )
    if isinstance(error, ConfigError):
        return ServiceError(
            ServiceErrorCode.CONFIGURATION_INVALID,
            "The Tongs configuration is invalid.",
            details=details,
        )
    if isinstance(error, (ValueError, KeyError, TypeError, AttributeError)):
        return ServiceError(
            ServiceErrorCode.INVALID_RESPONSE,
            "The forge returned an invalid response.",
            details=details,
        )
    return ServiceError(
        ServiceErrorCode.INTERNAL,
        "The operation failed.",
        details=details,
    )


def _caused_by_certificate_failure(error: BaseException) -> bool:
    """Return whether a TLS certificate check failure is in ``error``'s chain."""
    seen: set[int] = set()
    current: BaseException | None = error
    while current is not None and id(current) not in seen:
        if isinstance(current, ssl.SSLCertVerificationError):
            return True
        seen.add(id(current))
        current = current.__cause__ or current.__context__
    return False


__all__ = ["ServiceError", "ServiceErrorCode", "translate_error"]
