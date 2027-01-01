"""Alembic: the app runs this at startup; from the command line use `alembic upgrade head`."""
from alembic import context

from pa.config import get_settings
from pa.db import database_url, make_engine
from pa.models import Base

target = Base.metadata


def include_name(name, type_, parent_names):
    return type_ != "table" or name in target.tables  # leave the office's own tables (memory.py) alone


def run(connection) -> None:
    context.configure(connection=connection, target_metadata=target, include_name=include_name,
                      render_as_batch=connection.dialect.name == "sqlite")
    with context.begin_transaction():
        context.run_migrations()


given = context.config.attributes.get("connection")
if given is not None:
    run(given)
else:
    with make_engine(database_url(get_settings())).begin() as conn:
        run(conn)
