# Spec: signing in to Anthropic with OIDC
Owner (Design): — · Date: 2026-12-25 · Status: Implemented, waiting for review.

## Goal / user flow
The owner set up OIDC on Render, so that no Anthropic key is stored there. Render gives the app an identity token in a file; the Anthropic SDK exchanges it for access that expires by itself. The app accepted only `ANTHROPIC_API_KEY`, so every AI route answered "AI service is not configured".

| Setting | Set by | Needed |
|---|---|---|
| `ANTHROPIC_FEDERATION_RULE_ID` | owner | yes |
| `ANTHROPIC_ORGANIZATION_ID` | owner | yes |
| `ANTHROPIC_SERVICE_ACCOUNT_ID` | owner | as Render's guide asks |
| `ANTHROPIC_WORKSPACE_ID` | owner | when the rule covers more than one workspace |
| `ANTHROPIC_IDENTITY_TOKEN_FILE` | Render, during a deploy that has the rule id | yes, never by hand on Render |

Render's guide: https://render.com/docs/oidc (needs a Pro workspace or higher). `ANTHROPIC_API_KEY` still works, and wins when both are set.

## Endpoints & payloads
No change. Without a complete sign-in, AI routes still answer 503 "AI service is not configured". A refused sign-in answers 502: "AI service unavailable, please try again" for notes, "The document could not be read, please try again" for prescription and lab report photos. An ECG is saved as not analysed.

## Finding a problem (the server log, never the doctor's screen)
| Log line | Meaning |
|---|---|
| `Anthropic sign-in: OIDC` | the settings are complete; the first AI call does the exchange |
| `AI service is not configured: the OIDC sign-in is incomplete, missing …` | add the named setting; a missing token file means that the host provides no token |
| `AI call failed: WorkloadIdentityError (status 401)` | Anthropic refused the token: check issuer, audience and subject in the federation rule. The Console lists sign-in events on its Workload identity page |
| `AI call failed: IdentityTokenFileError` | the token file is missing, empty or not readable by the app's user |

## Accessibility notes (WCAG 2.2, API-side duties)
No new messages for the doctor.

## PHI / clinical-safety impact
The exchange sends the identity token and the ids above, nothing about a patient, and happens before the first prompt. The token, the short-lived access and Anthropic's error text are never logged.

## Acceptance criteria (testable)
1. With the OIDC settings and no key, AI routes work, and one exchange serves several calls.
2. With a key as well, the key is used.
3. An incomplete setup does not stop the app; the log names what is missing.
4. A refused sign-in or an unreadable token file is a 502 with a plain message, not a 500, and stops a guideline scan.

## Design (Architect)
- `Settings` holds the ids under the names that the SDK and Render use, and `app/services/ai.py` passes them to the SDK explicitly. The SDK could read them from the environment itself, but it would then also pick up an unrelated profile or token on the machine.
- The SDK reads the token file again for each exchange, because the host rewrites it, and renews access before it expires.
- An incomplete setup is a warning and not a startup error: everything except the AI still works.
- No new dependency and no migration. Rollback: set `ANTHROPIC_API_KEY`, or revert.

## QA report (QA)
Pending review by someone other than the author (CLAUDE.md section 8). The exchange with the real Render and Anthropic has not been tested here.
