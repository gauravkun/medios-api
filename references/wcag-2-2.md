# WCAG 2.2 (Web Content Accessibility Guidelines)

- Source: https://www.w3.org/TR/WCAG22/
- Retrieved: 2026-12-16
- Version: W3C Recommendation, 12 December 2024 (https://www.w3.org/TR/2024/REC-WCAG22-20241212/)

## Key points
- POUR principles: Perceivable, Operable, Understandable, Robust (including with assistive technologies).
- New in 2.2: 2.4.11 Focus Not Obscured (Minimum) AA; 2.4.12 Focus Not Obscured (Enhanced) AAA; 2.4.13 Focus Appearance AAA; 2.5.7 Dragging Movements AA; 2.5.8 Target Size (Minimum) AA; 3.2.6 Consistent Help A; 3.3.7 Redundant Entry A; 3.3.8 Accessible Authentication (Minimum) AA; 3.3.9 Accessible Authentication (Enhanced) AAA.
- API-relevant: 1.1.1 (A) non-text content needs a text alternative serving the same purpose; 3.1.1 (A) page language must be programmatically determinable; 3.3.1 (A) detected input errors must be identified and described in text; 3.3.3 (AA) suggest corrections when known unless that harms security.
- Note: WCAG applies to web content; an API only supports these through the data it supplies to clients.

## Applies to medios-api
- Return structured, human-readable error messages naming the failing field (supports 3.3.1/3.3.3).
- Store and return alt-text/description for uploaded images and documents (1.1.1).
- Carry a language code (e.g. BCP 47) on text content and LLM output so clients can set lang (3.1.1).
- Let auth flows avoid cognitive tests: support password managers and standard token flows (3.3.8).
- Avoid forcing clients to re-submit data already provided (3.3.7).
