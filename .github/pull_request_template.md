## Summary
<!-- what and why; link docs/specs/<feature>.md -->

## Role handoffs
- [ ] Design spec: <path>   - [ ] Architect note/ADR: <id>   - [ ] Develop: this PR   - [ ] QA verdict: PASS / BLOCK   - [ ] Deploy plan/rollback

## Commands run (paste real results)
- [ ] `./tasks.ps1 check`
- [ ] integration tests (if endpoints changed)

## Checklist (CLAUDE.md §5-7)
- [ ] Tenant isolation tested with a second user  - [ ] Pydantic validation, no mass assignment
- [ ] No PHI/tokens in logs, fixtures or prompts  - [ ] `.env.example` and docs updated  - [ ] Accessibility notes honoured
