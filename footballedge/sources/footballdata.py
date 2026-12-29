"""Real data from football-data.co.uk CSV files (no API key). Check the site's
terms before sharing the data. Kickoff times in the files are UK time."""
import csv, io
from datetime import datetime, timezone
from zoneinfo import ZoneInfo
import requests
from .. import db

BASE = "https://www.football-data.co.uk/"
SELECT = {"H": "H", "D": "D", "A": "A", "O25": ">2.5", "U25": "<2.5"}

def season_codes(now, count):
    y = now.year if now.month >= 7 else now.year - 1
    return [f"{(y-i)%100:02d}{(y-i+1)%100:02d}" for i in range(count)][::-1]

def num(row, key):
    try:
        v = float(row.get(key) or "")
        return v if 1.01 <= v <= 1000 else None
    except ValueError:
        return None

def parse_row(row):
    """Returns (match, pre_odds, close_odds) or None if the row is unusable."""
    try:
        fmt = "%d/%m/%Y" if len(row["Date"]) == 10 else "%d/%m/%y"
        t = datetime.strptime(f'{row["Date"]} {row.get("Time") or "15:00"}', fmt + " %H:%M")
        t = t.replace(tzinfo=ZoneInfo("Europe/London")).astimezone(timezone.utc)
        home, away, league = row["HomeTeam"].strip(), row["AwayTeam"].strip(), row["Div"].strip()
    except (KeyError, ValueError, AttributeError):
        return None
    if not home or not away:
        return None
    hg, ag = (row.get("FTHG") or "").strip(), (row.get("FTAG") or "").strip()
    done = hg.isdigit() and ag.isdigit() and int(hg) <= 20 and int(ag) <= 20
    season = t.year if t.month >= 7 else t.year - 1
    match = {"id": f"{league}-{season}-{home}-{away}", "league": league, "kickoff": db.iso(t),
             "home": home, "away": away, "home_goals": int(hg) if done else None,
             "away_goals": int(ag) if done else None, "synthetic": 0}
    def prices(c):
        out = {}
        for sel, s in SELECT.items():
            price, avg = num(row, f"B365{c}{s}"), num(row, f"Avg{c}{s}")
            if price and avg:
                out[sel] = (price, avg)
        return out
    return match, prices(""), prices("C")

def ingest_text(con, text, leagues, now):
    n = 0
    for row in csv.DictReader(io.StringIO(text.lstrip("\ufeff"))):
        parsed = parse_row(row)
        if not parsed or parsed[0]["league"] not in leagues:
            continue
        match, pre, close = parsed
        db.upsert_match(con, match, now)
        db.add_odds(con, match["id"], "pre", pre, now)
        db.add_odds(con, match["id"], "close", close, now)
        n += 1
    return n

def update(con, cfg, now):
    urls = [f"{BASE}mmz4281/{s}/{lg}.csv" for s in season_codes(now, cfg["history_seasons"]) for lg in cfg["leagues"]]
    urls.append(BASE + "fixtures.csv")
    for url in urls:
        try:
            r = requests.get(url, timeout=30)
            r.raise_for_status()
            n = ingest_text(con, r.content.decode("utf-8-sig", errors="replace"), cfg["leagues"], now)
            db.log(con, now, "download", True, f"{url.rsplit('/', 2)[-2:]}: {n} rows")
        except Exception as e:               # keep going; the dashboard shows the failure
            db.log(con, now, "download", False, f"{url}: {e}")
    con.commit()
