PRAGMA foreign_keys = ON;
CREATE TABLE IF NOT EXISTS projects (
    project_id TEXT PRIMARY KEY COLLATE NOCASE,
    source_language TEXT NOT NULL,
    document_json TEXT NOT NULL,
    revision INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
-- The document is authoritative; these transactionally maintained tables are projections.
CREATE TABLE IF NOT EXISTS project_languages (
    project_id TEXT NOT NULL REFERENCES projects(project_id) ON DELETE CASCADE,
    language_code TEXT NOT NULL,
    title TEXT NOT NULL,
    description TEXT NOT NULL,
    PRIMARY KEY (project_id, language_code)
);
CREATE TABLE IF NOT EXISTS characters (
    project_id TEXT NOT NULL REFERENCES projects(project_id) ON DELETE CASCADE,
    character_id TEXT NOT NULL,
    name TEXT NOT NULL,
    role TEXT NOT NULL CHECK(role IN ('narrator','character')),
    PRIMARY KEY (project_id, character_id)
);
CREATE TABLE IF NOT EXISTS scenes (
    project_id TEXT NOT NULL REFERENCES projects(project_id) ON DELETE CASCADE,
    scene_id TEXT NOT NULL,
    scene_order INTEGER NOT NULL,
    image_path TEXT NOT NULL,
    PRIMARY KEY (project_id, scene_id),
    UNIQUE (project_id, scene_order)
);
CREATE TABLE IF NOT EXISTS voice_profiles (
    profile_id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    provider TEXT NOT NULL,
    model_id TEXT NOT NULL,
    model_revision TEXT NOT NULL,
    reference_asset_id TEXT,
    reference_text TEXT NOT NULL,
    reference_language TEXT NOT NULL,
    metadata_json TEXT NOT NULL DEFAULT '{}'
);
CREATE TABLE IF NOT EXISTS voice_bindings (
    project_id TEXT NOT NULL,
    language_code TEXT NOT NULL,
    character_id TEXT NOT NULL,
    requested_profile_id TEXT,
    PRIMARY KEY(project_id, language_code, character_id),
    FOREIGN KEY(project_id, language_code) REFERENCES project_languages ON DELETE CASCADE,
    FOREIGN KEY(project_id, character_id) REFERENCES characters ON DELETE CASCADE
);
CREATE TABLE IF NOT EXISTS dialogues (
    project_id TEXT NOT NULL,
    language_code TEXT NOT NULL,
    dialogue_id TEXT NOT NULL,
    scene_id TEXT NOT NULL,
    character_id TEXT NOT NULL,
    line_order INTEGER NOT NULL,
    payload_json TEXT NOT NULL,
    PRIMARY KEY(project_id, language_code, dialogue_id),
    FOREIGN KEY(project_id, language_code) REFERENCES project_languages ON DELETE CASCADE,
    FOREIGN KEY(project_id, scene_id) REFERENCES scenes ON DELETE CASCADE,
    FOREIGN KEY(project_id, character_id) REFERENCES characters ON DELETE CASCADE
);
CREATE TABLE IF NOT EXISTS assets (
    asset_id TEXT PRIMARY KEY,
    project_id TEXT REFERENCES projects(project_id),
    language_code TEXT,
    kind TEXT NOT NULL,
    relative_path TEXT NOT NULL,
    sha256 TEXT NOT NULL,
    duration_ms INTEGER,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS generations (
    generation_id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES projects(project_id),
    language_code TEXT,
    scene_id TEXT,
    dialogue_id TEXT,
    kind TEXT NOT NULL CHECK(kind IN ('speech','music','render')),
    input_hash TEXT NOT NULL,
    provider TEXT NOT NULL,
    model_revision TEXT NOT NULL,
    request_json TEXT NOT NULL,
    asset_id TEXT REFERENCES assets(asset_id),
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS generation_cache ON generations(project_id, kind, language_code, input_hash);
CREATE TABLE IF NOT EXISTS jobs (
    job_id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES projects(project_id),
    language_code TEXT,
    kind TEXT NOT NULL,
    status TEXT NOT NULL CHECK(status IN ('queued','running','completed','failed','cancelled')),
    progress REAL NOT NULL DEFAULT 0 CHECK(progress BETWEEN 0 AND 1),
    error TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value_json TEXT NOT NULL);
PRAGMA user_version = 1;
