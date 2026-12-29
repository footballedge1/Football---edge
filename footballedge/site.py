"""Renders the whole dashboard as one static, phone-friendly HTML file."""
import json
from datetime import timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo
from jinja2 import Environment, FileSystemLoader
from . import db, metrics, model, value

def team_stats(con, team, league, before):
    rows = con.execute("""SELECT * FROM matches WHERE league=? AND (home=? OR away=?) AND home_goals IS NOT NULL
        AND kickoff<? ORDER BY kickoff DESC LIMIT 38""", (league, team, team, before)).fetchall()
    form, sides = [], {"Home": [], "Away": []}
    for r in rows:
        at_home = r["home"] == team
        f, a = (r["home_goals"], r["away_goals"]) if at_home else (r["away_goals"], r["home_goals"])
        form.append("W" if f > a else "L" if f < a else "D")
        sides["Home" if at_home else "Away"].append((f, a))
    split = [{"side": k, "n": len(v), "w": sum(f > a for f, a in v), "d": sum(f == a for f, a in v),
              "l": sum(f < a for f, a in v), "gf": sum(f for f, _ in v)/len(v), "ga": sum(a for _, a in v)/len(v)}
             for k, v in sides.items() if v]
    return {"name": team, "form": form[:5][::-1], "split": split}

def build(con, cfg, now, out, backtest=None, synthetic=False):
    tz = ZoneInfo(cfg["timezone"])
    local = lambda ts, f="%a %d %b · %H:%M": model.parse(ts).replace(tzinfo=timezone.utc).astimezone(tz).strftime(f)
    matches = []
    rows = con.execute("""SELECT p.*, m.league, m.kickoff, m.home, m.away FROM predictions p JOIN matches m ON m.id=p.match_id
        WHERE m.home_goals IS NULL AND m.kickoff>? AND p.id=(SELECT MAX(id) FROM predictions x WHERE x.match_id=p.match_id)
        ORDER BY m.kickoff, m.home""", (db.iso(now),)).fetchall()
    rank = {"VALUE CANDIDATE": 2, "MONITOR": 1, "AVOID": 0}
    for r in rows:
        a = json.loads(r["assessments"])
        # re-check odds age now: if downloads stop, an old verdict must not stay live
        current = db.latest_odds(con, r["match_id"])
        for x in a:
            seen = current[x["selection"]]["captured_at"]
            if (now - model.parse(seen)).total_seconds() > cfg["value"]["odds_max_age_hours"]*3600:
                x["label"], x["why"] = "AVOID", "Odds are stale (not confirmed by the source recently)."
        best = max(a, key=lambda x: (rank[x["label"]], x["ev"])) if a else None
        matches.append({"league": cfg["leagues"][r["league"]], "kickoff": local(r["kickoff"]),
            "home": team_stats(con, r["home"], r["league"], r["kickoff"]),
            "away": team_stats(con, r["away"], r["league"], r["kickoff"]),
            "xg": (r["home_xg"], r["away_xg"]), "p": json.loads(r["probs"]), "a": a, "best": best,
            "label": best["label"] if best else "AVOID", "quality": json.loads(r["quality"]),
            "made": local(r["created_at"])})
    perf = metrics.performance(con)
    for b in perf["bets"]:
        b["when"] = local(b["kickoff"], "%d %b")
    last = lambda step: con.execute("SELECT at FROM runs WHERE step=? AND ok=1 ORDER BY id DESC LIMIT 1", (step,)).fetchone()
    update, pred = last("download"), last("predict")
    # failures from the most recent run only
    failures = con.execute("SELECT * FROM runs WHERE ok=0 AND at=(SELECT MAX(at) FROM runs)").fetchall()
    worse = bool(perf["model"] and perf["model"]["n"] >= 50 and perf["model"]["log_loss"] > perf["market"]["log_loss"])
    env = Environment(loader=FileSystemLoader(Path(__file__).parent), autoescape=True)
    html = env.get_template("dashboard.html").render(
        matches=matches, perf=perf, bt=backtest, cfg=cfg, synthetic=synthetic, names=value.NAMES,
        worse=worse, failures=failures, generated=local(db.iso(now)), generated_utc=db.iso(now),
        last_update=local(update["at"]) if update else "never (no real source connected)" if synthetic else "never",
        last_pred=local(pred["at"]) if pred else "never",
        balance=cfg["paper"]["bankroll"] + perf["money"]["profit"])
    out = Path(out); out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(html, encoding="utf-8")
