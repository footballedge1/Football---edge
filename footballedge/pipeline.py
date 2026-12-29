import json
from datetime import timedelta
from . import db, model, value

def league_matches(con, league):
    return [dict(r) for r in con.execute("SELECT * FROM matches WHERE league=?", (league,))]

def predict(con, cfg, now, horizon_days=8):
    """Predict matches that have not kicked off; record a paper bet where one qualifies."""
    mc, made = cfg["model"], 0
    for league in cfg["leagues"]:
        matches = league_matches(con, league)
        upcoming = [m for m in matches if m["home_goals"] is None
                    and now < model.parse(m["kickoff"]) <= now + timedelta(days=horizon_days)]
        if not upcoming:
            continue
        # only results this system had actually seen by `now`
        known = [m for m in matches if m["result_seen_at"] and m["result_seen_at"] <= db.iso(now)]
        mod = model.fit(known, now, mc["half_life_days"], mc["shrinkage"])
        if mod is None:
            db.log(con, now, "predict", False, f"{league}: not enough history to fit a model")
            continue
        for m in upcoming:
            lh, la = model.expected_goals(mod, m["home"], m["away"])
            probs = model.probabilities(lh, la, mc["max_goals"])
            n_h, n_a = mod["count"].get(m["home"], 0), mod["count"].get(m["away"], 0)
            odds = db.latest_odds(con, m["id"])
            warnings = []
            if min(n_h, n_a) < mc["min_matches"]:
                warnings.append("Very little history for one team")
            if not odds:
                warnings.append("No bookmaker odds available")
            warnings.append("No xG, injury, suspension or lineup data")
            quality = {"home_matches": n_h, "away_matches": n_a,
                       "insufficient": min(n_h, n_a) < mc["min_matches"], "warnings": warnings}
            assessed = value.assess(probs, odds, quality, cfg["value"], now)
            key = json.dumps({k: [v["price"], v["market_price"]] for k, v in sorted(odds.items())})
            cur = con.execute("""INSERT OR IGNORE INTO predictions(match_id,created_at,model_version,odds_key,
                home_xg,away_xg,probs,assessments,quality) VALUES(?,?,?,?,?,?,?,?,?)""",
                (m["id"], db.iso(now), mc["version"], key, lh, la, json.dumps(probs),
                 json.dumps(assessed), json.dumps(quality)))
            if not cur.rowcount:
                continue
            made += 1
            picks = [a for a in assessed if a["label"] == "VALUE CANDIDATE"]
            if picks:                               # at most one flat-stake bet per match
                best = max(picks, key=lambda a: a["ev"])
                con.execute("INSERT OR IGNORE INTO bets VALUES(?,?,?,?,?,?)",
                    (m["id"], cur.lastrowid, db.iso(now), best["selection"], best["price"], cfg["paper"]["stake"]))
    db.log(con, now, "predict", True, f"{made} new predictions")
    con.commit()
    return made
