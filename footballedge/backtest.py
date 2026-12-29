"""Walk-forward backtest: each week is predicted from strictly earlier matches.
Chronological split: first season trains only, next part = validation (choose
settings), last part = test (reported once, never used to choose)."""
from datetime import timedelta
from . import db, model, value, metrics

def walk(con, cfg, start, end, half_life, weight):
    rows, market, bets = [], [], []
    vc = {**cfg["value"], "model_weight": weight}
    for league in cfg["leagues"]:
        ms = [dict(r) for r in con.execute("SELECT * FROM matches WHERE league=? ORDER BY kickoff", (league,))]
        week = start
        while week < end:
            nxt = min(week + timedelta(days=7), end)
            block = [m for m in ms if m["home_goals"] is not None and week <= model.parse(m["kickoff"]) < nxt]
            # 3-hour buffer: a match must have finished before the week starts
            mod = model.fit(ms, week - timedelta(hours=3), half_life, cfg["model"]["shrinkage"]) if block else None
            for m in block if mod else []:
                odds = db.latest_odds(con, m["id"])
                if not all(s in odds for s in "HDA"):
                    continue
                probs = model.probabilities(*model.expected_goals(mod, m["home"], m["away"]))
                fair, _ = value.fair_probs({s: odds[s]["market_price"] for s in "HDA"})
                y = metrics.outcome(m["home_goals"], m["away_goals"])
                rows.append((probs, y)); market.append((fair, y))
                low = min(mod["count"].get(m["home"], 0), mod["count"].get(m["away"], 0)) < cfg["model"]["min_matches"]
                # historical prices are assumed obtainable as recorded, so age is not tested
                odds = {k: {**v, "captured_at": db.iso(week)} for k, v in odds.items()}
                picks = [a for a in value.assess(probs, odds, {"insufficient": low}, vc, week)
                         if a["label"] == "VALUE CANDIDATE"]
                if picks:
                    a = max(picks, key=lambda x: x["ev"])
                    win = metrics.won(a["selection"], m["home_goals"], m["away_goals"])
                    bets.append({"kickoff": m["kickoff"], "stake": 1.0, "profit": a["price"]-1 if win else -1.0})
            week = nxt
    bets.sort(key=lambda b: b["kickoff"])
    return {"model": metrics.scores(rows), "market": metrics.scores(market), "money": metrics.money(bets)}

def run(con, cfg):
    first, last = con.execute("SELECT MIN(kickoff), MAX(kickoff) FROM matches WHERE home_goals IS NOT NULL").fetchone()
    if not first:
        return None
    a, b = model.parse(first) + timedelta(days=365), model.parse(last) + timedelta(seconds=1)
    if b - a < timedelta(days=120):
        return None
    cut = a + (b - a)/2
    trials = []
    for hl in (90, 180, 365):
        r = walk(con, cfg, a, cut, hl, cfg["value"]["model_weight"])
        if r["model"]:
            trials.append((r["model"]["log_loss"], hl, r))
    if not trials:
        return None
    _, hl, val = min(trials, key=lambda t: t[0])     # chosen on log loss, not profit
    test = walk(con, cfg, cut, b, hl, cfg["value"]["model_weight"])
    return {"half_life": hl, "validation": val, "test": test,
            "split": [db.iso(a)[:10], db.iso(cut)[:10], db.iso(b)[:10]]}
