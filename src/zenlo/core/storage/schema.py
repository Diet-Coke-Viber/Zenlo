"""SQLite schema version 1.

Design notes:

* ``files``, ``entities``, and ``imports`` hold extracted code facts.
* ``graph_nodes`` assigns stable public identities to graph participants and
  references the code facts they represent. The small amount of duplication
  (kind/label) is deliberate: graph queries and the exporter must not need
  unions across three tables.
* ``graph_edges`` is the only relationship representation used for traversal.
* Every persisted fact carries provenance and the extractor version.
"""

from __future__ import annotations

from dataclasses import dataclass

from zenlo.foundation.hashing import sha256_bytes

SCHEMA_VERSION = 5


@dataclass(frozen=True, slots=True)
class Migration:
    version: int
    description: str
    sql: str

    @property
    def checksum(self) -> str:
        return sha256_bytes(self.sql.encode("utf-8"))


SCHEMA_V1 = """
CREATE TABLE schema_migrations (
    version INTEGER PRIMARY KEY,
    description TEXT NOT NULL,
    applied_at TEXT NOT NULL,
    checksum TEXT NOT NULL
);

CREATE TABLE project (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    name TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    zenlo_version TEXT NOT NULL,
    storage_limit_bytes INTEGER NOT NULL CHECK (storage_limit_bytes > 0)
);

CREATE TABLE files (
    id INTEGER PRIMARY KEY,
    path TEXT NOT NULL UNIQUE,
    language TEXT NOT NULL,
    size_bytes INTEGER NOT NULL CHECK (size_bytes >= 0),
    content_hash TEXT NOT NULL,
    mtime_ns INTEGER,
    parse_status TEXT NOT NULL CHECK (parse_status IN ('ok', 'warning', 'error')),
    parse_error TEXT,
    indexed_at TEXT NOT NULL
);

CREATE INDEX idx_files_language ON files(language);

CREATE TABLE entities (
    id INTEGER PRIMARY KEY,
    file_id INTEGER NOT NULL REFERENCES files(id) ON DELETE CASCADE,
    parent_entity_id INTEGER REFERENCES entities(id) ON DELETE CASCADE,
    kind TEXT NOT NULL CHECK (kind IN ('class', 'function', 'method')),
    name TEXT NOT NULL,
    qualified_name TEXT NOT NULL,
    start_line INTEGER NOT NULL CHECK (start_line >= 1),
    start_column INTEGER NOT NULL CHECK (start_column >= 1),
    end_line INTEGER NOT NULL CHECK (end_line >= 1),
    end_column INTEGER NOT NULL CHECK (end_column >= 1),
    is_async INTEGER NOT NULL DEFAULT 0 CHECK (is_async IN (0, 1)),
    origin TEXT NOT NULL CHECK (origin IN ('extracted', 'declared', 'inferred', 'imported')),
    verification TEXT NOT NULL CHECK (verification IN ('unverified', 'verified', 'rejected')),
    confidence REAL NOT NULL CHECK (confidence >= 0.0 AND confidence <= 1.0),
    extractor TEXT NOT NULL,
    extractor_version TEXT NOT NULL,
    UNIQUE (file_id, qualified_name, kind)
);

CREATE INDEX idx_entities_file ON entities(file_id);
CREATE INDEX idx_entities_kind_name ON entities(kind, name);
CREATE INDEX idx_entities_parent ON entities(parent_entity_id);

CREATE TABLE graph_nodes (
    id INTEGER PRIMARY KEY,
    public_id TEXT NOT NULL UNIQUE,
    kind TEXT NOT NULL CHECK (kind IN ('file', 'class', 'function', 'method', 'module')),
    label TEXT NOT NULL,
    file_id INTEGER REFERENCES files(id) ON DELETE CASCADE,
    entity_id INTEGER REFERENCES entities(id) ON DELETE CASCADE,
    module_name TEXT,
    metadata_json TEXT NOT NULL DEFAULT '{}',
    origin TEXT NOT NULL CHECK (origin IN ('extracted', 'declared', 'inferred', 'imported')),
    verification TEXT NOT NULL CHECK (verification IN ('unverified', 'verified', 'rejected')),
    confidence REAL NOT NULL CHECK (confidence >= 0.0 AND confidence <= 1.0),
    extractor TEXT NOT NULL,
    extractor_version TEXT NOT NULL,
    created_at TEXT NOT NULL,
    CHECK (
        (kind IN ('class', 'function', 'method') AND entity_id IS NOT NULL)
        OR (kind IN ('file', 'module') AND entity_id IS NULL)
    ),
    CHECK (kind <> 'file' OR file_id IS NOT NULL)
);

CREATE UNIQUE INDEX idx_graph_nodes_entity
    ON graph_nodes(entity_id) WHERE entity_id IS NOT NULL;
CREATE INDEX idx_graph_nodes_kind ON graph_nodes(kind);
CREATE INDEX idx_graph_nodes_file ON graph_nodes(file_id);

CREATE TABLE imports (
    id INTEGER PRIMARY KEY,
    file_id INTEGER NOT NULL REFERENCES files(id) ON DELETE CASCADE,
    module TEXT NOT NULL,
    imported_name TEXT,
    alias TEXT,
    is_from INTEGER NOT NULL CHECK (is_from IN (0, 1)),
    level INTEGER NOT NULL DEFAULT 0 CHECK (level >= 0),
    start_line INTEGER NOT NULL CHECK (start_line >= 1),
    start_column INTEGER NOT NULL CHECK (start_column >= 1),
    end_line INTEGER NOT NULL CHECK (end_line >= 1),
    end_column INTEGER NOT NULL CHECK (end_column >= 1),
    resolution TEXT NOT NULL CHECK (resolution IN ('resolved', 'external', 'unresolved')),
    resolved_module_node_id INTEGER REFERENCES graph_nodes(id) ON DELETE SET NULL,
    resolved_entity_id INTEGER REFERENCES entities(id) ON DELETE SET NULL,
    origin TEXT NOT NULL CHECK (origin IN ('extracted', 'declared', 'inferred', 'imported')),
    verification TEXT NOT NULL CHECK (verification IN ('unverified', 'verified', 'rejected')),
    confidence REAL NOT NULL CHECK (confidence >= 0.0 AND confidence <= 1.0),
    extractor TEXT NOT NULL,
    extractor_version TEXT NOT NULL,
    UNIQUE (file_id, module, imported_name, alias, start_line, start_column)
);

CREATE INDEX idx_imports_file ON imports(file_id);
CREATE INDEX idx_imports_module ON imports(module);
CREATE INDEX idx_imports_resolution ON imports(resolution);

CREATE TABLE graph_edges (
    id INTEGER PRIMARY KEY,
    source_node_id INTEGER NOT NULL REFERENCES graph_nodes(id) ON DELETE CASCADE,
    target_node_id INTEGER NOT NULL REFERENCES graph_nodes(id) ON DELETE CASCADE,
    kind TEXT NOT NULL CHECK (kind IN ('contains', 'defines_module', 'imports', 'imports_symbol')),
    import_id INTEGER REFERENCES imports(id) ON DELETE SET NULL,
    file_id INTEGER REFERENCES files(id) ON DELETE CASCADE,
    start_line INTEGER NOT NULL CHECK (start_line >= 1),
    start_column INTEGER NOT NULL CHECK (start_column >= 1),
    end_line INTEGER CHECK (end_line >= 1),
    end_column INTEGER CHECK (end_column >= 1),
    metadata_json TEXT NOT NULL DEFAULT '{}',
    origin TEXT NOT NULL CHECK (origin IN ('extracted', 'declared', 'inferred', 'imported')),
    verification TEXT NOT NULL CHECK (verification IN ('unverified', 'verified', 'rejected')),
    confidence REAL NOT NULL CHECK (confidence >= 0.0 AND confidence <= 1.0),
    extractor TEXT NOT NULL,
    extractor_version TEXT NOT NULL,
    created_at TEXT NOT NULL,
    CHECK (source_node_id <> target_node_id),
    UNIQUE (source_node_id, target_node_id, kind, start_line, start_column)
);

CREATE INDEX idx_graph_edges_source ON graph_edges(source_node_id);
CREATE INDEX idx_graph_edges_target ON graph_edges(target_node_id);
CREATE INDEX idx_graph_edges_kind ON graph_edges(kind);
CREATE INDEX idx_graph_edges_file ON graph_edges(file_id);

CREATE TABLE indexing_runs (
    id INTEGER PRIMARY KEY,
    started_at TEXT NOT NULL,
    finished_at TEXT,
    status TEXT NOT NULL CHECK (status IN ('running', 'completed', 'failed')),
    files_seen INTEGER NOT NULL DEFAULT 0 CHECK (files_seen >= 0),
    files_parsed INTEGER NOT NULL DEFAULT 0 CHECK (files_parsed >= 0),
    files_failed INTEGER NOT NULL DEFAULT 0 CHECK (files_failed >= 0),
    entities_found INTEGER NOT NULL DEFAULT 0 CHECK (entities_found >= 0),
    imports_found INTEGER NOT NULL DEFAULT 0 CHECK (imports_found >= 0),
    nodes_written INTEGER NOT NULL DEFAULT 0 CHECK (nodes_written >= 0),
    edges_written INTEGER NOT NULL DEFAULT 0 CHECK (edges_written >= 0),
    error TEXT
);

CREATE TABLE index_metadata (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

INSERT INTO index_metadata (key, value, updated_at)
VALUES ('extractor.fingerprint', 'tree-sitter-python:0.25.x', strftime('%Y-%m-%dT%H:%M:%SZ', 'now'));
"""


SCHEMA_V2 = """
-- Widen kind vocabularies for Batch 3B languages/structured formats.
-- legacy_alter_table keeps FK references pointing at the original table names.
PRAGMA legacy_alter_table = ON;

ALTER TABLE entities RENAME TO entities_v1;
CREATE TABLE entities (
    id INTEGER PRIMARY KEY,
    file_id INTEGER NOT NULL REFERENCES files(id) ON DELETE CASCADE,
    parent_entity_id INTEGER REFERENCES entities(id) ON DELETE CASCADE,
    kind TEXT NOT NULL,
    name TEXT NOT NULL,
    qualified_name TEXT NOT NULL,
    start_line INTEGER NOT NULL CHECK (start_line >= 1),
    start_column INTEGER NOT NULL CHECK (start_column >= 1),
    end_line INTEGER NOT NULL CHECK (end_line >= 1),
    end_column INTEGER NOT NULL CHECK (end_column >= 1),
    is_async INTEGER NOT NULL DEFAULT 0 CHECK (is_async IN (0, 1)),
    origin TEXT NOT NULL CHECK (origin IN ('extracted', 'declared', 'inferred', 'imported')),
    verification TEXT NOT NULL CHECK (verification IN ('unverified', 'verified', 'rejected')),
    confidence REAL NOT NULL CHECK (confidence >= 0.0 AND confidence <= 1.0),
    extractor TEXT NOT NULL,
    extractor_version TEXT NOT NULL,
    UNIQUE (file_id, qualified_name, kind)
);
INSERT INTO entities SELECT * FROM entities_v1;

ALTER TABLE graph_nodes RENAME TO graph_nodes_v1;
CREATE TABLE graph_nodes (
    id INTEGER PRIMARY KEY,
    public_id TEXT NOT NULL UNIQUE,
    kind TEXT NOT NULL,
    label TEXT NOT NULL,
    file_id INTEGER REFERENCES files(id) ON DELETE CASCADE,
    entity_id INTEGER REFERENCES entities(id) ON DELETE CASCADE,
    module_name TEXT,
    metadata_json TEXT NOT NULL DEFAULT '{}',
    origin TEXT NOT NULL CHECK (origin IN ('extracted', 'declared', 'inferred', 'imported')),
    verification TEXT NOT NULL CHECK (verification IN ('unverified', 'verified', 'rejected')),
    confidence REAL NOT NULL CHECK (confidence >= 0.0 AND confidence <= 1.0),
    extractor TEXT NOT NULL,
    extractor_version TEXT NOT NULL,
    created_at TEXT NOT NULL,
    CHECK (
        (kind IN ('class', 'function', 'method', 'interface', 'enum', 'type', 'namespace',
                  'key', 'value', 'array', 'heading') AND entity_id IS NOT NULL)
        OR (kind IN ('file', 'module') AND entity_id IS NULL)
    ),
    CHECK (kind <> 'file' OR file_id IS NOT NULL)
);
INSERT INTO graph_nodes SELECT * FROM graph_nodes_v1;

ALTER TABLE imports RENAME TO imports_v1;
CREATE TABLE imports (
    id INTEGER PRIMARY KEY,
    file_id INTEGER NOT NULL REFERENCES files(id) ON DELETE CASCADE,
    module TEXT NOT NULL,
    imported_name TEXT,
    alias TEXT,
    is_from INTEGER NOT NULL CHECK (is_from IN (0, 1)),
    level INTEGER NOT NULL DEFAULT 0 CHECK (level >= 0),
    start_line INTEGER NOT NULL CHECK (start_line >= 1),
    start_column INTEGER NOT NULL CHECK (start_column >= 1),
    end_line INTEGER NOT NULL CHECK (end_line >= 1),
    end_column INTEGER NOT NULL CHECK (end_column >= 1),
    resolution TEXT NOT NULL CHECK (resolution IN ('resolved', 'external', 'unresolved')),
    resolved_module_node_id INTEGER REFERENCES graph_nodes(id) ON DELETE SET NULL,
    resolved_entity_id INTEGER REFERENCES entities(id) ON DELETE SET NULL,
    origin TEXT NOT NULL CHECK (origin IN ('extracted', 'declared', 'inferred', 'imported')),
    verification TEXT NOT NULL CHECK (verification IN ('unverified', 'verified', 'rejected')),
    confidence REAL NOT NULL CHECK (confidence >= 0.0 AND confidence <= 1.0),
    extractor TEXT NOT NULL,
    extractor_version TEXT NOT NULL,
    UNIQUE (file_id, module, imported_name, alias, start_line, start_column)
);
INSERT INTO imports SELECT * FROM imports_v1;

ALTER TABLE graph_edges RENAME TO graph_edges_v1;
CREATE TABLE graph_edges (
    id INTEGER PRIMARY KEY,
    source_node_id INTEGER NOT NULL REFERENCES graph_nodes(id) ON DELETE CASCADE,
    target_node_id INTEGER NOT NULL REFERENCES graph_nodes(id) ON DELETE CASCADE,
    kind TEXT NOT NULL CHECK (kind IN ('contains', 'defines_module', 'imports', 'imports_symbol',
        'exports', 'calls', 'inherits', 'implements', 'references_type', 'references_symbol')),
    import_id INTEGER REFERENCES imports(id) ON DELETE SET NULL,
    file_id INTEGER REFERENCES files(id) ON DELETE CASCADE,
    start_line INTEGER NOT NULL CHECK (start_line >= 1),
    start_column INTEGER NOT NULL CHECK (start_column >= 1),
    end_line INTEGER CHECK (end_line >= 1),
    end_column INTEGER CHECK (end_column >= 1),
    metadata_json TEXT NOT NULL DEFAULT '{}',
    origin TEXT NOT NULL CHECK (origin IN ('extracted', 'declared', 'inferred', 'imported')),
    verification TEXT NOT NULL CHECK (verification IN ('unverified', 'verified', 'rejected')),
    confidence REAL NOT NULL CHECK (confidence >= 0.0 AND confidence <= 1.0),
    extractor TEXT NOT NULL,
    extractor_version TEXT NOT NULL,
    created_at TEXT NOT NULL,
    CHECK (source_node_id <> target_node_id),
    UNIQUE (source_node_id, target_node_id, kind, start_line, start_column)
);
INSERT INTO graph_edges SELECT * FROM graph_edges_v1;
-- All source rows have been copied; drop temporaries in dependency order.
DROP TABLE graph_edges_v1;
DROP TABLE imports_v1;
DROP TABLE graph_nodes_v1;
DROP TABLE entities_v1;

-- Rebuild indexes after temporary tables are gone.
CREATE INDEX idx_entities_file ON entities(file_id);
CREATE INDEX idx_entities_kind_name ON entities(kind, name);
CREATE INDEX idx_entities_parent ON entities(parent_entity_id);
CREATE UNIQUE INDEX idx_graph_nodes_entity ON graph_nodes(entity_id) WHERE entity_id IS NOT NULL;
CREATE INDEX idx_graph_nodes_kind ON graph_nodes(kind);
CREATE INDEX idx_graph_nodes_file ON graph_nodes(file_id);
CREATE INDEX idx_imports_file ON imports(file_id);
CREATE INDEX idx_imports_module ON imports(module);
CREATE INDEX idx_imports_resolution ON imports(resolution);
CREATE INDEX idx_graph_edges_source ON graph_edges(source_node_id);
CREATE INDEX idx_graph_edges_target ON graph_edges(target_node_id);
CREATE INDEX idx_graph_edges_kind ON graph_edges(kind);
CREATE INDEX idx_graph_edges_file ON graph_edges(file_id);
PRAGMA legacy_alter_table = OFF;

CREATE VIRTUAL TABLE IF NOT EXISTS search_docs USING fts5(
    public_id UNINDEXED, title, body, tokenize = 'unicode61'
);
INSERT OR REPLACE INTO index_metadata (key, value, updated_at)
VALUES ('extractor.fingerprint', 'tree-sitter + zenlo structured adapters 0.2', strftime('%Y-%m-%dT%H:%M:%SZ', 'now'));
"""


SCHEMA_V3 = """
-- Widen node/edge kind vocabularies for deeper project information.
-- All copies complete before temporary tables are dropped; indexes rebuilt after.
PRAGMA legacy_alter_table = ON;
ALTER TABLE graph_nodes RENAME TO graph_nodes_v2;
ALTER TABLE graph_edges RENAME TO graph_edges_v2;
ALTER TABLE imports RENAME TO imports_v2;

CREATE TABLE graph_nodes (
    id INTEGER PRIMARY KEY,
    public_id TEXT NOT NULL UNIQUE,
    kind TEXT NOT NULL,
    label TEXT NOT NULL,
    file_id INTEGER REFERENCES files(id) ON DELETE CASCADE,
    entity_id INTEGER REFERENCES entities(id) ON DELETE CASCADE,
    module_name TEXT,
    metadata_json TEXT NOT NULL DEFAULT '{}',
    origin TEXT NOT NULL CHECK (origin IN ('extracted', 'declared', 'inferred', 'imported')),
    verification TEXT NOT NULL CHECK (verification IN ('unverified', 'verified', 'rejected')),
    confidence REAL NOT NULL CHECK (confidence >= 0.0 AND confidence <= 1.0),
    extractor TEXT NOT NULL,
    extractor_version TEXT NOT NULL,
    created_at TEXT NOT NULL,
    CHECK (
        (kind IN ('class', 'function', 'method', 'interface', 'enum', 'type', 'namespace',
                  'key', 'value', 'array', 'heading', 'dependency') AND entity_id IS NOT NULL)
        OR (kind IN ('file', 'module') AND entity_id IS NULL)
    ),
    CHECK (kind <> 'file' OR file_id IS NOT NULL)
);
INSERT INTO graph_nodes SELECT * FROM graph_nodes_v2;

CREATE TABLE imports (
    id INTEGER PRIMARY KEY,
    file_id INTEGER NOT NULL REFERENCES files(id) ON DELETE CASCADE,
    module TEXT NOT NULL,
    imported_name TEXT,
    alias TEXT,
    is_from INTEGER NOT NULL CHECK (is_from IN (0, 1)),
    level INTEGER NOT NULL DEFAULT 0 CHECK (level >= 0),
    start_line INTEGER NOT NULL CHECK (start_line >= 1),
    start_column INTEGER NOT NULL CHECK (start_column >= 1),
    end_line INTEGER NOT NULL CHECK (end_line >= 1),
    end_column INTEGER NOT NULL CHECK (end_column >= 1),
    resolution TEXT NOT NULL CHECK (resolution IN ('resolved', 'external', 'unresolved')),
    resolved_module_node_id INTEGER REFERENCES graph_nodes(id) ON DELETE SET NULL,
    resolved_entity_id INTEGER REFERENCES entities(id) ON DELETE SET NULL,
    origin TEXT NOT NULL CHECK (origin IN ('extracted', 'declared', 'inferred', 'imported')),
    verification TEXT NOT NULL CHECK (verification IN ('unverified', 'verified', 'rejected')),
    confidence REAL NOT NULL CHECK (confidence >= 0.0 AND confidence <= 1.0),
    extractor TEXT NOT NULL,
    extractor_version TEXT NOT NULL,
    UNIQUE (file_id, module, imported_name, alias, start_line, start_column)
);
INSERT INTO imports SELECT * FROM imports_v2;

CREATE TABLE graph_edges (
    id INTEGER PRIMARY KEY,
    source_node_id INTEGER NOT NULL REFERENCES graph_nodes(id) ON DELETE CASCADE,
    target_node_id INTEGER NOT NULL REFERENCES graph_nodes(id) ON DELETE CASCADE,
    kind TEXT NOT NULL CHECK (kind IN ('contains', 'defines_module', 'imports',
        'imports_symbol', 'exports', 'calls', 'inherits', 'implements',
        'references_type', 'references_symbol', 're_exports',
        'declares_dependency', 'documents', 'tests', 'configures',
        'uses_component', 'references_config', 'references')),
    import_id INTEGER REFERENCES imports(id) ON DELETE SET NULL,
    file_id INTEGER REFERENCES files(id) ON DELETE CASCADE,
    start_line INTEGER NOT NULL CHECK (start_line >= 1),
    start_column INTEGER NOT NULL CHECK (start_column >= 1),
    end_line INTEGER CHECK (end_line >= 1),
    end_column INTEGER CHECK (end_column >= 1),
    metadata_json TEXT NOT NULL DEFAULT '{}',
    origin TEXT NOT NULL CHECK (origin IN ('extracted', 'declared', 'inferred', 'imported')),
    verification TEXT NOT NULL CHECK (verification IN ('unverified', 'verified', 'rejected')),
    confidence REAL NOT NULL CHECK (confidence >= 0.0 AND confidence <= 1.0),
    extractor TEXT NOT NULL,
    extractor_version TEXT NOT NULL,
    created_at TEXT NOT NULL,
    CHECK (source_node_id <> target_node_id),
    UNIQUE (source_node_id, target_node_id, kind, start_line, start_column)
);
INSERT INTO graph_edges SELECT * FROM graph_edges_v2;

DROP TABLE graph_edges_v2;
DROP TABLE imports_v2;
DROP TABLE graph_nodes_v2;
PRAGMA legacy_alter_table = OFF;
CREATE UNIQUE INDEX idx_graph_nodes_entity ON graph_nodes(entity_id) WHERE entity_id IS NOT NULL;
CREATE INDEX idx_graph_nodes_kind ON graph_nodes(kind);
CREATE INDEX idx_graph_nodes_file ON graph_nodes(file_id);
CREATE INDEX idx_graph_edges_source ON graph_edges(source_node_id);
CREATE INDEX idx_graph_edges_target ON graph_edges(target_node_id);
CREATE INDEX idx_graph_edges_kind ON graph_edges(kind);
CREATE INDEX idx_graph_edges_file ON graph_edges(file_id);
CREATE INDEX idx_imports_file ON imports(file_id);
CREATE INDEX idx_imports_module ON imports(module);
CREATE INDEX idx_imports_resolution ON imports(resolution);
"""


SCHEMA_V4 = """
-- Cached parse results for incremental indexing. No graph duplication: this is
-- a serialised adapter output, derived and rebuildable from source.
CREATE TABLE IF NOT EXISTS file_snapshots (
    file_id INTEGER PRIMARY KEY REFERENCES files(id) ON DELETE CASCADE,
    content_hash TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_file_snapshots_hash ON file_snapshots(content_hash);
"""


SCHEMA_V5 = """
-- Project memory: authoritative, human-supplied or explicitly imported project
-- knowledge. Stored in the same SQLite database; compact append-only audit
-- history; no graph snapshots are duplicated.
PRAGMA legacy_alter_table = ON;
ALTER TABLE graph_nodes RENAME TO graph_nodes_v4;
ALTER TABLE graph_edges RENAME TO graph_edges_v4;
ALTER TABLE imports RENAME TO imports_v4;

CREATE TABLE graph_nodes (
    id INTEGER PRIMARY KEY,
    public_id TEXT NOT NULL UNIQUE,
    kind TEXT NOT NULL,
    label TEXT NOT NULL,
    file_id INTEGER REFERENCES files(id) ON DELETE CASCADE,
    entity_id INTEGER REFERENCES entities(id) ON DELETE CASCADE,
    module_name TEXT,
    metadata_json TEXT NOT NULL DEFAULT '{}',
    origin TEXT NOT NULL CHECK (origin IN ('extracted', 'declared', 'inferred', 'imported')),
    verification TEXT NOT NULL CHECK (verification IN ('unverified', 'verified', 'rejected')),
    confidence REAL NOT NULL CHECK (confidence >= 0.0 AND confidence <= 1.0),
    extractor TEXT NOT NULL,
    extractor_version TEXT NOT NULL,
    created_at TEXT NOT NULL,
    CHECK (
        (kind IN ('class', 'function', 'method', 'interface', 'enum', 'type', 'namespace',
                  'key', 'value', 'array', 'heading', 'dependency') AND entity_id IS NOT NULL)
        OR (kind IN ('file', 'module', 'requirement','decision','constraint','task','verification') AND entity_id IS NULL)
    ),
    CHECK (kind <> 'file' OR file_id IS NOT NULL)
);
INSERT INTO graph_nodes SELECT * FROM graph_nodes_v4;

CREATE TABLE imports (
    id INTEGER PRIMARY KEY,
    file_id INTEGER NOT NULL REFERENCES files(id) ON DELETE CASCADE,
    module TEXT NOT NULL,
    imported_name TEXT,
    alias TEXT,
    is_from INTEGER NOT NULL CHECK (is_from IN (0, 1)),
    level INTEGER NOT NULL DEFAULT 0 CHECK (level >= 0),
    start_line INTEGER NOT NULL CHECK (start_line >= 1),
    start_column INTEGER NOT NULL CHECK (start_column >= 1),
    end_line INTEGER NOT NULL CHECK (end_line >= 1),
    end_column INTEGER NOT NULL CHECK (end_column >= 1),
    resolution TEXT NOT NULL CHECK (resolution IN ('resolved', 'external', 'unresolved')),
    resolved_module_node_id INTEGER REFERENCES graph_nodes(id) ON DELETE SET NULL,
    resolved_entity_id INTEGER REFERENCES entities(id) ON DELETE SET NULL,
    origin TEXT NOT NULL CHECK (origin IN ('extracted', 'declared', 'inferred', 'imported')),
    verification TEXT NOT NULL CHECK (verification IN ('unverified', 'verified', 'rejected')),
    confidence REAL NOT NULL CHECK (confidence >= 0.0 AND confidence <= 1.0),
    extractor TEXT NOT NULL,
    extractor_version TEXT NOT NULL,
    UNIQUE (file_id, module, imported_name, alias, start_line, start_column)
);
INSERT INTO imports SELECT * FROM imports_v4;

CREATE TABLE graph_edges (
    id INTEGER PRIMARY KEY,
    source_node_id INTEGER NOT NULL REFERENCES graph_nodes(id) ON DELETE CASCADE,
    target_node_id INTEGER NOT NULL REFERENCES graph_nodes(id) ON DELETE CASCADE,
    kind TEXT NOT NULL CHECK (kind IN ('contains', 'defines_module', 'imports',
        'imports_symbol', 'exports', 'calls', 'inherits', 'implements',
        'references_type', 'references_symbol', 're_exports',
        'declares_dependency', 'documents', 'tests', 'configures',
        'uses_component', 'references_config', 'references', 'requirement_parent','requirement_child','requirement_related','requirement_implemented_by','requirement_verified_by','decision_affects','decision_supersedes','constraint_applies_to','task_implements','task_requires','verification_checks','verification_evidence','memory_references_code')),
    import_id INTEGER REFERENCES imports(id) ON DELETE SET NULL,
    file_id INTEGER REFERENCES files(id) ON DELETE CASCADE,
    start_line INTEGER NOT NULL CHECK (start_line >= 1),
    start_column INTEGER NOT NULL CHECK (start_column >= 1),
    end_line INTEGER CHECK (end_line >= 1),
    end_column INTEGER CHECK (end_column >= 1),
    metadata_json TEXT NOT NULL DEFAULT '{}',
    origin TEXT NOT NULL CHECK (origin IN ('extracted', 'declared', 'inferred', 'imported')),
    verification TEXT NOT NULL CHECK (verification IN ('unverified', 'verified', 'rejected')),
    confidence REAL NOT NULL CHECK (confidence >= 0.0 AND confidence <= 1.0),
    extractor TEXT NOT NULL,
    extractor_version TEXT NOT NULL,
    created_at TEXT NOT NULL,
    CHECK (source_node_id <> target_node_id),
    UNIQUE (source_node_id, target_node_id, kind, start_line, start_column)
);
INSERT INTO graph_edges SELECT * FROM graph_edges_v4;

DROP TABLE graph_edges_v4;
DROP TABLE imports_v4;
DROP TABLE graph_nodes_v4;
PRAGMA legacy_alter_table = OFF;
CREATE UNIQUE INDEX idx_graph_nodes_entity ON graph_nodes(entity_id) WHERE entity_id IS NOT NULL;
CREATE INDEX idx_graph_nodes_kind ON graph_nodes(kind);
CREATE INDEX idx_graph_nodes_file ON graph_nodes(file_id);
CREATE INDEX idx_graph_edges_source ON graph_edges(source_node_id);
CREATE INDEX idx_graph_edges_target ON graph_edges(target_node_id);
CREATE INDEX idx_graph_edges_kind ON graph_edges(kind);
CREATE INDEX idx_graph_edges_file ON graph_edges(file_id);
CREATE INDEX idx_imports_file ON imports(file_id);
CREATE INDEX idx_imports_module ON imports(module);
CREATE INDEX idx_imports_resolution ON imports(resolution);

CREATE TABLE memory_items (
    id INTEGER PRIMARY KEY,
    public_id TEXT NOT NULL UNIQUE,
    kind TEXT NOT NULL CHECK (kind IN ('requirement','decision','constraint','task','verification')),
    title TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL,
    priority TEXT,
    parent_public_id TEXT,
    origin TEXT NOT NULL CHECK (origin IN ('USER_SUPPLIED','USER_APPROVED','IMPORTED','EXTRACTED','INFERRED')),
    approval TEXT NOT NULL DEFAULT 'unapproved'
        CHECK (approval IN ('approved', 'unapproved', 'rejected')),
    result TEXT,
    source TEXT,
    evidence_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    created_by TEXT NOT NULL DEFAULT 'user',
    updated_by TEXT NOT NULL DEFAULT 'user',
    archived INTEGER NOT NULL DEFAULT 0 CHECK (archived IN (0, 1))
);
CREATE INDEX idx_memory_items_kind ON memory_items(kind);
CREATE INDEX idx_memory_items_status ON memory_items(status);
CREATE INDEX idx_memory_items_parent ON memory_items(parent_public_id);

CREATE TABLE memory_relations (
    id INTEGER PRIMARY KEY,
    source_public_id TEXT NOT NULL,
    target_public_id TEXT NOT NULL,
    kind TEXT NOT NULL CHECK (kind IN ('requirement_parent','requirement_child','requirement_related','requirement_implemented_by','requirement_verified_by','decision_affects','decision_supersedes','constraint_applies_to','task_implements','task_requires','verification_checks','verification_evidence','memory_references_code')),
    origin TEXT NOT NULL CHECK (origin IN ('USER_SUPPLIED','USER_APPROVED','IMPORTED','EXTRACTED','INFERRED')),
    verification TEXT NOT NULL CHECK (verification IN ('unverified', 'verified', 'rejected')),
    confidence REAL NOT NULL CHECK (confidence >= 0.0 AND confidence <= 1.0),
    metadata_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL,
    UNIQUE (source_public_id, target_public_id, kind)
);
CREATE INDEX idx_memory_relations_source ON memory_relations(source_public_id);
CREATE INDEX idx_memory_relations_target ON memory_relations(target_public_id);
CREATE INDEX idx_memory_relations_kind ON memory_relations(kind);

CREATE TABLE memory_history (
    id INTEGER PRIMARY KEY,
    item_public_id TEXT NOT NULL,
    action TEXT NOT NULL,
    field TEXT,
    old_value TEXT,
    new_value TEXT,
    reason TEXT,
    actor TEXT NOT NULL,
    origin TEXT,
    at TEXT NOT NULL
);
CREATE INDEX idx_memory_history_item ON memory_history(item_public_id, id);

CREATE TABLE memory_counters (
    kind TEXT PRIMARY KEY,
    next_value INTEGER NOT NULL CHECK (next_value > 0)
);
INSERT INTO memory_counters (kind, next_value) VALUES
    ('requirement', 1), ('decision', 1), ('constraint', 1), ('task', 1), ('verification', 1);
"""

MIGRATIONS: tuple[Migration, ...] = (
    Migration(version=1, description="initial code and graph schema", sql=SCHEMA_V1),
    Migration(version=2, description="multi-language kinds and bounded FTS index", sql=SCHEMA_V2),
    Migration(
        version=3, description="deeper project-information relationship vocabulary", sql=SCHEMA_V3
    ),
    Migration(
        version=4, description="cached parse snapshots for incremental indexing", sql=SCHEMA_V4
    ),
    Migration(version=5, description="structured project memory and audit history", sql=SCHEMA_V5),
)

CURRENT_SCHEMA = MIGRATIONS[-1]
