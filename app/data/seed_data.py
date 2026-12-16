"""MediOS clinical seed data: complaint library + structured question schemas.

Schemas live here (a structured configuration layer) so administrators can later
add/modify complaints without rewriting the app. Each complaint stores a full
resolved `question_schema` used by the dynamic questionnaire engine.
"""

# ---------------------------------------------------------------------------
# Reusable field builders
# ---------------------------------------------------------------------------


def _dur():
    return {"id": "duration", "label": "Duration", "type": "duration"}


def _onset():
    return {
        "id": "onset_type",
        "label": "Onset",
        "type": "single_select",
        "options": ["Sudden", "Gradual", "Insidious", "After trauma", "Post-procedure"],
    }


def _severity():
    return {"id": "severity", "label": "Severity", "type": "scale", "min": 0, "max": 10}


def _progression():
    return {
        "id": "progression",
        "label": "Progression",
        "type": "single_select",
        "options": ["Improving", "Worsening", "Static", "Fluctuating"],
    }


# ---------------------------------------------------------------------------
# Schema templates
# ---------------------------------------------------------------------------

SCHEMAS = {
    "generic": {
        "sections": [
            {"name": "Onset & Duration", "fields": [_onset(), _dur()]},
            {"name": "Severity", "fields": [_severity(), _progression()]},
            {
                "name": "Details",
                "fields": [
                    {"id": "associated", "label": "Associated symptoms", "type": "text"},
                    {"id": "aggravating", "label": "Aggravating factors", "type": "text"},
                    {"id": "relieving", "label": "Relieving factors", "type": "text"},
                    {"id": "notes", "label": "Additional notes", "type": "text"},
                ],
            },
        ]
    },
    "pain": {
        "sections": [
            {
                "name": "Site",
                "fields": [
                    {
                        "id": "site",
                        "label": "Site",
                        "type": "single_select",
                        "options": [
                            "Head",
                            "Face",
                            "Neck",
                            "Chest",
                            "Abdomen",
                            "Right lower abdomen",
                            "Right upper abdomen",
                            "Left lower abdomen",
                            "Left upper abdomen",
                            "Epigastrium",
                            "Back",
                            "Pelvis",
                            "Hip",
                            "Upper limb",
                            "Lower limb",
                            "Joint",
                            "Other",
                        ],
                    },
                ],
            },
            {"name": "Onset", "fields": [_onset(), _dur()]},
            {
                "name": "Character",
                "fields": [
                    {
                        "id": "character",
                        "label": "Character",
                        "type": "multi_select",
                        "options": [
                            "Sharp",
                            "Dull",
                            "Burning",
                            "Stabbing",
                            "Throbbing",
                            "Cramping",
                            "Colicky",
                            "Pressure",
                            "Tightness",
                            "Aching",
                            "Tearing",
                        ],
                    },
                ],
            },
            {
                "name": "Radiation",
                "fields": [
                    {"id": "radiation", "label": "Radiation", "type": "single_select", "options": ["None", "Yes"]},
                    {
                        "id": "radiation_site",
                        "label": "Radiates to",
                        "type": "text",
                        "conditional": {"field": "radiation", "value": "Yes"},
                    },
                ],
            },
            {
                "name": "Associated symptoms",
                "fields": [
                    {
                        "id": "associated",
                        "label": "Associated symptoms",
                        "type": "multi_select",
                        "options": [
                            "Fever",
                            "Nausea",
                            "Vomiting",
                            "Sweating",
                            "Breathlessness",
                            "Palpitations",
                            "Syncope",
                            "Diarrhea",
                            "Constipation",
                            "Distension",
                            "GI bleeding",
                            "Urinary symptoms",
                            "Radiation to arm",
                            "Radiation to jaw",
                        ],
                    },
                ],
            },
            {
                "name": "Timing",
                "fields": [
                    {
                        "id": "timing",
                        "label": "Timing",
                        "type": "multi_select",
                        "options": [
                            "Continuous",
                            "Intermittent",
                            "Episodic",
                            "Nocturnal",
                            "Postprandial",
                            "Morning",
                            "Evening",
                        ],
                    },
                ],
            },
            {
                "name": "Modifying factors",
                "fields": [
                    {
                        "id": "exacerbating",
                        "label": "Exacerbating factors",
                        "type": "multi_select",
                        "options": [
                            "Movement",
                            "Food",
                            "Deep inspiration",
                            "Cough",
                            "Position",
                            "Exercise",
                            "Urination",
                            "Defecation",
                            "Menstruation",
                        ],
                    },
                    {
                        "id": "relieving",
                        "label": "Relieving factors",
                        "type": "multi_select",
                        "options": ["Rest", "Medication", "Position", "Food", "Defecation", "Vomiting", "Other"],
                    },
                ],
            },
            {"name": "Severity", "fields": [_severity()]},
        ]
    },
    "fever": {
        "sections": [
            {"name": "Onset & Duration", "fields": [_onset(), _dur()]},
            {
                "name": "Grade & Pattern",
                "fields": [
                    {
                        "id": "grade",
                        "label": "Grade",
                        "type": "single_select",
                        "options": ["Low grade", "Moderate", "High grade"],
                    },
                    {"id": "max_temp", "label": "Max recorded temp (\u00b0F)", "type": "number"},
                    {
                        "id": "pattern",
                        "label": "Pattern",
                        "type": "single_select",
                        "options": ["Intermittent", "Continuous", "Remittent"],
                    },
                ],
            },
            {
                "name": "Associated",
                "fields": [
                    {"id": "chills", "label": "Chills", "type": "yes_no"},
                    {"id": "rigors", "label": "Rigors", "type": "yes_no"},
                    {"id": "sweating", "label": "Sweating", "type": "yes_no"},
                    {
                        "id": "response_med",
                        "label": "Response to medication",
                        "type": "single_select",
                        "options": ["Good", "Partial", "None"],
                    },
                    {"id": "associated", "label": "Associated symptoms", "type": "text"},
                ],
            },
            {
                "name": "Context",
                "fields": [
                    {"id": "travel", "label": "Travel history", "type": "text"},
                    {"id": "sick_contacts", "label": "Sick contacts", "type": "yes_no"},
                    {"id": "recent_procedure", "label": "Recent procedure/hospitalization", "type": "yes_no"},
                ],
            },
        ]
    },
    "cough": {
        "sections": [
            {"name": "Onset & Duration", "fields": [_onset(), _dur()]},
            {
                "name": "Type",
                "fields": [
                    {"id": "type", "label": "Type", "type": "single_select", "options": ["Dry", "Productive"]},
                    {
                        "id": "sputum_amount",
                        "label": "Sputum amount",
                        "type": "single_select",
                        "options": ["Scanty", "Moderate", "Copious"],
                        "conditional": {"field": "type", "value": "Productive"},
                    },
                    {
                        "id": "sputum_color",
                        "label": "Sputum color",
                        "type": "single_select",
                        "options": ["White", "Yellow", "Green", "Rusty", "Pink frothy"],
                        "conditional": {"field": "type", "value": "Productive"},
                    },
                    {"id": "blood", "label": "Blood in sputum", "type": "yes_no"},
                ],
            },
            {
                "name": "Timing & Triggers",
                "fields": [
                    {
                        "id": "diurnal",
                        "label": "Diurnal variation",
                        "type": "single_select",
                        "options": ["None", "Morning", "Nocturnal"],
                    },
                    {"id": "triggers", "label": "Triggers", "type": "text"},
                ],
            },
            {
                "name": "Associated",
                "fields": [
                    {
                        "id": "associated",
                        "label": "Associated symptoms",
                        "type": "multi_select",
                        "options": ["Wheezing", "Breathlessness", "Fever", "Chest pain"],
                    },
                    {"id": "smoking", "label": "Smoking history", "type": "yes_no"},
                    {"id": "tb_exposure", "label": "TB exposure", "type": "yes_no"},
                ],
            },
        ]
    },
    "breathlessness": {
        "sections": [
            {"name": "Onset & Duration", "fields": [_onset(), _dur()]},
            {
                "name": "Character",
                "fields": [
                    {
                        "id": "trigger",
                        "label": "At rest / on exertion",
                        "type": "single_select",
                        "options": ["At rest", "On exertion", "Both"],
                    },
                    {"id": "nyha", "label": "NYHA class", "type": "single_select", "options": ["I", "II", "III", "IV"]},
                    {"id": "orthopnea", "label": "Orthopnea", "type": "yes_no"},
                    {"id": "pnd", "label": "PND", "type": "yes_no"},
                ],
            },
            {
                "name": "Associated",
                "fields": [
                    {
                        "id": "associated",
                        "label": "Associated symptoms",
                        "type": "multi_select",
                        "options": ["Wheezing", "Chest pain", "Cough", "Fever", "Palpitations", "Leg swelling"],
                    },
                ],
            },
            {"name": "Severity", "fields": [_severity()]},
        ]
    },
    "vomiting": {
        "sections": [
            {"name": "Onset & Duration", "fields": [_onset(), _dur()]},
            {
                "name": "Character",
                "fields": [
                    {"id": "frequency", "label": "Episodes per day", "type": "number"},
                    {
                        "id": "contents",
                        "label": "Contents",
                        "type": "multi_select",
                        "options": ["Food particles", "Bile", "Blood", "Watery"],
                    },
                    {"id": "projectile", "label": "Projectile", "type": "yes_no"},
                    {
                        "id": "relation_meals",
                        "label": "Relation to meals",
                        "type": "single_select",
                        "options": ["Before meals", "After meals", "No relation"],
                    },
                ],
            },
            {
                "name": "Associated",
                "fields": [
                    {
                        "id": "associated",
                        "label": "Associated symptoms",
                        "type": "multi_select",
                        "options": ["Abdominal pain", "Diarrhea", "Fever", "Headache"],
                    },
                ],
            },
        ]
    },
    "diarrhea": {
        "sections": [
            {"name": "Onset & Duration", "fields": [_onset(), _dur()]},
            {
                "name": "Character",
                "fields": [
                    {"id": "frequency", "label": "Stools per day", "type": "number"},
                    {
                        "id": "consistency",
                        "label": "Consistency",
                        "type": "single_select",
                        "options": ["Watery", "Loose", "Mucoid", "Bloody"],
                    },
                    {"id": "nocturnal", "label": "Nocturnal", "type": "yes_no"},
                    {"id": "tenesmus", "label": "Tenesmus", "type": "yes_no"},
                ],
            },
            {
                "name": "Associated",
                "fields": [
                    {
                        "id": "associated",
                        "label": "Associated symptoms",
                        "type": "multi_select",
                        "options": ["Abdominal pain", "Fever", "Vomiting"],
                    },
                    {"id": "travel", "label": "Recent travel / food exposure", "type": "text"},
                    {"id": "antibiotics", "label": "Recent antibiotic use", "type": "yes_no"},
                ],
            },
        ]
    },
}


# ---------------------------------------------------------------------------
# Complaint library.  (name, display, department, system, category, schema)
# ---------------------------------------------------------------------------


def _c(name, dept, system, category, schema="generic"):
    return {
        "name": name.lower().replace(" ", "_"),
        "display_name": name,
        "department": dept,
        "system": system,
        "category": category,
        "schema_key": schema,
    }


GM = "General Medicine"
_RAW = [
    # ---- General Medicine ----
    _c("Fever", GM, "General", "General", "fever"),
    _c("Chills", GM, "General", "General"),
    _c("Cough", "Pulmonology", "Respiratory", "Respiratory", "cough"),
    _c("Dry cough", "Pulmonology", "Respiratory", "Respiratory", "cough"),
    _c("Productive cough", "Pulmonology", "Respiratory", "Respiratory", "cough"),
    _c("Sputum production", "Pulmonology", "Respiratory", "Respiratory", "cough"),
    _c("Hemoptysis", "Pulmonology", "Respiratory", "Respiratory"),
    _c("Breathlessness", "Pulmonology", "Respiratory", "Respiratory", "breathlessness"),
    _c("Orthopnea", "Cardiology", "Respiratory", "Respiratory", "breathlessness"),
    _c("PND", "Cardiology", "Respiratory", "Respiratory", "breathlessness"),
    _c("Wheezing", "Pulmonology", "Respiratory", "Respiratory"),
    _c("Chest tightness", "Pulmonology", "Respiratory", "Respiratory", "pain"),
    _c("Pleuritic chest pain", "Pulmonology", "Respiratory", "Respiratory", "pain"),
    _c("Chest pain", "Cardiology", "Cardiovascular", "Cardiac", "pain"),
    _c("Palpitations", "Cardiology", "Cardiovascular", "Cardiac"),
    _c("Dyspnea on exertion", "Cardiology", "Cardiovascular", "Cardiac", "breathlessness"),
    _c("Syncope", "Cardiology", "Cardiovascular", "Cardiac"),
    _c("Presyncope", "Cardiology", "Cardiovascular", "Cardiac"),
    _c("Leg swelling", "Cardiology", "Cardiovascular", "Cardiac"),
    _c("Pedal edema", GM, "Cardiovascular", "General"),
    _c("Fatigue", GM, "General", "General"),
    _c("Generalized weakness", GM, "General", "General"),
    _c("Loss of appetite", GM, "General", "General"),
    _c("Weight loss", GM, "General", "General"),
    _c("Weight gain", "Endocrinology", "Endocrine", "Endocrine"),
    _c("Sweating", GM, "General", "General"),
    _c("Dizziness", "Neurology", "Neurological", "Neurology"),
    _c("Headache", "Neurology", "Neurological", "Neurology", "pain"),
    _c("Body ache", GM, "Musculoskeletal", "General", "pain"),
    _c("Joint pain", "Orthopedics", "Musculoskeletal", "Orthopedics", "pain"),
    _c("Muscle pain", "Orthopedics", "Musculoskeletal", "Orthopedics", "pain"),
    _c("Swelling", GM, "General", "General"),
    # ---- Gastroenterology ----
    _c("Abdominal pain", "Gastroenterology", "Gastrointestinal", "GI", "pain"),
    _c("Nausea", "Gastroenterology", "Gastrointestinal", "GI"),
    _c("Vomiting", "Gastroenterology", "Gastrointestinal", "GI", "vomiting"),
    _c("Hematemesis", "Gastroenterology", "Gastrointestinal", "GI"),
    _c("Melena", "Gastroenterology", "Gastrointestinal", "GI"),
    _c("Hematochezia", "Gastroenterology", "Gastrointestinal", "GI"),
    _c("Diarrhea", "Gastroenterology", "Gastrointestinal", "GI", "diarrhea"),
    _c("Constipation", "Gastroenterology", "Gastrointestinal", "GI"),
    _c("Abdominal distension", "Gastroenterology", "Gastrointestinal", "GI"),
    _c("Dysphagia", "Gastroenterology", "Gastrointestinal", "GI"),
    _c("Odynophagia", "Gastroenterology", "Gastrointestinal", "GI"),
    _c("Heartburn", "Gastroenterology", "Gastrointestinal", "GI"),
    _c("Acid regurgitation", "Gastroenterology", "Gastrointestinal", "GI"),
    _c("Jaundice", "Gastroenterology", "Gastrointestinal", "GI"),
    # ---- Neurology ----
    _c("Vertigo", "Neurology", "Neurological", "Neurology"),
    _c("Limb weakness", "Neurology", "Neurological", "Neurology"),
    _c("Facial deviation", "Neurology", "Neurological", "Neurology"),
    _c("Slurring of speech", "Neurology", "Neurological", "Neurology"),
    _c("Altered sensorium", "Neurology", "Neurological", "Neurology"),
    _c("Seizure", "Neurology", "Neurological", "Neurology"),
    _c("Loss of consciousness", "Neurology", "Neurological", "Neurology"),
    _c("Tingling", "Neurology", "Neurological", "Neurology"),
    _c("Numbness", "Neurology", "Neurological", "Neurology"),
    _c("Tremor", "Neurology", "Neurological", "Neurology"),
    _c("Gait disturbance", "Neurology", "Neurological", "Neurology"),
    _c("Memory impairment", "Neurology", "Neurological", "Neurology"),
    # ---- Renal / Urology ----
    _c("Dysuria", "Urology", "Genitourinary", "Renal"),
    _c("Increased frequency", "Urology", "Genitourinary", "Renal"),
    _c("Urinary urgency", "Urology", "Genitourinary", "Renal"),
    _c("Hematuria", "Urology", "Genitourinary", "Renal"),
    _c("Flank pain", "Urology", "Genitourinary", "Renal", "pain"),
    _c("Decreased urine output", "Nephrology", "Genitourinary", "Renal"),
    _c("Increased urine output", "Nephrology", "Genitourinary", "Renal"),
    _c("Urinary retention", "Urology", "Genitourinary", "Renal"),
    _c("Incontinence", "Urology", "Genitourinary", "Renal"),
    _c("Nocturia", "Urology", "Genitourinary", "Renal"),
    # ---- Endocrine ----
    _c("Polyuria", "Endocrinology", "Endocrine", "Endocrine"),
    _c("Polydipsia", "Endocrinology", "Endocrine", "Endocrine"),
    _c("Polyphagia", "Endocrinology", "Endocrine", "Endocrine"),
    _c("Heat intolerance", "Endocrinology", "Endocrine", "Endocrine"),
    _c("Cold intolerance", "Endocrinology", "Endocrine", "Endocrine"),
    _c("Excessive sweating", "Endocrinology", "Endocrine", "Endocrine"),
    _c("Menstrual irregularity", "Gynecology", "Reproductive", "Gynecology"),
    # ---- Surgery ----
    _c("Groin swelling", "Surgery", "General", "Surgery"),
    _c("Inguinal swelling", "Surgery", "General", "Surgery"),
    _c("Incisional swelling", "Surgery", "General", "Surgery"),
    _c("Umbilical swelling", "Surgery", "General", "Surgery"),
    _c("Scrotal swelling", "Surgery", "General", "Surgery"),
    _c("Breast lump", "Surgery", "General", "Surgery"),
    _c("Breast pain", "Surgery", "General", "Surgery", "pain"),
    _c("Breast discharge", "Surgery", "General", "Surgery"),
    _c("Neck swelling", "Surgery", "General", "Surgery"),
    _c("Thyroid swelling", "Surgery", "Endocrine", "Surgery"),
    _c("Limb swelling", "Surgery", "General", "Surgery"),
    _c("Limb pain", "Surgery", "Musculoskeletal", "Surgery", "pain"),
    _c("Non-healing wound", "Surgery", "General", "Surgery"),
    _c("Ulcer", "Surgery", "General", "Surgery"),
    _c("Discharge from wound", "Surgery", "General", "Surgery"),
    _c("Bleeding", "Surgery", "General", "Surgery"),
    _c("Trauma", "Surgery", "General", "Surgery"),
    _c("Burns", "Surgery", "General", "Surgery"),
    _c("Intestinal obstruction symptoms", "Surgery", "Gastrointestinal", "Surgery"),
    _c("Rectal bleeding", "Surgery", "Gastrointestinal", "Surgery"),
    _c("Anal pain", "Surgery", "Gastrointestinal", "Surgery", "pain"),
    _c("Perianal swelling", "Surgery", "Gastrointestinal", "Surgery"),
    _c("Fistula discharge", "Surgery", "Gastrointestinal", "Surgery"),
    _c("Prolapse", "Surgery", "Gastrointestinal", "Surgery"),
    # ---- Orthopedics ----
    _c("Knee pain", "Orthopedics", "Musculoskeletal", "Orthopedics", "pain"),
    _c("Hip pain", "Orthopedics", "Musculoskeletal", "Orthopedics", "pain"),
    _c("Shoulder pain", "Orthopedics", "Musculoskeletal", "Orthopedics", "pain"),
    _c("Elbow pain", "Orthopedics", "Musculoskeletal", "Orthopedics", "pain"),
    _c("Wrist pain", "Orthopedics", "Musculoskeletal", "Orthopedics", "pain"),
    _c("Ankle pain", "Orthopedics", "Musculoskeletal", "Orthopedics", "pain"),
    _c("Back pain", "Orthopedics", "Musculoskeletal", "Orthopedics", "pain"),
    _c("Neck pain", "Orthopedics", "Musculoskeletal", "Orthopedics", "pain"),
    _c("Joint swelling", "Orthopedics", "Musculoskeletal", "Orthopedics"),
    _c("Restricted movement", "Orthopedics", "Musculoskeletal", "Orthopedics"),
    _c("Fall", "Orthopedics", "Musculoskeletal", "Orthopedics"),
    _c("Fracture", "Orthopedics", "Musculoskeletal", "Orthopedics"),
    _c("Deformity", "Orthopedics", "Musculoskeletal", "Orthopedics"),
    _c("Instability", "Orthopedics", "Musculoskeletal", "Orthopedics"),
    # ---- Obstetrics ----
    _c("Missed period", "Obstetrics", "Reproductive", "Obstetrics"),
    _c("Amenorrhea", "Gynecology", "Reproductive", "Obstetrics"),
    _c("Pregnancy confirmation", "Obstetrics", "Reproductive", "Obstetrics"),
    _c("Lower abdominal pain", "Obstetrics", "Reproductive", "Obstetrics", "pain"),
    _c("Vaginal bleeding", "Obstetrics", "Reproductive", "Obstetrics"),
    _c("Per vaginal bleeding", "Obstetrics", "Reproductive", "Obstetrics"),
    _c("Vaginal discharge", "Gynecology", "Reproductive", "Obstetrics"),
    _c("Leaking per vaginum", "Obstetrics", "Reproductive", "Obstetrics"),
    _c("Decreased fetal movements", "Obstetrics", "Reproductive", "Obstetrics"),
    _c("Labour pain", "Obstetrics", "Reproductive", "Obstetrics", "pain"),
    _c("Uterine contractions", "Obstetrics", "Reproductive", "Obstetrics"),
    _c("Blurring of vision", "Obstetrics", "Reproductive", "Obstetrics"),
    _c("Swelling of feet", "Obstetrics", "Reproductive", "Obstetrics"),
    _c("Epigastric pain", "Obstetrics", "Reproductive", "Obstetrics", "pain"),
    _c("Vomiting in pregnancy", "Obstetrics", "Reproductive", "Obstetrics", "vomiting"),
    _c("Convulsions", "Obstetrics", "Reproductive", "Obstetrics"),
    _c("Postpartum bleeding", "Obstetrics", "Reproductive", "Obstetrics"),
    _c("Breastfeeding difficulty", "Obstetrics", "Reproductive", "Obstetrics"),
    _c("Postpartum fever", "Obstetrics", "Reproductive", "Obstetrics", "fever"),
    # ---- Gynecology ----
    _c("Heavy menstrual bleeding", "Gynecology", "Reproductive", "Gynecology"),
    _c("Intermenstrual bleeding", "Gynecology", "Reproductive", "Gynecology"),
    _c("Postcoital bleeding", "Gynecology", "Reproductive", "Gynecology"),
    _c("Dysmenorrhea", "Gynecology", "Reproductive", "Gynecology", "pain"),
    _c("Vaginal itching", "Gynecology", "Reproductive", "Gynecology"),
    _c("Pelvic pain", "Gynecology", "Reproductive", "Gynecology", "pain"),
    _c("Dyspareunia", "Gynecology", "Reproductive", "Gynecology"),
    _c("Infertility", "Gynecology", "Reproductive", "Gynecology"),
    _c("Hot flushes", "Gynecology", "Reproductive", "Gynecology"),
    # ---- Pediatrics ----
    _c("Cold", "Pediatrics", "Respiratory", "Pediatrics"),
    _c("Running nose", "Pediatrics", "Respiratory", "Pediatrics"),
    _c("Difficulty breathing", "Pediatrics", "Respiratory", "Pediatrics", "breathlessness"),
    _c("Poor feeding", "Pediatrics", "General", "Pediatrics"),
    _c("Refusal to feed", "Pediatrics", "General", "Pediatrics"),
    _c("Excessive crying", "Pediatrics", "General", "Pediatrics"),
    _c("Irritability", "Pediatrics", "General", "Pediatrics"),
    _c("Lethargy", "Pediatrics", "General", "Pediatrics"),
    _c("Rash", "Dermatology", "Skin", "Pediatrics"),
    _c("Failure to gain weight", "Pediatrics", "General", "Pediatrics"),
    _c("Developmental concern", "Pediatrics", "Neurological", "Pediatrics"),
    _c("Delayed milestones", "Pediatrics", "Neurological", "Pediatrics"),
    _c("Ear pain", "ENT", "ENT", "Pediatrics", "pain"),
    _c("Sore throat", "ENT", "ENT", "Pediatrics"),
    # ---- ENT / Eye / Skin / Psych ----
    _c("Ear discharge", "ENT", "ENT", "ENT"),
    _c("Hearing loss", "ENT", "ENT", "ENT"),
    _c("Nasal obstruction", "ENT", "ENT", "ENT"),
    _c("Epistaxis", "ENT", "ENT", "ENT"),
    _c("Hoarseness of voice", "ENT", "ENT", "ENT"),
    _c("Red eye", "Ophthalmology", "Eye", "Ophthalmology"),
    _c("Watering of eyes", "Ophthalmology", "Eye", "Ophthalmology"),
    _c("Diminished vision", "Ophthalmology", "Eye", "Ophthalmology"),
    _c("Eye pain", "Ophthalmology", "Eye", "Ophthalmology", "pain"),
    _c("Itching", "Dermatology", "Skin", "Dermatology"),
    _c("Skin lesion", "Dermatology", "Skin", "Dermatology"),
    _c("Hair loss", "Dermatology", "Skin", "Dermatology"),
    _c("Low mood", "Psychiatry", "Psychiatric", "Psychiatry"),
    _c("Anxiety", "Psychiatry", "Psychiatric", "Psychiatry"),
    _c("Insomnia", "Psychiatry", "Psychiatric", "Psychiatry"),
]


def get_complaint_docs():
    """Return complaint documents with resolved question schemas and sort order."""
    docs = []
    for i, c in enumerate(_RAW):
        docs.append(
            {
                "id": c["name"],
                "name": c["name"],
                "display_name": c["display_name"],
                "department": c["department"],
                "system": c["system"],
                "category": c["category"],
                "description": "",
                "active": True,
                "sort_order": i,
                "is_custom": False,
                "owner_id": None,
                "question_schema": SCHEMAS.get(c["schema_key"], SCHEMAS["generic"]),
            }
        )
    return docs


DEPARTMENTS = [
    "General Medicine",
    "Emergency Medicine",
    "Surgery",
    "Orthopedics",
    "Obstetrics",
    "Gynecology",
    "Pediatrics",
    "ENT",
    "Ophthalmology",
    "Dermatology",
    "Psychiatry",
    "Neurology",
    "Cardiology",
    "Pulmonology",
    "Gastroenterology",
    "Nephrology",
    "Urology",
    "Oncology",
    "Endocrinology",
    "Infectious Disease",
    "Dentistry",
    "Anesthesia",
    "Critical Care",
]

ENCOUNTER_TYPES = [
    "OPD",
    "Emergency",
    "Inpatient",
    "Follow-up",
    "Pre-operative",
    "Post-operative",
    "Antenatal",
    "Postnatal",
    "Pediatric",
    "Procedure",
    "Teleconsultation",
]


# ---------------------------------------------------------------------------
# Structured form schemas (History, Examination, Pediatrics, Obstetrics).
# Rendered by the same dynamic questionnaire engine used for complaints.
# ---------------------------------------------------------------------------


def _sel(fid, label, options):
    return {"id": fid, "label": label, "type": "single_select", "options": options}


def _multi(fid, label, options):
    return {"id": fid, "label": label, "type": "multi_select", "options": options}


def _txt(fid, label):
    return {"id": fid, "label": label, "type": "text"}


def _yn(fid, label):
    return {"id": fid, "label": label, "type": "yes_no"}


def _numf(fid, label):
    return {"id": fid, "label": label, "type": "number"}


FORM_SCHEMAS = {
    "history": {
        "title": "Past & Personal History",
        "icon": "book",
        "sections": [
            {
                "name": "Past medical history",
                "fields": [
                    _multi(
                        "past_conditions",
                        "Known conditions",
                        [
                            "Diabetes",
                            "Hypertension",
                            "CKD",
                            "CAD",
                            "COPD",
                            "Asthma",
                            "TB",
                            "Epilepsy",
                            "Stroke",
                            "Cancer",
                            "Liver disease",
                            "Thyroid disease",
                        ],
                    ),
                    _txt("past_other", "Other conditions"),
                ],
            },
            {"name": "Surgical history", "fields": [_txt("surgical", "Previous surgeries / procedures")]},
            {
                "name": "Drug history",
                "fields": [
                    _multi(
                        "drug_classes",
                        "Current / recent medications",
                        [
                            "Antihypertensives",
                            "Antidiabetics",
                            "Insulin",
                            "Steroids",
                            "Anticoagulants",
                            "Antiplatelets",
                            "Recent antibiotics",
                        ],
                    ),
                    _txt("drug_details", "Medication details"),
                ],
            },
            {
                "name": "Allergy history",
                "fields": [
                    _txt("allergies", "Known allergies (drug / food)"),
                    _sel("allergy_severity", "Reaction severity", ["Mild", "Moderate", "Severe"]),
                ],
            },
            {
                "name": "Family history",
                "fields": [
                    _multi(
                        "family",
                        "Family conditions",
                        ["Diabetes", "Hypertension", "CAD", "Cancer", "Stroke", "Thyroid", "Asthma"],
                    ),
                    _txt("family_other", "Other family history"),
                ],
            },
            {
                "name": "Personal history",
                "fields": [
                    _sel("diet", "Diet", ["Vegetarian", "Mixed"]),
                    _sel("appetite", "Appetite", ["Normal", "Reduced", "Increased"]),
                    _sel("sleep", "Sleep", ["Normal", "Disturbed"]),
                    _sel("bowel", "Bowel", ["Regular", "Constipation", "Diarrhea"]),
                    _sel("bladder", "Bladder", ["Normal", "Abnormal"]),
                    _yn("smoking", "Smoking"),
                    _yn("alcohol", "Alcohol"),
                    _yn("tobacco", "Tobacco"),
                ],
            },
        ],
    },
    "examination": {
        "title": "Clinical Examination",
        "icon": "thermometer",
        "sections": [
            {
                "name": "General examination",
                "fields": [
                    _sel("consciousness", "Consciousness", ["Conscious", "Drowsy", "Unconscious"]),
                    _sel("orientation", "Orientation", ["Oriented", "Disoriented"]),
                    _multi(
                        "general_signs",
                        "Signs",
                        ["Pallor", "Icterus", "Cyanosis", "Clubbing", "Lymphadenopathy", "Pedal edema", "Dehydration"],
                    ),
                    _txt("gcs", "GCS (if applicable)"),
                ],
            },
            {
                "name": "Cardiovascular (CVS)",
                "fields": [
                    _sel("cvs_sounds", "Heart sounds", ["S1 S2 normal", "Added sounds present"]),
                    _txt("cvs_murmur", "Murmurs"),
                    _txt("cvs_pulses", "Pulses / JVP"),
                ],
            },
            {
                "name": "Respiratory",
                "fields": [
                    _sel("resp_air", "Air entry", ["Equal bilaterally", "Reduced"]),
                    _multi("resp_sounds", "Added sounds", ["None", "Crepitations", "Rhonchi", "Wheeze"]),
                    _txt("resp_notes", "Notes"),
                ],
            },
            {
                "name": "Abdomen",
                "fields": [
                    _multi("abd_findings", "Findings", ["Soft", "Tender", "Distended", "Guarding", "Rigidity"]),
                    _txt("abd_notes", "Organomegaly / notes"),
                ],
            },
            {
                "name": "Central nervous system (CNS)",
                "fields": [
                    _txt("cns_higher", "Higher functions"),
                    _sel("cns_motor", "Motor", ["Normal", "Deficit present"]),
                    _txt("cns_notes", "Reflexes / sensory / notes"),
                ],
            },
        ],
    },
    "pediatrics": {
        "title": "Pediatric History",
        "icon": "smile",
        "sections": [
            {
                "name": "Birth & antenatal",
                "fields": [
                    _sel("term", "Gestation at birth", ["Term", "Preterm", "Post-term"]),
                    _sel("delivery", "Mode of delivery", ["Normal vaginal", "LSCS", "Assisted"]),
                    _sel("birth_cry", "Birth cry", ["Immediate", "Delayed"]),
                    _numf("birth_weight", "Birth weight (kg)"),
                    _txt("perinatal", "Antenatal / neonatal complications"),
                ],
            },
            {
                "name": "Immunization",
                "fields": [
                    _sel("immunization", "Status", ["Up to date", "Partial", "Not immunized"]),
                    _txt("immunization_details", "Details"),
                ],
            },
            {
                "name": "Development",
                "fields": [
                    _sel("milestones", "Milestones", ["Age appropriate", "Delayed"]),
                    _txt("dev_concerns", "Developmental concerns"),
                ],
            },
            {
                "name": "Nutrition & feeding",
                "fields": [
                    _sel(
                        "feeding", "Feeding", ["Exclusive breastfeeding", "Formula", "Weaning started", "Family diet"]
                    ),
                ],
            },
            {
                "name": "Growth parameters",
                "fields": [
                    _numf("weight", "Weight (kg)"),
                    _numf("height", "Height / length (cm)"),
                    _numf("head_circ", "Head circumference (cm)"),
                ],
            },
        ],
    },
    "obstetrics": {
        "title": "Obstetric History",
        "icon": "heart",
        "sections": [
            {
                "name": "Obstetric score",
                "fields": [
                    _numf("gravida", "Gravida"),
                    _numf("para", "Para"),
                    _numf("abortions", "Abortions"),
                    _numf("living", "Living"),
                ],
            },
            {
                "name": "Dates",
                "fields": [
                    _txt("lmp", "LMP (date)"),
                    _txt("edd", "EDD (date)"),
                    _txt("ga", "Gestational age"),
                ],
            },
            {
                "name": "Current pregnancy",
                "fields": [
                    _sel("anc", "ANC registration", ["Registered", "Unregistered"]),
                    _yn("fetal_movements", "Fetal movements present"),
                    _txt("blood_group", "Blood group & Rh"),
                    _multi("immunization", "Immunization", ["TT / Td done"]),
                ],
            },
            {
                "name": "History",
                "fields": [
                    _txt("previous_obstetric", "Previous obstetric history"),
                    _txt("investigations", "Investigations / ultrasound"),
                ],
            },
        ],
    },
}


def get_form_schemas():
    return FORM_SCHEMAS
