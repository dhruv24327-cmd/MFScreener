# Publish the daily fund data (one-time setup, about 10 minutes)

The data engine runs on GitHub Actions each day and publishes three kinds of file on GitHub Pages:

| File | Content |
|---|---|
| `meta.json` | as-of date, counts, quality-gate results |
| `app_data.json` | all funds, both plans, all metrics and ranks (about 7 MB) |
| `funds/<fund_id>.json` | monthly NAV, 3Y rolling series, managers, sector weights |

## Steps

1. Sign in to github.com. Create a new **public** repository, for example `fund-data`. Do not add a README.
2. In the repository: Settings > Pages > Build and deployment > Source: **GitHub Actions**.
3. Push this folder (`MF-Analysis`) to the repository. The `.gitignore` keeps NAV caches, raw downloads and outputs out.
4. Actions tab > "Daily fund data" > Run workflow. Tick "Fetch every NAV history again" for the first run. It takes about 15–25 minutes.
5. When the run is green, open `https://<your-github-name>.github.io/fund-data/meta.json`. You should see today's or the last business day's `as_of`.
6. In the Base44 prompts (handoff Part G), replace `<DATA_BASE_URL>` with `https://<your-github-name>.github.io/fund-data`.

## "Refresh data now" button in Base44 (optional, Phase 6)

1. github.com > Settings > Developer settings > Fine-grained tokens > Generate new token.
2. Repository access: only `fund-data`. Permissions: Actions = Read and write. Nothing else.
3. In Base44, save the token as secret `GITHUB_TOKEN`. Never paste it into a prompt or page.
4. The backend function sends `POST https://api.github.com/repos/<owner>/fund-data/actions/workflows/daily-data.yml/dispatches` with body `{"ref":"main"}`.

## Schedule

| Run | IST | UTC |
|---|---|---|
| Main | 23:45 daily | 18:15 |
| Late NAVs | 07:00 daily | 01:30 |
| Full history refresh | Sunday 02:30 | Saturday 21:00 |

GitHub can start scheduled runs some minutes late. If a quality gate fails, the run is red, nothing is published, and GitHub sends you an email.

## Run it on this PC instead

```powershell
cd "C:\Users\AIWIN CT\MF-Analysis\scripts"; py s01_universe.py; py -u s02_nav.py; py -u s09_app_export.py
```

The output is in `output\app`.

## Known risk

AMFI's site (portal.amfiindia.com) sometimes refuses requests from outside India. GitHub runners are in the US. If step 1 of the run fails on the NAVAll download, tell Claude. The fix is a fallback that rebuilds the latest NAVs from mfapi.in.
