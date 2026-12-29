"""python -m footballedge.run demo | real"""
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
import yaml
from . import backtest, db, pipeline, site
from .sources import footballdata, synthetic

ROOT = Path(__file__).resolve().parent.parent

def main(mode):
    cfg = yaml.safe_load((ROOT/"config.yaml").read_text())
    now = datetime.now(timezone.utc).replace(tzinfo=None, microsecond=0)
    path = ROOT/"data"/f"{mode}.db"           # synthetic and real data never share a file
    path.parent.mkdir(exist_ok=True)
    if mode == "demo":
        path.unlink(missing_ok=True)
        con = db.connect(path)
        data = synthetic.generate(cfg, now)
        t = now - timedelta(weeks=8)
        while t < now:                        # replay: results appear only as time passes
            synthetic.feed(con, data, t); pipeline.predict(con, cfg, t); t += timedelta(days=3)
        synthetic.feed(con, data, now)
    else:
        con = db.connect(path)
        footballdata.update(con, cfg, now)
    pipeline.predict(con, cfg, now)
    bt = backtest.run(con, cfg)
    site.build(con, cfg, now, ROOT/"site"/"index.html", bt, synthetic=mode == "demo")
    con.commit()
    print(f"matches={con.execute('SELECT COUNT(*) FROM matches').fetchone()[0]} "
          f"predictions={con.execute('SELECT COUNT(*) FROM predictions').fetchone()[0]} "
          f"bets={con.execute('SELECT COUNT(*) FROM bets').fetchone()[0]}")
    if bt:
        for k in ("validation", "test"):
            r = bt[k]
            print(k, "logloss model/market", round(r["model"]["log_loss"], 4), round(r["market"]["log_loss"], 4),
                  "bets", r["money"]["n"], "roi", r["money"]["roi"])
    con.close()

if __name__ == "__main__":
    if sys.argv[1:] not in (["demo"], ["real"]):
        sys.exit(__doc__)
    main(sys.argv[1])
