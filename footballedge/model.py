"""FE-01: time-weighted Poisson attack/defence ratings.

log(home goals) = base + home_adv + attack[home] - defence[away]
log(away goals) = base + attack[away] - defence[home]
Fitted jointly (so opponent strength is accounted for), older matches weigh less
(recent form), and ratings are pulled towards average (small samples)."""
from datetime import datetime
import numpy as np
from scipy.optimize import minimize
from scipy.stats import poisson

def parse(ts):
    return datetime.strptime(ts, "%Y-%m-%dT%H:%M:%SZ")

def fit(matches, as_of, half_life_days=180, shrinkage=2.0):
    """matches: dicts from ONE league. Only those kicked off before as_of are used."""
    past = [m for m in matches if m["home_goals"] is not None and parse(m["kickoff"]) < as_of]
    if len(past) < 30:
        return None
    teams = sorted({m["home"] for m in past} | {m["away"] for m in past})
    ix = {t: i for i, t in enumerate(teams)}
    n = len(teams)
    h = np.array([ix[m["home"]] for m in past]); a = np.array([ix[m["away"]] for m in past])
    hg = np.array([m["home_goals"] for m in past], float); ag = np.array([m["away_goals"] for m in past], float)
    w = np.array([0.5 ** ((as_of - parse(m["kickoff"])).days / half_life_days) for m in past])

    def loss(p):
        base, adv, att, dfn = p[0], p[1], p[2:2+n], p[2+n:]
        lh = np.exp(base + adv + att[h] - dfn[a]); la = np.exp(base + att[a] - dfn[h])
        value = np.sum(w * (lh - hg*np.log(lh) + la - ag*np.log(la))) + shrinkage*(att@att + dfn@dfn)/2
        eh, ea = w*(lh - hg), w*(la - ag)
        g = np.zeros_like(p)
        g[0] = eh.sum() + ea.sum(); g[1] = eh.sum()
        g[2:2+n] = np.bincount(h, eh, n) + np.bincount(a, ea, n) + shrinkage*att
        g[2+n:] = -np.bincount(a, eh, n) - np.bincount(h, ea, n) + shrinkage*dfn
        return value, g

    res = minimize(loss, np.zeros(2 + 2*n), jac=True, method="L-BFGS-B", bounds=[(-3, 3)]*(2+2*n))
    if not res.success:
        return None
    p = res.x
    counts = np.bincount(h, minlength=n) + np.bincount(a, minlength=n)
    return {"base": p[0], "adv": p[1], "att": dict(zip(teams, p[2:2+n])), "def": dict(zip(teams, p[2+n:])),
            "count": {t: int(counts[i]) for t, i in ix.items()}, "n": len(past)}

def expected_goals(mod, home, away):
    att, dfn = mod["att"], mod["def"]
    return (float(np.exp(mod["base"] + mod["adv"] + att.get(home, 0) - dfn.get(away, 0))),
            float(np.exp(mod["base"] + att.get(away, 0) - dfn.get(home, 0))))

def probabilities(lh, la, max_goals=12):
    g = np.arange(max_goals + 1)
    m = np.outer(poisson.pmf(g, lh), poisson.pmf(g, la))
    m /= m.sum()                       # redistribute the tiny truncated tail
    total = g[:, None] + g[None, :]
    over = float(m[total > 2].sum())
    return {"H": float(np.tril(m, -1).sum()), "D": float(np.trace(m)), "A": float(np.triu(m, 1).sum()),
            "O25": over, "U25": 1 - over, "BTTS": float(m[1:, 1:].sum())}
