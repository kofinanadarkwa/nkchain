"""Adversarial tests for the HTTP request boundary and strict financial schemas."""
from decimal import Decimal

import pytest
from fastapi import HTTPException
from starlette.requests import Request
from pydantic import ValidationError

from app.core.rate_limit import enforce_ip_rate_limit, enforce_user_rate_limit
from app.schemas.transfer import TransferCreate
from app.schemas.funding import FundingCreate


def test_request_body_limit_rejects_oversized_json_before_route(client):
    response = client.post(
        "/auth/register",
        content=b"x" * 65537,
        headers={"Content-Type": "application/json"},
    )
    assert response.status_code == 413


def test_mutating_endpoint_rejects_non_json_body(client):
    response = client.post(
        "/auth/register",
        content="username=alice",
        headers={"Content-Type": "application/x-www-form-urlencoded"},
    )
    assert response.status_code == 415


def test_auth_request_rejects_undeclared_fields(client):
    response = client.post("/auth/register", json={
        "username": "strict_user",
        "password": "correct-horse-battery-staple",
        "reset_phrase": "a sufficiently long private recovery phrase",
        "reset_phrase_confirmation": "a sufficiently long private recovery phrase",
        "is_admin": True,
    })
    assert response.status_code == 422


@pytest.mark.parametrize("amount", [Decimal("NaN"), Decimal("Infinity"), Decimal("-Infinity")])
def test_transfer_schema_rejects_non_finite_amounts(amount):
    with pytest.raises(ValidationError):
        TransferCreate(
            sender_account_id=1,
            receiver_account_id=2,
            asset="NKC",
            amount=amount,
            reference="finite-amount-test",
        )


def test_transfer_schema_rejects_amounts_outside_numeric_capacity():
    with pytest.raises(ValidationError):
        TransferCreate(
            sender_account_id=1,
            receiver_account_id=2,
            asset="NKC",
            amount=Decimal("123456789012345678901.00"),
            reference="numeric-capacity-test",
        )


def test_funding_schema_rejects_unknown_fields():
    with pytest.raises(ValidationError):
        FundingCreate(
            account_id=1,
            asset="NKC",
            amount=Decimal("1"),
            reference="strict-funding",
            bypass_limits=True,
        )


def test_authenticated_rate_limit_is_independent_of_ip(db):
    enforce_user_rate_limit(db, user_id=987654, action="test-operation", limit=1)
    with pytest.raises(HTTPException) as error:
        enforce_user_rate_limit(db, user_id=987654, action="test-operation", limit=1)
    assert error.value.status_code == 429


def test_ip_rate_limit_is_shared_and_returns_retry_after(db):
    request = Request({
        "type": "http",
        "method": "GET",
        "path": "/",
        "headers": [],
        "client": ("203.0.113.25", 43210),
        "scheme": "http",
        "server": ("testserver", 80),
        "query_string": b"",
    })
    enforce_ip_rate_limit(db, request, "test-ip-operation", limit=1)
    with pytest.raises(HTTPException) as error:
        enforce_ip_rate_limit(db, request, "test-ip-operation", limit=1)
    assert error.value.status_code == 429
    assert error.value.headers["Retry-After"] == "900"
