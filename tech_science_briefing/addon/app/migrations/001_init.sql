CREATE TABLE runs (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  trigger_type TEXT NOT NULL,
  report_date TEXT NOT NULL,
  started_at TEXT NOT NULL,
  finished_at TEXT,
  status TEXT NOT NULL,
  phase TEXT NOT NULL,
  active INTEGER CHECK (active = 1),
  dry_run INTEGER NOT NULL DEFAULT 0,
  resume_count INTEGER NOT NULL DEFAULT 0,
  approved INTEGER NOT NULL DEFAULT 0,
  limited INTEGER NOT NULL DEFAULT 0,
  score_total REAL, score_depth REAL, score_accuracy REAL,
  score_novelty REAL, score_coverage REAL, score_practical REAL,
  hard_gate_passed INTEGER,
  failure_reason TEXT,
  prompt_version TEXT NOT NULL,
  software_version TEXT NOT NULL
);
-- Khóa chạy ở mức cơ sở dữ liệu: chỉ một dòng có active = 1.
CREATE UNIQUE INDEX runs_one_active ON runs(active) WHERE active = 1;

CREATE TABLE usage (
  run_id INTEGER NOT NULL REFERENCES runs(id),
  kind TEXT NOT NULL,
  used INTEGER NOT NULL DEFAULT 0,
  limit_value INTEGER NOT NULL,
  PRIMARY KEY (run_id, kind)
);

CREATE TABLE queries (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  run_id INTEGER NOT NULL REFERENCES runs(id),
  group_id TEXT NOT NULL,
  section_id INTEGER NOT NULL,
  section_ids TEXT NOT NULL,
  kind TEXT NOT NULL CHECK (kind IN ('SEARCH','API','FEED')),
  query_text TEXT NOT NULL,
  provider TEXT NOT NULL,
  started_at TEXT NOT NULL,
  finished_at TEXT,
  status TEXT NOT NULL,
  result_count INTEGER NOT NULL DEFAULT 0,
  error_code TEXT,
  remediation_round INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX queries_run ON queries(run_id, group_id);

CREATE TABLE sources (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  url TEXT NOT NULL,
  canonical_url TEXT NOT NULL UNIQUE,
  title TEXT NOT NULL,
  publisher TEXT,
  source_type TEXT NOT NULL,
  published_at TEXT,
  event_at TEXT,
  fetched_at TEXT NOT NULL,
  content_hash TEXT,
  http_status INTEGER,
  language TEXT,
  is_primary INTEGER NOT NULL DEFAULT 0,
  is_peer_reviewed INTEGER NOT NULL DEFAULT 0,
  is_official INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE candidates (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  run_id INTEGER NOT NULL REFERENCES runs(id),
  group_id TEXT NOT NULL,
  section_id INTEGER NOT NULL,
  query_id INTEGER REFERENCES queries(id),
  source_id INTEGER REFERENCES sources(id),
  canonical_url TEXT NOT NULL,
  url TEXT NOT NULL,
  title TEXT NOT NULL,
  snippet TEXT,
  published_at TEXT,
  publisher TEXT,
  source_type TEXT NOT NULL,
  priority REAL NOT NULL DEFAULT 0,
  status TEXT NOT NULL CHECK (status IN ('NEW','REJECTED','FETCHED','FETCH_FAILED','EXTRACTED')),
  reason TEXT,
  UNIQUE (run_id, canonical_url)
);

CREATE TABLE evidence (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  run_id INTEGER NOT NULL REFERENCES runs(id),
  group_id TEXT NOT NULL,
  section_id INTEGER NOT NULL CHECK (section_id BETWEEN 4 AND 18),
  source_id INTEGER NOT NULL REFERENCES sources(id),
  entity_name TEXT NOT NULL,
  kind TEXT NOT NULL,
  claim TEXT NOT NULL,
  quote TEXT,
  quantitative_result_json TEXT NOT NULL DEFAULT '[]',
  method_summary TEXT,
  sample_size TEXT,
  control_summary TEXT,
  limitations TEXT,
  novelty TEXT,
  reproducibility_status TEXT,
  application_value TEXT,
  release_state TEXT NOT NULL DEFAULT 'UNKNOWN',
  event_date TEXT,
  details_json TEXT NOT NULL DEFAULT '{}',
  verification_status TEXT NOT NULL CHECK (verification_status IN ('VERIFIED','PARTIAL','INSUFFICIENT')),
  novelty_status TEXT NOT NULL CHECK (novelty_status IN ('NEW','DUPLICATE')),
  freshness TEXT NOT NULL,
  confidence REAL NOT NULL DEFAULT 0,
  remediation_round INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX evidence_run ON evidence(run_id, section_id);

CREATE TABLE coverage (
  run_id INTEGER NOT NULL REFERENCES runs(id),
  group_id TEXT NOT NULL,
  section_id INTEGER NOT NULL,
  status TEXT NOT NULL CHECK (status IN ('SUFFICIENT_EVIDENCE','REVIEWED_NO_QUALIFYING_NEWS','MISSING_REVIEW')),
  reason TEXT NOT NULL,
  source_count INTEGER NOT NULL DEFAULT 0,
  primary_source_count INTEGER NOT NULL DEFAULT 0,
  last_checked_at TEXT NOT NULL,
  remediation_needed INTEGER NOT NULL DEFAULT 0,
  PRIMARY KEY (run_id, group_id, section_id)
);

CREATE TABLE claims (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  run_id INTEGER NOT NULL REFERENCES runs(id),
  round_no INTEGER NOT NULL DEFAULT 0,
  claim_key TEXT NOT NULL,
  section_id INTEGER NOT NULL,
  claim_text TEXT NOT NULL,
  evidence_ids TEXT NOT NULL,
  date_verified INTEGER NOT NULL,
  release_state_verified INTEGER NOT NULL,
  numeric_verified INTEGER NOT NULL,
  contradiction_status TEXT NOT NULL,
  audit_result TEXT NOT NULL
);
CREATE INDEX claims_run ON claims(run_id, round_no);

CREATE TABLE validation_results (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  run_id INTEGER NOT NULL REFERENCES runs(id),
  round_no INTEGER NOT NULL,
  validator_type TEXT NOT NULL,
  rule_id TEXT NOT NULL,
  passed INTEGER NOT NULL,
  severity TEXT NOT NULL CHECK (severity IN ('BLOCKER','CRITICAL','MAJOR','MINOR','INFO')),
  message TEXT NOT NULL,
  section_id INTEGER,
  evidence_ref TEXT
);
CREATE INDEX validation_run ON validation_results(run_id, round_no);

CREATE TABLE scores (
  run_id INTEGER NOT NULL REFERENCES runs(id),
  round_no INTEGER NOT NULL,
  total REAL NOT NULL, depth REAL NOT NULL, accuracy REAL NOT NULL,
  novelty REAL NOT NULL, coverage REAL NOT NULL, practical REAL NOT NULL,
  details_json TEXT NOT NULL,
  PRIMARY KEY (run_id, round_no)
);

CREATE TABLE artifacts (
  run_id INTEGER NOT NULL REFERENCES runs(id),
  name TEXT NOT NULL,
  content_json TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  PRIMARY KEY (run_id, name)
);

CREATE TABLE reports (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  run_id INTEGER NOT NULL UNIQUE REFERENCES runs(id),
  report_date TEXT NOT NULL,
  title TEXT NOT NULL,
  status TEXT NOT NULL CHECK (status IN ('APPROVED','LIMITED')),
  markdown_path TEXT NOT NULL,
  html_path TEXT NOT NULL,
  json_path TEXT NOT NULL,
  content_hash TEXT NOT NULL,
  published_at TEXT NOT NULL
);

CREATE TABLE audit_log (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  run_id INTEGER REFERENCES runs(id),
  timestamp TEXT NOT NULL,
  phase TEXT NOT NULL,
  event_type TEXT NOT NULL,
  message TEXT NOT NULL,
  details_json TEXT NOT NULL DEFAULT '{}'
);
CREATE INDEX audit_run ON audit_log(run_id, event_type);
-- Nhật ký chỉ được ghi thêm, không sửa, không xóa.
CREATE TRIGGER audit_no_update BEFORE UPDATE ON audit_log
BEGIN SELECT RAISE(ABORT, 'audit_log chi ghi them'); END;
CREATE TRIGGER audit_no_delete BEFORE DELETE ON audit_log
BEGIN SELECT RAISE(ABORT, 'audit_log chi ghi them'); END;

CREATE TABLE lessons (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  lesson_type TEXT NOT NULL CHECK (lesson_type IN ('SUCCESS','FAILURE','CORRECTION')),
  group_id TEXT,
  pattern TEXT NOT NULL,
  validated_action TEXT NOT NULL,
  evidence_run_id INTEGER NOT NULL REFERENCES runs(id),
  created_at TEXT NOT NULL
);

CREATE TABLE settings_state (
  key TEXT PRIMARY KEY,
  value TEXT NOT NULL
);
