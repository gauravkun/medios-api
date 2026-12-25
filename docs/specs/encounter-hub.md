# Spec: the encounter hub as the only encounter form

Status: accepted (owner decisions of 2026-12-23) · ADRs: ADR-027 to ADR-033

The clinical encounter (`/api/clinical/encounters`) becomes the one encounter form. This file is the contract
between the API and `medios-app`; the owner's decisions are marked **(owner)**.

## 1. Lifecycle, lock and addenda (ADR-027)

`draft -> in_progress -> completed -> closed`. `completed` and `closed` are **locked**.

- **(owner)** After completion *every* field is locked: hub sections, prescription, neurology, the linked heart
  workup, its ECG studies and every document made from the encounter.
- **(owner)** A change needs an **addendum**: the owning doctor or an admin starts it with a mandatory reason, any
  field can then be edited, and finalising it locks the encounter again. Doctor id, date/time and a change log are kept.
- An admin can start and finalise an addendum on another doctor's encounter, but clinical data stays owner-scoped:
  only the owning doctor can edit the fields.
- **(owner)** Completing or closing needs a prescription: at least one active medicine, or "no medicines needed".
  It also needs a linked patient. Checked when leaving an unlocked state, including when an addendum is finalised.

| Route | Who | Result |
|---|---|---|
| `PATCH /clinical/encounters/{eid}` `{status}` | owner | conditional on the status read; 409 if it changed; finalises the open addendum if there is one |
| `POST /clinical/encounters/{eid}/reopen` `{reason}` (5-500) | owner, admin | starts an addendum: `{id, status, reopened_from, addendum}`; 409 unless locked |
| `POST /clinical/encounters/{eid}/addenda/{aid}/finalise` | owner, admin | re-locks to the earlier status; repeating it is safe |
| `GET /clinical/encounters/{eid}/addenda` | owner | `{addenda: [...]}` newest first; reopenings from before this feature are listed with `legacy: true` |
| `GET /clinical/encounters/{eid}/addenda/{aid}` | owner | `{addendum, changes: [{at, by, by_name, kind, label, action, from, to}]}` |

Addendum: `{id, seq, reason, reopened_from, started_at, started_by, started_by_name, by_admin, finalised_at,
finalised_by, finalised_by_name}`. `GET /clinical/encounters/{eid}` adds `locked`, `open_addendum` (or null),
`counts.addenda`, `counts.prescription_items`, `counts.documents` and `neuro` (section 2).

How the change log is built: append-only rows written while an addendum is open carry `addendum_id` (retractions carry
`retracted_addendum_id`). Records edited in place (encounter fields, heart workup, ECG review, documents) are compared
with a snapshot taken when the addendum started, kept in `encounter_addendum_snapshots` (insert-only). A change the log
cannot show in words (for example a hidden setting) still appears, as "Saved again". Files uploaded during an addendum
appear with `kind: "file"`.

Lock hooks (`app/clinical/encounter_hooks.py`): `BEFORE_LOCK` may refuse with an HTTP error; `AFTER_LOCK` runs once the
encounter is locked and must be idempotent. If an after-lock step fails the encounter stays locked with
`after_lock_pending: true`, and the steps run again the next time the encounter is opened. The `BEFORE_LOCK` checks run
once more after the lock is on, because a removal can land in between; if they fail the lock is taken back, as if it had
never been on, and the after-lock steps never run for it. A prescription or neurology save that was already on its way
and lands after the lock runs the after-lock steps again.

Errors: a locked write answers **409** with `Encounter is completed. Start an addendum to make changes.`

Legacy-side lock (`app/services/encounter_lock.py`): heart workup, ECG, documents, uploads and medicines hang off a
"legacy" encounter id. The helper resolves that id (or a hub id) to the hub encounter. `GET /encounters/{id}`,
`GET /ecg/{id}` and `GET /documents/{id}` return `lock: {encounter_id, locked, status, addendum_id} | null`.

## 2. Neurology section (ADR-028)

**(owner)** The neurology engine is part of the form, like the heart workup and the ECG: findings and engine results are
saved with the encounter and follow the same lock and addendum rules.

- Stored as append-only revisions in `encounter_observations` with `kind: "neuro_case"`.
- `GET /clinical/encounters/{eid}/neuro` -> `{record | null}`.
- `PUT /clinical/encounters/{eid}/neuro` `{case_text, manual_logics, exam_done, results, expected_revision}` -> the saved
  record. 409 when locked or when the revision moved on; an identical save returns `unchanged: true`.
- `results` is the engine output for exactly this case text, computed in the app: `{engine_version, localisation:
  {levels: [{level, prob}], sub, low_confidence, supporting: [str]} | null, logics: [{id, title, low_confidence,
  ranked: [{dx, prob}]}], next_tests: [{source, tests}]}`. It is stored as decision support, never as a diagnosis, and is
  validated and size-capped like any client input.
- `GET /clinical/encounters/{eid}` adds `neuro: {revision, saved_at, has_findings, top_level, low_confidence} | null`.
- The history summary's `structured.neurology` and the hub documents carry the findings and, under a "decision support,
  not a diagnosis" heading, the results.

## 3. Prescription (ADR-029)

Collection `encounter_prescription_items`: append-only revisions, unique on `(encounter_id, item_key, revision)`.
Fields: `item_key, revision, status (active|removed), generic_name, strength, frequency, duration, time_of_day[],
instructions, source, source_medication_id, supersedes, addendum_id, entered_by, patient_id`.

`MedicineIn` = `{generic_name (1-200, required), strength?, frequency?, duration?, time_of_day: ["morning"|"afternoon"|
"evening"|"night"], instructions? (<=1000), source: "manual"|"photo"|"patient_list", source_medication_id?}`

| Route (`/clinical/encounters/{eid}/prescription...`) | Body | Result |
|---|---|---|
| `GET /prescription` | | `{items, no_medicines, general_instructions, patient_medicines, ready, locked, document}` |
| `POST /prescription/items` | `{items: [MedicineIn] (1-30)}` | 201 `{items}`; clears `no_medicines` |
| `PUT /prescription/items/{item_key}` | `MedicineIn` + `expected_revision` | the new revision |
| `POST /prescription/items/{item_key}/remove` | `{expected_revision}` | the `removed` revision |
| `PUT /prescription/plan` | `{no_medicines, general_instructions: [{bundle_key?, item_id?, text (1-500)}] (<=40)}` | `{no_medicines, general_instructions}` |
| `GET /clinical/instruction-bundles` | | `{bundles: [{key, version, title, review_status, items: [{id, text, basis}]}]}` |

- `items` = the latest active revision of each medicine, in the order added. An exact repeat is 409:
  same name, strength and frequency, unless both lines give a time of day or `instructions` and these differ (20 units in
  the morning, 10 units at night). `no_medicines: true` with active medicines is 422.
- `patient_medicines` = the patient's long-term list: `{id, generic_name, brand_name, strength, route, indication, frequency,
  duration, time_of_day, instructions, created_at, source_encounter_id, on_prescription}`.
- `document` = `{id, version, updated_at} | null`, the prescription document.
- Completing needs a linked patient (422). `PATCH /clinical/encounters/{eid}` `{patient_id}` links one while the encounter
  has none and is unlocked; an encounter never moves to another patient (409).
- `no_medicines` and `general_instructions` live on the encounter as `prescription: {...}`.
- **(owner)** After locking, every active medicine joins the patient's long-term list (`patient_medications`); an entry
  with the same name, strength, frequency, time of day and `instructions` is not repeated, and anything else is **kept
  alongside** the old one: a dose is often typed as "10 units" in the instructions. The route and purpose of an older entry
  count as part of its instructions, because the app writes them there ("Route: IM. For: pain").
  When an addendum *corrects or removes* an item this encounter itself added, that encounter's own entry follows the
  correction (removed ones are soft-deleted), so a typing error does not stay on the list as a second dose. If another
  completed encounter still prescribes the earlier medicine, it stays listed under that encounter. One with an open
  addendum counts with the prescription it issued, not with its unfinished edits.
- `POST /medications/confirm` with a hub encounter id answers 409: its medicines are added on the prescription.
- **(owner)** General-instruction bundles for MASLD, diabetes, hypertension and other chronic disease (fomentation,
  walking and so on). The shipped text is `review_status: "draft"` until the owner has reviewed it.

## 4. Documents (ADR-030)

- `POST /clinical/encounters/{eid}/documents` `{doc_type: "full_history" | "discharge_summary"}` -> 201 document (AI
  draft). Only while the encounter is unlocked. Stored in `documents` with `encounter_id` = hub id and `source: "hub"`.
  422 when no patient is linked or nothing is recorded. The neurology findings, the engine results and (discharge summary)
  the exact prescription are appended word for word after the model's text. The medicines are not sent to the model. The
  appended part is kept up to date: after every change of the prescription before completion, on completion, and when an
  addendum is finalised. If the doctor edited that part, or an older text was saved over it, that text stays and the
  current part is added below under "Recorded in the encounter (replaces the same sections above)", so a wrong dose
  never stands alone. A section that is no longer recorded is listed there as "Nothing recorded.", and a section that the
  doctor took out stays out.
- `GET /clinical/encounters/{eid}/documents` -> `{documents: [{id, type, title, source, version, ai_generated, read_only,
  amendments, amendments_count, created_at, updated_at}]}`: hub documents and the linked heart workup's, newest first.
- **(owner)** The prescription document is created when the encounter is completed and **updated in place** when an
  addendum is finalised: `version` goes up, and `amendments: [{addendum_id, seq, at, by, by_name, version}]` records each
  change (the earlier text is in the addendum snapshot). It is read-only: `PATCH /documents/{id}` answers 409.
- Names, record numbers, phone numbers, birth dates and similar identifiers are removed before text goes to the AI
  provider, for the hub documents and for the history summary. Other clinical dates stay.
- PDFs print dates as the day in India and mark AI text with "Drafted with AI. Check before use."
- `POST /documents/generate` answers 409 for a prescription on a heart workup that belongs to a hub encounter.

## 5. Drafts and Home (ADR-031)

- **(owner)** Drafts never expire; only the doctor removes one. `DELETE /clinical/encounters/{eid}`: 409 once the
  encounter has ever been completed. A blank one is erased; anything else is hidden (`deleted_at`, `deleted_by`) and kept.
  Result `{id, removed: "erased" | "hidden"}`.
- Hidden encounters, their heart workup and their documents answer 404 and never appear in lists. ECG studies stay on the
  patient and stay reviewable (`lock: null`).
- `GET /dashboard` adds `pending_encounters: {items: [...], total}` (unfinished hub encounters, newest first, 10 items,
  each `{id, status, encounter_at, setting, presenting_complaint, patient: {id, first_name, last_name} | null,
  open_addendum}`). `pending_documentation` still lists drafts from the earlier form. `stats.patients_today` and
  `stats.documents_pending` count both kinds.
- `GET /clinical/encounters` accepts `status=pending` (draft or in progress).

## 6. Reading documents (ADR-032)

One reader service with a provider per task, so MedGemma can replace Claude by configuration:
`VISION_PROVIDER_PRESCRIPTION`, `VISION_PROVIDER_LAB_REPORT`, `VISION_PROVIDER_ECG` = `anthropic` (default) | `medgemma`.

- `POST /medications/extract` `{attachment_id}`: photo or PDF -> `{medications, pages, pages_failed, items_unread,
  reader}`. `pages` is the page count, `pages_failed` the page numbers that could not be read, `items_unread` how many
  medicines were seen but left out as illegible, `reader` = `{provider, model}`. A drafted medicine may have only a brand
  name. PDFs up to 10 pages. A page counts as failed when part of it was lost (a cut-off or damaged file, a picture or text
  that could not be drawn). A PDF whose last change was cut off is refused with 400, because pages added later would be
  missing without notice.
- Files are opened in a separate process with a limit of 60 seconds from when the process is ready (ADR-033). A doctor's
  files are opened one at a time. A file whose turn does not come within 75 seconds gets 429 (the doctor's own earlier
  file is still open) or 503 (server busy), each with a message the app can show.
- `POST /clinical/lab-reports/read` `{attachment_id}` -> a **draft** `{report, pages, pages_failed, items_unread, reader}`; nothing
  saved.
- `POST /clinical/lab-reports` (doctor-confirmed) `{patient_id, encounter_id?, attachment_id?, reader?, title, lab_name,
  report_date, collected_date, results, notes}` -> 201 (422 when the encounter has no patient yet); `GET /clinical/lab-reports?patient_id=&limit=&skip=` -> `{reports,
  total}`;
  `GET /clinical/lab-reports/{id}`; `POST /clinical/lab-reports/{id}/retract` `{reason}`.
- A file with results of two laboratories, or with two dates, leaves the laboratory and/or dates empty and counts it in
  `items_unread`, so the doctor fills them in. Names are compared as whole words, every page with every other. Numbers are kept as printed ("13.50").
- ECG: three readings are merged. ST elevation, ST depression, T-wave inversion, urgent flags, other findings and
  limitations that any reading reported are kept, with the worst image quality of the three. `consensus.disagreement` is true,
  and `consensus.note` says why, when the readings differ on the kind of rhythm, the heart rate (by more than 15 bpm), the
  QTc (by more than 30 ms), the leads with ST or T changes, whether anything is urgent, a finding in `p_waves`, `q_waves`,
  `st_segments`, `t_waves`, `conduction` or `hypertrophy` ("not assessable" counts as one), or on whether the tracing could
  be assessed. ST segments that most readings could not assess are `assessable: false`.
- A rhythm the code has no class for is the same only as itself: "Asystole" against "Idioventricular rhythm" is a
  disagreement. A reading that names no rhythm does not decide which one is shown.
- In those six fields, texts that say different things are shown side by side, separated by " / ". When they differ only in
  words the code does not know as a finding, or in one interval that is picked out ("PR 280 ms, normal QRS"), that is no
  disagreement: the note says "The wording differs on ...", leaves the field out of the consistent ones, and
  `consensus.worded_differently` lists the names of these fields. PR and QRS times given there only as numbers are shown but
  not compared; `pr_ms` and `qrs_ms` are those of one reading.
- The heart rate shown belongs to the rhythm shown; 0 is a valid rate (asystole). If only a reading with another rhythm gave
  a rate, `rate_bpm` is null and the note names that rate.
- The free wording of a reading (`st_segments`, `t_waves`, `rapid_read`, `reciprocal_changes`, `other_findings`,
  `ischemia.summary` and the step-by-step notes in `observations`) is searched for ST elevation, acute myocardial infarction and ischaemic changes too
  (`app/services/ecg_text.py`). A denied finding ("No ST elevation, ST depression or T-wave inversion") or an old infarct
  raises no flag; where the wording leaves doubt ("ST elevation cannot be excluded"), it does. T-wave inversion only in aVR,
  V1 or both is normal, unless the text calls it new, deep, marked or abnormal, or gives its depth in mm. A finding that was
  absent on an earlier tracing is not denied for this one. ST elevation stated with a lead, a region (anterior, inferior,
  septal, widespread, all leads) or a size in mm or mV is flagged even when `assessable` is false.
- `PATCH /ecg/{id}/structured` with no values at all takes the clinician's reading back: no values, no text, and the study
  waits for review again (a rejected one stays rejected).
- `POST /ecg/analyze` uses the ECG provider and records which provider and model read the tracing. If the encounter was
  completed or removed while the tracing was being read, the study is stored on the patient only (`encounter_id: null`).
- Abnormal flags are stored only as printed on the report. Nothing is interpreted.
