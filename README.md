# Article ingestion & OptiBot

Zendesk → Markdown → Gemini File Search. Bootstrap collects ≥30 articles;
later runs use a watermark and content hashes to upload only changes. Conversion
preserves headings, relative links and code blocks while removing navigation/ads.
The CLI runs once and exits.

## Setup and run

Requires Python 3.10+ or Docker Desktop with Linux containers. If `.env` does not
exist, copy `.env.sample` to `.env` and set your Gemini `API_KEY`.
Set `VECTOR_STORE_ID=fileSearchStores/...` to match your state, or leave it blank
to reuse the saved store.

```powershell
py -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe main.py
```

If no local store exists, run `.\.venv\Scripts\python.exe main.py create-store`
before the last command. Subsequent runs need only the last command.
Docker uses a separate store:

```powershell
docker compose build
docker compose run --rm pipeline python main.py create-store
docker compose run --rm pipeline
```

Build initially or after code/dependency changes; create the store if missing
(existing state reuses its store). Subsequent Docker runs need only the last line.
[Compose](compose.yaml) persists state in `evidence/docker/data/`.
Exit codes: `0` complete; `1` error/backlog; `130` interrupted.
The evidence below used `docker run`; the new Compose configuration is unverified.

## Execution evidence — 2026-12-31

| Item | Result / evidence |
| --- | --- |
| AI Studio | [“How do I add a YouTube video?” with citations](docs/evidence/ai-studio-youtube.png) |
| Answer scope | [Declines a poetry request](docs/evidence/ai-studio-out-of-scope.png); [acknowledges missing error-code information](docs/evidence/ai-studio-missing-information.png) |
| Docker build | Exit 0: [screenshot](docs/evidence/docker-build-success.png), [log](docs/evidence/docker-build.log) |
| Docker sync | added=30, updated=0, skipped=0, failed=0, completed=true, exit 0: [screenshot](docs/evidence/docker-run-success.png), [log](docs/evidence/docker-run.log) |
| Cloud manual #4 | Success, skipped=30, failed=0, checkpoint ready: [screenshot](docs/evidence/github-manual-success.png), [run/log](https://github.com/phuocnguyen10051307/news_scraping/actions/runs/52919597428) |

## Daily job and limitations

[Workflow/logs](https://github.com/phuocnguyen10051307/news_scraping/actions/workflows/daily-sync.yml)
are scheduled for **15:30 Vietnam time** (`30 8 * * *` UTC). Set repository secrets
`API_KEY`, `VECTOR_STORE_ID`, `STATE_ENCRYPTION_KEY` (a Fernet key), and the variable
`DAILY_SYNC_ENABLED=true`. Install `requirements-actions.txt`, then seed complete
state once with `scripts/actions_state.py seed --repository OWNER/REPO --data-dir data`;
set `GH_TOKEN`, `STATE_ENCRYPTION_KEY` and `VECTOR_STORE_ID` in the helper environment.
The workflow restores/saves encrypted checkpoints on `pipeline-state`.
Keep all of `DATA_DIR` and one writer per store. For a running/blocked checkpoint,
disable scheduling and reconcile remote operations before recovery.

Chunking: **400 tokens maximum per chunk, 40-token overlap**. The API does not
report the total chunk count; the actual embedded-chunk logging requirement remains
unmet. Estimates and answer grounding chunks are not substitutes.
**No successful `schedule` run is evidenced yet**; manual runs use `workflow_dispatch`.
The [prompt file](prompts/assistant.txt) matches the assignment verbatim;
AI Studio prompt configuration and the OptiBot trial/chat warm-up remain unconfirmed.
