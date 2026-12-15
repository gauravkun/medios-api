# OWASP API Security Top 10 (2023)

- Source: https://api-security.owasp.org/editions/2023/en/0x11-t10 (redirected from owasp.org/API-Security/editions/2023/en/0x11-t10)
- Retrieved: 2026-12-16
- Version: 2023 edition

## Key points
1. API1:2023 Broken Object Level Authorization - manipulating object IDs exposes other users' data when ownership is not checked.
2. API2:2023 Broken Authentication - flawed login or token handling lets attackers impersonate users.
3. API3:2023 Broken Object Property Level Authorization - fields a caller should not read or write are exposed or modifiable.
4. API4:2023 Unrestricted Resource Consumption - no usage limits allows denial of service or cost blowup.
5. API5:2023 Broken Function Level Authorization - muddled roles let users reach admin or other users' functions.
6. API6:2023 Unrestricted Access to Sensitive Business Flows - legitimate features are abused through automation.
7. API7:2023 Server Side Request Forgery - the server is tricked into requesting unintended destinations.
8. API8:2023 Security Misconfiguration - insecure or incomplete settings across the API stack.
9. API9:2023 Improper Inventory Management - forgotten, outdated or debug endpoints/versions widen attack surface.
10. API10:2023 Unsafe Consumption of APIs - third-party API data is trusted too readily.

## Applies to medios-api
- Enforce per-record ownership/care-team checks on every patient/document lookup by ID (API1), not just "is logged in".
- Use explicit Pydantic response models so Mongo fields (internal flags, hashes) are never leaked, and restrict writable fields (API3).
- Validate bearer-session expiry, revocation and rate-limit login/token endpoints (API2, API4).
- Cap upload size/count and LLM request rate/tokens per user (API4, API6).
- Treat LLM and any third-party responses as untrusted input; block user-supplied URLs reaching internal hosts (API7, API10).
- Keep an inventory of routes; disable /docs, debug and unused endpoints in production (API8, API9).
