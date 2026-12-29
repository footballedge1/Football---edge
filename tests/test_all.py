import sqlite3
from datetime import datetime, timedelta
from pathlib import Path
import numpy as np, pytest, yaml
from footballedge import db, model, value, metrics, pipeline
from footballedge.sources import footballdata, synthetic

CFG = yaml.safe_load((Path(__file__).parent.parent/"config.yaml").read_text())
NOW = datetime(2026, 12, 29, 10, 0)

def test_probabilities_sum_to_one():
    for lh, la in [(.2, .2), (1.5, 1.1), (4.0, .5)]:
        p = model.probabilities(lh, la)
        assert p["H"]+p["D"]+p["A"] == pytest.approx(1) and p["O25"]+p["U25"] == pytest.approx(1)
    assert model.probabilities(2, 1)["H"] == pytest.approx(model.probabilities(1, 2)["A"])

def test_margin_removed():
    fair, over = value.fair_probs({"H": 2.0, "D": 3.4, "A": 3.6})
    assert sum(fair.values()) == pytest.approx(1) and over > 0

def test_model_ignores_future_matches():
    data = [m for m, _, _ in synthetic.generate(CFG, NOW) if m["league"] == "E0"]
    cut = NOW - timedelta(days=100)
    a = model.fit(data, cut)
    altered = [{**m, "home_goals": 9} if model.parse(m["kickoff"]) >= cut else m for m in data]
    assert a["att"] == model.fit(altered, cut)["att"]

def test_stronger_team_gets_more_expected_goals():
    ms = [{"home": h, "away": a, "home_goals": 3 if h == "S" else 0, "away_goals": 3 if a == "S" else 0,
           "kickoff": db.iso(NOW - timedelta(days=i+1))}
          for i, (h, a) in enumerate([("S", "W"), ("W", "S")]*20)]
    lh, la = model.expected_goals(model.fit(ms, NOW), "W", "S")
    assert la > lh

def test_assessment_labels():
    odds = {s: {"price": p, "market_price": m, "captured_at": db.iso(NOW)}
            for s, p, m in [("H", 2.3, 2.0), ("D", 3.4, 3.4), ("A", 3.4, 3.6)]}
    probs = {"H": .55, "D": .25, "A": .20}
    q = {"insufficient": False}
    assert value.assess(probs, odds, q, CFG["value"], NOW)[0]["label"] == "VALUE CANDIDATE"
    assert {a["label"] for a in value.assess(probs, odds, {"insufficient": True}, CFG["value"], NOW)} == {"AVOID"}
    assert value.assess(probs, odds, q, CFG["value"], NOW + timedelta(days=9))[0]["why"].startswith("Odds are stale")

def test_no_duplicates_and_immutable(tmp_path):
    con = db.connect(tmp_path/"t.db")
    synthetic.feed(con, synthetic.generate(CFG, NOW), NOW)
    assert pipeline.predict(con, CFG, NOW) > 0
    assert pipeline.predict(con, CFG, NOW) == 0
    for sql in ("UPDATE predictions SET home_xg=0", "DELETE FROM predictions"):
        with pytest.raises(sqlite3.IntegrityError):
            con.execute(sql)

def test_settlement_and_drawdown():
    assert metrics.won("O25", 2, 1) and metrics.won("U25", 1, 1) and metrics.won("D", 0, 0)
    m = metrics.money([{"profit": p, "stake": 1} for p in (1.5, -1, -1, .8)])
    assert m["profit"] == pytest.approx(.3) and m["drawdown"] == pytest.approx(2)

def test_footballdata_import(tmp_path):
    # hand-written rows in the source's column layout, not real matches
    text = ("\ufeffDiv,Date,Time,HomeTeam,AwayTeam,FTHG,FTAG,B365H,B365D,B365A,AvgH,AvgD,AvgA\n"
            "E0,26/12/2026,15:00,Test A,Test B,2,1,2.0,3.4,3.6,1.98,3.35,3.5\n"
            "E0,02/01/2027,17:30,Test B,Test A,,,2.5,,3.0,2.4,3.1,2.9\n"
            "E0,bad,,X,Y,,,,,,,,\n")
    con = db.connect(tmp_path/"t.db")
    assert footballdata.ingest_text(con, text, CFG["leagues"], NOW) == 2
    rows = con.execute("SELECT * FROM matches ORDER BY kickoff").fetchall()
    assert rows[0]["home_goals"] == 2 and rows[1]["home_goals"] is None
    assert rows[1]["kickoff"] == "2027-01-02T17:30:00Z"
    assert set(db.latest_odds(con, rows[1]["id"])) == {"H", "A"}   # missing draw price is not invented

def test_real_mode_end_to_end_with_fake_download(tmp_path, monkeypatch):
    """Real-data path with the network replaced by synthetic CSV text."""
    from datetime import datetime, timezone
    from footballedge import run
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    lines = {"E0": [], "F1": []}
    for m, pre, _ in synthetic.generate(CFG, now):
        ko = model.parse(m["kickoff"])
        score = f'{m["home_goals"]},{m["away_goals"]}' if ko < now else ","
        lines[m["league"]].append(f'{m["league"]},{ko:%d/%m/%Y},{ko:%H:%M},{m["home"]},{m["away"]},{score},'
            + ",".join(str(pre[s][i]) for i in (0, 1) for s in "HDA"))
    head = "Div,Date,Time,HomeTeam,AwayTeam,FTHG,FTAG,B365H,B365D,B365A,AvgH,AvgD,AvgA\n"
    class Reply:
        def __init__(self, url):
            self.content = (head + "\n".join(lines["F1" if url.endswith("F1.csv") else "E0"])).encode()
        def raise_for_status(self): pass
    monkeypatch.setattr(footballdata.requests, "get", lambda url, timeout: Reply(url))
    monkeypatch.setattr(run, "ROOT", tmp_path)
    (tmp_path/"config.yaml").write_text(yaml.safe_dump(CFG))
    run.main("real"); run.main("real")
    assert "SYNTHETIC DEMO" not in (tmp_path/"site"/"index.html").read_text()
