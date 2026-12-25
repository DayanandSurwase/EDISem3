# CodeSentra AI — Live Repository Demonstration

This walkthrough uses the public [Pallets Click repository](https://github.com/pallets/click), cloned into `.demo_repos/click`. It compares two real upstream commits and runs the selected pytest files in that checkout. The clone is ignored by the main project Git repository and is preserved for repeat demonstrations.

## Recorded demonstration evidence

The checked out target is `656c391b60c9`, compared with base `4f776f287abe`. The selected commit changes 14 files (5 source files), with 65 additions and 331 deletions. CodeSentra found 9 candidate test files and built 11 static evidence links across 14 graph nodes. The commit-level Random Forest JIT risk estimate is 65/100; this is an estimate, not a file-level score or defect finding.

The app ran those 9 selected files with pytest: **1,019 passed, 1 skipped, 0 failed** in 6.64 seconds end to end (pytest itself reported 4.25 seconds). Running the Click repository’s full configured suite separately produced **2,682 passed, 24 skipped, 31,000 deselected, 1 xfailed** in 8.40 seconds. The focused run is not presented as equivalent to the full suite.

## Start the application in VS Code

Open the project root in VS Code. Start the backend in one integrated terminal:

```bash
cd backend
source .venv/bin/activate       # Windows PowerShell: .venv\Scripts\Activate.ps1
uvicorn app.main:app --reload --port 8000
```

Start the frontend in a second terminal:

```bash
cd frontend
npm run dev
```

Open the local URL printed by Vite (normally `http://localhost:8443`). Sign in with the demo account already set up for this workspace. Keep its password out of recordings and reports.

To track a local repository, its parent directory must be included in `LOCAL_REPOSITORY_ROOTS` in `backend/.env`. The demo clone is under the project root, which is already allowed by the example configuration. Restart the backend after changing that setting.

## Demonstration flow

### 1. Set the project context

Choose **click** in the project selector. The analysis compares the real base and target commit hashes shown in the dashboard. Use **Projects → Refresh local analysis** to fetch the current Git diff and static test-file evidence again.

### 2. Inspect the commit diff

Open **Code Comparison**. The file list and unified diff come from Git for the selected revisions, including documentation, source, and test changes. Symbol-level deltas are not available in this analysis, so the view says so instead of inventing them.

### 3. Explain the dependency graph

Open **Dependency Visualization**. It displays changed source files, candidate test files, and only static file links found by the analyzer. Each edge is a file-level static match, not a runtime call trace, code coverage result, or complete dependency graph.

### 4. Review test selection

Open **Regression Test Selection**. The 9 candidates are based on static import/path evidence and their Random Forest ranking scores. The default 0.50 threshold includes these candidates. Scores are model estimates trained on the data documented in [`ml/README.md`](ml/README.md); they do not prove that a test will fail or generalize to every repository.

### 5. Run the selected files

Press **Run Selected Tests**. For this local Python repository, the backend invokes pytest for only the selected repository-relative test files, applies a 120-second timeout, and returns pytest’s actual summary and output. The demonstrated run reported 1,019 passed, 1 skipped, and no failures. Individual pytest cases are not mapped back to candidate-file rows; the result panel shows the actual aggregate run.

The runner executes code from the selected local checkout. Use a repository you trust. No test process starts during analysis; it starts only after the explicit run action.

### 6. Review risk and reports

The risk page shows the commit-level `random_forest_jit` estimate and explains that the model does not provide feature attribution, file risk scores, historical risk series, or model-generated mitigation recommendations. Reports summarize saved analysis snapshots and changed module/test-link counts; they do not claim historical CI telemetry.

### 7. Demonstrate the full suite (optional)

The selected run shows focused test selection. For comparison, run the full upstream suite separately from the repository folder:

```bash
cd .demo_repos/click
PYTHONPATH=src ../../backend/.venv/bin/pytest -q tests
```

On the prepared checkout this produced 2,682 passed, 24 skipped, 31,000 deselected, and 1 expected failure. The repository’s pytest configuration excludes its marked stress tests by default.

## Re-run the project checks

From the project root:

```bash
cd backend && .venv/bin/pytest -q
cd ../ml && PYTHONPATH=. ../backend/.venv/bin/pytest -q
cd ../frontend && npm run build
```

The current workspace checks pass: backend 12 tests, ML 31 tests, and a successful production build. Vite reports existing configuration and bundle-size warnings; they do not fail the build.

## Scope and limitations to state in the presentation

- Local analysis reads Git diffs and test source files. Test links are file-level static evidence; indirect runtime dependencies are not measured.
- Selected local Python pytest files can be executed after the user requests a run. Other languages/frameworks are not run by this endpoint.
- Random Forest outputs are estimates; use the documented dataset scope and evaluation results. They are not guarantees of defect detection or test selection quality on arbitrary repositories.
- A single repository snapshot cannot produce historical trend claims.
- GitHub OAuth and private-repository access require an OAuth App configuration and a credentialed live check. Do not present that path as verified by this Click local-repository demonstration.
