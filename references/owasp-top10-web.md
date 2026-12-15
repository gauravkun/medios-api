# OWASP Top 10 (Web Application Security Risks) - 2025

- Source: https://top10.owasp.org/2025/ (via redirect from https://owasp.org/Top10)
- Retrieved: 2026-12-16
- Version: OWASP Top 10:2025
- Note: the page lists titles only; the one-line meanings below are interpretive glosses, not text from the page.

## Key points
1. A01:2025 Broken Access Control - acting outside intended permissions.
2. A02:2025 Security Misconfiguration - weak or incomplete settings.
3. A03:2025 Software Supply Chain Failures - compromised dependencies or build processes.
4. A04:2025 Cryptographic Failures - weak or missing encryption.
5. A05:2025 Injection - untrusted input executed as commands/queries.
6. A06:2025 Insecure Design - architectural flaws.
7. A07:2025 Authentication Failures - weak identity checks.
8. A08:2025 Software or Data Integrity Failures - unverified code or data.
9. A09:2025 Security Logging and Alerting Failures - attacks go unnoticed.
10. A10:2025 Mishandling of Exceptional Conditions - poor handling of errors and unexpected states.

## Applies to medios-api
- Pin and audit Python dependencies (pip-audit, lockfile) for A03.
- NoSQL injection: never pass raw request dicts into Motor filters; use typed models (A05).
- TLS everywhere, hashed tokens/passwords with a modern KDF, encrypt sensitive fields/backups (A04).
- Add audit logging and alerts for auth failures and PHI access (A09).
- Global exception handlers that fail closed without leaking stack traces (A10).
- Restrict CORS and secure headers; disable debug in production (A02).
