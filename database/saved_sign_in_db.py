"""What the trader asked OpenAlgo to remember, so the day begins with one code.

Two tables, made together with the broker keys:

- remembered_devices: a browser that stays signed in to OpenAlgo. The browser holds a random token
  in a cookie its pages cannot read; only the token's SHA-256 digest is stored here, so a copy of
  the table signs nobody in. Any logout, password change or reset ends it.
- broker_sign_ins: the details of a broker's sign-in form that stay the same, such as the mobile
  number and MPIN, encrypted with the auth_db Fernet and bound to their broker like the broker keys.
  The code that changes is never stored.
"""

from __future__ import annotations

import hashlib
import json
import secrets
from collections.abc import Mapping
from datetime import UTC, datetime, timedelta

from sqlalchemy import DateTime, Integer, String, Text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Mapped, mapped_column

from database import broker_keys_db as keys
from utils.logging import get_logger

logger = get_logger(__name__)

#: How long a browser stays signed in, counted from its password sign-in.
REMEMBERED_FOR = timedelta(days=30)
_MOST_DEVICES = 10
#: The name the encrypted details are bound to, beside their broker.
_FIELD = "sign_in"


class RememberedDevice(keys.Base):
    """A browser that stays signed in."""

    __tablename__ = "remembered_devices"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    username: Mapped[str] = mapped_column(String(80), nullable=False)
    token_hash: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)


class BrokerSignIn(keys.Base):
    """The unchanging details of a broker's sign-in form, as Fernet ciphertext."""

    __tablename__ = "broker_sign_ins"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    broker: Mapped[str] = mapped_column(String(50), nullable=False, unique=True)
    details: Mapped[str] = mapped_column(Text, nullable=False)


def _digest(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _now() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None)


def remember_device(username: str) -> str | None:
    """Let this browser stay signed in.

    Returns:
        The token for its cookie, or None when it could not be stored.
    """
    token = secrets.token_urlsafe(32)
    now = _now()
    try:
        keys.db_session.query(RememberedDevice).filter(
            RememberedDevice.created_at <= now - REMEMBERED_FOR
        ).delete()
        keys.db_session.add(
            RememberedDevice(username=username, token_hash=_digest(token), created_at=now)
        )
        keys.db_session.flush()
        newest = keys.db_session.query(RememberedDevice).order_by(RememberedDevice.id.desc())
        for extra in newest.offset(_MOST_DEVICES):
            keys.db_session.delete(extra)
        keys.db_session.commit()
    except SQLAlchemyError:
        keys.db_session.rollback()
        logger.exception("Could not remember this browser")
        return None
    finally:
        keys.db_session.remove()
    return token


def remembered(token: str) -> tuple[str, datetime] | None:
    """Whose browser holds a token, and since when (aware UTC). None when it no longer counts.

    The caller still has to check that nobody signed out since.
    """
    try:
        row = (
            keys.db_session.query(RememberedDevice)
            .filter(
                RememberedDevice.token_hash == _digest(token),
                RememberedDevice.created_at > _now() - REMEMBERED_FOR,
            )
            .first()
        )
        return None if row is None else (row.username, row.created_at.replace(tzinfo=UTC))
    except SQLAlchemyError:
        logger.exception("Could not read the remembered browsers")
        return None
    finally:
        keys.db_session.remove()


def forget_device(token: str) -> None:
    """Drop a browser's token. A logout ends it even when this fails."""
    try:
        keys.db_session.query(RememberedDevice).filter_by(token_hash=_digest(token)).delete()
        keys.db_session.commit()
    except SQLAlchemyError:
        keys.db_session.rollback()
        logger.exception("Could not forget this browser")
    finally:
        keys.db_session.remove()


def save_sign_in(broker: str, details: Mapping[str, str]) -> bool:
    """Keep a broker's details for its next sign-ins."""
    try:
        row = keys.db_session.query(BrokerSignIn).filter_by(broker=broker).first()
        if row is None:
            row = BrokerSignIn(broker=broker)
            keys.db_session.add(row)
        row.details = keys._encrypt(broker, _FIELD, json.dumps(dict(details)))
        keys.db_session.commit()
    except SQLAlchemyError:
        keys.db_session.rollback()
        logger.exception("Could not save the sign-in details for %s", broker)
        return False
    finally:
        keys.db_session.remove()
    return True


def get_sign_in(broker: str) -> dict[str, str] | None:
    """A broker's saved details, or None when there are none that can be read."""
    try:
        row = keys.db_session.query(BrokerSignIn).filter_by(broker=broker).first()
        text = "" if row is None else keys._decrypt(broker, _FIELD, row.details)
    except SQLAlchemyError:
        logger.exception("Could not read the sign-in details for %s", broker)
        return None
    finally:
        keys.db_session.remove()
    return {str(name): str(value) for name, value in json.loads(text).items()} if text else None


def forget_sign_in(broker: str) -> bool:
    """Remove a broker's saved details.

    Returns:
        Whether they are gone; also True when none were saved.
    """
    try:
        keys.db_session.query(BrokerSignIn).filter_by(broker=broker).delete()
        keys.db_session.commit()
    except SQLAlchemyError:
        keys.db_session.rollback()
        logger.exception("Could not remove the sign-in details for %s", broker)
        return False
    finally:
        keys.db_session.remove()
    return True
