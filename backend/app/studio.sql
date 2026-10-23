CREATE TABLE IF NOT EXISTS studio_assets (
 id TEXT PRIMARY KEY, project_id TEXT REFERENCES projects(project_id),
 kind TEXT NOT NULL, relative_path TEXT NOT NULL, sha256 TEXT NOT NULL,
 metadata_json TEXT NOT NULL, created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS studio_requests (
 job_id TEXT PRIMARY KEY REFERENCES jobs(job_id), payload_json TEXT NOT NULL,
 result_json TEXT, input_revision INTEGER
);
PRAGMA user_version=2;
