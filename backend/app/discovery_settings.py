"""Persisted discovery filter record.

The filters that decide which discovered postings are worth surfacing are
stored as one JSON object in the :class:`~app.models.AppSetting` key/value
table under :data:`DISCOVERY_FILTERS_KEY`. Reads never fail: a missing,
unparseable or invalid row yields the default record, so callers always get a
valid :class:`~app.schemas.DiscoveryFilters`.
"""

from __future__ import annotations

import json

from pydantic import ValidationError

from .db import SessionLocal
from .models import AppSetting
from .schemas import DiscoveryFilters

DISCOVERY_FILTERS_KEY = "discovery_filters"


def get_discovery_filters() -> DiscoveryFilters:
    """Return the stored filters, or the defaults when none are usable."""
    with SessionLocal() as session:
        row = session.get(AppSetting, DISCOVERY_FILTERS_KEY)
        raw = row.value if row is not None else None
    if raw is None:
        return DiscoveryFilters()
    try:
        data = json.loads(raw)
    except (TypeError, json.JSONDecodeError):
        return DiscoveryFilters()
    if not isinstance(data, dict):
        return DiscoveryFilters()
    try:
        return DiscoveryFilters.model_validate(data)
    except ValidationError:
        return DiscoveryFilters()


def set_discovery_filters(filters: DiscoveryFilters) -> DiscoveryFilters:
    """Replace the stored filter record and return what was stored."""
    value = json.dumps(filters.model_dump(), sort_keys=True)
    with SessionLocal() as session:
        row = session.get(AppSetting, DISCOVERY_FILTERS_KEY)
        if row is None:
            session.add(AppSetting(key=DISCOVERY_FILTERS_KEY, value=value))
        else:
            row.value = value
        session.commit()
    return filters
