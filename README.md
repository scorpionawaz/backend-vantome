# Vantome Backend (FastAPI)

## 1. Project Overview

Vantome is an AI-assisted operations platform for Google Cloud Run services. This backend repository provides authentication, service/account management, GCP integrations, live log/state streaming, and realtime assistant sessions over WebSocket.

This is the backend repository only.

Related frontend repository:
- https://github.com/Shriniwas27/frontend

## 2. What This Repo Contains

- `main.py`: API and websocket routes.
- `database.py`: MongoDB connection and collections.
- `operations/`: cloud operations (projects, services, logging, rollback, metrics).
- `vantome/`: assistant runtime.
- `ventomeloganalyzer/`: log analysis and suggestion engine.
- `.env.example`: backend environment template.

## 3. Backend Features

- User signup/signin with token issuance.
- Account and service registration APIs.
- GCP projects and Cloud Run service discovery.
- Agent state endpoint (`/api/agents/{agent_id}/state`).
- Server-Sent Events log stream (`/api/agents/{agent_id}/logs/stream`).
- Assistant websocket endpoint (`/vantome-agent/`).

## 4. Prerequisites

- Python 3.10+
- MongoDB (local or cloud)
- GCP service account credentials (uploaded through UI)
- Gemini API key

## 5. Setup and Run

### 5.1 Create virtual environment

```bash
python -m venv .venv
```

Windows PowerShell:

```powershell
.\.venv\Scripts\Activate.ps1
```

### 5.2 Install dependencies

```bash
pip install -r requirements.txt
```

### 5.3 Configure environment

Create `.env` from `.env.example`.

Linux/macOS:

```bash
cp .env.example .env
```

Windows PowerShell:

```powershell
Copy-Item .env.example .env
```

### 5.4 Start backend

```bash
python main.py
```

Default URL: `http://localhost:8080`

## 6. Environment Variables

Reference: `.env.example`

Most important keys:
- `MONGO_DETAILS` or `MONGODB_URI`
- `MONGO_DB_NAME`
- `AUTH_SECRET`
- `TOKEN_TTL_SECONDS`
- `API_KEY`

## 7. API Summary

Auth and users:
- `POST /api/auth/signup`
- `POST /api/auth/signin`
- `POST /api/auth/register` (alias)
- `POST /api/auth/login` (alias)
- `GET /api/users/{user_id}`

Accounts and services:
- `POST /api/accounts`
- `GET /api/accounts/{user_id}`
- `POST /api/services`
- `GET /api/services`
- `PUT /api/services/{service_id}`
- `PATCH /api/services/{service_id}/status`
- `DELETE /api/services/{service_id}`

GCP and agent operations:
- `GET /api/projects/{user_id}`
- `GET /api/projects/{user_id}/services`
- `GET /api/agents/{agent_id}/state`
- `GET /api/agents/{agent_id}/logs/stream`
- `WS /vantome-agent/`

Health:
- `GET /api/health`

## 8. Frontend Integration

In the frontend repo `.env` set:

```env
VITE_BACKEND_URL=http://localhost:8080
```

Then run frontend dev server from:
- https://github.com/Shriniwas27/frontend

## 9. Quick Start

1. Run backend using sections 5.1 to 5.4.
2. Run frontend from the frontend repository.
3. Register/login from UI.
4. Upload GCP account credentials.
5. Register service and open Agent Details.
6. Verify state/log stream and assistant websocket flow.

## 10. Troubleshooting

- Mongo connection failure: verify `MONGO_DETAILS` or `MONGODB_URI`.
- GCP fetch issues: confirm service account permissions.
- AI call issues: verify `API_KEY`.
- CORS/host issues: ensure frontend points to correct backend URL.

## 11. Security Notes

- Do not commit `.env` or private credentials.
- Current CORS policy is permissive for development and should be restricted for production.
