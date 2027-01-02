"""The shared database: SQLite by default, PostgreSQL by setting DATABASE_URL.

The tables are made and changed only by the Alembic migrations in migrations/, which run at startup.
"""
from __future__ import annotations

import sqlite3
import time
from pathlib import Path

from alembic import command
from alembic.config import Config
from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory
from sqlalchemy import Engine, create_engine, event
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from .config import ROOT, Settings


def database_url(settings: Settings) -> str:
    url = settings.database_url
    if not url:
        return f"sqlite:///{Path(settings.db_path).as_posix()}"  # the same file as the office's own memory
    for prefix in ("postgres://", "postgresql://"):  # the form hosting providers hand out
        if url.startswith(prefix):
            return "postgresql+psycopg://" + url[len(prefix):]
    return url


def make_engine(url: str) -> Engine:
    parsed = make_url(url)
    if parsed.get_backend_name() != "sqlite":
        return create_engine(url, pool_pre_ping=True)
    options: dict = {"connect_args": {"check_same_thread": False, "timeout": 15}}
    if parsed.database in (None, "", ":memory:"):
        options["poolclass"] = StaticPool  # tests: every session must see the one in-memory database
    else:
        Path(parsed.database).parent.mkdir(parents=True, exist_ok=True)
    engine = create_engine(url, **options)

    @event.listens_for(engine, "connect")
    def _foreign_keys(connection, _record) -> None:
        connection.execute("PRAGMA foreign_keys=ON")  # SQLite ignores foreign keys unless asked

    return engine


KEEP_BACKUPS = 5


def backup(engine: Engine, config: Config) -> Path | None:
    """A copy of a SQLite file before its tables are changed. PostgreSQL has its provider's own backups."""
    if engine.dialect.name != "sqlite" or engine.url.database in (None, "", ":memory:"):
        return None
    with engine.connect() as connection:
        now = MigrationContext.configure(connection).get_current_revision()
        if now is None or now == ScriptDirectory.from_config(config).get_current_head():
            return None   # new and empty, or nothing will change
        file = Path(engine.url.database)
        folder = file.parent / "backups"
        folder.mkdir(exist_ok=True)
        copy = folder / f"{file.stem}-before-update-{now}-{time.strftime('%Y%m%d-%H%M%S')}.sqlite3"
        target = sqlite3.connect(copy)
        try:   # SQLite's own way: right even while something is being written
            connection.connection.driver_connection.backup(target)
        finally:
            target.close()
    for old in sorted(folder.glob(f"{file.stem}-before-update-*.sqlite3"), key=lambda p: p.stat().st_mtime)[:-KEEP_BACKUPS]:
        old.unlink()
    return copy


def migrate(engine: Engine) -> None:
    config = Config()
    config.set_main_option("script_location", (ROOT / "migrations").as_posix().replace("%", "%%"))
    backup(engine, config)
    with engine.begin() as connection:
        config.attributes["connection"] = connection
        command.upgrade(config, "head")


def open_database(settings: Settings) -> sessionmaker[Session]:
    engine = make_engine(database_url(settings))
    migrate(engine)
    return sessionmaker(engine, expire_on_commit=False)
