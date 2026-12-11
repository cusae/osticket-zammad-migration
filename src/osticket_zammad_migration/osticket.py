from __future__ import annotations

import base64
import logging
import re
from collections import defaultdict
from typing import Any
from typing import cast

import pandas as pd
from mysql.connector.abstracts import MySQLCursorAbstract

logger = logging.getLogger(__name__)

_IDENTIFIER = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


def _identifier(name: str) -> str:
    """Validate and quote a SQL identifier."""
    if not _IDENTIFIER.fullmatch(name):
        raise ValueError(f"Invalid SQL identifier: {name!r}")
    return f"`{name}`"


def select_to_df(
    cur: MySQLCursorAbstract, table: str, columns: list[str]
) -> pd.DataFrame:
    """
    Return the selected columns from the selected table as a DataFrame,
    using the first column as index.
    """
    selected = ", ".join(_identifier(column) for column in columns)
    query = f"SELECT {selected} FROM {_identifier(table)}"
    cur.execute(query)
    description = cur.description
    if description is None:
        raise RuntimeError(f"Query returned no column description: {query}")
    df = pd.DataFrame(cur.fetchall(), columns=[i[0] for i in description])
    df.set_index(columns[0], inplace=True)
    return df


def join(df_left: pd.DataFrame, df_right: pd.DataFrame, column: str) -> pd.DataFrame:
    """
    Left join the specified column in the left DataFrame, using the index of
    the right DataFrame.
    """
    return df_left.merge(
        df_right, left_on=column, right_index=True, how="left", validate="many_to_one"
    )


def get_user_emails(cur: MySQLCursorAbstract) -> pd.DataFrame:
    """
    Return one email address per osTicket user.

    ``ost_user_email.user_id`` is not unique, so keep the lowest id per user.
    The result is indexed by ``user_id`` so joins on ``user_id`` match.
    """
    df = select_to_df(cur, "ost_user_email", ["id", "user_id", "address"])
    duplicated = df[df["user_id"].duplicated(keep=False)]
    if not duplicated.empty:
        users = sorted({int(user_id) for user_id in duplicated["user_id"].dropna()})
        logger.warning(
            "Multiple email addresses for user id(s) %s; using the lowest id",
            users,
        )
    df = df.sort_index().drop_duplicates("user_id", keep="first")
    df = df.set_index("user_id")
    return df[["address"]]


def get_tickets(cur: MySQLCursorAbstract) -> pd.DataFrame:
    """Construct a dataframe with a row for each ticket."""
    # ost_ticket: ticket id, number, user_id, status_id, created
    df = select_to_df(
        cur, "ost_ticket", ["ticket_id", "number", "user_id", "status_id", "created"]
    )

    # ost_ticket_status: status_id -> state
    df_status = select_to_df(cur, "ost_ticket_status", ["id", "state"])
    df = join(df, df_status, "status_id")

    # ost_user_email: user_id -> address
    df = join(df, get_user_emails(cur), "user_id")

    # ost_user: user_id -> name
    df_user = select_to_df(cur, "ost_user", ["id", "name"])
    df = join(df, df_user, "user_id")

    # ost_ticket__cdata: ticket id -> subject
    df_subject = select_to_df(cur, "ost_ticket__cdata", ["ticket_id", "subject"])
    df = df.merge(
        df_subject, left_index=True, right_index=True, how="left", validate="one_to_one"
    )

    # drop unnecessary columns
    df.drop(["user_id", "status_id"], axis=1, inplace=True)
    return df


def get_threads(cur: MySQLCursorAbstract, system_email: str) -> pd.DataFrame:
    """
    Construct a dataframe with a row for each thread (message within a
    ticket), including sender details.
    """
    # ost_thread_entry: the `id` column is the unique thread id.
    # NOTE: `thread_id` is actually the corresponding ticket id (not unique).
    df = select_to_df(
        cur,
        "ost_thread_entry",
        [
            "id",
            "thread_id",
            "staff_id",
            "user_id",
            "type",
            "poster",
            "title",
            "body",
            "created",
            "format",
            "recipients",
        ],
    )
    # rename confusing `thread_id` column to `ticket_id`
    df.rename(columns={"thread_id": "ticket_id"}, inplace=True)

    # ost_user_email: user_id -> address
    df = join(df, get_user_emails(cur), "user_id")

    # ost_staff: staff_id -> agent email and name
    df_staff = select_to_df(
        cur, "ost_staff", ["staff_id", "email", "firstname", "lastname"]
    ).rename(
        columns={
            "email": "staff_email",
            "firstname": "staff_firstname",
            "lastname": "staff_lastname",
        }
    )
    df = join(df, df_staff, "staff_id")

    staff_mask = df["staff_id"].fillna(0).astype(int) != 0
    df["address"] = df["address"].astype("object")
    df.loc[staff_mask, "address"] = df.loc[staff_mask, "staff_email"].fillna(
        df.loc[staff_mask, "address"]
    )
    system_mask = (~staff_mask) & (df["user_id"].fillna(0).astype(int) == 0)
    df.loc[system_mask, "address"] = system_email

    staff_name = (
        df["staff_firstname"].fillna("").astype(str).str.strip()
        + " "
        + df["staff_lastname"].fillna("").astype(str).str.strip()
    ).str.strip()
    empty_poster = df["poster"].fillna("").astype(str).str.strip() == ""
    df.loc[staff_mask & empty_poster, "poster"] = staff_name[staff_mask & empty_poster]

    return df


def get_attachments(cur: MySQLCursorAbstract, thread_id: int) -> list[dict[str, str]]:
    """
    Return the attachments for this thread, with filename, mimetype and
    base64-encoded binary data for each.
    """
    cur.execute(
        """
        SELECT a.file_id, f.type, f.name, f.bk
        FROM ost_attachment a
        JOIN ost_file f ON f.id = a.file_id
        WHERE a.object_id = %s AND a.type = 'H'
        ORDER BY a.id
        """,
        (thread_id,),
    )
    file_rows = cast(list[tuple[Any, Any, Any, Any]], cur.fetchall())
    if not file_rows:
        return []

    file_ids = [int(row[0]) for row in file_rows]
    placeholders = ", ".join(["%s"] * len(file_ids))
    cur.execute(
        f"""
        SELECT file_id, filedata
        FROM ost_file_chunk
        WHERE file_id IN ({placeholders})
        ORDER BY file_id, chunk_id
        """,
        tuple(file_ids),
    )
    chunks: dict[int, list[bytes]] = defaultdict(list)
    chunk_rows = cast(list[tuple[Any, Any]], cur.fetchall())
    for file_id, filedata in chunk_rows:
        chunks[int(file_id)].append(bytes(filedata))

    attachments: list[dict[str, str]] = []
    for file_id, mimetype, filename, backend in file_rows:
        file_id = int(file_id)
        filename = filename or f"attachment-{file_id}"
        if backend != "D":
            logger.warning(
                "Skipping attachment %s (file %s): storage backend %r is not database",
                filename,
                file_id,
                backend,
            )
            continue
        data = b"".join(chunks.get(file_id, []))
        if not data:
            logger.warning(
                "Skipping attachment %s (file %s): no data in ost_file_chunk",
                filename,
                file_id,
            )
            continue
        attachments.append(
            {
                "mime-type": mimetype or "application/octet-stream",
                "filename": filename,
                "data": base64.b64encode(data).decode("ascii"),
            }
        )
    return attachments
