"""Tests for safe service error translation."""

from __future__ import annotations

import ssl

import httpx
import pytest

from tongs.errors import NetworkError, RateLimitError
from tongs.services.errors import ServiceErrorCode, translate_error


@pytest.mark.parametrize(
    ("error", "code", "retryable"),
    [
        (
            NetworkError("Bearer highly-secret"),
            ServiceErrorCode.NETWORK_UNAVAILABLE,
            True,
        ),
        (RateLimitError("ghp_secret", 17), ServiceErrorCode.RATE_LIMITED, True),
        (RuntimeError("PRIVATE-TOKEN: secret"), ServiceErrorCode.INTERNAL, False),
    ],
)
def test_error_translation_never_copies_exception_text(
    error: Exception, code: ServiceErrorCode, retryable: bool
) -> None:
    translated = translate_error(error, operation="read", hostname="github.com")
    assert translated.code == code
    assert translated.retryable is retryable
    assert "secret" not in str(translated).lower()
    assert "secret" not in repr(translated.details).lower()


def _network_error_from(cause: BaseException) -> NetworkError:
    """Build the chain the forge transport raises: NetworkError from httpx."""
    try:
        try:
            raise cause
        except BaseException as inner:
            raise httpx.ConnectError("Bearer highly-secret") from inner
    except httpx.ConnectError as outer:
        try:
            raise NetworkError("Bearer highly-secret") from outer
        except NetworkError as error:
            return error
    raise AssertionError("unreachable")


def test_certificate_failure_names_tls_instead_of_reachability() -> None:
    error = _network_error_from(
        ssl.SSLCertVerificationError(
            1, "certificate verify failed: self-signed certificate in chain"
        )
    )
    translated = translate_error(error, operation="read", hostname="gitlab.example")
    assert translated.code == ServiceErrorCode.NETWORK_UNAVAILABLE
    assert translated.retryable is False
    assert "TLS certificate could not be verified" in str(translated)
    assert "SSL_CERT_FILE" in str(translated)
    assert "secret" not in str(translated).lower()


def test_other_transport_failures_still_report_an_unreachable_forge() -> None:
    error = _network_error_from(ConnectionRefusedError("refused"))
    translated = translate_error(error, operation="read", hostname="gitlab.example")
    assert translated.code == ServiceErrorCode.NETWORK_UNAVAILABLE
    assert translated.retryable is True
    assert str(translated) == "The forge could not be reached."
