"""Project lifecycle and dependency wiring.

The CLI and a future desktop application both use these functions. Core engines
never import this package.
"""

from __future__ import annotations

import contextlib
import shutil
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from zenlo import __version__
from zenlo.core.graph.reader import GraphReader
from zenlo.core.storage.budget import StorageManager
from zenlo.core.storage.database import Database, backup_database
from zenlo.core.storage.schema import MIGRATIONS, Migration
from zenlo.foundation.config import (
    PRODUCT_LIMIT_BYTES,
    ProjectConfig,
    default_config,
    load_config,
    render_config,
)
from zenlo.foundation.errors import (
    ConfigError,
    DatabaseError,
    ProjectAlreadyInitializedError,
)
from zenlo.foundation.hashing import utc_now_iso
from zenlo.foundation.paths import (
    CONFIG_FILE_NAME,
    DATABASE_FILE_NAME,
    ZENLO_DIR_NAME,
    find_project_root,
)


@dataclass(slots=True)
class ProjectContext:
    """Everything an application service needs for one project."""

    root: Path
    zenlo_dir: Path
    config: ProjectConfig
    storage: StorageManager
    database: Database
    reader: GraphReader

    @property
    def name(self) -> str:
        return self.config.name

    def close(self) -> None:
        self.database.close()

    def __enter__(self) -> ProjectContext:
        return self

    def __exit__(self, exc_type: object, exc: object, tb: object) -> None:
        self.close()


def _pre_migration_backup(
    storage: StorageManager,
    database_path: Path,
    migrations: Sequence[Migration],
) -> Path | None:
    """Back up an existing database before a forward migration.

    A failed or interrupted migration then has a verified restore point. The
    backup is counted against the hard cap; if it cannot fit, the migration is
    blocked rather than performed without a safety net.
    """
    target_version = max((migration.version for migration in migrations), default=0)
    current_version = Database.on_disk_version(database_path)
    if target_version <= 0 or current_version >= target_version or not database_path.is_file():
        return None
    if database_path.stat().st_size == 0:
        return None

    backup_dir = storage.ensure_dir("backups")
    stamp = utc_now_iso().replace(":", "").replace("-", "")
    destination = backup_dir / f"pre-migration-v{target_version}-{stamp}.db"
    counter = 1
    while destination.exists():
        destination = backup_dir / f"pre-migration-v{target_version}-{stamp}-{counter}.db"
        counter += 1

    estimate = database_path.stat().st_size + storage.size_of("zenlo.db-wal")
    try:
        with storage.reserve(estimate, "pre-migration backup"):
            backup_database(database_path, destination)
        storage.check_budget("pre-migration backup")
    except BaseException:
        destination.unlink(missing_ok=True)
        raise
    return destination


def initialize_project(
    path: str | Path = ".",
    *,
    name: str | None = None,
    limit_bytes: int = PRODUCT_LIMIT_BYTES,
) -> ProjectContext:
    """Create ``.zenlo`` for a project without touching existing source files.

    ``limit_bytes`` exists so tests and constrained machines can request a lower
    cap. Values above 100 MiB are clamped by the storage manager.
    """
    requested_root = Path(path).expanduser()
    root_created = False
    if requested_root.exists():
        if not requested_root.is_dir():
            raise ConfigError(f"project path is not a directory: {requested_root}")
        root = requested_root.resolve()
    else:
        root = requested_root.resolve(strict=False)
        root.mkdir(parents=True, exist_ok=True)
        root_created = True

    zenlo_dir = root / ZENLO_DIR_NAME
    if zenlo_dir.exists():
        raise ProjectAlreadyInitializedError(
            f"ZENLO data already exists at {zenlo_dir}; refusing to overwrite it"
        )

    config = default_config(
        name or root.name or "project",
        zenlo_version=__version__,
        limit_bytes=limit_bytes,
    )
    storage = StorageManager(zenlo_dir, config.limit_bytes)
    database: Database | None = None
    succeeded = False
    try:
        storage.ensure_dir()
        storage.ensure_dir("exports")
        storage.ensure_dir("logs")
        storage.ensure_dir("tmp")
        storage.write_text(
            CONFIG_FILE_NAME,
            render_config(config),
            purpose="write project configuration",
        )

        with storage.reserve(storage.wal_reserve_bytes, "initialize database"):
            database = Database.create(
                zenlo_dir / DATABASE_FILE_NAME,
                max_bytes=storage.database_ceiling(),
            )
            database.set_project(config)
            database.checkpoint()

        storage.check_budget("initialize project")
        storage.purge_temp()
        context = ProjectContext(
            root=root,
            zenlo_dir=zenlo_dir,
            config=config,
            storage=storage,
            database=database,
            reader=GraphReader(database),
        )
        succeeded = True
        return context
    finally:
        if not succeeded:
            if database is not None:
                with contextlib.suppress(Exception):
                    database.close()
            if zenlo_dir.exists():
                shutil.rmtree(zenlo_dir, ignore_errors=True)
            if root_created:
                with contextlib.suppress(OSError):
                    root.rmdir()


def open_project(
    path: str | Path = ".",
    *,
    migrations: Sequence[Migration] | None = None,
    read_only: bool = False,
) -> ProjectContext:
    """Open an initialised project, walking upward when given a subdirectory.

    ``read_only=True`` opens the database with SQLite ``mode=ro`` and skips
    temp purging, backups and migrations, so a referral client (MCP) can never
    modify the project.
    """
    root = find_project_root(path)
    zenlo_dir = root / ZENLO_DIR_NAME
    config = load_config(zenlo_dir / CONFIG_FILE_NAME)
    storage = StorageManager(zenlo_dir, config.limit_bytes)
    database_path = zenlo_dir / DATABASE_FILE_NAME
    if read_only:
        database = Database.open_read_only(database_path)
    else:
        storage.purge_temp()
        active_migrations = tuple(MIGRATIONS if migrations is None else migrations)
        _pre_migration_backup(storage, database_path, active_migrations)
        database = Database.open(
            database_path,
            max_bytes=storage.database_ceiling(),
            migrations=active_migrations,
        )
    try:
        project = database.get_project()
        if project is None:
            raise DatabaseError(f"database at {database_path} has no project record")
        return ProjectContext(
            root=root,
            zenlo_dir=zenlo_dir,
            config=config,
            storage=storage,
            database=database,
            reader=GraphReader(database),
        )
    except BaseException:
        database.close()
        raise
