"""Alembic environment for Tik.

`app.db.run_migrations` passes an open connection in `config.attributes['connection']`.
From the command line (`alembic -c migrations/alembic.ini …`) the URL comes from `Settings`;
that path does not stamp legacy databases, so prefer `python -m app.manage migrate`.
"""
from alembic import context

from app.db import Base

target_metadata = Base.metadata


def _run(connection):
    context.configure(
        connection=connection,
        target_metadata=target_metadata,
        render_as_batch=True,
        compare_type=True,
    )
    with context.begin_transaction():
        context.run_migrations()


def run_online():
    connection = context.config.attributes.get('connection')
    if connection is not None:
        _run(connection)
        return
    from app.config import Settings
    from app.db import make_engine
    engine = make_engine(Settings().prepare())
    with engine.connect() as connection:
        _run(connection)


if context.is_offline_mode():
    raise SystemExit('Offline SQL generation is not supported; run against a database.')
run_online()
