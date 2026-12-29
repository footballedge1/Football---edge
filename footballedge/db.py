"""SQLite storage. Odds are snapshots; predictions and bets are never rewritten."""
import sqlite3

SCHEMA = """
CREATE TABLE IF NOT EXISTS matches(
  id TEXT PRIMARY KEY, league TEXT NOT NULL, kickoff TEXT NOT NULL,
  home TEXT NOT NULL, away TEXT NOT NULL, home_goals INTEGER, away_goals INTEGER,
  result_seen_at TEXT, synthetic INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS odds(
  id INTEGER PRIMARY KEY, match_id TEXT NOT NULL REFERENCES matches(id),
  captured_at TEXT NOT NULL, kind TEXT NOT NULL,          -- 'pre' or 'close'
  selection TEXT NOT NULL, price REAL NOT NULL, market_price REAL NOT NULL,
  UNIQUE(match_id, kind, selection, price, market_price));
CREATE TABLE IF NOT EXISTS predictions(
  id INTEGER PRIMARY KEY, match_id TEXT NOT NULL REFERENCES matches(id),
  created_at TEXT NOT NULL, model_version TEXT NOT NULL, odds_key TEXT NOT NULL,
  home_xg REAL, away_xg REAL, probs TEXT NOT NULL, assessments TEXT NOT NULL,
  quality TEXT NOT NULL, UNIQUE(match_id, model_version, odds_key));
CREATE TABLE IF NOT EXISTS bets(
  match_id TEXT PRIMARY KEY REFERENCES matches(id), prediction_id INTEGER NOT NULL,
  placed_at TEXT NOT NULL, selection TEXT NOT NULL, price REAL NOT NULL, stake REAL NOT NULL);
CREATE TABLE IF NOT EXISTS runs(
  id INTEGER PRIMARY KEY, at TEXT NOT NULL, step TEXT NOT NULL, ok INTEGER NOT NULL, detail TEXT);
CREATE TRIGGER IF NOT EXISTS pred_no_update BEFORE UPDATE ON predictions
  BEGIN SELECT RAISE(ABORT,'predictions are immutable'); END;
CREATE TRIGGER IF NOT EXISTS pred_no_delete BEFORE DELETE ON predictions
  BEGIN SELECT RAISE(ABORT,'predictions are immutable'); END;
CREATE TRIGGER IF NOT EXISTS bet_no_update BEFORE UPDATE ON bets
  BEGIN SELECT RAISE(ABORT,'bets are immutable'); END;
CREATE TRIGGER IF NOT EXISTS bet_no_delete BEFORE DELETE ON bets
  BEGIN SELECT RAISE(ABORT,'bets are immutable'); END;
"""

def connect(path):
    con = sqlite3.connect(path)
    con.row_factory = sqlite3.Row
    con.executescript(SCHEMA)
    return con

def iso(dt):
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")

def log(con, now, step, ok, detail=""):
    con.execute("INSERT INTO runs(at,step,ok,detail) VALUES(?,?,?,?)", (iso(now), step, int(ok), detail))

def upsert_match(con, m, now):
    """Insert a fixture or fill in its result. A recorded result is not overwritten."""
    has = m.get("home_goals") is not None
    con.execute("""INSERT INTO matches VALUES(:id,:league,:kickoff,:home,:away,:home_goals,:away_goals,:seen,:synthetic)
      ON CONFLICT(id) DO UPDATE SET
        kickoff=CASE WHEN matches.home_goals IS NULL THEN excluded.kickoff ELSE matches.kickoff END,
        home_goals=COALESCE(matches.home_goals, excluded.home_goals),
        away_goals=COALESCE(matches.away_goals, excluded.away_goals),
        result_seen_at=COALESCE(matches.result_seen_at, excluded.result_seen_at)""",
      {**m, "seen": iso(now) if has else None})

def add_odds(con, match_id, kind, prices, now):
    for sel, (price, market) in prices.items():
        con.execute("""INSERT INTO odds(match_id,captured_at,kind,selection,price,market_price)
          VALUES(?,?,?,?,?,?) ON CONFLICT(match_id,kind,selection,price,market_price)
          DO UPDATE SET captured_at=excluded.captured_at""",
          (match_id, iso(now), kind, sel, price, market))

def latest_odds(con, match_id, kind="pre"):
    out = {}
    for r in con.execute("SELECT * FROM odds WHERE match_id=? AND kind=? ORDER BY captured_at, id", (match_id, kind)):
        out[r["selection"]] = dict(r)
    return out
