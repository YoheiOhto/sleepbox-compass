PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS capture (
  id INTEGER PRIMARY KEY, path TEXT NOT NULL, sha256 TEXT NOT NULL UNIQUE,
  captured_at TEXT NOT NULL, kind TEXT NOT NULL
    CHECK(kind IN ('detail_upper','detail_lower','box_list'))
);

-- Captures already read and imported by `scan`. Later scans skip them so only
-- new screenshots/videos are read, and reviewed fields are never overwritten
-- by a repeated OCR pass.
CREATE TABLE IF NOT EXISTS scan_source (
  sha256 TEXT PRIMARY KEY, name TEXT NOT NULL, reader TEXT NOT NULL,
  items INTEGER NOT NULL, scanned_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS individual (
  uid TEXT PRIMARY KEY, species TEXT NOT NULL, display_name TEXT,
  level INTEGER, nature TEXT NOT NULL, pokemon_type TEXT,
  berry TEXT,
  production_scores_json TEXT NOT NULL DEFAULT '{}',
  energy_scores_json TEXT NOT NULL DEFAULT '{}',
  island_scores_json TEXT NOT NULL DEFAULT '{}',
  ingredients_json TEXT NOT NULL, subskills_json TEXT NOT NULL,
  main_skill TEXT NOT NULL, skill_level INTEGER NOT NULL, sp INTEGER,
  box_index INTEGER, first_seen TEXT NOT NULL, last_seen TEXT NOT NULL,
  confidence REAL NOT NULL, verified INTEGER NOT NULL DEFAULT 0,
  review_confirmed INTEGER NOT NULL DEFAULT 0,
  sp_computed INTEGER, sp_diff INTEGER,
  verify_mode TEXT CHECK(verify_mode IN ('strict','tolerant','skipped','failed')),
  -- 1 when `sync` corrected the read level from the SP (see repair.py).
  repaired INTEGER NOT NULL DEFAULT 0,
  archived INTEGER NOT NULL DEFAULT 0,
  archived_at TEXT,
  final_evolution TEXT,
  -- 1 when `sync` verified the row from an exact SP match (not a human review).
  auto_verified INTEGER NOT NULL DEFAULT 0,
  -- Why the last SP check left the row unverified, e.g. an SP mismatch.
  sp_flag TEXT,
  -- How `sync` corrected the read, e.g. 「Lv 16→14（SPで補正）」.
  repair_note TEXT,
  -- 1 when marked as a shiny Pokemon (protected from 'send' verdict).
  shiny INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS evaluation (
  uid TEXT NOT NULL REFERENCES individual(uid), anchor_level INTEGER NOT NULL,
  role TEXT NOT NULL CHECK(role IN ('berry','ingredient','skill')),
  score REAL NOT NULL, percentile REAL, delta_team REAL,
  engine_version TEXT NOT NULL, valuation_hash TEXT NOT NULL,
  evaluated_at TEXT NOT NULL,
  PRIMARY KEY(uid, anchor_level, role, engine_version, valuation_hash)
);

CREATE TABLE IF NOT EXISTS decision (
  uid TEXT PRIMARY KEY REFERENCES individual(uid),
  verdict TEXT NOT NULL CHECK(verdict IN ('keep','send','protected')),
  reason TEXT NOT NULL, decided_at TEXT NOT NULL
);
