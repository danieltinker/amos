"""Administration commands.

    python -m app.manage migrate     # bring the database schema to the latest revision
    python -m app.manage seed-demo   # add the three synthetic demo clients (empty database only)

The staff-access package adds create-admin, reset-password and list-users (spec §9).
"""
import argparse
import sys

from .config import Settings
from .db import current_revision, database, head_revision, make_engine, run_migrations
from .seed import seed


def cmd_migrate(args, settings) -> int:
    engine = make_engine(settings)
    run_migrations(engine)
    with engine.connect() as connection:
        revision = current_revision(connection)
    print(f'Database schema at revision {revision} (head {head_revision()}).')
    return 0


def cmd_seed_demo(args, settings) -> int:
    _, factory = database(settings)
    with factory() as db:
        seed(db)
    print('Synthetic demo clients are present (seeding is skipped when clients already exist).')
    return 0


COMMANDS = {
    'migrate': (cmd_migrate, 'Apply database migrations.'),
    'seed-demo': (cmd_seed_demo, 'Add synthetic demo clients to an empty database.'),
}


def build_parser():
    parser = argparse.ArgumentParser(prog='python -m app.manage', description='Tik administration')
    sub = parser.add_subparsers(dest='command', required=True)
    for name, (_, help_text) in COMMANDS.items():
        sub.add_parser(name, help=help_text)
    return parser


def main(argv=None, settings=None) -> int:
    args = build_parser().parse_args(argv)
    cfg = (settings or Settings()).prepare()
    handler, _ = COMMANDS[args.command]
    return handler(args, cfg)


if __name__ == '__main__':
    sys.exit(main())
