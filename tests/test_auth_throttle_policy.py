"""PostgreSQL-backed authentication throttle policy tests."""

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

from app.core.security import hash_password
from app.models.auth_attempt import AuthAttempt
from app.models.user import User
from app.services.auth_throttle import (
    clear_failures,
    record_failure,
    remaining_delay,
)


def _request(ip: str):
    return SimpleNamespace(client=SimpleNamespace(host=ip))


def test_authentication_delay_progression_and_cap(db, monkeypatch):
    import app.services.auth_throttle as throttle

    class FrozenClock:
        current = datetime(2027, 1, 1, tzinfo=timezone.utc)

        @classmethod
        def now(cls, tz=None):
            return cls.current

    monkeypatch.setattr(throttle, "datetime", FrozenClock)
    request = _request("198.51.100.10")
    expected = [0, 2, 5, 15, 30, 60, 120, 300, 300]
    for delay in expected:
        assert record_failure(db, "login", "throttle-user", request) == delay
        if delay:
            assert remaining_delay(db, "login", "throttle-user", request) == delay
            FrozenClock.current += timedelta(seconds=delay + 1)


def test_authentication_throttle_buckets_are_independent_by_source_ip(db):
    first_ip = _request("198.51.100.11")
    second_ip = _request("198.51.100.12")
    record_failure(db, "login", "shared-username", first_ip)
    assert record_failure(db, "login", "shared-username", first_ip) == 2
    assert record_failure(db, "login", "shared-username", second_ip) == 0
    assert remaining_delay(db, "login", "shared-username", second_ip) == 0
    assert remaining_delay(db, "login", "shared-username", first_ip) > 0


def test_successful_login_clears_the_source_ip_throttle_bucket(
    client, db, monkeypatch
):
    monkeypatch.setenv(
        "JWT_SECRET_KEY",
        "test-only-secret-key-with-more-than-thirty-two-characters",
    )
    username = "successful_throttle_reset"
    password = "CorrectHorseBattery12!"
    user = User(
        username=username,
        password_hash=hash_password(password),
        role="CUSTOMER",
        is_verified=True,
    )
    db.add(user)
    db.commit()
    request = _request("testclient")
    record_failure(db, "login", username, request)
    assert db.query(AuthAttempt).filter(
        AuthAttempt.username_hash.is_not(None)
    ).count() == 1

    response = client.post(
        "/auth/token",
        json={"username": username, "password": password},
    )
    assert response.status_code == 200
    assert db.query(AuthAttempt).filter(
        AuthAttempt.username_hash.is_not(None)
    ).count() == 0
