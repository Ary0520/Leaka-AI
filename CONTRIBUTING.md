# Contributing to Leaka AI

Thanks for helping. Leaka is a small project with one maintainer, so this guide is mostly about making
your contribution easy to review and merge.

## Before you start

- **New here?** [Write a Bug or Not? level](frontend/arena/README.md): one small HTML file with a bug that fools the
  AI. No API key, no setup, and no issue needed first.
- **Small fixes** (typos, docs, an obvious bug with a test): open a pull request directly.
- **Anything bigger** (a feature, a new integration, a refactor, a dependency change): **open an issue first**
  and wait for a maintainer to agree on the approach. Unrequested large PRs are usually closed, however good they are.
- Look for issues labelled [`good first issue`](https://github.com/Ary0520/Leaka-AI/labels/good%20first%20issue)
  or [`help wanted`](https://github.com/Ary0520/Leaka-AI/labels/help%20wanted). Comment on one before starting so
  two people don't build the same thing.
- Security problems: **don't open an issue.** Follow [SECURITY.md](SECURITY.md).

## Local development

Follow **Run it yourself** in the [README](README.md#run-it-yourself) to get the backend and frontend running.

### Backend tests

```bash
cd backend
source .venv/bin/activate
pip install -r requirements.txt -r requirements-dev.txt
pytest
```

Tests run on SQLite with no API keys and no network. New behaviour needs a test. Bug fixes need a test that
fails before the fix.

### Frontend checks

```bash
cd frontend
npm run typecheck
npm run build
```

CI runs the backend tests and the frontend type-check and build on every pull request. A PR with red CI won't be
reviewed until it's green.

## Making a change

1. Fork the repo and create a branch from `main`: `fix/short-description`, `feat/short-description` or
   `docs/short-description`.
2. Keep the PR focused on one thing. Don't mix a refactor with a feature, or reformat files you didn't change.
3. Match the code around you. The backend is FastAPI + SQLAlchemy, the frontend is Next.js + React Query + Tailwind.
4. Use [Conventional Commits](https://www.conventionalcommits.org): `fix(worker): …`, `feat(jira): …`, `docs: …`.
5. Fill in the pull request template, including how you tested the change.

### Things that need extra care

- **Secrets and credentials.** Leaka stores model keys, integration tokens and test-account credentials. Never log
  them, never return them from an API unredacted, and store new ones through `backend/app/secrets_store.py`.
- **Tenant isolation.** Every endpoint that takes an id (test, suite, environment, application, workspace) must
  check that the caller owns it or belongs to its workspace.
- **Outbound requests.** Any URL a user or a web page can influence must go through the SSRF guard.
- **Prompts.** Changes to the agent's task prompt (`backend/app/worker.py`) change behaviour for every user.
  Describe before-and-after runs in the PR.
- **Database changes.** Update `backend/app/models.py` and add the matching additive migration in
  `backend/app/migrations.py`. Existing databases must keep working.

## AI-assisted contributions

You may use AI coding tools (Claude Code, Cursor, Copilot, Codex and others). We also ask the following, because
reviewing confident, untested, generated code is what burns out maintainers:

1. **You are the author.** You must understand every line you submit and be able to explain and change it in review.
   "The AI wrote it" is not an answer to a review question.
2. **You ran it.** You ran the tests and exercised the change yourself. Say how in the PR.
3. **Disclose it.** Tick the AI box in the PR template and say briefly what the tool did (e.g. "drafted the
   tests with Claude Code; I rewrote the fixture").
4. **No autonomous agent PRs or issues.** A human must review the change and open the pull request or issue. Accounts
   that open bulk, unreviewed, agent-generated PRs will be blocked.
5. **Keep it small.** Generated PRs tend to sprawl. One concern per PR.
6. **Write to us yourself.** Write issue and PR descriptions, and review replies, in your own words. Short is fine.

Coding agents working in this repo should read [AGENTS.md](AGENTS.md).

## Review and merge

- A maintainer reviews every PR. Expect a first response within about a week; ping the PR if it's been longer.
- PRs are squash-merged into `main`.
- By contributing, you agree that your contribution is licensed under [AGPL-3.0](LICENSE), the project's license.

## Code of conduct

Be kind and assume good faith. See [CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md).
