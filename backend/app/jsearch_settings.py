"""The operator's JSearch API key (ADR-016).

Saved from the Settings page in the ``app_settings`` table, or read from the
``JSEARCH_API_KEY`` environment variable when nothing is saved. The key is
sent only to JSearch. It is never logged or written to a run record, and the
API shows only its last four characters.
"""

from __future__ import annotations

import os
import re
from typing import Optional

from sqlalchemy.orm import Session

from .models import AppSetting

SETTING_KEY = "jsearch_api_key"
ENV_VAR = "JSEARCH_API_KEY"
MAX_KEY_LENGTH = 200
# Printable, no spaces: an API key, not a sentence pasted by mistake.
_KEY = re.compile(r"^[\x21-\x7e]{8,200}$")


class JSearchKeyInvalid(ValueError):
    """The text given is not an API key. The message never quotes it."""


def _stored(db: Session) -> Optional[str]:
    row = db.get(AppSetting, SETTING_KEY)
    value = (row.value if row is not None else "") or ""
    return value.strip() or None


def get_api_key(db: Session) -> Optional[str]:
    """The key to send, from Settings first, then the environment."""
    return _stored(db) or (os.environ.get(ENV_VAR, "").strip() or None)


def get_view(db: Session) -> dict:
    """What the Settings page may know: where the key comes from and its end."""
    stored = _stored(db)
    env = os.environ.get(ENV_VAR, "").strip() or None
    key = stored or env
    return {
        "configured": key is not None,
        "source": "settings" if stored else "environment" if env else "none",
        "key_last4": key[-4:] if key else None,
    }


def save_key(db: Session, key: str) -> None:
    clean = (key or "").strip()
    if not _KEY.match(clean):
        raise JSearchKeyInvalid(
            "That does not look like an API key: paste the key from your OpenWeb Ninja account, "
            "8 to 200 characters with no spaces."
        )
    row = db.get(AppSetting, SETTING_KEY)
    if row is None:
        db.add(AppSetting(key=SETTING_KEY, value=clean))
    else:
        row.value = clean
    db.commit()


def delete_key(db: Session) -> None:
    row = db.get(AppSetting, SETTING_KEY)
    if row is not None:
        db.delete(row)
        db.commit()
