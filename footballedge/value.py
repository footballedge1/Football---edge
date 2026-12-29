"""Compare model probabilities with prices. 'price' is one bookmaker (bettable),
'market_price' is the market average (used as the reference opinion)."""
from .model import parse

GROUPS = [("H", "D", "A"), ("O25", "U25")]
NAMES = {"H": "Home win", "D": "Draw", "A": "Away win", "O25": "Over 2.5", "U25": "Under 2.5"}

def fair_probs(prices):
    """Remove the bookmaker margin proportionally. Returns (probabilities, overround)."""
    inv = {k: 1/v for k, v in prices.items()}
    s = sum(inv.values())
    return {k: v/s for k, v in inv.items()}, s - 1

def assess(probs, odds, quality, cfg, now):
    out = []
    for group in GROUPS:
        if not all(s in odds for s in group):
            continue
        fair, margin = fair_probs({s: odds[s]["market_price"] for s in group})
        for s in group:
            o = odds[s]
            adjusted = cfg["model_weight"]*probs[s] + (1-cfg["model_weight"])*fair[s]
            ev, raw = adjusted*o["price"] - 1, probs[s]*o["price"] - 1
            age = (now - parse(o["captured_at"])).total_seconds()/3600
            if quality["insufficient"]:
                label, why = "AVOID", "Not enough match history for one of the teams."
            elif age > cfg["odds_max_age_hours"]:
                label, why = "AVOID", f"Odds are stale ({age:.0f} hours old)."
            elif ev > cfg["suspicious_ev"]:
                label, why = "MONITOR", "Edge is implausibly large; check team news and data before trusting it."
            elif ev >= cfg["min_ev"] and o["price"] <= cfg["max_odds"]:
                label, why = "VALUE CANDIDATE", (f"Adjusted estimate {adjusted:.0%} vs market {fair[s]:.0%}. "
                                                 "A possible edge, not proof of profit.")
            elif ev >= cfg["min_ev"]:
                label, why = "MONITOR", "Long odds: small probability errors swing the result."
            elif raw >= cfg["min_ev"]:
                label, why = "MONITOR", "The model alone sees value, but it disappears once blended with the market."
            else:
                label, why = "AVOID", "The price does not compensate for the estimated risk."
            out.append({"selection": s, "price": o["price"], "implied": 1/o["price"], "fair": fair[s],
                        "model": probs[s], "adjusted": adjusted, "ev": ev, "raw_ev": raw,
                        "overround": margin, "label": label, "why": why, "odds_at": o["captured_at"]})
    return out
