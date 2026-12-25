# Spec: a model for each AI task, and notes that can move to MedGemma
Owner (Design): — · Date: 2026-12-25 · Status: Implemented, waiting for review. Replaces the "Haiku for all AI calls" decision of 2026-12-16 in `remove-emergent.md`.

## Goal / user flow
Owner decision: Haiku for written notes, Sonnet for ECGs and prescription photos, and a setting that can move the notes to MedGemma later. Before this change `LLM_MODEL` served all of them, so ECGs could not get a stronger model without paying for it on every note. The doctor's screens do not change.

| Setting | Default | Used for |
|---|---|---|
| `LLM_MODEL` (existing) | `claude-haiku-5-5` | notes, history summaries, guideline extraction, and the two "same as" rows |
| `VISION_MODEL_ECG` | `claude-sonnet-5-6` | reading an ECG (three passes) and comparing two |
| `VISION_MODEL_PRESCRIPTION` | `claude-sonnet-5-6` | prescription photos and PDFs |
| `VISION_MODEL_LAB_REPORT` | same as `LLM_MODEL` | lab report photos and PDFs |
| `OCR_MODEL` (existing) | same as `LLM_MODEL` | scanned guideline pages |
| `NOTES_PROVIDER` | `anthropic` | `medgemma` sends notes to `MEDGEMMA_BASE_URL` |

## Endpoints & payloads
No route, request or response field changes. `reader.model`, `provenance.model` and `ai_model` hold the model that was asked.

A guideline scan that is interrupted now ends as `processing_status: "failed"` with `extraction_error: "Reading stopped at scanned page 12: AI service unavailable, please try again"`. The existing `POST /api/clinical/knowledge/documents/{id}/process` starts it again.

## Accessibility notes (WCAG 2.2, API-side duties)
The one new message is a plain sentence that names the page and says what to do.

## PHI / clinical-safety impact
- Notes go through the same redaction (ADR-030) for either provider. In production `MEDGEMMA_BASE_URL` must be https; the app refuses to start otherwise.
- A note or reading that is cut off, aborted or empty is an error and is never saved as complete. MedGemma answers now count as finished only when the server says `stop`.
- A guideline scan stopped by an outage used to be saved as finished, with every later page counted as unreadable. A missing page of dosing advice looked like a page without text.

## Acceptance criteria (testable)
1. With no settings, notes use Haiku, and ECGs and prescriptions use Sonnet; the stored model name is the one that was asked.
2. Changing `LLM_MODEL` does not change who reads ECGs or prescriptions.
3. `NOTES_PROVIDER=medgemma` moves all three kinds of notes (documents, hub documents, history summary), without identifiers and with MedGemma's thinking off. Photos stay where they were.
4. An outage during a scan fails the document; a single unreadable page does not. Blank and failed pages count towards the 40-page limit.

## Design (Architect)
- `app/services/notes.py` picks the writer and is injected where `ai_generate` was. The MedGemma client moved from `vision.py` to `app/services/medgemma.py`, because notes and photos now share it.
- `AIUnavailable` (`app/services/ai.py`) marks failures that would hit the next request too: no key, no credit, rate limit, no connection. A 400, 413 or 422 is about one request, so a scan goes on after it.
- The Claude timeout went from 90 to 180 seconds. Sonnet thinks before it answers, and a call that times out is sent, and paid for, up to two more times.
- When Sonnet declines a request the doctor gets an error. Anthropic's automatic fallback to another model is not used: the stored model name would then be wrong.
- Not changed: MedGemma keeps its own thinking default when it reads photos.
- Rollback: `VISION_MODEL_ECG` and `VISION_MODEL_PRESCRIPTION` set to `claude-haiku-5-5` restore the old models without a deploy.

## QA report (QA)
Pending review by someone other than the author (CLAUDE.md section 8).
