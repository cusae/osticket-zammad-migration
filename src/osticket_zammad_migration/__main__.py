import logging

import click

from .config import Config
from .zammad import migrate_tickets


@click.command()
def main() -> None:
    logging.basicConfig(
        level=logging.DEBUG,
        format="%(asctime)s :: %(levelname)s :: %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
        handlers=[logging.FileHandler("osticket-zammad-migration.log")],
    )
    try:
        config = Config.from_env()
    except RuntimeError as error:
        raise click.ClickException(str(error)) from error

    delete_all_existing_tickets = click.confirm(
        "Delete all existing Zammad tickets?", default=False
    )
    dry_run = click.confirm("Log only without API calls (dry run)?", default=True)
    click.confirm("Do you want to continue?", abort=True, default=False)
    exit_code = migrate_tickets(config, delete_all_existing_tickets, dry_run)
    if exit_code:
        raise SystemExit(exit_code)


if __name__ == "__main__":
    main()
