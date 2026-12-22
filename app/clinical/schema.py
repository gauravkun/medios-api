"""Collection names, enums and index specifications for the clinical foundation.

All collections are NEW and additive. Existing `patients` and `users` are reused
(never duplicated). `audit_logs` (existing) is kept; `audit_events` is the richer
clinical audit trail added here.
"""

# ---- Reused existing collections (DO NOT recreate) ----
REUSED = ["patients", "users", "encounters", "documents", "attachments"]

# ---- New clinical collections (additive) ----
# A. Patient & encounter data
CLINICAL_ENCOUNTERS = "clinical_encounters"
ENCOUNTER_VITALS = "encounter_vitals"
ENCOUNTER_FINDINGS = "encounter_findings"
ENCOUNTER_OBSERVATIONS = "encounter_observations"
# B. Checklist system
CHECKLIST_TEMPLATES = "checklist_templates"
CHECKLIST_SECTIONS = "checklist_sections"
CHECKLIST_ITEMS = "checklist_items"
CHECKLIST_OPTIONS = "checklist_options"
CHECKLIST_RESPONSES = "checklist_responses"
# C. Clinical knowledge system
SPECIALTIES = "specialties"
CLINICAL_PRESENTATIONS = "clinical_presentations"
DISEASES = "diseases"
SYMPTOMS = "symptoms"
SIGNS = "signs"
MANIFESTATIONS = "manifestations"
DISEASE_MANIFESTATIONS = "disease_manifestations"
CLINICAL_RULES = "clinical_rules"
DIFFERENTIAL_RULES = "differential_rules"
INVESTIGATIONS = "investigations"
MANAGEMENT_PATHWAYS = "management_pathways"
CONTRAINDICATIONS = "contraindications"
RED_FLAGS = "red_flags"
# D. Clinical assessment system
AI_ASSESSMENTS = "ai_assessments"
DIFFERENTIALS = "differentials"
MISSING_INFORMATION = "missing_information"
RECOMMENDATIONS = "recommendations"
RECOMMENDATION_EVIDENCE = "recommendation_evidence"
ASSESSMENT_VERSIONS = "assessment_versions"
# E. Evidence & RAG system
EVIDENCE_SOURCES = "evidence_sources"
KNOWLEDGE_DOCUMENTS = "knowledge_documents"
KNOWLEDGE_CHUNKS = "knowledge_chunks"
KNOWLEDGE_REVIEWS = "knowledge_reviews"
# F. Audit & security
AUDIT_EVENTS = "audit_events"
# Part 3 additions (migration 0002)
ENCOUNTER_HISTORY_ENTRIES = "encounter_history_entries"  # PMH/PSH/meds/allergies/family/social…
HISTORY_SUMMARIES = "history_summaries"  # versioned, immutable summaries
# Encounter hub additions (startup migration 0006, docs/specs/encounter-hub.md)
ENCOUNTER_ADDENDUM_SNAPSHOTS = "encounter_addendum_snapshots"  # state of in-place records when an addendum started
ENCOUNTER_PRESCRIPTION_ITEMS = "encounter_prescription_items"  # append-only medicine revisions
LAB_REPORTS = "lab_reports"  # doctor-confirmed previous lab reports (patient-level)
# Migration tracking
CLINICAL_MIGRATIONS = "clinical_migrations"

# Clinical DATA collections. Rollback may drop these (only when empty).
DATA_COLLECTIONS = [
    CLINICAL_ENCOUNTERS,
    ENCOUNTER_VITALS,
    ENCOUNTER_FINDINGS,
    ENCOUNTER_OBSERVATIONS,
    CHECKLIST_TEMPLATES,
    CHECKLIST_SECTIONS,
    CHECKLIST_ITEMS,
    CHECKLIST_OPTIONS,
    CHECKLIST_RESPONSES,
    SPECIALTIES,
    CLINICAL_PRESENTATIONS,
    DISEASES,
    SYMPTOMS,
    SIGNS,
    MANIFESTATIONS,
    DISEASE_MANIFESTATIONS,
    CLINICAL_RULES,
    DIFFERENTIAL_RULES,
    INVESTIGATIONS,
    MANAGEMENT_PATHWAYS,
    CONTRAINDICATIONS,
    RED_FLAGS,
    AI_ASSESSMENTS,
    DIFFERENTIALS,
    MISSING_INFORMATION,
    RECOMMENDATIONS,
    RECOMMENDATION_EVIDENCE,
    ASSESSMENT_VERSIONS,
    EVIDENCE_SOURCES,
    KNOWLEDGE_DOCUMENTS,
    KNOWLEDGE_CHUNKS,
    KNOWLEDGE_REVIEWS,
    AUDIT_EVENTS,
    ENCOUNTER_HISTORY_ENTRIES,
    HISTORY_SUMMARIES,
    ENCOUNTER_ADDENDUM_SNAPSHOTS,
    ENCOUNTER_PRESCRIPTION_ITEMS,
    LAB_REPORTS,
]
# +1 bookkeeping collection that records migration runs. It is created on the very
# first apply and is intentionally NEVER dropped by rollback (it keeps the
# rollback record itself) — this is why a fresh re-apply creates N-1, not N.
ALL_COLLECTIONS = DATA_COLLECTIONS + [CLINICAL_MIGRATIONS]

# ---- Tenant-scoped (patient-data) collections: every doc MUST carry owner_id and
# every read/write MUST go through clinical.access.ClinicalRepo. ----
TENANT_COLLECTIONS = [
    CLINICAL_ENCOUNTERS,
    ENCOUNTER_VITALS,
    ENCOUNTER_FINDINGS,
    ENCOUNTER_OBSERVATIONS,
    CHECKLIST_RESPONSES,
    AI_ASSESSMENTS,
    DIFFERENTIALS,
    MISSING_INFORMATION,
    RECOMMENDATIONS,
    RECOMMENDATION_EVIDENCE,
    ASSESSMENT_VERSIONS,
    ENCOUNTER_HISTORY_ENTRIES,
    HISTORY_SUMMARIES,
    ENCOUNTER_ADDENDUM_SNAPSHOTS,
    ENCOUNTER_PRESCRIPTION_ITEMS,
    LAB_REPORTS,
]
# ---- Global knowledge collections: shared, contain NO patient data, admin-write only,
# and every text field is PHI-scanned before write / embedding. ----
KNOWLEDGE_COLLECTIONS = [
    CHECKLIST_TEMPLATES,
    CHECKLIST_SECTIONS,
    CHECKLIST_ITEMS,
    CHECKLIST_OPTIONS,
    SPECIALTIES,
    CLINICAL_PRESENTATIONS,
    DISEASES,
    SYMPTOMS,
    SIGNS,
    MANIFESTATIONS,
    DISEASE_MANIFESTATIONS,
    CLINICAL_RULES,
    DIFFERENTIAL_RULES,
    INVESTIGATIONS,
    MANAGEMENT_PATHWAYS,
    CONTRAINDICATIONS,
    RED_FLAGS,
    EVIDENCE_SOURCES,
    KNOWLEDGE_DOCUMENTS,
    KNOWLEDGE_CHUNKS,
    KNOWLEDGE_REVIEWS,
]
# Immutable collections: inserts only, never updated in place (new version instead).
IMMUTABLE_COLLECTIONS = [
    AI_ASSESSMENTS,
    ASSESSMENT_VERSIONS,
    AUDIT_EVENTS,
    CHECKLIST_RESPONSES,
    HISTORY_SUMMARIES,
    ENCOUNTER_ADDENDUM_SNAPSHOTS,
    ENCOUNTER_PRESCRIPTION_ITEMS,
]

# ---- Application-level referential integrity (MongoDB has no foreign keys) ----
# {collection: [(field, target_collection, required, owner_must_match)]}
REFERENCES = {
    CLINICAL_ENCOUNTERS: [("patient_id", "patients", False, True)],
    ENCOUNTER_VITALS: [("encounter_id", CLINICAL_ENCOUNTERS, True, True)],
    ENCOUNTER_FINDINGS: [("encounter_id", CLINICAL_ENCOUNTERS, True, True)],
    ENCOUNTER_OBSERVATIONS: [("encounter_id", CLINICAL_ENCOUNTERS, True, True)],
    CHECKLIST_SECTIONS: [("template_id", CHECKLIST_TEMPLATES, True, False)],
    CHECKLIST_ITEMS: [("section_id", CHECKLIST_SECTIONS, True, False)],
    CHECKLIST_OPTIONS: [("item_id", CHECKLIST_ITEMS, True, False)],
    CHECKLIST_RESPONSES: [
        ("encounter_id", CLINICAL_ENCOUNTERS, True, True),
        ("item_id", CHECKLIST_ITEMS, True, False),
        ("template_id", CHECKLIST_TEMPLATES, True, False),
    ],
    ENCOUNTER_HISTORY_ENTRIES: [("encounter_id", CLINICAL_ENCOUNTERS, True, True)],
    HISTORY_SUMMARIES: [("encounter_id", CLINICAL_ENCOUNTERS, True, True)],
    ENCOUNTER_ADDENDUM_SNAPSHOTS: [("encounter_id", CLINICAL_ENCOUNTERS, True, True)],
    ENCOUNTER_PRESCRIPTION_ITEMS: [
        ("encounter_id", CLINICAL_ENCOUNTERS, True, True),
        ("patient_id", "patients", False, True),
    ],
    LAB_REPORTS: [("patient_id", "patients", True, True), ("encounter_id", CLINICAL_ENCOUNTERS, False, True)],
    # Part 4: knowledge records are versioned and linked by stable `key` (validated in knowledge_api).
    DISEASE_MANIFESTATIONS: [],
    MANAGEMENT_PATHWAYS: [],
    AI_ASSESSMENTS: [("encounter_id", CLINICAL_ENCOUNTERS, True, True)],
    DIFFERENTIALS: [("assessment_id", AI_ASSESSMENTS, True, True)],
    MISSING_INFORMATION: [("assessment_id", AI_ASSESSMENTS, True, True)],
    RECOMMENDATIONS: [("assessment_id", AI_ASSESSMENTS, True, True), ("encounter_id", CLINICAL_ENCOUNTERS, True, True)],
    RECOMMENDATION_EVIDENCE: [
        ("recommendation_id", RECOMMENDATIONS, True, True),
        ("evidence_source_id", EVIDENCE_SOURCES, False, False),
    ],
    ASSESSMENT_VERSIONS: [("assessment_id", AI_ASSESSMENTS, True, True)],
    KNOWLEDGE_DOCUMENTS: [("source_id", EVIDENCE_SOURCES, True, False)],
    KNOWLEDGE_CHUNKS: [("document_id", KNOWLEDGE_DOCUMENTS, True, False), ("source_id", EVIDENCE_SOURCES, True, False)],
    KNOWLEDGE_REVIEWS: [],  # Part 4: reviews cover every knowledge entity (entity + record_id)
}

# ---- Enums (string constants kept in app layer; stored as plain strings) ----
# Observation provenance — an absent measurement is NEVER assumed normal.
OBS_SOURCES = ["measured", "reported", "imported", "ai_extracted"]
# Checklist response states — distinct from completion status.
RESPONSE_STATES = ["positive", "negative", "unknown", "not_assessed", "not_applicable", "unable_to_obtain"]
# Recommendation lifecycle — accepted != completed.
RECOMMENDATION_STATES = ["suggested", "reviewed", "accepted", "declined", "completed", "deferred"]
# Assessment urgency.
URGENCY_LEVELS = ["routine", "soon", "urgent", "emergency"]
# Evidence review status — recommendations must not rely on unreviewed knowledge.
REVIEW_STATES = ["draft", "in_review", "approved", "rejected", "superseded"]
ENCOUNTER_STATUS = ["draft", "in_progress", "completed", "closed"]
# Encounter status = documentation lifecycle. History collection has its OWN status and a
# clinically completed assessment is a separate (Part 4+) concept.
HISTORY_STATUS = ["not_started", "in_progress", "completed"]
STATUS_TRANSITIONS = {
    "draft": ["in_progress", "closed"],
    "in_progress": ["completed", "closed"],
    "completed": ["closed"],
    "closed": [],
}  # backwards only via /reopen

# ---- Index specifications: {collection: [(keys, options), ...]} ----
# Additive only. `keys` is a list of (field, direction) tuples.
INDEXES = {
    CLINICAL_ENCOUNTERS: [
        ([("owner_id", 1), ("patient_id", 1), ("created_at", -1)], {}),
        ([("id", 1)], {"unique": True}),
    ],
    ENCOUNTER_VITALS: [([("encounter_id", 1), ("captured_at", -1)], {})],
    ENCOUNTER_FINDINGS: [([("encounter_id", 1)], {}), ([("id", 1)], {"unique": True})],
    ENCOUNTER_OBSERVATIONS: [([("encounter_id", 1), ("observed_at", -1)], {})],
    CHECKLIST_TEMPLATES: [
        ([("key", 1), ("version", -1)], {"unique": True}),
        ([("specialty", 1), ("presentation", 1)], {}),
    ],
    CHECKLIST_SECTIONS: [([("template_id", 1), ("display_order", 1)], {})],
    CHECKLIST_ITEMS: [([("section_id", 1), ("display_order", 1)], {})],
    CHECKLIST_OPTIONS: [([("item_id", 1), ("display_order", 1)], {})],
    CHECKLIST_RESPONSES: [([("encounter_id", 1), ("item_id", 1)], {})],
    SPECIALTIES: [([("key", 1)], {"unique": True})],
    CLINICAL_PRESENTATIONS: [([("specialty", 1), ("key", 1)], {"unique": True})],
    DISEASES: [([("key", 1), ("version", -1)], {"unique": True}), ([("specialties", 1)], {})],
    SYMPTOMS: [([("key", 1)], {"unique": True})],
    SIGNS: [([("key", 1)], {"unique": True})],
    MANIFESTATIONS: [([("key", 1), ("version", -1)], {"unique": True})],
    DISEASE_MANIFESTATIONS: [([("disease_id", 1), ("manifestation_id", 1)], {})],
    CLINICAL_RULES: [([("presentation", 1)], {}), ([("specialty", 1)], {})],
    DIFFERENTIAL_RULES: [([("presentation", 1)], {})],
    INVESTIGATIONS: [([("key", 1), ("version", -1)], {"unique": True})],
    MANAGEMENT_PATHWAYS: [([("disease_id", 1)], {}), ([("presentation", 1)], {})],
    CONTRAINDICATIONS: [([("subject_key", 1)], {})],
    RED_FLAGS: [([("presentation", 1)], {}), ([("specialty", 1)], {})],
    AI_ASSESSMENTS: [([("encounter_id", 1), ("version", -1)], {}), ([("id", 1)], {"unique": True})],
    DIFFERENTIALS: [([("assessment_id", 1)], {})],
    MISSING_INFORMATION: [([("assessment_id", 1)], {})],
    RECOMMENDATIONS: [([("assessment_id", 1)], {}), ([("encounter_id", 1)], {}), ([("status", 1)], {})],
    RECOMMENDATION_EVIDENCE: [([("recommendation_id", 1)], {})],
    ASSESSMENT_VERSIONS: [([("assessment_id", 1), ("version", -1)], {})],
    EVIDENCE_SOURCES: [([("key", 1), ("version", -1)], {"unique": True}), ([("status", 1)], {})],
    KNOWLEDGE_DOCUMENTS: [([("source_id", 1)], {}), ([("review_status", 1)], {})],
    KNOWLEDGE_CHUNKS: [([("document_id", 1), ("chunk_index", 1)], {})],
    KNOWLEDGE_REVIEWS: [([("document_id", 1), ("created_at", -1)], {})],
    AUDIT_EVENTS: [([("actor_id", 1), ("created_at", -1)], {}), ([("entity_type", 1), ("entity_id", 1)], {})],
    CLINICAL_MIGRATIONS: [([("migration_id", 1)], {"unique": True})],
    # ---- 0002 (Part 3) ----
    ENCOUNTER_HISTORY_ENTRIES: [([("encounter_id", 1), ("domain", 1)], {})],
    HISTORY_SUMMARIES: [([("encounter_id", 1), ("version", -1)], {"unique": True})],
    # ---- encounter hub (startup migration 0006) ----
    ENCOUNTER_ADDENDUM_SNAPSHOTS: [([("encounter_id", 1), ("addendum_id", 1)], {"unique": True})],
    # append-only: two saves can never take the same revision of one medicine
    ENCOUNTER_PRESCRIPTION_ITEMS: [([("encounter_id", 1), ("item_key", 1), ("revision", -1)], {"unique": True})],
    LAB_REPORTS: [
        ([("owner_id", 1), ("patient_id", 1), ("report_date", -1)], {}),
        ([("id", 1)], {"unique": True}),
    ],
}
INDEXES_0002 = [
    # append-only response revisions: duplicate revision for same item is impossible
    (CHECKLIST_RESPONSES, [("encounter_id", 1), ("item_id", 1), ("revision", -1)], {"unique": True}),
    (ENCOUNTER_FINDINGS, [("encounter_id", 1), ("category", 1)], {}),
    # idempotent encounter creation (repeat taps / retries)
    (
        CLINICAL_ENCOUNTERS,
        [("owner_id", 1), ("client_request_id", 1)],
        {"unique": True, "partialFilterExpression": {"client_request_id": {"$type": "string"}}},
    ),
    (CLINICAL_ENCOUNTERS, [("owner_id", 1), ("status", 1), ("encounter_at", -1)], {}),
    # Pulse & BP exam records: append-only revisions per encounter
    (
        ENCOUNTER_OBSERVATIONS,
        [("encounter_id", 1), ("kind", 1), ("revision", -1)],
        {"unique": True, "partialFilterExpression": {"kind": {"$type": "string"}}},
    ),
]
# ---- 0003 (Part 4): versioned knowledge records, chunk retrieval, document de-duplication ----
INDEXES_0003 = [
    (DISEASE_MANIFESTATIONS, [("key", 1), ("version", -1)], {"unique": True}),
    (CLINICAL_RULES, [("key", 1), ("version", -1)], {"unique": True}),
    (MANAGEMENT_PATHWAYS, [("key", 1), ("version", -1)], {"unique": True}),
    (RED_FLAGS, [("key", 1), ("version", -1)], {"unique": True}),
    (CONTRAINDICATIONS, [("key", 1), ("version", -1)], {"unique": True}),
    (KNOWLEDGE_CHUNKS, [("text", "text"), ("section_heading", "text")], {"name": "chunk_text"}),
    (KNOWLEDGE_CHUNKS, [("document_status", 1), ("source_status", 1)], {}),
    (KNOWLEDGE_CHUNKS, [("id", 1)], {"unique": True}),
    (KNOWLEDGE_DOCUMENTS, [("sha256", 1)], {}),
    (KNOWLEDGE_REVIEWS, [("record_id", 1), ("created_at", -1)], {}),
]
# Part 2 unique indexes on `key` alone are replaced by (key, version) — dropped once by migration 0003.
LEGACY_UNIQUE_KEY_INDEXES = [DISEASES, MANIFESTATIONS, INVESTIGATIONS, EVIDENCE_SOURCES]
for _c, _k, _o in INDEXES_0002 + INDEXES_0003:
    INDEXES[_c].append((_k, _o))
