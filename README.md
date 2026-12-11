# osticket-zammad-migration

This script exports tickets from osTicket and recreates them in Zammad.

It keeps osTicket thread semantics: customer messages and agent responses become
email articles, and internal notes stay internal. Attachments are read from the
database storage backend.

## Example

```console
$ export ZAMMAD_URL="https://zammad.example.com/api/v1/"
$ export ZAMMAD_USERNAME="agent@example.com"
$ export ZAMMAD_TOKEN="..."
$ export OSTICKET_DB_USER="osticket"
$ export OSTICKET_PASSWORD="..."
$ osticket-zammad-migration
Delete all existing Zammad tickets? [y/N]: n
Log only without API calls (dry run)? [Y/n]: y
Do you want to continue? [y/N]: y
2026-01-15 10:00:00 :: INFO :: Migrating osTicket 42 (#12345)
#12345: 100%|██████████████████████████████████| 3/3 [00:01<00:00,  2.10it/s]
```

## Install

```bash
pip install .
```

For development:

```bash
pip install -e '.[dev]'
```

## Configuration

The script reads its settings from the environment.

| Variable | Required | Default | Meaning |
| --- | --- | --- | --- |
| `ZAMMAD_URL` | yes | | Zammad API URL, for example `https://zammad.example.com/api/v1/` |
| `ZAMMAD_USERNAME` | yes | | Zammad user that owns the HTTP token |
| `ZAMMAD_TOKEN` | yes | | Zammad HTTP access token |
| `ZAMMAD_GROUP` | no | `Users` | Target Zammad group |
| `OSTICKET_DB_HOST` | no | `localhost` | MySQL host |
| `OSTICKET_DB_PORT` | no | `3306` | MySQL port |
| `OSTICKET_DB_NAME` | no | `osticket` | MySQL database |
| `OSTICKET_DB_USER` | yes | | MySQL user |
| `OSTICKET_PASSWORD` | yes | | MySQL password |
| `OSTICKET_SYSTEM_EMAIL` | no | `osTicket <noreply@localhost>` | Sender for system entries |
| `MIGRATION_STATE_FILE` | no | `osticket-zammad-migration-state.json` | Resume state |
| `ZAMMAD_STATE_MAP` | no | see below | JSON object that overrides the osTicket to Zammad state map |

Default state map:

```json
{
  "open": "open",
  "assigned": "open",
  "overdue": "open",
  "closed": "closed",
  "resolved": "closed",
  "archived": "closed",
  "deleted": "closed"
}
```

An unknown osTicket state falls back to `open` and writes a warning to the log.

## Run

```bash
osticket-zammad-migration
```

The prompts are:

- Delete all existing Zammad tickets? Default no.
- Log only without API calls (dry run)? Default yes.
- Continue? Default no.

A dry run builds and validates the payloads, writes them to the log, and makes
no API calls. It cannot detect errors that only Zammad raises, such as an unknown
group or state name.

## Resume

Progress is written to the state file after every successful API call. If a run
fails, fix the cause and run again: completed tickets are skipped, and partially
migrated tickets continue from the next article. Delete the state file to start
from scratch. Selecting "Delete all existing Zammad tickets" clears it.

## TLS

The script uses normal TLS certificate verification. If your Zammad uses a
private CA, point `REQUESTS_CA_BUNDLE` at the CA file instead of disabling
verification.

## Tests

```bash
PYTHONPATH=src python -m unittest discover -s tests -v
mypy src
```
