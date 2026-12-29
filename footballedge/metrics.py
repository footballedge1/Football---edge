import json, math
from . import db, value

def outcome(hg, ag):
    return "H" if hg > ag else "A" if ag > hg else "D"

def won(sel, hg, ag):
    if sel in "HDA" and len(sel) == 1:
        return outcome(hg, ag) == sel
    return (hg + ag > 2) == (sel == "O25")

def scores(rows):
    """rows: (probs dict with H,D,A ; actual). Three-way Brier and log loss."""
    if not rows:
        return None
    brier = sum(sum((p[k] - (k == y))**2 for k in "HDA") for p, y in rows) / len(rows)
    ll = -sum(math.log(max(p[y], 1e-12)) for p, y in rows) / len(rows)
    acc = sum(max("HDA", key=p.get) == y for p, y in rows) / len(rows)
    return {"n": len(rows), "brier": brier, "log_loss": ll, "accuracy": acc}

def calibration(rows, bins=5):
    pts = [(p[k], y == k) for p, y in rows for k in "HDA"]
    out = []
    for i in range(bins):
        g = [(p, y) for p, y in pts if i/bins <= p < (i+1)/bins or (i == bins-1 and p == 1)]
        if g:
            out.append({"range": f"{100*i//bins}–{100*(i+1)//bins}%", "n": len(g),
                        "predicted": sum(p for p, _ in g)/len(g), "actual": sum(y for _, y in g)/len(g)})
    return out

def money(bets):
    """bets: settled, in time order, with profit and stake."""
    bal = peak = dd = 0.0
    for b in bets:
        bal += b["profit"]; peak = max(peak, bal); dd = max(dd, peak - bal)
    staked = sum(b["stake"] for b in bets)
    out = {"n": len(bets), "profit": bal, "roi": bal/staked if staked else None, "drawdown": dd,
           "ci": None}
    if len(bets) > 1:           # rough 95% interval on ROI
        r = [b["profit"]/b["stake"] for b in bets]
        mean = sum(r)/len(r)
        se = math.sqrt(sum((x-mean)**2 for x in r)/(len(r)-1)/len(r))
        out["ci"] = (mean - 1.96*se, mean + 1.96*se)
    return out

def performance(con):
    """Uses the last prediction made before each finished match."""
    model_rows, market_rows = [], []
    q = """SELECT p.*, m.home_goals hg, m.away_goals ag FROM predictions p JOIN matches m ON m.id=p.match_id
           WHERE m.home_goals IS NOT NULL AND p.created_at < m.kickoff
           AND p.id=(SELECT MAX(id) FROM predictions x WHERE x.match_id=p.match_id AND x.created_at<m.kickoff)"""
    for r in con.execute(q):
        fair = {a["selection"]: a["fair"] for a in json.loads(r["assessments"])}
        if "H" in fair:               # compare model and market on the same matches
            y = outcome(r["hg"], r["ag"])
            model_rows.append((json.loads(r["probs"]), y)); market_rows.append((fair, y))
    bets = []
    for b in con.execute("""SELECT b.*, m.home, m.away, m.kickoff, m.home_goals hg, m.away_goals ag
                            FROM bets b JOIN matches m ON m.id=b.match_id ORDER BY m.kickoff, b.match_id"""):
        b = dict(b)
        b["settled"] = b["hg"] is not None
        if b["settled"]:
            b["won"] = won(b["selection"], b["hg"], b["ag"])
            b["profit"] = b["stake"]*(b["price"]-1) if b["won"] else -b["stake"]
        close = db.latest_odds(con, b["match_id"], "close")
        group = next(g for g in value.GROUPS if b["selection"] in g)
        b["clv"] = None
        if all(s in close for s in group):   # price taken vs margin-free closing price
            fair, _ = value.fair_probs({s: close[s]["market_price"] for s in group})
            b["clv"] = b["price"]*fair[b["selection"]] - 1
        bets.append(b)
    settled = [b for b in bets if b["settled"]]
    clv = [b["clv"] for b in settled if b["clv"] is not None]
    return {"model": scores(model_rows), "market": scores(market_rows), "calibration": calibration(model_rows),
            "money": money(settled), "bets": bets, "clv": sum(clv)/len(clv) if clv else None,
            "total_predictions": con.execute("SELECT COUNT(*) FROM predictions").fetchone()[0],
            "candidates": sum(a["label"] == "VALUE CANDIDATE"
                              for r in con.execute("SELECT assessments FROM predictions") for a in json.loads(r[0]))}
