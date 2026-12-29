"""SYNTHETIC test data. Invented teams, random results, invented odds."""
from datetime import datetime, timedelta
import numpy as np
from .. import db, model

WORDS = ["Alder", "Birch", "Cedar", "Dune", "Ember", "Fjord", "Grove", "Harbor", "Iris", "Juniper",
         "Kestrel", "Lumen", "Maple", "Nimbus", "Onyx", "Pine", "Quartz", "Raven", "Sable", "Thistle"]

def schedule(teams):
    t, rounds = list(teams), []
    for i in range(len(t) - 1):
        pairs = [(t[j], t[-1-j]) for j in range(len(t)//2)]
        rounds.append([p if i % 2 == 0 else p[::-1] for p in pairs])
        t = [t[0], t[-1]] + t[1:-1]
    return rounds + [[p[::-1] for p in r] for r in rounds]

def generate(cfg, now, seed=7):
    """Returns a list of (match_with_final_score, pre_odds, close_odds)."""
    rng, out = np.random.default_rng(seed), []
    for league in cfg["leagues"]:
        teams = [f"Syn {w}" for w in WORDS[:20 if league == "E0" else 18]]
        att = dict(zip(teams, rng.normal(0, .25, len(teams))))
        dfn = dict(zip(teams, rng.normal(0, .2, len(teams))))
        rounds = schedule(teams)
        for season in range(now.year - 3, now.year + 1):
            start = datetime(season, 8, 10, 14, 0)
            start += timedelta(days=(5 - start.weekday()) % 7)
            for i, rnd in enumerate(rounds):
                day = start + timedelta(weeks=i)
                if day > now + timedelta(days=8):
                    break
                for k, (h, a) in enumerate(rnd):
                    ko = day + timedelta(hours=2*(k % 3), days=k % 2)
                    lh = float(np.exp(.15 + .25 + att[h] - dfn[a])); la = float(np.exp(.15 + att[a] - dfn[h]))
                    true = model.probabilities(lh, la)
                    def book(noise):
                        pre = {}
                        for group in (("H", "D", "A"), ("O25", "U25")):
                            q = np.array([true[s] for s in group]) * np.exp(rng.normal(0, noise, len(group)))
                            q /= q.sum()
                            for s, p in zip(group, q):
                                pre[s] = (round(float(1/(p*1.05)) * float(np.exp(rng.normal(.005, .03))), 2),
                                          round(float(1/(p*1.05)), 2))
                        return pre
                    out.append(({"id": f"SYN-{league}-{season}-{h}-{a}", "league": league, "kickoff": db.iso(ko),
                                 "home": h, "away": a, "home_goals": int(rng.poisson(lh)),
                                 "away_goals": int(rng.poisson(la)), "synthetic": 1}, book(.12), book(.05)))
    return out

def feed(con, data, now):
    """Reveal to the database only what would be known at `now`."""
    for match, pre, close in data:
        ko = model.parse(match["kickoff"])
        done = ko + timedelta(hours=2) <= now
        if ko > now + timedelta(days=8):
            continue
        db.upsert_match(con, match if done else {**match, "home_goals": None, "away_goals": None}, now)
        if done:
            db.add_odds(con, match["id"], "close", close, ko)
        known = con.execute("SELECT 1 FROM odds WHERE match_id=? AND kind='pre'", (match["id"],)).fetchone()
        if done and not known:          # backfilled history
            db.add_odds(con, match["id"], "pre", pre, ko - timedelta(days=2))
        elif not done and ko > now:     # current quote
            db.add_odds(con, match["id"], "pre", pre, now)
