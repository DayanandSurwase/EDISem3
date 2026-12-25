# CodeSentra AI

CodeSentra AI is a code-change impact analysis and regression test selection project. The frontend is in [`frontend/`](frontend/README.md), the FastAPI service is in [`backend/`](backend/README.md), and the model and dataset work is in [`ml/`](ml/README.md).

## Current capabilities

- Email/password accounts with bearer-token sessions and per-user project records.
- Local Git tracking: inspect a repository on the same machine as the backend, compare refs or compare a base ref with `WORKTREE`, and identify changed files plus likely related test files using static import/path evidence. The separate runner executes explicitly selected repository-relative Python pytest files with a 120-second timeout.
- GitHub OAuth connection, repository and branch listing, and repository analysis. This requires a GitHub OAuth app configured in `backend/.env`; it has not been verified against this project’s live GitHub credentials.
- ML endpoints for regression-test ranking, coverage ranking, and commit defect-risk scoring. See [ML evaluation and limitations](ml/README.md).
- Local archive upload and storage. Archives are stored without executing their contents.

For the prepared end-to-end demonstration, see [`DEMO_GUIDE.md`](DEMO_GUIDE.md). It uses the public Pallets Click repository and records the real diff, focused pytest result, and full-suite result.

## Run locally in VS Code

Open the repository root in VS Code. Start the backend and frontend in separate integrated terminals.

Backend (Python 3.10+):

```bash
cd backend
python -m venv .venv
source .venv/bin/activate       # Windows: .venv\Scripts\Activate.ps1
pip install -r requirements-dev.txt
cp .env.example .env            # Windows: Copy-Item .env.example .env
uvicorn app.main:app --reload --port 8000
```

Frontend (Node.js 20+):

```bash
cd frontend
npm install
npm run dev
```

Open the local URL printed by Vite (usually `http://localhost:8443`). API documentation is at `http://localhost:8000/docs`. To track a local repository outside this checkout, add its parent folder to `LOCAL_REPOSITORY_ROOTS` in `backend/.env`, then restart the backend.

### GitHub OAuth setup

Create a GitHub OAuth App and set `GITHUB_CLIENT_ID`, `GITHUB_CLIENT_SECRET`, `GITHUB_REDIRECT_URI`, and `FRONTEND_URL` in `backend/.env`. The callback URL configured in GitHub must exactly match `GITHUB_REDIRECT_URI`. Keep the client secret private. Use a persistent, protected backend data directory because the current SQLite implementation stores GitHub access tokens there; this is suitable for a local demonstration, not a hardened multi-user deployment.

## Verification

```bash
cd backend && .venv/bin/pytest -q
cd ml && PYTHONPATH=. ../backend/.venv/bin/pytest -q
cd frontend && npm run build
```

The automated checks cover backend API behavior, local Git analysis, database migration, and ML components. A successful build does not verify live GitHub OAuth; that requires the OAuth app credentials and a browser sign-in.

## What the analysis claims mean

Local Git results are static file-level candidates, not proof that a test will fail or that all runtime dependencies were found. The test runner executes only selected pytest files after an explicit request. The Random Forest evaluations and their dataset scope are documented in [`ml/README.md`](ml/README.md). Model results should be presented with their measured evaluation protocol and limitations; they do not establish production reliability or generalization to arbitrary repositories. GitHub analysis downloads repository data to the backend’s configured local storage and does not continuously monitor remote changes.
