# Backend Auth API

Simple backend with signup/signin and account setup.

## Features
- Signup with name, email, password
- Signin with email and password
- Save account details with uploaded `credentials.json`
- MongoDB storage (users + accounts)

## Endpoints
- `POST /api/auth/signup`
- `POST /api/auth/signin`
- `POST /api/auth/register` (alias of signup)
- `POST /api/auth/login` (alias of signin)
- `POST /api/accounts`
- `GET /api/accounts/{user_id}`
- `GET /api/users/{user_id}`
- `GET /api/health`

## Run
1. Install dependencies:
   - `python -m pip install -r requirements.txt`
2. Configure environment:
   - `MONGO_DETAILS=<mongodb-connection-string>`
   - Optional: `MONGO_DB_NAME=cybermedic_db`
3. Start server:
   - `python -m uvicorn main:app --host 0.0.0.0 --port 8001 --app-dir D:/josh/backend`
