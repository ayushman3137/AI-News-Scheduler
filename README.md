# AI News Scheduler

A software news digest that ranks new stories, summarizes them and links readers directly to the original publishers. The delivery workflow selects **up to five new stories every two hours** from a rolling 24-hour window. A quiet edition reports fewer stories instead of repeating older coverage.

**Workshop release · Phase 6**
The Python project runs locally. The cloud edition is a separate managed task with its own app conversation and Gmail connection. Cloning this repository does not activate a schedule or send email.

## What is complete?

| Phase | Completed work | Status |
| --- | --- | --- |
| 1. Foundation | Python 3.13 environment, SQLite schema and migrations, configuration, health checks and rotating logs | Complete |
| 2. Collection | Nine RSS and Atom sources, conditional requests, publisher timestamp checks, URL normalization and rejection records | Complete |
| 3. Editorial processing | Local MiniLM embeddings, relevance scoring, story matching and extractive summaries | Implemented. Human review still pending |
| 4. Delivery | Two-hour slots, durable outbox, story reservations, retry states, HTML reports and a tested Gmail handoff | Implemented. External worker required |
| 5. Reliability | Automated tests and a simulated 36-edition pilot | Simulation complete. Live pilot pending |
| 6. Cloud operation | Managed cloud schedule registered. One live test confirmed the app result and Gmail inbox copy | Initial delivery verified. Long-term monitoring pending |

## Try it on Windows

Use Python 3.13, PowerShell and an internet connection. Run these commands from the repository root. The pinned dependencies were tested on Windows x64.

```powershell
py -3.13 -m venv .venv
$py = ".\.venv\Scripts\python.exe"
& $py -m pip install -r requirements.lock
& $py setup_model.py
& $py scheduler.py init
& $py scheduler.py doctor
& $py -m pytest -q
```

The model setup downloads the [MiniLM-L6-v2 model](https://huggingface.co/sentence-transformers/all-MiniLM-L6-v2) and tokenizer at a pinned revision and checks both files. Initialization creates a fresh database and applies pending migrations. The offline tests use temporary databases and local model inference.

### Generate a digest without sending email

```powershell
& $py scheduler.py probe
& $py scheduler.py collect
& $py scheduler.py rank
Start-Process .\data\digest.html
```

The probe checks feed reachability. Collection verifies publication evidence. Ranking produces a working preview of eligible stories. The delivery layer applies the five-story cap and excludes reserved events. One manual preview can therefore contain more than five stories. If a command reports partial coverage, inspect the local JSON reports before using the result.

| Local output | Purpose |
| --- | --- |
| `data/collection.json` | Feed counts, verified URLs and coverage status |
| `data/ranked.json` | Scores, excerpts and editorial decisions |
| `data/digest.html` | Browser preview |
| `data/news.sqlite3` | Local article, story, run and outbox history |

## Architecture

```mermaid
flowchart LR
  A[RSS and Atom] --> B[Verify publisher and time]
  B --> C[(SQLite)]
  C --> D[MiniLM ranking and deduplication]
  D --> E[HTML preview]
  D --> F[Top five and outbox]
  F --> G[External delivery worker]
```

The local model selects sentences from publisher text. A heuristic score assigns up to 45 points for topic similarity, 25 for software terms, 15 for impact signals and 15 for freshness. Scores are ranking aids, not confidence estimates. Semantic similarity and shared headline terms identify likely duplicates. Version and event checks help preserve follow-ups.

The [cloud task template](docs/cloud-task.md) describes the independent laptop-off workflow. It uses live research and prior Gmail digests for duplicate checks. No Python server or hosted SQLite instance was deployed in Phase 6.

## Repository guide

| Path | Responsibility |
| --- | --- |
| [config](config/) | Publisher list, time zone, lookback and safe delivery defaults |
| [news_scheduler](news_scheduler/) | Collection, AI processing, rendering, delivery and diagnostics |
| [schema.sql](schema.sql) and [migrations](migrations/) | Empty schema and versioned upgrades |
| [tests](tests/) | Automated checks including [the pilot simulation](tests/test_pilot.py) |
| [editorial.csv](editorial.csv) | Sample editorial decisions |
| [verify.ps1](verify.ps1) | Dependency, database and test checks after setup |

## Verification and remaining work

The 36-slot simulation selected 180 distinct synthetic stories and tested replay protection. It used simulated transport. The one-time cloud test produced five matching links in the app and Gmail. These checks do not establish an uninterrupted production run.

- [ ] Observe 36 consecutive live editions and check for missed slots, duplicate messages and delivery delays above ten minutes.
- [ ] Complete human review of 20 summaries against publisher articles.
- [ ] Review publisher access terms, feed stability and operating costs before wider use.

## Privacy and publishing

Live scheduling and delivery are disabled in the workshop configuration. The repository excludes credentials, personal delivery details, message IDs, runtime databases, logs, downloaded model weights, generated reports and local environments. Use a private connector or secret store for account access. Only source code, public configuration, schema definitions, tests and documentation belong in version control.
