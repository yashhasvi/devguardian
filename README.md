# DevGuardian

**An AI-powered debugging and automated repair system for GitHub Actions failures.**

DevGuardian investigates failed CI workflows, uses Groq AI to propose code repairs, validates proposed changes in an isolated Docker environment, and produces an investigation report with supporting evidence.

## The problem

A failed CI pipeline often leaves developers searching through lengthy logs, identifying the root cause, editing code, and rerunning tests manually.

DevGuardian aims to shorten this process by combining failure analysis, AI-assisted repair, and automated verification.

## How it works

1. **Connect** — Connect a GitHub account and select a repository, or upload a ZIP project.
2. **Investigate** — Retrieve relevant failure information, source code, and test context.
3. **Diagnose** — Use Groq-powered AI analysis to identify the likely cause.
4. **Propose a repair** — Generate a suggested code patch.
5. **Validate** — Run baseline and patched tests in a restricted Docker container.
6. **Report** — Store the investigation result, timeline, modified files, and verification evidence.

A proposed repair is not considered verified merely because an AI model generated it. Docker test results provide the verification evidence.

## Architecture

    DevGuardian
         |
    +----+------------------+
    |                       |
    React UI           FastAPI backend
                            |
                     GitHub integration
                            |
                   Failure investigation
                            |
                      Groq AI analysis
                            |
                     Patch generation
                            |
                    Docker validation
                            |
                    Investigation report

## Technology stack

| Component | Technology |
|---|---|
| Frontend | React 19, Vite |
| Styling | Tailwind CSS |
| Backend | Python, FastAPI |
| AI provider | Groq |
| AI integration | OpenAI-compatible Python client |
| Source control | GitHub API and OAuth |
| Validation | Docker, Python, pytest |
| Persistence | SQLite |
| Token encryption | Fernet |

## Features

- GitHub OAuth authentication.
- GitHub repository selection and workflow investigation.
- Failed workflow log and source-context analysis.
- Groq-powered AI repair suggestions.
- Docker-based baseline and patched test execution.
- ZIP project upload and analysis.
- Investigation timeline and report.
- Test-result summaries and modified-file evidence.
- Restricted Docker execution with resource limits and network isolation.

## Project structure

    DevGuardian/
    ├── backend/
    │   ├── main.py
    │   ├── agent_fixer.py
    │   ├── analysis_service.py
    │   ├── database.py
    │   ├── docker_runner.py
    │   ├── github_auth.py
    │   ├── github_projects.py
    │   ├── github_service.py
    │   ├── github_tool.py
    │   ├── log_tool.py
    │   ├── project_uploads.py
    │   ├── requirements.txt
    │   └── .env.example
    ├── frontend/
    │   ├── src/
    │   ├── public/
    │   ├── package.json
    │   └── vite.config.js
    ├── trap-pack-tests/
    │   ├── trap16/
    │   ├── trap16.zip
    │   ├── trap17/
    │   └── trap17.zip
    └── README.md

## Prerequisites

- Python 3.12 or later.
- Node.js and npm.
- Docker Desktop or another compatible Docker Engine.
- A GitHub account and GitHub OAuth application.
- A Groq API key.

Docker must be running before attempting repair validation.

## Getting started

### 1. Clone the repository

    git clone https://github.com/yashhasvi/devguardian.git
    cd devguardian

### 2. Configure the backend

Open PowerShell:

    cd backend
    python -m venv .venv
    .\.venv\Scripts\Activate.ps1
    python -m pip install -r requirements.txt
    Copy-Item .env.example .env

Configure the values in ackend/.env.

Generate a Fernet encryption key:

    python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"

Set the generated value as DEVGUARDIAN_TOKEN_ENCRYPTION_KEY.

Start the backend:

    python -m uvicorn main:app --host 127.0.0.1 --port 8000 --reload

Backend URL: http://127.0.0.1:8000

Health check: http://127.0.0.1:8000/health

### 3. Configure the frontend

Open another PowerShell terminal:

    cd frontend
    npm ci
    npm run dev -- --host 127.0.0.1

Frontend URL: http://127.0.0.1:5173

### 4. Configure GitHub OAuth

Create a GitHub OAuth application and configure its callback URL to match:

    http://127.0.0.1:8000/api/auth/github/callback

Use the corresponding client ID and client secret in the backend environment file.

For local development, set FRONTEND_URL to:

    http://127.0.0.1:5173

Never publish OAuth credentials or API keys.

## Environment configuration

See ackend/.env.example for the configuration template.

Important settings:

- GROQ_API_KEY — Groq API key.
- GROQ_MODEL — AI model identifier.
- GITHUB_CLIENT_ID — GitHub OAuth client ID.
- GITHUB_CLIENT_SECRET — GitHub OAuth client secret.
- GITHUB_CALLBACK_URL — OAuth callback URL.
- DEVGUARDIAN_TOKEN_ENCRYPTION_KEY — Fernet encryption key.
- FRONTEND_URL — Frontend origin.
- COOKIE_SECURE — Secure-cookie setting.
- WEBHOOK_SECRET — GitHub webhook secret, when webhook verification is used.

## Demo projects

Download these sample projects to test DevGuardian's ZIP upload and automated repair workflows.

| Demo project | Download |
|---|---|
| Invoice demo | [Download ZIP](https://github.com/yashhasvi/devguardian/raw/refs/heads/main/demo-downloads/devguardian_invoice_demo.zip) |
| Checkout demo | [Download ZIP](https://github.com/yashhasvi/devguardian/raw/refs/heads/main/demo-downloads/devguardian_checkout_demo.zip) |
| Original demo project | [Download ZIP](https://github.com/yashhasvi/devguardian/raw/refs/heads/main/demo-downloads/devguardian-demo.zip) |

## Trap pack tests

Use these sample projects to test DevGuardian's repair and validation workflow.

- [Download Trap 16](https://github.com/yashhasvi/devguardian/raw/refs/heads/main/trap-pack-tests/trap16.zip)
- [Download Trap 17](https://github.com/yashhasvi/devguardian/raw/refs/heads/main/trap-pack-tests/trap17.zip)

The separate demo target repository is:

https://github.com/yashhasvi/devguardian-demo

## API overview

| Method | Endpoint | Purpose |
|---|---|---|
| GET | /health | Backend health check |
| GET | /api/repositories | List repositories |
| POST | /api/repositories | Register a repository |
| GET | /api/github/{owner}/{repo}/overview | Repository overview |
| GET | /api/github/{owner}/{repo}/runs | Workflow runs |
| GET | /api/github/{owner}/{repo}/runs/{run_id}/investigation | Investigation details |
| POST | /api/projects/{project_id}/analyze | Start uploaded-project analysis |
| GET | /api/projects/{project_id}/analysis | Retrieve analysis status |

## Security considerations

DevGuardian processes source code and test projects that may be untrusted.

The Docker validation environment applies restrictions including:

- Memory limits.
- CPU limits.
- Process limits.
- Network isolation.
- Read-only container configuration.
- Dropped Linux capabilities.
- No-new-privileges configuration.

These measures reduce risk but do not guarantee complete isolation or production-grade security.

Use test repositories and non-sensitive sample projects when evaluating the application.

Never commit .env files, API keys, OAuth credentials, encryption keys, databases, or private uploaded projects.

## Current project status

DevGuardian is a hackathon-stage prototype.

The GitHub investigation, AI-assisted repair, Docker validation, and ZIP upload workflows have been exercised with demonstration projects.

Production deployment, broader automated testing, and additional security validation remain areas for improvement.

## Author

**Dasari Yashasvi**

GitHub: https://github.com/yashhasvi

---

Built to make debugging less manual and software delivery more reliable.
