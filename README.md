# Football Edge (FE-01)

    pip install -r requirements.txt
    python -m pytest
    python -m footballedge.run demo    # invented data, writes site/index.html
    python -m footballedge.run real    # downloads football-data.co.uk CSVs

## Status
| Milestone | State |
|---|---|
| 1 Structure, database, dashboard | Built, tested on synthetic data |
| 2 Data ingestion | Written; NOT yet tested against the real download |
| 3 Poisson engine | Built, tested on synthetic data |
| 4 Odds comparison, EV | Built, tested on synthetic data |
| 5 Backtesting | Basic walk-forward built; closing line value only in paper tracker |
| 6 Paper trading | Built; prospective trading has not started |
| 7 Scheduling, notifications | Not active: manual demo publish only; no notifications |
| 8 Cloud hosting | Not done |

## Cloud setup (GitHub)
Settings > Pages > Source: GitHub Actions. Then Actions > Publish Football Edge demo > Run workflow.
The workflow publishes synthetic data only and has no schedule.

## Real data: on hold
football-data.co.uk says its data is for private individuals and not for commercial or
data-training products built with bots, scrapers or AI (https://football-data.co.uk/data.php).
Before automating downloads in this public repository, get the site's permission or
choose a source whose terms allow it.

## Limits
Free source: odds are periodic snapshots, not live, and cover no xG or injuries.
Team names must match between result and fixture files.
