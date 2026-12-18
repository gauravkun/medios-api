# OWASP Top 10 for LLM Applications (2025)

- Source: https://genai.owasp.org/llm-top-10/
- Retrieved: 2026-12-16
- Version: 2025 edition (the page also links a separate "LLM Top 10 for 2026", whose content was not fetched)

## Key points
1. LLM01 Prompt Injection - user input alters model behavior unintentionally.
2. LLM02 Sensitive Information Disclosure - private data exposed by model or app.
3. LLM03 Supply Chain - vulnerable models, data or dependencies.
4. LLM04 Data and Model Poisoning - tampered training, fine-tuning or embedding data.
5. LLM05 Improper Output Handling - model output passed on without validation.
6. LLM06 Excessive Agency - too much autonomy, permission or function.
7. LLM07 System Prompt Leakage - hidden instructions exposed.
8. LLM08 Vector and Embedding Weaknesses - flaws in vector/embedding handling.
9. LLM09 Misinformation - false content people may rely on.
10. LLM10 Unbounded Consumption - uncontrolled compute or cost.

## Applies to medios-api
- Treat uploaded documents and patient text as untrusted prompt content; separate instructions from data.
- Minimize PHI sent to the LLM provider; de-identify and avoid logging prompts (LLM02).
- Validate/escape model output before storing in Mongo or rendering; never execute it (LLM05).
- Give the LLM no write tools or DB access; read-only, user-scoped context only (LLM06).
- Show clinical-safety disclaimers and require clinician review of generated content (LLM09).
- Per-user rate limits, max tokens and timeouts (LLM10); keep secrets out of the system prompt (LLM07).
