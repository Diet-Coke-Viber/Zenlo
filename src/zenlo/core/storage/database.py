"""SQLite adapter: schema lifecycle, transactions, integrity, and page limits.

SQLite is the authoritative store. This module owns connections and schema
migrations; it does not parse source or render HTML.
"""

from __future__ import annotations

import os
import sqlite3
from collections.abc import Iterator, Sequence
from contextlib import contextmanager, suppress
from pathlib import Path
from typing import Any

from zenlo.core.storage.schema import MIGRATIONS, Migration
from zenlo.foundation.config import ProjectConfig
from zenlo.foundation.errors import (
    DatabaseError,
    SchemaVersionError,
    StorageBudgetExceeded,
)
from zenlo.foundation.hashing import utc_now_iso


def _is_full_error(error: sqlite3.OperationalError) -> bool:
    message = str(error).lower()
    return "database or disk is full" in message or "database is full" in message


def _sql_statements(sql: str) -> list[str]:
    """Split migration SQL without breaking strings, comments, or triggers."""
    statements: list[str] = []
    buffer: list[str] = []
    for line in sql.splitlines(keepends=True):
        buffer.append(line)
        candidate = "".join(buffer)
        if sqlite3.complete_statement(candidate):
            statements.append(candidate.strip())
            buffer = []
    tail = "".join(buffer).strip()
    if tail:
        statements.append(tail)
    return [statement for statement in statements if statement]


def _readonly_connection(path: Path) -> sqlite3.Connection:
    connection = sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True, timeout=10.0)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA busy_timeout = 10000")
    return connection


def _verify_database_file(path: Path) -> None:
    """Fail unless *path* is a self-consistent SQLite database."""
    try:
        connection = _readonly_connection(path)
        try:
            messages = [str(row[0]) for row in connection.execute("PRAGMA integrity_check")]
            if messages != ["ok"]:
                raise DatabaseError(f"integrity check failed for {path}: {'; '.join(messages)}")
            violations = connection.execute("PRAGMA foreign_key_check").fetchall()
            if violations:
                raise DatabaseError(f"{path} has {len(violations)} foreign key violations")
        finally:
            connection.close()
    except sqlite3.Error as exc:
        raise DatabaseError(f"cannot verify database {path}: {exc}") from exc


def backup_database(source: str | Path, destination: str | Path) -> Path:
    """Create a consistent backup of *source* with SQLite's backup API."""
    source_path = Path(source)
    if not source_path.is_file():
        raise DatabaseError(f"database not found: {source_path}")
    try:
        connection = _readonly_connection(source_path)
    except sqlite3.Error as exc:
        raise DatabaseError(f"cannot open database for backup {source_path}: {exc}") from exc
    try:
        return Database(source_path, connection, migrations=()).backup_to(destination)
    finally:
        connection.close()


def restore_database(
    backup: str | Path,
    target: str | Path,
    *,
    retain_current: bool = True,
) -> Path:
    """Verify *backup* and atomically replace *target* with it.

    A consistent copy of the current database is retained beside the target by
    default. WAL and shared-memory sidecars are removed after the swap so
    SQLite cannot replay stale frames over the restored file.
    """
    backup_path = Path(backup)
    target_path = Path(target)
    if not backup_path.is_file():
        raise DatabaseError(f"backup not found: {backup_path}")
    if backup_path.resolve() == target_path.resolve():
        raise DatabaseError("backup and target must be different files")

    _verify_database_file(backup_path)
    try:
        version = Database.on_disk_version(backup_path)
    except DatabaseError:
        version = 0
    if version > Database.latest_supported_version():
        raise SchemaVersionError(
            f"backup schema version {version} is newer than supported version "
            f"{Database.latest_supported_version()}"
        )

    target_path.parent.mkdir(parents=True, exist_ok=True)
    if retain_current and target_path.is_file():
        stamp = utc_now_iso().replace(":", "").replace("-", "")
        retained = target_path.with_name(f"{target_path.name}.pre-restore-{stamp}")
        backup_database(target_path, retained)

    temp_path = target_path.with_name(f"{target_path.name}.restore-partial")
    temp_path.unlink(missing_ok=True)
    try:
        with backup_path.open("rb") as source, temp_path.open("wb") as output:
            while chunk := source.read(1024 * 1024):
                output.write(chunk)
            output.flush()
            os.fsync(output.fileno())
        os.replace(temp_path, target_path)
    except BaseException:
        temp_path.unlink(missing_ok=True)
        raise
    for suffix in ("-wal", "-shm", "-journal"):
        target_path.with_name(target_path.name + suffix).unlink(missing_ok=True)
    _verify_database_file(target_path)
    return target_path


class Database:
    """A single project database connection."""

    def __init__(
        self,
        path: Path,
        connection: sqlite3.Connection,
        *,
        migrations: Sequence[Migration] | None = None,
    ) -> None:
        self.path = path
        self.connection = connection
        self.migrations = tuple(MIGRATIONS if migrations is None else migrations)
        versions = [migration.version for migration in self.migrations]
        if versions != sorted(set(versions)):
            raise ValueError("migrations must be ordered, unique, and positive")
        self.schema_version = max(versions, default=0)

    # ------------------------------------------------------------------ open
    @classmethod
    def create(
        cls,
        path: str | Path,
        *,
        max_bytes: int | None = None,
        migrations: Sequence[Migration] | None = None,
    ) -> Database:
        """Create a new database and apply every migration."""
        db_path = Path(path)
        if db_path.exists() and db_path.stat().st_size > 0:
            raise DatabaseError(f"refusing to overwrite existing database: {db_path}")
        db_path.parent.mkdir(parents=True, exist_ok=True)
        connection = cls._connect(db_path, create=True)
        database = cls(db_path, connection, migrations=migrations)
        try:
            database._prepare(max_bytes, verify_integrity=True)
            return database
        except BaseException:
            connection.close()
            raise

    @classmethod
    def open(
        cls,
        path: str | Path,
        *,
        max_bytes: int | None = None,
        migrations: Sequence[Migration] | None = None,
    ) -> Database:
        """Open an existing database and verify its schema."""
        db_path = Path(path)
        if not db_path.is_file():
            raise DatabaseError(f"database not found: {db_path}")
        connection = cls._connect(db_path, create=False)
        database = cls(db_path, connection, migrations=migrations)
        try:
            database._prepare(max_bytes, verify_integrity=False)
            return database
        except BaseException:
            connection.close()
            raise

    @classmethod
    def open_read_only(cls, path: str | Path) -> Database:
        """Open an existing database strictly read-only.

        No migrations, no WAL switch, no growth configuration: the file is
        opened with SQLite ``mode=ro`` and the schema is only verified. Used by
        referral surfaces (MCP) that must never modify a project.
        """
        db_path = Path(path)
        if not db_path.is_file():
            raise DatabaseError(f"database not found: {db_path}")
        connection = _readonly_connection(db_path)
        database = cls(db_path, connection)
        try:
            database._verify_schema()
            return database
        except BaseException:
            connection.close()
            raise

    @staticmethod
    def latest_supported_version() -> int:
        return max((migration.version for migration in MIGRATIONS), default=0)

    @staticmethod
    def on_disk_version(path: str | Path) -> int:
        """Read ``PRAGMA user_version`` without creating or migrating the file."""
        db_path = Path(path)
        if not db_path.is_file():
            return 0
        try:
            connection = _readonly_connection(db_path)
            try:
                row = connection.execute("PRAGMA user_version").fetchone()
                return int(row[0]) if row else 0
            finally:
                connection.close()
        except sqlite3.Error as exc:
            raise DatabaseError(f"cannot read schema version from {db_path}: {exc}") from exc

    def backup_to(self, destination: str | Path) -> Path:
        """Write a consistent, verified backup and return its path.

        The destination is written through a partial file and atomically
        renamed, so a failed backup never replaces an older good backup.
        """
        destination_path = Path(destination)
        if destination_path.exists():
            raise DatabaseError(f"refusing to overwrite existing backup: {destination_path}")
        if self.connection.in_transaction:
            raise DatabaseError("cannot back up during an open transaction")
        destination_path.parent.mkdir(parents=True, exist_ok=True)
        temp_path = destination_path.with_name(f"{destination_path.name}.partial")
        temp_path.unlink(missing_ok=True)
        target: sqlite3.Connection | None = None
        try:
            target = sqlite3.connect(str(temp_path), timeout=10.0, isolation_level=None)
            target.execute("PRAGMA journal_mode = DELETE")
            self.connection.backup(target)
            target.close()
            target = None
            _verify_database_file(temp_path)
            with temp_path.open("rb+") as handle:
                os.fsync(handle.fileno())
            os.replace(temp_path, destination_path)
        except sqlite3.Error as exc:
            raise DatabaseError(f"database backup failed: {exc}") from exc
        finally:
            if target is not None:
                with suppress(sqlite3.Error):
                    target.close()
            if temp_path.exists():
                temp_path.unlink(missing_ok=True)
            for suffix in ("-wal", "-shm", "-journal"):
                temp_path.with_name(temp_path.name + suffix).unlink(missing_ok=True)
        return destination_path

    @classmethod
    def _connect(cls, path: Path, *, create: bool) -> sqlite3.Connection:
        try:
            connection = sqlite3.connect(
                str(path),
                timeout=10.0,
                isolation_level=None,
                check_same_thread=True,
            )
        except sqlite3.Error as exc:
            raise DatabaseError(f"cannot open database {path}: {exc}") from exc
        connection.row_factory = sqlite3.Row
        try:
            connection.execute("PRAGMA foreign_keys = ON")
            connection.execute("PRAGMA busy_timeout = 10000")
            connection.execute("PRAGMA temp_store = MEMORY")
            connection.execute("PRAGMA cache_size = -8192")
            connection.execute("PRAGMA trusted_schema = OFF")
            if create:
                connection.execute("PRAGMA auto_vacuum = INCREMENTAL")
            mode = connection.execute("PRAGMA journal_mode = WAL").fetchone()
            if not mode or str(mode[0]).lower() != "wal":
                raise DatabaseError(f"database did not enter WAL mode: {path}")
            connection.execute("PRAGMA synchronous = NORMAL")
            connection.execute("PRAGMA wal_autocheckpoint = 64")
            connection.execute("PRAGMA journal_size_limit = 0")
        except BaseException:
            connection.close()
            raise
        return connection

    def _prepare(self, max_bytes: int | None, *, verify_integrity: bool) -> None:
        """Run startup work and translate SQLite cap failures.

        Schema creation can hit ``max_page_count`` before any application
        transaction exists. Without this translation the caller would receive a
        raw ``sqlite3.OperationalError`` instead of the documented budget error.
        """
        try:
            self._configure_growth(max_bytes)
            self._apply_migrations()
            self._verify_schema()
            if verify_integrity:
                self._verify_integrity()
        except sqlite3.OperationalError as exc:
            if _is_full_error(exc):
                raise StorageBudgetExceeded(
                    requested=max_bytes or 0,
                    available=0,
                    message=(
                        "the project storage cap is too small to create or open the "
                        f"database: {exc}"
                    ),
                ) from exc
            raise DatabaseError(f"database startup failed: {exc}") from exc
        except sqlite3.Error as exc:
            raise DatabaseError(f"database startup failed: {exc}") from exc

    # ------------------------------------------------------------------ schema
    def _table_exists(self, name: str) -> bool:
        row = self.connection.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?", (name,)
        ).fetchone()
        return row is not None

    def _applied_migrations(self) -> dict[int, sqlite3.Row]:
        if not self._table_exists("schema_migrations"):
            return {}
        rows = self.connection.execute(
            "SELECT version, description, applied_at, checksum FROM schema_migrations"
        ).fetchall()
        return {int(row["version"]): row for row in rows}

    def _apply_migrations(self) -> None:
        applied = self._applied_migrations()
        if applied:
            newest = max(applied)
            if newest > self.schema_version:
                raise SchemaVersionError(
                    f"database schema version {newest} is newer than supported version "
                    f"{self.schema_version}; update ZENLO instead of opening it"
                )
        for migration in self.migrations:
            if migration.version in applied:
                row = applied[migration.version]
                if row["checksum"] != migration.checksum:
                    raise SchemaVersionError(
                        f"schema checksum mismatch for version {migration.version}; "
                        "the database was modified by an unknown tool"
                    )
                continue
            self._run_migration(migration)

    def _run_migration(self, migration: Migration) -> None:
        statements = _sql_statements(migration.sql)
        if not statements:
            raise DatabaseError(f"migration {migration.version} contains no SQL")
        self.connection.execute("BEGIN IMMEDIATE")
        try:
            for statement in statements:
                self.connection.execute(statement)
            self.connection.execute(
                "INSERT INTO schema_migrations (version, description, applied_at, checksum) "
                "VALUES (?, ?, ?, ?)",
                (
                    migration.version,
                    migration.description,
                    utc_now_iso(),
                    migration.checksum,
                ),
            )
            self.connection.execute(f"PRAGMA user_version = {int(migration.version)}")
            self.connection.execute("COMMIT")
        except BaseException:
            with suppress(sqlite3.Error):
                self.connection.execute("ROLLBACK")
            raise

    def _verify_schema(self) -> None:
        applied = self._applied_migrations()
        if not applied:
            raise SchemaVersionError("database has no applied schema migrations")
        newest = max(applied)
        if newest != self.schema_version:
            raise SchemaVersionError(
                f"database schema version {newest} does not match required {self.schema_version}"
            )
        required_tables = {
            "project",
            "files",
            "entities",
            "graph_nodes",
            "graph_edges",
            "imports",
            "indexing_runs",
            "index_metadata",
            "schema_migrations",
        }
        missing = sorted(name for name in required_tables if not self._table_exists(name))
        if missing:
            raise SchemaVersionError("database is missing tables: " + ", ".join(missing))

    def _verify_integrity(self) -> None:
        rows = self.connection.execute("PRAGMA quick_check").fetchall()
        messages = [str(row[0]) for row in rows]
        if messages != ["ok"]:
            raise DatabaseError("database quick_check failed: " + "; ".join(messages))
        violations = self.connection.execute("PRAGMA foreign_key_check").fetchall()
        if violations:
            raise DatabaseError(f"database has {len(violations)} foreign key violations")

    def quick_check(self) -> list[str]:
        """Run SQLite's fast integrity check and foreign-key check."""
        rows = self.connection.execute("PRAGMA quick_check").fetchall()
        messages = [str(row[0]) for row in rows]
        violations = self.connection.execute("PRAGMA foreign_key_check").fetchall()
        if violations:
            messages.append(f"{len(violations)} foreign key violations")
        return messages

    def verify_integrity(self) -> list[str]:
        """Run a full integrity check and return SQLite's messages."""
        rows = self.connection.execute("PRAGMA integrity_check").fetchall()
        messages = [str(row[0]) for row in rows]
        violations = self.connection.execute("PRAGMA foreign_key_check").fetchall()
        if violations:
            messages.append(f"{len(violations)} foreign key violations")
        return messages

    # ------------------------------------------------------------------ growth
    def _configure_growth(self, max_bytes: int | None) -> None:
        """Set the absolute maximum logical database size in bytes."""
        if max_bytes is None:
            return
        if max_bytes < 0:
            raise ValueError("max_bytes must not be negative")
        page_size = int(self.connection.execute("PRAGMA page_size").fetchone()[0])
        page_count = int(self.connection.execute("PRAGMA page_count").fetchone()[0])
        target_pages = max(page_count, int(max_bytes) // page_size)
        self.connection.execute(f"PRAGMA max_page_count = {target_pages}")
        actual = int(self.connection.execute("PRAGMA max_page_count").fetchone()[0])
        if actual < page_count:
            raise StorageBudgetExceeded(
                requested=max_bytes,
                available=0,
                message=(
                    f"database already uses {page_count * page_size} bytes, which leaves "
                    "no room under the project storage cap"
                ),
            )

    def set_growth_limit(self, max_bytes: int) -> None:
        """Allow at most *max_bytes* of additional database growth."""
        page_size = int(self.connection.execute("PRAGMA page_size").fetchone()[0])
        page_count = int(self.connection.execute("PRAGMA page_count").fetchone()[0])
        self._configure_growth(page_count * page_size + max(0, max_bytes))

    def set_database_ceiling(self, total_bytes: int) -> None:
        """Set the absolute maximum database size, including existing pages."""
        self._configure_growth(total_bytes)

    def page_usage(self) -> dict[str, int]:
        page_size = int(self.connection.execute("PRAGMA page_size").fetchone()[0])
        page_count = int(self.connection.execute("PRAGMA page_count").fetchone()[0])
        max_pages = int(self.connection.execute("PRAGMA max_page_count").fetchone()[0])
        return {
            "page_size": page_size,
            "page_count": page_count,
            "database_bytes": page_size * page_count,
            "max_pages": max_pages,
            "max_database_bytes": page_size * max_pages,
        }

    # ------------------------------------------------------------------ writes
    @contextmanager
    def transaction(self) -> Iterator[sqlite3.Connection]:
        """Run a multi-row mutation in one immediate transaction."""
        try:
            self.connection.execute("BEGIN IMMEDIATE")
        except sqlite3.Error as exc:
            raise DatabaseError(f"cannot begin transaction: {exc}") from exc
        try:
            yield self.connection
        except BaseException as exc:
            with suppress(sqlite3.Error):
                self.connection.execute("ROLLBACK")
            if isinstance(exc, sqlite3.OperationalError) and _is_full_error(exc):
                raise StorageBudgetExceeded(
                    requested=0,
                    available=0,
                    message="database write hit the project storage cap; transaction rolled back",
                ) from exc
            if isinstance(exc, sqlite3.Error):
                raise DatabaseError(f"database transaction failed: {exc}") from exc
            raise
        else:
            try:
                self.connection.execute("COMMIT")
            except sqlite3.OperationalError as exc:
                with suppress(sqlite3.Error):
                    self.connection.execute("ROLLBACK")
                if _is_full_error(exc):
                    raise StorageBudgetExceeded(
                        requested=0,
                        available=0,
                        message="database commit hit the project storage cap; transaction rolled back",
                    ) from exc
                raise DatabaseError(f"database commit failed: {exc}") from exc

    def checkpoint(self) -> None:
        """Fold the WAL into the database and truncate it."""
        row = self.connection.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()
        if row is not None and int(row[0]) != 0:
            raise DatabaseError(
                "could not checkpoint the write-ahead log; another reader may be active"
            )

    def try_checkpoint(self) -> bool:
        """Best-effort truncating checkpoint; return whether it succeeded."""
        try:
            self.checkpoint()
        except (DatabaseError, sqlite3.Error):
            return False
        return True

    def incremental_vacuum(self) -> None:
        """Reclaim free pages created by a full rebuild."""
        self.connection.execute("PRAGMA incremental_vacuum")

    def set_project(self, config: ProjectConfig) -> None:
        now = utc_now_iso()
        with self.transaction():
            self.connection.execute(
                "INSERT INTO project (id, name, created_at, updated_at, zenlo_version, "
                "storage_limit_bytes) VALUES (1, ?, ?, ?, ?, ?) "
                "ON CONFLICT(id) DO UPDATE SET name = excluded.name, "
                "updated_at = excluded.updated_at, zenlo_version = excluded.zenlo_version, "
                "storage_limit_bytes = excluded.storage_limit_bytes",
                (
                    config.name,
                    config.created_at,
                    now,
                    config.zenlo_version,
                    config.limit_bytes,
                ),
            )

    def touch_project(self) -> None:
        self.connection.execute("UPDATE project SET updated_at = ? WHERE id = 1", (utc_now_iso(),))

    def set_metadata(self, key: str, value: str) -> None:
        self.connection.execute(
            "INSERT INTO index_metadata (key, value, updated_at) VALUES (?, ?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value, "
            "updated_at = excluded.updated_at",
            (key, value, utc_now_iso()),
        )

    # ------------------------------------------------------------------ reads
    def get_project(self) -> dict[str, Any] | None:
        row = self.connection.execute("SELECT * FROM project WHERE id = 1").fetchone()
        return dict(row) if row else None

    def get_metadata(self, key: str) -> str | None:
        row = self.connection.execute(
            "SELECT value FROM index_metadata WHERE key = ?", (key,)
        ).fetchone()
        return str(row["value"]) if row else None

    def scalar(self, sql: str, parameters: Sequence[Any] = ()) -> Any:
        row = self.connection.execute(sql, tuple(parameters)).fetchone()
        return row[0] if row else None

    def query(self, sql: str, parameters: Sequence[Any] = ()) -> list[sqlite3.Row]:
        return list(self.connection.execute(sql, tuple(parameters)).fetchall())

    def table_counts(self) -> dict[str, int]:
        counts: dict[str, int] = {}
        for table in (
            "files",
            "entities",
            "imports",
            "graph_nodes",
            "graph_edges",
            "indexing_runs",
        ):
            counts[table] = int(self.scalar(f"SELECT COUNT(*) FROM {table}") or 0)
        return counts

    def last_indexing_run(self) -> dict[str, Any] | None:
        row = self.connection.execute(
            "SELECT * FROM indexing_runs ORDER BY id DESC LIMIT 1"
        ).fetchone()
        return dict(row) if row else None

    def schema_info(self) -> dict[str, Any]:
        applied = self._applied_migrations()
        return {
            "version": max(applied) if applied else 0,
            "required_version": self.schema_version,
            "migrations": [
                {
                    "version": int(row["version"]),
                    "description": row["description"],
                    "applied_at": row["applied_at"],
                }
                for row in sorted(applied.values(), key=lambda item: int(item["version"]))
            ],
        }

    # ------------------------------------------------------------------ close
    def close(self) -> None:
        try:
            self.checkpoint()
        except (DatabaseError, sqlite3.Error):
            pass
        finally:
            with suppress(sqlite3.Error):
                self.connection.close()

    def __enter__(self) -> Database:
        return self

    def __exit__(self, exc_type: object, exc: object, tb: object) -> None:
        self.close()
