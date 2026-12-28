-- Lanova Picks SHADOW ledger schema (Cloudflare D1 / SQLite dialect)
-- STATUS: SPECIFICATION ONLY. Not applied to any D1 database.
-- Separation: these tables are dedicated to established-coin Lanova Picks shadow research.
-- They must never be joined into, written from, or backfilled with Alpha World
-- scanner / safety-gate / new-coin outcome tables.
-- Immutability: rows are append-only. UPDATE and DELETE are blocked by triggers,
-- so misses can never be edited away or deleted.

CREATE TABLE IF NOT EXISTS picks_shadow_runs (
  run_id              TEXT PRIMARY KEY,            -- e.g. 'picks-shadow-lr-v1@2026-12-28T00:00:00Z'
  model_version       TEXT NOT NULL,
  mode                TEXT NOT NULL DEFAULT 'shadow' CHECK (mode = 'shadow'),
  created_at_utc      TEXT NOT NULL,
  code_commit_sha     TEXT NOT NULL,               -- git commit of picks_walkforward.py
  data_manifest_sha256 TEXT NOT NULL,              -- hash of data/manifest.json used
  universe_json       TEXT NOT NULL,               -- '["BTC","ETH",...]' established coins only
  horizon_hours       INTEGER NOT NULL DEFAULT 24 CHECK (horizon_hours = 24),
  train_window_rule   TEXT NOT NULL,               -- 'expanding; labels resolved before fold start'
  refit_days          INTEGER NOT NULL,
  calibration_method  TEXT NOT NULL,               -- 'platt on trailing 120d of training window'
  cost_round_trip_bps REAL NOT NULL DEFAULT 20.0,
  regime_rule         TEXT NOT NULL,
  features_json       TEXT NOT NULL,
  oot_start_utc       TEXT,
  oot_end_utc         TEXT,
  gate1_sample_pass   INTEGER CHECK (gate1_sample_pass IN (0,1)),
  gate2_calibration_pass INTEGER CHECK (gate2_calibration_pass IN (0,1)),
  gate3_economic_pass INTEGER CHECK (gate3_economic_pass IN (0,1)),
  gate4_stability_pass INTEGER CHECK (gate4_stability_pass IN (0,1)),
  verdict             TEXT NOT NULL CHECK (verdict IN ('FAIL / HOLD SHADOW MODE','GO_SHADOW_PROBATION')),
  results_json        TEXT NOT NULL,               -- full backtest_results.json snapshot
  notes               TEXT
);

CREATE TABLE IF NOT EXISTS picks_shadow_calls (
  call_id             TEXT PRIMARY KEY,            -- run_id || '|' || coin || '|' || decision_utc
  run_id              TEXT NOT NULL REFERENCES picks_shadow_runs(run_id),
  model_version       TEXT NOT NULL,
  coin                TEXT NOT NULL,               -- established coin symbol, e.g. 'BTC'
  decision_utc        TEXT NOT NULL,               -- UTC daily close at which the call is made
  horizon_hours       INTEGER NOT NULL DEFAULT 24 CHECK (horizon_hours = 24),
  regime              TEXT NOT NULL CHECK (regime IN ('bull','bear','chop')),
  p_up_raw            REAL NOT NULL CHECK (p_up_raw >= 0 AND p_up_raw <= 1),
  p_up                REAL NOT NULL CHECK (p_up >= 0 AND p_up <= 1),  -- calibrated
  regime_base_rate    REAL NOT NULL,               -- naive regime base rate from training only
  direction           TEXT NOT NULL CHECK (direction IN ('up','down')),
  close_at_decision   REAL NOT NULL,
  -- historical conditional range from previously RESOLVED out-of-time matches
  band_n              INTEGER,
  band_match_rule     TEXT CHECK (band_match_rule IN ('same_regime_same_prob_bin','same_regime_all_bins','insufficient_history')),
  band_p10            REAL,
  band_p25            REAL,
  band_median         REAL,
  band_p75            REAL,
  band_p90            REAL,
  band_share_up       REAL,
  -- resolution fields are written ONCE as a separate resolution row? No: see resolutions table.
  recorded_at_utc     TEXT NOT NULL,
  UNIQUE (run_id, coin, decision_utc)
);

-- Resolutions are separate append-only rows so the original call is never updated.
CREATE TABLE IF NOT EXISTS picks_shadow_resolutions (
  call_id             TEXT PRIMARY KEY REFERENCES picks_shadow_calls(call_id),
  resolved_at_utc     TEXT NOT NULL,               -- decision_utc + 24h
  close_at_resolution REAL NOT NULL,
  fwd_ret_24h         REAL NOT NULL,
  outcome             TEXT NOT NULL CHECK (outcome IN ('win','miss')),  -- flat (0) counts as down
  recorded_at_utc     TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_picks_calls_coin_time ON picks_shadow_calls(coin, decision_utc);
CREATE INDEX IF NOT EXISTS idx_picks_calls_regime ON picks_shadow_calls(regime);
CREATE INDEX IF NOT EXISTS idx_picks_calls_run ON picks_shadow_calls(run_id);

-- Append-only enforcement: no UPDATE, no DELETE, on any ledger table.
CREATE TRIGGER IF NOT EXISTS picks_runs_no_update BEFORE UPDATE ON picks_shadow_runs
BEGIN SELECT RAISE(ABORT, 'picks_shadow_runs is append-only'); END;
CREATE TRIGGER IF NOT EXISTS picks_runs_no_delete BEFORE DELETE ON picks_shadow_runs
BEGIN SELECT RAISE(ABORT, 'picks_shadow_runs is append-only'); END;

CREATE TRIGGER IF NOT EXISTS picks_calls_no_update BEFORE UPDATE ON picks_shadow_calls
BEGIN SELECT RAISE(ABORT, 'picks_shadow_calls is append-only'); END;
CREATE TRIGGER IF NOT EXISTS picks_calls_no_delete BEFORE DELETE ON picks_shadow_calls
BEGIN SELECT RAISE(ABORT, 'picks_shadow_calls is append-only'); END;

CREATE TRIGGER IF NOT EXISTS picks_res_no_update BEFORE UPDATE ON picks_shadow_resolutions
BEGIN SELECT RAISE(ABORT, 'picks_shadow_resolutions is append-only'); END;
CREATE TRIGGER IF NOT EXISTS picks_res_no_delete BEFORE DELETE ON picks_shadow_resolutions
BEGIN SELECT RAISE(ABORT, 'picks_shadow_resolutions is append-only'); END;

-- Permanent win/miss ledger view: every call, including unresolved and every miss.
CREATE VIEW IF NOT EXISTS picks_shadow_ledger AS
SELECT c.call_id, c.run_id, c.model_version, c.coin, c.decision_utc, c.regime,
       c.p_up, c.direction, c.band_n, c.band_p10, c.band_p25, c.band_median, c.band_p75, c.band_p90,
       r.resolved_at_utc, r.fwd_ret_24h,
       COALESCE(r.outcome, 'unresolved') AS outcome
FROM picks_shadow_calls c
LEFT JOIN picks_shadow_resolutions r ON r.call_id = c.call_id;
