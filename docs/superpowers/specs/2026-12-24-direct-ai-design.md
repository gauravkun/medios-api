# AI features on Anthropic directly, with a switchable notes model

Status: approved in conversation on 2026-12-24.

## Why

MediOS's AI features already exist but only work through Emergent's private package and key. The owner has their
own Anthropic key and wants the features running on it at the lowest sensible cost, with the option to move
written notes to MedGemma later.

## What was decided

- Written notes use the latest Haiku: `claude-haiku-5-5`.
- ECGs and prescription photos use the latest Sonnet: `claude-sonnet-5-6`.
- The notes model is switchable by configuration, including to a self-hosted MedGemma.

## Builder's calls (stated to the owner, open to correction)

- "Written notes" = the documents on `/documents/generate` and the history-summary draft.
- Everything else uses the Sonnet: ECG read and compare, prescription photos, guideline extraction and comparison,
  and scanned-page transcription (was Gemini).
- New uploads go into MongoDB (GridFS). Older files are still read from Emergent while `EMERGENT_LLM_KEY` is set.
- The demo account cannot use AI unless `AI_ALLOW_DEMO=1`: its login token is public in the source code, so anyone
  could spend the owner's credit.
- Photo reading is limited to 10 per user per minute, guideline jobs to 3 per minute, scanned guideline pages to 120 per
  hour. Scanned pages count against whoever asked for them.
- AI that is missing, busy, declined or cut off is reported as such and nothing is saved. Today a failed ECG read is
  stored as if the photo were unreadable.
- `temperature=0` is dropped: current models reject it. ECG consistency rests on the existing three-read vote.

## Approaches considered

1. **Official Anthropic SDK plus one plain HTTP call for a self-hosted notes server (chosen).** Small, no lock-in.
   Ollama, llama.cpp and vLLM all serve the same `/v1/chat/completions` format.
2. A multi-provider library such as LiteLLM. One interface, but a large dependency that lags behind new models.
3. Keep Emergent's wrapper. Not on public PyPI and still needs their key.

## Non-goals

Sign-in (still Emergent), removing patient names from note prompts, prompt rewrites, moving old files.

## Configuration

| Variable | Default | Meaning |
|---|---|---|
| `ANTHROPIC_API_KEY` | none | Needed for every Claude feature |
| `AI_CLINICAL_MODEL` | `claude-sonnet-5-6` | ECGs, prescriptions, guidelines, scanned pages |
| `AI_NOTES_MODEL` | `claude-haiku-5-5`, or `medgemma2` when a notes server is set | Written notes |
| `AI_NOTES_BASE_URL` | none | Self-hosted notes server, e.g. `http://localhost:11434/v1` |
| `AI_NOTES_API_KEY` | none | Only if that server needs one |
| `AI_ALLOW_DEMO` | off | Let the public demo account use AI |
