from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any

import mysql.connector
import pandas as pd
from mysql.connector.abstracts import MySQLCursorAbstract
from tqdm import tqdm
from zammad_py import ZammadAPI

from .config import Config
from .osticket import get_attachments
from .osticket import get_threads
from .osticket import get_tickets
from .utils import format_address
from .utils import make_valid_body_string
from .utils import map_state
from .utils import parse_recipients

logger = logging.getLogger(__name__)


class MigrationState:
    """Persist progress so a failed migration can resume without duplicates."""

    def __init__(self, path: Path, dry_run: bool):
        self.path = path
        self.dry_run = dry_run
        self.tickets: dict[str, dict[str, int]] = {}
        if not dry_run:
            self._load()

    def _load(self) -> None:
        if not self.path.exists():
            return
        try:
            data = json.loads(self.path.read_text())
        except (OSError, json.JSONDecodeError) as error:
            raise RuntimeError(f"Cannot read migration state {self.path}") from error
        if not isinstance(data, dict):
            raise TypeError(f"Invalid migration state in {self.path}")
        tickets = data.get("tickets", {})
        if not isinstance(tickets, dict):
            raise TypeError(f"Invalid migration state in {self.path}")
        self.tickets = tickets

    def get(self, ticket_id: int) -> dict[str, int] | None:
        return self.tickets.get(str(ticket_id))

    def record(self, ticket_id: int, zammad_ticket_id: int, threads_done: int) -> None:
        if self.dry_run:
            return
        self.tickets[str(ticket_id)] = {
            "zammad_ticket_id": zammad_ticket_id,
            "threads_done": threads_done,
        }
        self._save()

    def _save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.path.with_name(self.path.name + ".tmp")
        temporary.write_text(
            json.dumps({"tickets": self.tickets}, indent=2, sort_keys=True)
        )
        temporary.replace(self.path)

    def clear(self) -> None:
        if self.dry_run:
            return
        self.tickets = {}
        if self.path.exists():
            self.path.unlink()


def _as_int(value: Any) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return 0


def _clean_text(value: Any) -> str:
    if value is None or pd.isna(value):
        return ""
    return str(value).strip()


def _timestamp(value: Any) -> str | None:
    if value is None or pd.isna(value):
        return None
    timestamp = pd.Timestamp(value)
    if timestamp is pd.NaT:
        return None
    return timestamp.strftime("%Y-%m-%d %H:%M:%S")


def _create_client(config: Config) -> ZammadAPI:
    return ZammadAPI(
        url=config.zammad_url,
        username=config.zammad_username,
        http_token=config.zammad_token,
    )


def _article_from_thread(
    cur: MySQLCursorAbstract,
    zammad_ticket_id: int | None,
    thread_id: int,
    thread_row: pd.Series,
) -> dict[str, Any]:
    """Convert one osTicket thread entry to a Zammad article."""
    entry_type = _clean_text(thread_row.get("type"))
    staff_id = _as_int(thread_row.get("staff_id"))
    user_id = _as_int(thread_row.get("user_id"))

    # osTicket thread entry types: M = message, R = response, N = note.
    internal = entry_type == "N"
    agent = entry_type in {"R", "N"} or staff_id != 0
    sender = "Agent" if agent else ("Customer" if user_id != 0 else "System")

    recipients = parse_recipients(_clean_text(thread_row.get("recipients")) or None)
    from_address = format_address(
        thread_row.get("poster"), thread_row.get("address")
    ) or recipients.get("from", "")

    article: dict[str, Any] = {
        "subject": _clean_text(thread_row.get("title"))
        or f"osTicket thread {thread_id}",
        "body": make_valid_body_string(thread_row.get("body")),
        "type": "note" if internal else "email",
        "internal": internal,
        "content_type": (
            "text/html"
            if _clean_text(thread_row.get("format")) == "html"
            else "text/plain"
        ),
        "sender": sender,
        "attachments": get_attachments(cur, int(thread_id)),
        "from": from_address,
        "to": recipients.get("to", ""),
        "cc": recipients.get("cc", ""),
    }
    if zammad_ticket_id is not None:
        article["ticket_id"] = zammad_ticket_id
    created_at = _timestamp(thread_row.get("created"))
    if created_at:
        article["created_at"] = created_at
    return article


def _ticket_payload(
    cur: MySQLCursorAbstract,
    ticket_id: int,
    ticket_row: pd.Series,
    threads: pd.DataFrame,
    config: Config,
) -> dict[str, Any]:
    address = _clean_text(ticket_row.get("address"))
    if not address:
        raise ValueError(f"Ticket {ticket_id} has no customer email address")
    number = _clean_text(ticket_row.get("number"))
    title = _clean_text(ticket_row.get("subject")) or f"osTicket #{number or ticket_id}"
    ticket: dict[str, Any] = {
        "title": title,
        "group": config.zammad_group,
        "state": map_state(_clean_text(ticket_row.get("state")), config.state_map),
        "customer_id": f"guess:{address}",
        "article": _article_from_thread(
            cur, None, int(threads.index[0]), threads.iloc[0]
        ),
    }
    if number:
        ticket["number"] = number
    created_at = _timestamp(ticket_row.get("created"))
    if created_at:
        ticket["created_at"] = created_at
    return ticket


def _validate_ticket(ticket: dict[str, Any]) -> None:
    for key in ("title", "group", "state", "customer_id", "article"):
        if not ticket.get(key):
            raise ValueError(f"Ticket payload is missing {key!r}")
    article = ticket["article"]
    for key in ("subject", "body", "type", "sender"):
        if not article.get(key):
            raise ValueError(f"Article payload is missing {key!r}")


def _create_ticket(
    client: ZammadAPI | None,
    cur: MySQLCursorAbstract,
    ticket_id: int,
    ticket_row: pd.Series,
    threads: pd.DataFrame,
    dry_run: bool,
    state: MigrationState,
    config: Config,
) -> None:
    """Create one Zammad ticket and its articles, resuming if recorded."""
    threads = threads.sort_index()
    existing = state.get(ticket_id)
    if existing:
        zammad_ticket_id = int(existing["zammad_ticket_id"])
        threads_done = int(existing["threads_done"])
        logger.info(
            "Resuming osTicket %s at Zammad ticket %s (%d/%d threads)",
            ticket_id,
            zammad_ticket_id,
            threads_done,
            len(threads),
        )
    else:
        ticket = _ticket_payload(cur, ticket_id, ticket_row, threads, config)
        _validate_ticket(ticket)
        logger.debug("Creating ticket:\n%s", json.dumps(ticket, indent=2, default=str))
        if dry_run:
            logger.info(
                "Dry run: would create ticket for osTicket %s and %d article(s)",
                ticket_id,
                len(threads),
            )
            zammad_ticket_id = 0
            threads_done = 1
        else:
            if client is None:
                raise RuntimeError("Zammad client is required outside dry run")
            result = client.ticket.create(ticket)
            zammad_ticket_id = int(result["id"])
            threads_done = 1
            state.record(ticket_id, zammad_ticket_id, threads_done)

    if threads_done > len(threads):
        logger.warning(
            "State for osTicket %s has %d threads done, but only %d exist; skipping",
            ticket_id,
            threads_done,
            len(threads),
        )
        return

    for thread_id, thread_row in threads.iloc[threads_done:].iterrows():
        logger.debug(
            "Creating article for Zammad ticket %s from osTicket thread %s",
            zammad_ticket_id,
            thread_id,
        )
        article = _article_from_thread(
            cur, None if dry_run else zammad_ticket_id, int(thread_id), thread_row
        )
        logger.debug(
            "Creating article:\n%s", json.dumps(article, indent=2, default=str)
        )
        if dry_run:
            continue
        if client is None:
            raise RuntimeError("Zammad client is required outside dry run")
        client.ticket_article.create(article)
        threads_done += 1
        state.record(ticket_id, zammad_ticket_id, threads_done)


def _delete_all_existing_tickets(client: ZammadAPI | None, dry_run: bool) -> None:
    """Delete every ticket in Zammad, with a no-progress guard."""
    if dry_run:
        logger.warning("Dry run: would delete all existing Zammad tickets")
        return
    logger.warning("Deleting all existing Zammad tickets")
    if client is None:
        raise RuntimeError("Zammad client is required outside dry run")
    deleted = 0
    while True:
        page = client.ticket.all()
        if not page:
            break
        ids = [int(ticket["id"]) for ticket in page if "id" in ticket]
        if not ids:
            break
        progress = 0
        for ticket_id in ids:
            try:
                client.ticket.destroy(ticket_id)
            except Exception:
                logger.exception("Could not delete Zammad ticket %s", ticket_id)
            else:
                progress += 1
                deleted += 1
        if progress == 0:
            raise RuntimeError(
                "Deleted no tickets in this pass; aborting to avoid an infinite loop"
            )
    logger.warning("Deleted %d Zammad ticket(s)", deleted)


def migrate_tickets(
    config: Config, delete_all_existing_tickets: bool, dry_run: bool
) -> int:
    """Migrate all osTicket tickets to Zammad. Return a process exit code."""
    state = MigrationState(config.state_file, dry_run)
    client = None if dry_run else _create_client(config)
    failures: list[int] = []
    cnx = mysql.connector.connect(
        host=config.mysql_host,
        port=config.mysql_port,
        user=config.mysql_user,
        password=config.mysql_password,
        database=config.mysql_database,
    )
    try:
        cur = cnx.cursor(buffered=True)
        try:
            if delete_all_existing_tickets:
                state.clear()
                _delete_all_existing_tickets(client, dry_run)

            df_tickets = get_tickets(cur)
            df_threads = get_threads(cur, config.system_email)

            pbar = tqdm(df_tickets.iterrows(), total=len(df_tickets))
            for ticket_id, ticket_row in pbar:
                ticket_id = int(ticket_id)
                logger.info(
                    "Migrating osTicket %s (#%s)",
                    ticket_id,
                    ticket_row.get("number"),
                )
                pbar.set_description(f"#{ticket_row.get('number')}")
                threads = df_threads.loc[df_threads["ticket_id"] == ticket_id]
                if len(threads) == 0:
                    logger.warning("Ticket %s has no threads - ignoring", ticket_id)
                    continue
                logger.info("  - found %d thread(s) for this ticket", len(threads))
                try:
                    _create_ticket(
                        client,
                        cur,
                        ticket_id,
                        ticket_row,
                        threads,
                        dry_run,
                        state,
                        config,
                    )
                except Exception:
                    logger.exception("Failed to migrate osTicket ticket %s", ticket_id)
                    failures.append(ticket_id)
        finally:
            cur.close()
    finally:
        cnx.close()

    if failures:
        logger.error("%d ticket(s) failed: %s", len(failures), failures)
        return 1
    return 0
