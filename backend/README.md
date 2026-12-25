# CodeSentra backend

The local-machine phase provides password accounts, signed sessions, per-user projects, private local archive storage, and read-only tracking of Git repositories already on this machine. It uses FastAPI and SQLite. GitHub sign-in and online repository tracking are a separate later phase.

## Project layout

```text
backend/
├── app/
│   ├── api/             # API router, auth dependency, route handlers
│   ├── core/            # Settings and password/token security
│   ├── db/              # SQLite connection and schema initialization
│   ├── repositories/    # SQL persistence for users and projects
│   ├── schemas/         # Request and response validation
│   ├── services/        # Account, project, and local Git analysis rules
│   └── main.py          # FastAPI app setup and lifecycle
├── tests/               # API behavior and ownership tests
├── data/                # Local SQLite DB and archives (created at runtime)
├── requirements.txt
└── requirements-dev.txt
```

Route handlers stay small: they validate the HTTP request, call a service, and return a response. Services own behavior, repositories own SQL, and schemas define the frontend-facing API shape.

## Run from VS Code

Open the repository root (`EDISem3`) in VS Code. Install the Microsoft Python extension if it is not already available. Use **Terminal → New Terminal** to open two integrated terminals.

Use Python 3.10 or newer and Node.js 20 or newer.

### Terminal 1: backend

```bash
cd backend
python -m venv .venv
```

Activate the virtual environment, then install dependencies and start the API:

```bash
# macOS / Linux
source .venv/bin/activate
pip install -r requirements-dev.txt
cp .env.example .env
uvicorn app.main:app --reload --port 8000
```

```powershell
# Windows PowerShell
.venv\Scripts\Activate.ps1
pip install -r requirements-dev.txt
Copy-Item .env.example .env
uvicorn app.main:app --reload --port 8000
```

To use VS Code's Run and Debug panel instead, select the `CodeSentra API` configuration in `.vscode/launch.json`. Create `backend/.env` first. Select the interpreter at `backend/.venv` if VS Code has not picked it automatically.

### Terminal 2: frontend

```bash
cd frontend
npm install
npm run dev
```

Open the local URL Vite prints, usually `http://localhost:8443`. The Vite development server forwards `/api` requests to `http://127.0.0.1:8000`. Keep both terminals running while using the app.

## Test phase 1

With the backend virtual environment active and the terminal in `backend/`, run:

```bash
pytest -q
```

The backend tests cover account creation and login, project ownership, archive validation/storage, local Git registration/analysis, and the selected pytest runner. For an HTTP-level manual check, open `http://localhost:8000/docs`, create an account with `POST /api/auth/signup`, authorize with its returned bearer token, then register a local repository and analyze it. The frontend sign-up screen can also create the account; tracked projects should persist after a page reload.

## API routes

| Method | Route | Purpose |
| --- | --- | --- |
| `GET` | `/api/health` | Service health |
| `POST` | `/api/auth/signup` | Create an account and issue a bearer token |
| `POST` | `/api/auth/login` | Sign in and issue a bearer token |
| `GET` | `/api/projects` | List the signed-in user's projects |
| `POST` | `/api/projects` | Save a project under the signed-in user |
| `DELETE` | `/api/projects/{id}` | Delete an owned project |
| `POST` | `/api/projects/local-git` | Register a local repository path under the signed-in user |
| `GET` | `/api/projects/{id}/local-git/status` | Read the current branch, worktree status, and commits since the baseline |
| `POST` | `/api/projects/{id}/local-git/analyze` | Compare local refs or a ref against `WORKTREE`; return changed files and static test-file matches |
| `POST` | `/api/projects/{id}/local-git/tests` | Execute selected repository-relative Python pytest files after an explicit request; 120-second timeout |
| `POST` | `/api/archives?project_id=…&variant=baseline\|target` | Store a `.zip`, `.tar.gz`, or `.tgz` archive |

Archive uploads stream to disk in chunks, default to a 100 MB limit, and are not extracted. User ownership comes from the verified bearer token rather than a client-supplied ID.

## Configuration and deployment notes

Copy `.env.example` to `.env` for local configuration. `DATABASE_PATH` and `ARCHIVE_DIR` accept absolute paths or paths relative to `backend/`. Set a private, random `JWT_SECRET` outside local development. Set `CORS_ORIGINS` to the deployed frontend origin and use persistent storage for both the database and archive directory. SQLite and local disk storage are intended for phase 1 development; production multi-instance deployment will need shared database and object storage.

`LOCAL_REPOSITORY_ROOTS` is a comma-separated list of folders that CodeSentra may inspect. The example allows the project folder containing this checkout. Add other local project folders explicitly, using absolute paths where possible, then restart the backend. The API resolves symlinks and rejects repositories outside these roots. Analysis reads Git diffs and test-file imports without executing code. The separate test endpoint runs only user-selected pytest files in a trusted local Python repository after an explicit request; it does not switch branches, modify files, push commits, or contact GitHub.

## Local repository tracking

In the Import page, choose **Track Local Git Repo**, enter the absolute repository path, and set the base and target refs. `WORKTREE` compares the baseline commit to the current local working tree, including non-ignored untracked files. Branch names and commit SHAs compare two committed trees. CodeSentra stores the resolved local path with the signed-in user's project record, then re-reads that repository when you refresh its analysis.

The analyzer reports changed paths and line counts, discovers common test-file naming patterns, and ranks static import/path matches. It does not discover individual test functions or indirect runtime dependencies. The Random Forest scores are estimates from the bundled training data and may not generalize to a new repository. GitHub OAuth, GitHub App setup, online repository cloning, and continuous remote tracking are reserved for the next phase.
