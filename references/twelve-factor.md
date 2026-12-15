# Twelve-Factor App: Config, Logs, Disposability

- Source: https://12factor.net/config ; https://12factor.net/logs ; https://12factor.net/disposability
- Retrieved: 2026-12-16
- Version: no software version; each page says "Last updated 2017".

## Key points

Factor III, Config
- Config is anything that varies between deploys (backing-service URLs, credentials, hostnames). Keep it out of code; a quick test is whether the codebase could be open-sourced without leaking secrets.
- Config files outside version control are better than hardcoding but are error-prone (accidental commits, scattered formats).
- Store config in environment variables, and manage each variable independently per deploy rather than bundling named "environments" (dev/test/prod groups scale badly).

Factor XI, Logs
- Treat logs as a time-ordered event stream. The app does not route or store logs; each process writes unbuffered to stdout and the execution environment collects and forwards them.

Factor IX, Disposability
- Processes should start fast (seconds) and shut down gracefully on SIGTERM: web processes stop accepting new connections, finish in-flight requests, then exit; workers return unfinished jobs to the queue, and jobs should be safe to re-run (idempotent).
- Processes should also be robust against sudden termination.

## Applies to medios-api

- Read all secrets and endpoints (Mongo URI, JWT secret, CORS origins) from environment variables via a Pydantic `BaseSettings` class; never commit `.env` with real values and ship only a placeholder `.env.example`.
- Log JSON/plain lines to stdout only; do not write log files in the app. Never log PHI, tokens or full request bodies; log request ids instead.
- Use the FastAPI lifespan handler to close the Motor client on shutdown and let the server (uvicorn) handle SIGTERM draining; keep startup free of slow work so restarts and rollouts are quick.
- Keep write endpoints idempotent where practical (idempotency keys) so retries after abrupt termination do not duplicate records.
- Avoid per-environment code branches; vary behaviour through individual env vars.
