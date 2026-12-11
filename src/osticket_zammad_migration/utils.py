from __future__ import annotations

import json
import logging
from collections.abc import Iterable
from collections.abc import Mapping
from typing import Any

logger = logging.getLogger(__name__)

DEFAULT_STATE_MAP: dict[str, str] = {
    "open": "open",
    "assigned": "open",
    "overdue": "open",
    "closed": "closed",
    "resolved": "closed",
    "archived": "closed",
    "deleted": "closed",
}

RECIPIENT_KEYS = frozenset({"from", "to", "cc"})


def make_valid_body_string(body: str | None) -> str:
    """
    Return a body Zammad accepts.

    Zammad rejects an empty article body, so use "-" for an empty or
    whitespace-only body. HTML non-breaking spaces count as empty.
    """
    if body is None:
        return "-"
    text = str(body)
    if not text.strip():
        return "-"
    if not text.replace("&nbsp;", "").replace("\xa0", "").strip():
        return "-"
    return text


def _addresses(value: Any) -> list[str]:
    """Flatten one recipients value into a list of address strings."""
    if isinstance(value, Mapping):
        items: Iterable[Any] = value.values()
    elif isinstance(value, str):
        items = [value]
    elif isinstance(value, Iterable):
        items = value
    else:
        return []
    return [str(item) for item in items if item]


def parse_recipients(raw: str | None) -> dict[str, str]:
    """
    Parse osTicket's JSON recipients field.

    osTicket stores either ``dict[str, list[str]]`` or
    ``dict[str, dict[str, str]]``. Both are reduced to comma-separated
    address strings, keyed by "from", "to" or "cc".
    """
    if not raw:
        return {}
    try:
        data = json.loads(raw)
    except (TypeError, json.JSONDecodeError):
        logger.warning("Could not parse recipients JSON: %r", raw)
        return {}
    if not isinstance(data, Mapping):
        logger.warning("Recipients JSON is not an object: %r", raw)
        return {}
    result: dict[str, str] = {}
    for key, value in data.items():
        if key not in RECIPIENT_KEYS:
            continue
        addresses = _addresses(value)
        if addresses:
            result[str(key)] = ", ".join(addresses)
    return result


def map_state(state: str | None, state_map: Mapping[str, str] | None = None) -> str:
    """Map an osTicket ticket state to a Zammad state name."""
    mapping = dict(DEFAULT_STATE_MAP)
    if state_map:
        mapping.update({str(k).lower(): str(v) for k, v in state_map.items()})
    key = str(state or "").strip().lower()
    if key in mapping:
        return mapping[key]
    logger.warning("Unknown osTicket state %r; using Zammad state 'open'", state)
    return "open"


def format_address(name: Any, address: Any) -> str:
    """Build a mail address, keeping a display name when one exists."""
    display_name = "" if name is None else str(name).strip()
    email = "" if address is None else str(address).strip()
    if email in {"", "nan", "None"}:
        return display_name
    if display_name in {"", "nan", "None"}:
        return email
    return f"{display_name} <{email}>"
