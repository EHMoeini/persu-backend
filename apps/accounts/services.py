"""Authentication business logic."""

from __future__ import annotations

import secrets
from datetime import datetime, timedelta

from django.conf import settings
from django.contrib.auth.hashers import check_password as verify_password
from django.contrib.auth.hashers import make_password
from django.db import IntegrityError, transaction
from django.utils import timezone

from .models import OtpChallenge, User
from .sms import get_sms_provider
from .tokens import TokenPair, issue_token_pair


class InvalidCredentials(Exception):
    """The phone/password combination is not valid."""


class PhoneAlreadyRegistered(Exception):
    """The normalized phone number already belongs to an account."""


class InvalidOtpCode(Exception):
    """The supplied OTP code is missing, expired, or incorrect."""


# Equalizes timing when the phone number is unknown.
_DUMMY_PASSWORD_HASH = make_password("persu-dummy-password-not-a-real-account")


def _new_otp_code() -> str:
    if settings.SMS_PROVIDER == "mock":
        return settings.AUTH_OTP_MOCK_CODE
    return f"{secrets.randbelow(10**6):06d}"


def request_otp(
    phone_e164: str,
    *,
    now: datetime | None = None,
) -> OtpChallenge:
    """Create and deliver a single-use OTP challenge.

    Previous unconsumed challenges for the phone are invalidated first. The
    code is hashed before storage and is never returned by the API or included
    in logs. If delivery fails, the new challenge is consumed so it cannot be
    used later.
    """

    now = now or timezone.now()
    code = _new_otp_code()
    expires_at = now + timedelta(seconds=settings.AUTH_OTP_TTL_SECONDS)

    with transaction.atomic():
        OtpChallenge.objects.filter(
            phone_e164=phone_e164,
            consumed_at__isnull=True,
        ).update(consumed_at=now)
        challenge = OtpChallenge.objects.create(
            phone_e164=phone_e164,
            code_hash=make_password(code),
            expires_at=expires_at,
        )

    try:
        get_sms_provider().send_otp(phone_e164, code)
    except Exception:
        OtpChallenge.objects.filter(pk=challenge.pk).update(consumed_at=now)
        raise

    return challenge


def phone_exists(phone_e164: str) -> bool:
    return User.objects.filter(phone_e164=phone_e164).exists()


def authenticate_user(phone_e164: str, password: str) -> User:
    user = User.objects.filter(phone_e164=phone_e164).first()

    if user is None or not user.is_active or not user.has_usable_password():
        verify_password(password, _DUMMY_PASSWORD_HASH)
        raise InvalidCredentials

    if not user.check_password(password):
        raise InvalidCredentials

    return user


def login_user(phone_e164: str, password: str) -> tuple[User, TokenPair]:
    user = authenticate_user(phone_e164, password)
    return user, issue_token_pair(user)


def register_user(
    phone_e164: str,
    password: str,
    *,
    full_name: str = "",
) -> tuple[User, TokenPair]:
    nick_name = full_name.strip() if isinstance(full_name, str) else ""
    try:
        # Savepoint keeps the outer transaction usable on duplicate phones.
        with transaction.atomic():
            user = User.objects.create_user(
                phone_e164=phone_e164,
                password=password,
                nick_name=nick_name,
            )
    except IntegrityError as exc:
        raise PhoneAlreadyRegistered from exc

    return user, issue_token_pair(user)


def verify_otp(
    phone_e164: str,
    code: str,
    *,
    now: datetime | None = None,
) -> tuple[User, TokenPair]:
    """Validate a single-use OTP challenge and issue a real token pair.

    A user is created for an unknown phone number so OTP verification can also
    act as a passwordless registration flow. The challenge is consumed before
    tokens are issued, so replaying a code cannot create a second session.
    """

    now = now or timezone.now()
    invalid = False

    with transaction.atomic():
        challenge = (
            OtpChallenge.objects.select_for_update()
            .filter(
                phone_e164=phone_e164,
                consumed_at__isnull=True,
                expires_at__gt=now,
            )
            .order_by("-created_at")
            .first()
        )
        if challenge is None:
            invalid = True
        else:
            challenge.attempts += 1
            valid = (
                isinstance(code, str)
                and bool(code)
                and verify_password(code, challenge.code_hash)
            )

            if not valid:
                update_fields = ["attempts"]
                if challenge.attempts >= settings.AUTH_OTP_MAX_ATTEMPTS:
                    challenge.consumed_at = now
                    update_fields.append("consumed_at")
                challenge.save(update_fields=update_fields)
                invalid = True
            else:
                challenge.consumed_at = now
                challenge.save(update_fields=["attempts", "consumed_at"])

    if invalid:
        raise InvalidOtpCode

    user = User.objects.filter(phone_e164=phone_e164).first()
    if user is None:
        try:
            # Savepoint keeps the outer transaction usable on a concurrent
            # create for the same phone number.
            with transaction.atomic():
                user = User.objects.create_user(phone_e164=phone_e164)
        except IntegrityError:
            user = User.objects.get(phone_e164=phone_e164)

    if not user.is_active:
        raise InvalidOtpCode

    return user, issue_token_pair(user)
