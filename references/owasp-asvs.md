# OWASP Application Security Verification Standard (ASVS)

- Source: https://asvs.owasp.org/ (project page); chapter list from https://github.com/OWASP/ASVS/tree/v5.0.0/5.0/en and level text from https://raw.githubusercontent.com/OWASP/ASVS/v5.0.0/5.0/en/0x03-What-is-the-ASVS.md (official OWASP repo)
- Retrieved: 2026-12-16
- Version: 5.0.0, stable release, published 30 May 2025

## Key points
Chapters (v5.0.0): V1 Encoding and Sanitization; V2 Validation and Business Logic; V3 Web Frontend Security; V4 API and Web Service; V5 File Handling; V6 Authentication; V7 Session Management; V8 Authorization; V9 Self-contained Tokens; V10 OAuth and OIDC; V11 Cryptography; V12 Secure Communication; V13 Configuration; V14 Data Protection; V15 Secure Coding and Architecture; V16 Security Logging and Error Handling; V17 WebRTC.

Levels:
- L1: baseline for all applications, roughly 20% of requirements, first-line defenses.
- L2: target for most applications; adds about half the requirements (about 70% cumulative), covering less common or more sophisticated attacks.
- L3: remaining ~30%, mainly defense-in-depth for the highest-assurance apps.

## Applies to medios-api
- Medical data justifies targeting L2 as a minimum; use L1 as the first checklist.
- V5 File Handling: validate upload type/size, store outside web root, randomize names, scan if possible.
- V7/V9: server-side session lifecycle for bearer tokens (expiry, logout/revocation, rotation).
- V8 Authorization: central dependency-based access checks in FastAPI, deny by default.
- V14 Data Protection and V16 Logging: classify PHI, avoid logging it, return generic errors.
- V4 API: schema-validate all inputs; V1: guard Mongo queries against operator injection ($ne, $where).
