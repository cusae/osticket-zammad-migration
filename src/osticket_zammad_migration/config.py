from __future__ import annotations

import json
import os
from dataclasses import dataclass
from pathlib import Path

from .utils import DEFAULT_STATE_MAP


def _required(name: str) -> str:
    value = os.environ.get(name)
    if not value:
        raise RuntimeError(f"Environment variable {name} is required")
    return value


def _state_map() -> dict[str, str]:
    mapping = dict(DEFAULT_STATE_MAP)
    raw = os.environ.get("ZAMMAD_STATE_MAP")
    if not raw:
        return mapping
    try:
        overrides = json.loads(raw)
    except json.JSONDecodeError as error:
        raise RuntimeError("ZAMMAD_STATE_MAP must be valid JSON") from error
    if not isinstance(overrides, dict):
        raise RuntimeError("ZAMMAD_STATE_MAP must be a JSON object")
    mapping.update({str(key).lower(): str(value) for key, value in overrides.items()})
    return mapping


@dataclass(frozen=True)
class Config:
    zammad_url: str
    zammad_username: str
    zammad_token: str
    zammad_group: str
    mysql_host: str
    mysql_port: int
    mysql_user: str
    mysql_password: str
    mysql_database: str
    system_email: str
    state_file: Path
    state_map: dict[str, str]

    @classmethod
    def from_env(cls) -> "Config":
        try:
            mysql_port = int(os.environ.get("OSTICKET_DB_PORT", "3306"))
        except ValueError as error:
            raise RuntimeError("OSTICKET_DB_PORT must be an integer") from error
        return cls(
            zammad_url=_required("ZAMMAD_URL"),
            zammad_username=_required("ZAMMAD_USERNAME"),
            zammad_token=_required("ZAMMAD_TOKEN"),
            zammad_group=os.environ.get("ZAMMAD_GROUP", "Users"),
            mysql_host=os.environ.get("OSTICKET_DB_HOST", "localhost"),
            mysql_port=mysql_port,
            mysql_user=_required("OSTICKET_DB_USER"),
            mysql_password=_required("OSTICKET_PASSWORD"),
            mysql_database=os.environ.get("OSTICKET_DB_NAME", "osticket"),
            system_email=os.environ.get(
                "OSTICKET_SYSTEM_EMAIL", "osTicket <noreply@localhost>"
            ),
            state_file=Path(
                os.environ.get(
                    "MIGRATION_STATE_FILE",
                    "osticket-zammad-migration-state.json",
                )
            ),
            state_map=_state_map(),
        )
