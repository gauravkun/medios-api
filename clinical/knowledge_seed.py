"""Part 4 — General Medicine knowledge seed (chest pain, fever, breathlessness).

HONESTY RULES
- Compiled by the AI assistant from widely published guidelines it cites by title/publisher/year.
  The assistant could NOT open or re-verify the source documents in this environment, so every
  record is created as `awaiting_review` with created_by_kind="ai_compiled" and
  `last_verified=None`. Nothing here is active clinical knowledge until a human reviewer approves it.
- Locators name the guideline section/topic, never invented page numbers.
- No diagnostic weights, probabilities or drug doses are included.
Idempotent: a key that already exists (any version) is never modified by re-seeding.
"""
from __future__ import annotations
import re
import uuid
from datetime import datetime, timezone

from . import schema as S

SEED_ID = "0003_knowledge_gm_seed_v1"
VNOTE = ("AI-compiled from the cited source; citation, wording and applicability (incl. Indian practice) "
         "must be verified by a clinician against the original document before approval.")


def _iso():
    return datetime.now(timezone.utc).isoformat()


def slug(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", s.lower()).strip("_")[:80]


# key: (title, publisher, source_type, published, edition, jurisdiction, reference)
SOURCES = {
    "esc_acs_2023": ("2023 ESC Guidelines for the management of acute coronary syndromes", "European Society of Cardiology",
                     "professional_society", "2023", "2023", "Europe", "Byrne RA et al. Eur Heart J 2023;44:3720–3826"),
    "aha_chest_pain_2021": ("2021 AHA/ACC/ASE/CHEST/SAEM/SCCT/SCMR Guideline for the Evaluation and Diagnosis of Chest Pain",
                            "American Heart Association / American College of Cardiology", "professional_society", "2021",
                            "2021", "USA", "Gulati M et al. Circulation 2021;144:e368–e454"),
    "acc_aha_aortic_2022": ("2022 ACC/AHA Guideline for the Diagnosis and Management of Aortic Disease",
                            "American College of Cardiology / American Heart Association", "professional_society", "2022",
                            "2022", "USA", "Isselbacher EM et al. Circulation 2022;146:e334–e482"),
    "esc_pe_2019": ("2019 ESC Guidelines for the diagnosis and management of acute pulmonary embolism",
                    "European Society of Cardiology / European Respiratory Society", "professional_society", "2019", "2019",
                    "Europe", "Konstantinides SV et al. Eur Heart J 2020;41:543–603"),
    "esc_pericardial_2015": ("2015 ESC Guidelines for the diagnosis and management of pericardial diseases",
                             "European Society of Cardiology", "professional_society", "2015", "2015", "Europe",
                             "Adler Y et al. Eur Heart J 2015;36:2921–2964 (check for the newer ESC myocarditis & pericarditis guideline)"),
    "esc_myocarditis_2013": ("Current state of knowledge on aetiology, diagnosis, management and therapy of myocarditis (ESC position statement)",
                             "European Society of Cardiology Working Group on Myocardial and Pericardial Diseases",
                             "professional_society", "2013", "2013", "Europe", "Caforio ALP et al. Eur Heart J 2013;34:2636–2648"),
    "bts_pleural_2023": ("British Thoracic Society Guideline for pleural disease", "British Thoracic Society",
                         "professional_society", "2023", "2023", "UK", "Roberts ME et al. Thorax 2023;78(Suppl 3):s1–s42"),
    "ats_idsa_cap_2019": ("Diagnosis and Treatment of Adults with Community-acquired Pneumonia (ATS/IDSA)",
                          "American Thoracic Society / Infectious Diseases Society of America", "professional_society",
                          "2019", "2019", "USA", "Metlay JP et al. Am J Respir Crit Care Med 2019;200:e45–e67"),
    "sepsis3_2016": ("The Third International Consensus Definitions for Sepsis and Septic Shock (Sepsis-3)",
                     "SCCM / ESICM task force", "peer_reviewed_research", "2016", "2016", "International",
                     "Singer M et al. JAMA 2016;315:801–810"),
    "ssc_2021": ("Surviving Sepsis Campaign: International Guidelines for Management of Sepsis and Septic Shock 2021",
                 "Society of Critical Care Medicine / ESICM", "professional_society", "2021", "2021", "International",
                 "Evans L et al. Crit Care Med 2021;49:e1063–e1143"),
    "ncvbdc_malaria_2014": ("National Guidelines for Diagnosis and Treatment of Malaria",
                            "National Vector Borne Disease Control Programme, MoHFW, Government of India",
                            "government_guidance", "2014", "2014", "India", "NVBDCP (now NCVBDC), Directorate General of Health Services, New Delhi, 2014"),
    "ncvbdc_dengue_2023": ("National Guidelines for Clinical Management of Dengue Fever",
                           "National Center for Vector Borne Diseases Control, MoHFW, Government of India",
                           "government_guidance", "2023", "2023", "India", "NCVBDC, MoHFW, New Delhi, 2023"),
    "who_dengue_2009": ("Dengue: guidelines for diagnosis, treatment, prevention and control", "World Health Organization",
                        "official_guideline", "2009", "New edition 2009", "International", "WHO/HTM/NTD/DEN/2009.1, Geneva"),
    "icmr_amr_2022": ("Treatment Guidelines for Antimicrobial Use in Common Syndromes", "Indian Council of Medical Research",
                      "government_guidance", "2022", "2nd edition", "India", "ICMR, New Delhi, 2022"),
    "who_tb_diag_2024": ("WHO consolidated guidelines on tuberculosis. Module 3: diagnosis", "World Health Organization",
                         "official_guideline", "2024", "2024 update", "International", "WHO, Geneva, 2024"),
    "ntep_india": ("Training Modules / Technical and operational guidelines, National TB Elimination Programme",
                   "Central TB Division, MoHFW, Government of India", "government_guidance", "2020", "current programme edition",
                   "India", "Central TB Division, MoHFW, New Delhi (NTEP)"),
    "escmid_meningitis_2016": ("ESCMID guideline: diagnosis and treatment of acute bacterial meningitis",
                               "European Society of Clinical Microbiology and Infectious Diseases", "professional_society",
                               "2016", "2016", "Europe", "van de Beek D et al. Clin Microbiol Infect 2016;22 Suppl 3:S37–S62"),
    "eau_uti_2024": ("EAU Guidelines on Urological Infections", "European Association of Urology", "professional_society",
                     "2024", "2024", "Europe", "EAU Guidelines Office, Arnhem, 2024"),
    "esc_hf_2021": ("2021 ESC Guidelines for the diagnosis and treatment of acute and chronic heart failure",
                    "European Society of Cardiology", "professional_society", "2021", "2021 (+2023 focused update)", "Europe",
                    "McDonagh TA et al. Eur Heart J 2021;42:3599–3726"),
    "gina_2024": ("Global Strategy for Asthma Management and Prevention", "Global Initiative for Asthma",
                  "professional_society", "2024", "2024 report", "International", "GINA 2024, www.ginasthma.org"),
    "gold_2025": ("Global Strategy for Prevention, Diagnosis and Management of COPD", "Global Initiative for Chronic Obstructive Lung Disease",
                  "professional_society", "2025", "2025 report", "International", "GOLD 2025, goldcopd.org"),
    "who_anaemia_2024": ("Guideline on haemoglobin cutoffs to define anaemia in individuals and populations",
                         "World Health Organization", "official_guideline", "2024", "2024", "International", "WHO, Geneva, 2024"),
    "harrison_21": ("Harrison's Principles of Internal Medicine", "McGraw Hill", "licensed_textbook", "2022", "21st edition",
                    "International", "Loscalzo J et al (eds). Harrison's Principles of Internal Medicine, 21e. McGraw Hill, 2022"),
}

# Compact disease seed. Lists: sx symptoms, sg signs, rf risk factors, lab/img findings, red flags, ddx keys.
D = [
    dict(key="acute_coronary_syndrome", name="Acute coronary syndrome", syn=["ACS", "myocardial infarction", "unstable angina"],
         cat="Cardiovascular", pres=["chest_pain", "breathlessness"], src=[("esc_acs_2023", "Diagnosis: clinical presentation, ECG, hs-troponin"), ("aha_chest_pain_2021", "Initial evaluation of acute chest pain")],
         sx=["Retrosternal chest pressure or heaviness", "Pain radiating to arm, neck or jaw", "Diaphoresis", "Dyspnoea", "Nausea"],
         sg=["May be normal between episodes", "Signs of heart failure or shock in large infarcts"],
         rf=["Diabetes mellitus", "Hypertension", "Smoking", "Dyslipidaemia", "Family history of premature CAD", "Older age"],
         lab=["Rise and/or fall of cardiac troponin above the 99th percentile URL"], img=["ST-segment elevation or new LBBB on ECG", "ST depression / T-wave inversion on ECG", "Regional wall-motion abnormality on echocardiography"],
         red=["Ongoing ischaemic chest pain with ST elevation", "Haemodynamic instability or cardiogenic shock", "Life-threatening arrhythmia"],
         ddx=["aortic_dissection", "pulmonary_embolism", "acute_pericarditis", "myocarditis"]),
    dict(key="aortic_dissection", name="Acute aortic dissection", syn=["dissecting aneurysm"], cat="Cardiovascular", pres=["chest_pain"],
         src=[("acc_aha_aortic_2022", "Acute aortic syndromes: clinical presentation and diagnostic imaging")],
         sx=["Abrupt severe chest or back pain", "Tearing or ripping pain", "Syncope", "Focal neurological deficit"],
         sg=["Pulse deficit", "Inter-arm systolic BP difference", "New aortic regurgitation murmur", "Hypotension or shock"],
         rf=["Hypertension", "Marfan or other heritable aortopathy", "Bicuspid aortic valve", "Known thoracic aortic aneurysm", "Recent aortic manipulation"],
         lab=[], img=["Intimal flap on CT angiography", "Widened mediastinum on chest X-ray (insensitive)"],
         red=["Sudden severe tearing chest/back pain with pulse deficit", "Chest pain with neurological deficit"],
         ddx=["acute_coronary_syndrome", "pulmonary_embolism"]),
    dict(key="pulmonary_embolism", name="Pulmonary embolism", syn=["PE", "venous thromboembolism"], cat="Cardiorespiratory",
         pres=["chest_pain", "breathlessness"], src=[("esc_pe_2019", "Clinical presentation, pre-test probability and diagnostic strategies")],
         sx=["Sudden dyspnoea", "Pleuritic chest pain", "Haemoptysis", "Syncope"], sg=["Tachycardia", "Tachypnoea", "Hypoxaemia", "Signs of DVT", "Hypotension in high-risk PE"],
         rf=["Recent surgery or immobilisation", "Active cancer", "Previous VTE", "Pregnancy / postpartum", "Oestrogen therapy", "Major trauma"],
         lab=["Elevated D-dimer (sensitive, non-specific)"], img=["Filling defect on CT pulmonary angiography", "RV dilatation on echocardiography"],
         red=["Suspected PE with hypotension or shock (high-risk PE)"], ddx=["acute_coronary_syndrome", "pneumothorax", "pneumonia", "acute_heart_failure"]),
    dict(key="acute_pericarditis", name="Acute pericarditis", syn=["pericarditis"], cat="Cardiovascular", pres=["chest_pain"],
         src=[("esc_pericardial_2015", "Acute pericarditis: diagnostic criteria")],
         sx=["Sharp pleuritic chest pain", "Pain improved by sitting forward"], sg=["Pericardial friction rub"], rf=["Recent viral infection", "Recent MI or cardiac surgery", "Autoimmune disease", "Tuberculosis (relevant in India)"],
         lab=["Raised CRP / inflammatory markers"], img=["Widespread ST elevation or PR depression on ECG", "New or worsening pericardial effusion"],
         red=["Fever >38 °C, large effusion or tamponade, subacute course, or no response to therapy (high-risk features)"],
         ddx=["acute_coronary_syndrome", "myocarditis"]),
    dict(key="myocarditis", name="Myocarditis", syn=["inflammatory cardiomyopathy"], cat="Cardiovascular", pres=["chest_pain", "breathlessness"],
         src=[("esc_myocarditis_2013", "Clinical presentations and diagnostic criteria for clinically suspected myocarditis")],
         sx=["Chest pain", "Dyspnoea", "Palpitations", "Recent viral illness"], sg=["Signs of heart failure", "Arrhythmia"], rf=["Viral infection", "Immune checkpoint inhibitor therapy", "Autoimmune disease"],
         lab=["Elevated troponin"], img=["Myocardial oedema / late gadolinium enhancement on cardiac MRI", "ECG abnormalities", "Ventricular dysfunction on echocardiography"],
         red=["Haemodynamic compromise or life-threatening arrhythmia"], ddx=["acute_coronary_syndrome", "acute_pericarditis"]),
    dict(key="pneumothorax", name="Pneumothorax", syn=["collapsed lung"], cat="Respiratory", pres=["chest_pain", "breathlessness"],
         src=[("bts_pleural_2023", "Spontaneous pneumothorax")],
         sx=["Sudden pleuritic chest pain", "Breathlessness"], sg=["Reduced breath sounds on affected side", "Hyper-resonant percussion", "Tracheal deviation / hypotension in tension pneumothorax"],
         rf=["Smoking", "Tall thin habitus", "Underlying lung disease (COPD, TB)", "Chest trauma or procedures"], lab=[], img=["Visible visceral pleural line on chest X-ray", "Absent lung sliding on ultrasound"],
         red=["Haemodynamic compromise suggesting tension pneumothorax"], ddx=["pulmonary_embolism", "acute_coronary_syndrome"]),
    dict(key="community_acquired_pneumonia", name="Community-acquired pneumonia", syn=["CAP", "pneumonia"], cat="Respiratory / Infectious",
         pres=["chest_pain", "fever", "breathlessness", "cough"], src=[("ats_idsa_cap_2019", "Diagnostic testing and site-of-care decisions"), ("icmr_amr_2022", "Community-acquired pneumonia")],
         sx=["Fever", "Cough", "Purulent sputum", "Pleuritic chest pain", "Dyspnoea"], sg=["Tachypnoea", "Focal crackles", "Bronchial breathing", "Dullness to percussion"],
         rf=["Older age", "COPD", "Smoking", "Diabetes", "Immunosuppression"], lab=["Leucocytosis (variable)"], img=["New infiltrate on chest X-ray"],
         red=["Hypoxaemia, hypotension, confusion or high respiratory rate (severity markers)"], ddx=["tuberculosis", "pulmonary_embolism", "acute_heart_failure"]),
    dict(key="gastro_oesophageal_chest_pain", name="Gastro-oesophageal causes of chest pain", syn=["GERD", "oesophageal spasm"], cat="Gastrointestinal",
         pres=["chest_pain"], src=[("aha_chest_pain_2021", "Noncardiac chest pain"), ("harrison_21", "Chest discomfort")],
         sx=["Burning retrosternal pain", "Relation to meals or recumbency", "Regurgitation", "Dysphagia"], sg=["Usually normal examination"], rf=["Obesity", "Hiatus hernia"],
         lab=[], img=[], red=["Cardiac causes must be excluded first in acute chest pain"], ddx=["acute_coronary_syndrome"]),
    dict(key="musculoskeletal_chest_pain", name="Musculoskeletal chest pain", syn=["costochondritis", "chest wall pain"], cat="Musculoskeletal",
         pres=["chest_pain"], src=[("aha_chest_pain_2021", "Noncardiac chest pain"), ("harrison_21", "Chest discomfort")],
         sx=["Localised pain worse with movement or palpation"], sg=["Reproducible chest wall tenderness"], rf=["Recent strain or trauma"], lab=[], img=[],
         red=["Reproducible tenderness does not exclude ACS"], ddx=["acute_coronary_syndrome"]),
    dict(key="sepsis", name="Sepsis", syn=["septic shock"], cat="Infectious / Critical care", pres=["fever", "breathlessness"],
         src=[("sepsis3_2016", "Definitions: sepsis and septic shock"), ("ssc_2021", "Screening and early management")],
         sx=["Fever or hypothermia", "Confusion", "Breathlessness", "Reduced urine output"], sg=["Tachycardia", "Tachypnoea", "Hypotension", "Altered mentation", "Mottled skin"],
         rf=["Older age", "Immunosuppression", "Diabetes", "Recent surgery or invasive devices"], lab=["Raised lactate", "Organ dysfunction (SOFA increase ≥2)"], img=[],
         red=["Hypotension requiring vasopressors with lactate >2 mmol/L (septic shock)", "Altered mental status, RR ≥22, SBP ≤100 (qSOFA criteria)"],
         ddx=["malaria", "dengue", "meningitis"]),
    dict(key="malaria", name="Malaria", syn=["P. falciparum malaria", "P. vivax malaria"], cat="Infectious (vector-borne)", pres=["fever"],
         src=[("ncvbdc_malaria_2014", "Diagnosis and management of uncomplicated and severe malaria")],
         sx=["Fever with chills and rigors", "Headache", "Body ache", "Vomiting"], sg=["Pallor", "Splenomegaly", "Jaundice (severe)", "Altered sensorium (severe)"],
         rf=["Residence or travel in endemic area", "Monsoon / post-monsoon season"], lab=["Positive peripheral smear or RDT", "Thrombocytopenia", "Anaemia"], img=[],
         red=["Impaired consciousness, convulsions, shock, jaundice, severe anaemia, renal failure, hypoglycaemia (severe malaria)"],
         ddx=["dengue", "enteric_fever", "sepsis", "scrub_typhus"]),
    dict(key="dengue", name="Dengue", syn=["dengue fever", "dengue haemorrhagic fever"], cat="Infectious (vector-borne)", pres=["fever"],
         src=[("ncvbdc_dengue_2023", "Clinical features, warning signs and management"), ("who_dengue_2009", "Case classification and warning signs")],
         sx=["Acute fever", "Headache / retro-orbital pain", "Myalgia and arthralgia", "Rash", "Abdominal pain (warning sign)"], sg=["Positive tourniquet test", "Petechiae", "Hepatomegaly", "Mucosal bleeding"],
         rf=["Residence or travel in endemic area", "Monsoon season", "Previous dengue infection (severe disease)"], lab=["NS1 antigen (early) or IgM positivity", "Leucopenia", "Thrombocytopenia", "Rising haematocrit"], img=["Pleural effusion / ascites (plasma leakage)"],
         red=["Warning signs: abdominal pain, persistent vomiting, fluid accumulation, mucosal bleed, lethargy, liver >2 cm, rising Hct with falling platelets"],
         ddx=["malaria", "enteric_fever", "scrub_typhus", "sepsis"]),
    dict(key="enteric_fever", name="Enteric fever", syn=["typhoid", "paratyphoid"], cat="Infectious", pres=["fever"],
         src=[("icmr_amr_2022", "Enteric fever")], sx=["Prolonged fever", "Headache", "Abdominal pain", "Constipation or diarrhoea"], sg=["Relative bradycardia", "Coated tongue", "Hepatosplenomegaly", "Rose spots (uncommon)"],
         rf=["Unsafe water or food", "Residence in endemic area"], lab=["Salmonella Typhi/Paratyphi on blood culture"], img=[],
         red=["Intestinal perforation or bleeding, encephalopathy"], ddx=["malaria", "dengue", "tuberculosis"]),
    dict(key="urinary_tract_infection", name="Urinary tract infection / pyelonephritis", syn=["UTI", "acute pyelonephritis", "cystitis"], cat="Infectious / Renal", pres=["fever"],
         src=[("eau_uti_2024", "Uncomplicated cystitis and pyelonephritis"), ("icmr_amr_2022", "Urinary tract infections")],
         sx=["Dysuria", "Frequency and urgency", "Flank pain", "Fever and chills (pyelonephritis)"], sg=["Renal angle tenderness", "Suprapubic tenderness"],
         rf=["Female sex", "Diabetes", "Urinary obstruction", "Catheterisation", "Pregnancy"], lab=["Pyuria and bacteriuria", "Positive urine culture"], img=["Obstruction / abscess on ultrasound (complicated cases)"],
         red=["Sepsis or obstruction with infection"], ddx=["sepsis"]),
    dict(key="tuberculosis", name="Pulmonary tuberculosis", syn=["TB", "Koch's"], cat="Infectious", pres=["fever", "cough", "breathlessness"],
         src=[("who_tb_diag_2024", "Initial diagnostic tests (mWRDs)"), ("ntep_india", "Presumptive TB and diagnostic algorithm")],
         sx=["Cough ≥2 weeks", "Evening fever", "Night sweats", "Weight loss", "Haemoptysis"], sg=["Lymphadenopathy", "Crackles or signs of effusion"],
         rf=["Close contact with TB", "HIV infection", "Diabetes", "Malnutrition", "Smoking"], lab=["M. tuberculosis detected on NAAT (e.g. CBNAAT/Truenat) or smear/culture"], img=["Upper-zone infiltrates or cavitation on chest X-ray"],
         red=["Massive haemoptysis", "Respiratory failure"], ddx=["community_acquired_pneumonia", "enteric_fever"]),
    dict(key="meningitis", name="Acute bacterial meningitis", syn=["meningitis"], cat="Infectious / Neurological", pres=["fever", "headache"],
         src=[("escmid_meningitis_2016", "Clinical features and diagnostic work-up")],
         sx=["Fever", "Headache", "Neck stiffness", "Photophobia", "Vomiting", "Confusion"], sg=["Neck stiffness", "Altered consciousness", "Petechial/purpuric rash (meningococcal)", "Seizures"],
         rf=["Immunosuppression", "Recent head trauma or neurosurgery", "Otitis or sinusitis", "Asplenia"], lab=["CSF pleocytosis with low glucose ratio and raised protein", "Positive CSF Gram stain/culture or PCR"], img=["CT before LP when focal deficit, seizures, papilloedema or reduced GCS"],
         red=["Fever with altered consciousness, neck stiffness or purpuric rash — emergency"], ddx=["sepsis", "malaria"]),
    dict(key="scrub_typhus", name="Scrub typhus", syn=["Orientia tsutsugamushi infection"], cat="Infectious", pres=["fever"],
         src=[("icmr_amr_2022", "Acute undifferentiated fever / scrub typhus")], sx=["Acute fever", "Headache", "Myalgia"], sg=["Eschar", "Lymphadenopathy", "Hepatosplenomegaly"],
         rf=["Rural or agricultural exposure", "Rainy season"], lab=["IgM ELISA positivity"], img=[], red=["Respiratory distress, shock, encephalitis"],
         ddx=["dengue", "malaria", "enteric_fever"]),
    dict(key="acute_heart_failure", name="Acute heart failure", syn=["AHF", "acute decompensated heart failure", "pulmonary oedema"], cat="Cardiovascular",
         pres=["breathlessness"], src=[("esc_hf_2021", "Acute heart failure: diagnosis and clinical profiles")],
         sx=["Breathlessness", "Orthopnoea", "Paroxysmal nocturnal dyspnoea", "Ankle swelling"], sg=["Raised JVP", "Bibasal crackles", "Third heart sound", "Peripheral oedema", "Hypotension / cold periphery (low output)"],
         rf=["Coronary artery disease", "Hypertension", "Valvular heart disease", "Atrial fibrillation"], lab=["Elevated BNP / NT-proBNP"], img=["Pulmonary congestion on chest X-ray or lung ultrasound", "Reduced or abnormal ventricular function on echocardiography"],
         red=["Cardiogenic shock or respiratory failure"], ddx=["copd_exacerbation", "community_acquired_pneumonia", "pulmonary_embolism"]),
    dict(key="acute_asthma", name="Acute asthma exacerbation", syn=["asthma attack"], cat="Respiratory", pres=["breathlessness"],
         src=[("gina_2024", "Management of worsening asthma and exacerbations")], sx=["Breathlessness", "Wheeze", "Chest tightness", "Cough"], sg=["Wheeze", "Prolonged expiration", "Use of accessory muscles", "Inability to complete sentences (severe)"],
         rf=["Known asthma", "Allergen or viral trigger", "Poor adherence to controller therapy"], lab=["Reduced PEF/FEV1"], img=[],
         red=["Drowsiness, confusion or silent chest (life-threatening)"], ddx=["copd_exacerbation", "acute_heart_failure", "pneumothorax"]),
    dict(key="copd_exacerbation", name="COPD exacerbation", syn=["AECOPD"], cat="Respiratory", pres=["breathlessness"],
         src=[("gold_2025", "Management of exacerbations")], sx=["Increased dyspnoea", "Increased sputum volume or purulence", "Increased cough"], sg=["Wheeze", "Hyperinflation", "Cyanosis", "Accessory muscle use"],
         rf=["Smoking", "Biomass fuel exposure (relevant in India)", "Known COPD"], lab=["Hypercapnia / acidosis on ABG (severe)"], img=["Exclude pneumonia / pneumothorax on chest X-ray"],
         red=["Respiratory acidosis, confusion or hypoxaemia not correcting"], ddx=["acute_heart_failure", "community_acquired_pneumonia", "pneumothorax", "pulmonary_embolism"]),
    dict(key="pleural_effusion", name="Pleural effusion", syn=["hydrothorax"], cat="Respiratory", pres=["breathlessness"],
         src=[("bts_pleural_2023", "Investigation of a unilateral pleural effusion")], sx=["Breathlessness", "Pleuritic pain"], sg=["Stony dullness", "Reduced breath sounds", "Reduced vocal resonance"],
         rf=["Heart failure", "Malignancy", "Tuberculosis", "Pneumonia"], lab=["Pleural fluid analysis (protein, LDH, cytology, microbiology; ADA for TB)"], img=["Effusion on chest X-ray or thoracic ultrasound"],
         red=["Large effusion with respiratory compromise", "Suspected empyema"], ddx=["acute_heart_failure", "tuberculosis", "community_acquired_pneumonia"]),
    dict(key="anaemia", name="Anaemia", syn=["low haemoglobin"], cat="Haematology", pres=["breathlessness"],
         src=[("who_anaemia_2024", "Haemoglobin thresholds"), ("harrison_21", "Anemia and polycythemia")], sx=["Exertional breathlessness", "Fatigue", "Palpitations"], sg=["Pallor", "Tachycardia", "Flow murmur"],
         rf=["Nutritional deficiency", "Blood loss", "Pregnancy", "Chronic disease"], lab=["Haemoglobin below WHO threshold for age, sex and pregnancy status"], img=[],
         red=["Severe anaemia with heart failure or active bleeding"], ddx=["acute_heart_failure"]),
    dict(key="metabolic_acidosis", name="Metabolic acidosis", syn=["acidaemia", "DKA-related acidosis"], cat="Metabolic", pres=["breathlessness"],
         src=[("harrison_21", "Acidosis and alkalosis")], sx=["Breathlessness without lung disease", "Vomiting", "Altered sensorium"], sg=["Kussmaul (deep, rapid) breathing"],
         rf=["Diabetes (DKA)", "Kidney failure", "Sepsis (lactic acidosis)", "Toxic ingestion"], lab=["Low pH and bicarbonate on ABG/VBG", "Anion gap calculation"], img=[],
         red=["Severe acidaemia with altered consciousness"], ddx=["sepsis"]),
]

INVESTIGATIONS = [
    ("ecg_12_lead", "12-lead ECG", "bedside", "Detect ischaemia, arrhythmia, pericarditis pattern", ["chest_pain", "breathlessness"], ["acute_coronary_syndrome", "acute_pericarditis", "pulmonary_embolism"], ["A normal ECG does not exclude ACS; repeat if symptoms persist"], "esc_acs_2023"),
    ("hs_troponin", "High-sensitivity cardiac troponin", "laboratory", "Detect myocardial injury; serial testing per validated algorithm", ["chest_pain"], ["acute_coronary_syndrome", "myocarditis", "pulmonary_embolism"], ["Raised in non-ACS myocardial injury (sepsis, PE, CKD, myocarditis)"], "esc_acs_2023"),
    ("chest_xray", "Chest X-ray", "imaging", "Evaluate pneumonia, pneumothorax, effusion, congestion", ["chest_pain", "breathlessness", "fever", "cough"], ["community_acquired_pneumonia", "pneumothorax", "pleural_effusion", "acute_heart_failure", "tuberculosis"], ["Insensitive for aortic dissection and PE"], "ats_idsa_cap_2019"),
    ("ctpa", "CT pulmonary angiography", "imaging", "Confirm or exclude PE", ["chest_pain", "breathlessness"], ["pulmonary_embolism"], ["Contrast precautions in renal impairment or allergy", "Radiation in pregnancy — follow pregnancy-adapted pathway"], "esc_pe_2019"),
    ("d_dimer", "D-dimer", "laboratory", "Rule out PE/VTE in low or intermediate pre-test probability", ["chest_pain", "breathlessness"], ["pulmonary_embolism"], ["Not useful when pre-test probability is high", "Less specific in older age, pregnancy, cancer, inflammation"], "esc_pe_2019"),
    ("ct_aortography", "CT angiography of the aorta", "imaging", "Diagnose acute aortic syndrome", ["chest_pain"], ["aortic_dissection"], ["Contrast precautions"], "acc_aha_aortic_2022"),
    ("echocardiography", "Transthoracic echocardiography", "imaging", "Assess ventricular function, effusion, RV strain, valves", ["chest_pain", "breathlessness"], ["acute_heart_failure", "acute_pericarditis", "myocarditis", "pulmonary_embolism"], ["Operator-dependent"], "esc_hf_2021"),
    ("natriuretic_peptide", "BNP / NT-proBNP", "laboratory", "Support or exclude heart failure in acute dyspnoea", ["breathlessness"], ["acute_heart_failure"], ["Affected by age, renal function, obesity, AF"], "esc_hf_2021"),
    ("blood_culture", "Blood cultures", "microbiology", "Identify bacteraemia before antimicrobials where feasible", ["fever"], ["sepsis", "enteric_fever"], ["Yield falls after antibiotics"], "ssc_2021"),
    ("serum_lactate", "Serum lactate", "laboratory", "Assess hypoperfusion in suspected sepsis", ["fever"], ["sepsis"], ["Raised in other states (seizures, liver failure, drugs)"], "ssc_2021"),
    ("malaria_test", "Malaria smear / RDT", "laboratory", "Confirm malaria parasitaemia before treatment", ["fever"], ["malaria"], ["Single negative smear does not exclude — repeat if suspicion persists"], "ncvbdc_malaria_2014"),
    ("dengue_ns1_igm", "Dengue NS1 antigen / IgM ELISA", "laboratory", "Confirm dengue (NS1 early, IgM after ~day 5)", ["fever"], ["dengue"], ["Timing-dependent sensitivity"], "ncvbdc_dengue_2023"),
    ("cbc", "Complete blood count", "laboratory", "Haemoglobin, leucocyte and platelet assessment", ["fever", "breathlessness"], ["dengue", "malaria", "anaemia", "sepsis"], [], "ncvbdc_dengue_2023"),
    ("urine_culture", "Urine routine microscopy and culture", "microbiology", "Diagnose UTI and guide therapy", ["fever"], ["urinary_tract_infection"], ["Contamination if not midstream / clean-catch"], "eau_uti_2024"),
    ("tb_naat", "Molecular WHO-recommended rapid diagnostic test (e.g. CBNAAT/Truenat)", "microbiology", "Detect M. tuberculosis and rifampicin resistance", ["cough", "fever"], ["tuberculosis"], [], "who_tb_diag_2024"),
    ("lumbar_puncture", "Lumbar puncture with CSF analysis", "microbiology", "Diagnose meningitis", ["fever", "headache"], ["meningitis"], ["CT first if focal deficit, papilloedema, seizure or reduced GCS", "Coagulopathy / anticoagulation precaution"], "escmid_meningitis_2016"),
    ("abg", "Arterial blood gas", "laboratory", "Assess oxygenation, ventilation and acid–base status", ["breathlessness"], ["copd_exacerbation", "metabolic_acidosis", "acute_asthma"], ["Radial artery: check collateral circulation"], "gold_2025"),
    ("peak_flow", "Peak expiratory flow / spirometry", "physiological", "Assess airflow obstruction severity", ["breathlessness"], ["acute_asthma", "copd_exacerbation"], ["Effort-dependent; may be impossible in severe distress"], "gina_2024"),
    ("thoracic_ultrasound", "Thoracic / lung ultrasound", "imaging", "Detect effusion, pneumothorax, interstitial syndrome", ["breathlessness", "chest_pain"], ["pleural_effusion", "pneumothorax", "acute_heart_failure"], ["Operator-dependent"], "bts_pleural_2023"),
]

RED_FLAGS = [
    ("chest_pain_st_elevation", "Chest pain with ST elevation or haemodynamic instability", "chest_pain", ["Ischaemic chest pain", "ST elevation / new LBBB", "Hypotension or shock"], "Adults", "Immediate senior/cardiology escalation", "emergency", "esc_acs_2023"),
    ("chest_pain_dissection", "Features of acute aortic syndrome", "chest_pain", ["Abrupt severe tearing chest/back pain", "Pulse deficit or inter-arm BP difference", "Neurological deficit"], "Adults", "Urgent aortic imaging and senior escalation", "emergency", "acc_aha_aortic_2022"),
    ("breathless_high_risk_pe", "Suspected high-risk pulmonary embolism", "breathlessness", ["Sudden dyspnoea", "Hypotension or shock", "Syncope"], "Adults", "Immediate escalation per high-risk PE pathway", "emergency", "esc_pe_2019"),
    ("breathless_tension_ptx", "Possible tension pneumothorax", "breathlessness", ["Unilateral absent breath sounds", "Tracheal deviation", "Hypotension"], "All ages", "Immediate decompression by trained clinician", "emergency", "bts_pleural_2023"),
    ("fever_septic_shock", "Suspected sepsis / septic shock", "fever", ["Hypotension", "Altered mentation", "RR ≥22", "Raised lactate"], "Adults", "Immediate sepsis pathway and senior escalation", "emergency", "ssc_2021"),
    ("fever_meningism", "Fever with meningism or purpuric rash", "fever", ["Neck stiffness", "Altered consciousness", "Purpuric rash"], "All ages", "Emergency evaluation for meningitis/meningococcal disease", "emergency", "escmid_meningitis_2016"),
    ("fever_dengue_warning", "Dengue warning signs", "fever", ["Abdominal pain", "Persistent vomiting", "Mucosal bleed", "Lethargy", "Rising haematocrit with falling platelets"], "All ages", "Admit and monitor per national dengue guideline", "urgent", "ncvbdc_dengue_2023"),
    ("fever_severe_malaria", "Severe malaria features", "fever", ["Impaired consciousness", "Convulsions", "Jaundice", "Shock", "Severe anaemia"], "All ages", "Urgent referral / severe-malaria management", "emergency", "ncvbdc_malaria_2014"),
    ("breathless_life_threatening_asthma", "Life-threatening asthma", "breathlessness", ["Drowsiness or confusion", "Silent chest", "Cyanosis"], "All ages", "Immediate escalation / critical care", "emergency", "gina_2024"),
]

PATHWAYS = [
    ("acute_chest_pain_initial", "Acute chest pain — initial assessment", "chest_pain", None,
     ["Assess airway, breathing, circulation", "12-lead ECG early after arrival", "Focused history for ACS, dissection, PE, pneumothorax features"],
     ["Serial hs-troponin per validated algorithm", "Consider alternative life-threatening causes before discharge"],
     ["ST elevation", "Haemodynamic instability", "Features of aortic dissection"], ["Avoid attributing pain to non-cardiac cause before excluding ACS"],
     ["Continuous ECG monitoring when ACS suspected"], ["Re-evaluate with repeat ECG if pain recurs"], "aha_chest_pain_2021"),
    ("suspected_sepsis_initial", "Suspected sepsis — initial assessment", "fever", "sepsis",
     ["Recognise organ dysfunction", "Measure lactate", "Obtain blood cultures where feasible"],
     ["Time-critical source identification and control", "Follow institutional sepsis bundle"],
     ["Hypotension", "Rising lactate", "Altered mentation"], [], ["Vital signs, urine output, lactate trend"], ["Reassess perfusion after initial resuscitation"], "ssc_2021"),
    ("acute_breathlessness_initial", "Acute breathlessness — initial assessment", "breathlessness", None,
     ["ABCDE assessment and SpO2", "Focused examination for wheeze, crackles, effusion, pneumothorax", "Chest X-ray / ECG / ABG as indicated"],
     ["Target oxygen saturation according to risk of hypercapnia", "Identify heart failure, airway disease, PE, infection"],
     ["Exhaustion, silent chest, confusion", "Hypotension", "Respiratory acidosis"], [], ["SpO2, RR, mental status"], ["Reassess response to initial measures"], "gold_2025"),
]

RULES = [
    ("sepsis3_definition", "Sepsis-3 definition", "Adult with suspected infection", "fever", ["suspected_infection", "sofa_change"],
     ["Suspected or documented infection", "Acute increase in SOFA score ≥2 points"], "Meets Sepsis-3 definition of sepsis — documentation criterion only", "warning", "sepsis3_2016"),
    ("qsofa_screen", "qSOFA bedside prompt", "Adult with suspected infection outside ICU", "fever", ["respiratory_rate", "systolic_bp", "mental_status"],
     ["RR ≥22/min", "Altered mentation", "SBP ≤100 mmHg", "≥2 criteria present"], "Prompt to consider sepsis and organ-dysfunction assessment; not a diagnostic test", "warning", "sepsis3_2016"),
    ("orthostatic_hypotension_def", "Orthostatic hypotension", "Postural BP measurement", None, ["supine_bp", "standing_bp_3min"],
     ["SBP fall ≥20 mmHg or DBP fall ≥10 mmHg within 3 min of standing"], "Meets orthostatic hypotension criteria", "caution", "harrison_21"),
]

CONTRA = [
    ("ddimer_high_ptp", "D-dimer testing", "Suspected PE with high pre-test probability", "A negative D-dimer should not be used to exclude PE when clinical probability is high; proceed to imaging.", "Adults", "esc_pe_2019"),
    ("dengue_nsaids", "NSAIDs / aspirin in dengue", "Suspected or confirmed dengue", "Avoid NSAIDs and aspirin because of bleeding risk; follow national dengue guideline.", "All ages", "ncvbdc_dengue_2023"),
    ("lp_before_ct", "Lumbar puncture before CT", "Suspected meningitis with focal deficit, papilloedema, seizures or reduced GCS", "Perform CT before LP when these features are present.", "Adults", "escmid_meningitis_2016"),
]


async def apply(db) -> dict:
    """Drop the Part-2 unique-on-key indexes (index only, no data), then insert missing seed keys."""
    for coll in S.LEGACY_UNIQUE_KEY_INDEXES:
        try:
            info = await db[coll].index_information()
            if "key_1" in info and info["key_1"].get("unique"):
                await db[coll].drop_index("key_1")
        except Exception:
            pass
    srcs = {}
    counts = {}

    async def put(coll, doc):
        if await db[coll].find_one({"key": doc["key"]}, {"_id": 1}):
            return False
        base = {"id": str(uuid.uuid4()), "version": 1, "status": "awaiting_review", "created_by": "seed",
                "created_by_kind": "ai_compiled", "created_at": _iso(), "seed_id": SEED_ID,
                "previous_version_id": None, "change_summary": [], "verification_note": VNOTE,
                "review_history": [{"action": "compiled_and_submitted", "by": "seed", "by_name": "AI-compiled seed", "at": _iso()}]}
        await db[coll].insert_one({**base, **doc})
        counts[coll] = counts.get(coll, 0) + 1
        return True

    for k, (title, pub, stype, date, ed, jur, ref) in SOURCES.items():
        await put(S.EVIDENCE_SOURCES, {"key": k, "title": title, "publisher": pub, "authors": "", "source_type": stype,
                                       "published_date": date, "edition": ed, "jurisdiction": jur, "reference": ref,
                                       "licence": "Cite only; full text not stored", "permitted_use": "Reference citation",
                                       "last_verified": None})
    async for s in db[S.EVIDENCE_SOURCES].find({}, {"_id": 0}).sort("version", 1):
        srcs[s["key"]] = s

    def ev(pairs):
        out = []
        for key, loc in pairs:
            s = srcs[key]
            out.append({"source_key": key, "locator": loc, "statement": "", "source_id": s["id"], "source_version": s["version"],
                        "source_title": s["title"], "jurisdiction": s["jurisdiction"], "published_date": s["published_date"]})
        return out

    kinds = (("sx", "symptom", "typical_feature"), ("sg", "sign", "typical_feature"), ("rf", "risk_factor", "risk_factor"),
             ("lab", "laboratory", "supporting_finding"), ("img", "imaging", "supporting_finding"), ("red", "history", "red_flag"))
    for d in D:
        e = ev(d["src"])
        await put(S.DISEASES, {"key": d["key"], "name": d["name"], "synonyms": d["syn"], "specialty": "general_medicine",
                               "description": "", "age_groups": ["adult"], "settings": ["OPD", "ER", "Ward"], "category": d["cat"],
                               "presentations": d["pres"], "icd10": None, "evidence": e, "conflict": False, "conflict_note": "",
                               "differential_keys": d["ddx"]})
        for field, kind, rel in kinds:
            for text in d[field]:
                mk = slug(text)
                await put(S.MANIFESTATIONS, {"key": mk, "name": text, "kind": kind, "description": "", "evidence": [],
                                             "conflict": False, "conflict_note": ""})
                await put(S.DISEASE_MANIFESTATIONS, {"key": f"{d['key']}__{mk}"[:80], "disease_key": d["key"], "manifestation_key": mk,
                                                     "relation_type": rel, "clinical_context": ", ".join(d["pres"]), "population": "Adults",
                                                     "exceptions": [], "evidence": e, "conflict": False, "conflict_note": ""})
    for key, name, cat, purpose, pres, dks, lim, src in INVESTIGATIONS:
        await put(S.INVESTIGATIONS, {"key": key, "name": name, "category": cat, "purpose": purpose, "presentations": pres,
                                     "disease_keys": dks, "expected_findings": [], "limitations": lim, "precautions": [],
                                     "evidence": ev([(src, name)]), "conflict": False, "conflict_note": ""})
    for key, title, pres, trig, pop, act, urg, src in RED_FLAGS:
        await put(S.RED_FLAGS, {"key": key, "title": title, "presentation": pres, "triggering_findings": trig, "population": pop,
                                "required_action": act, "urgency": urg, "exceptions": [], "evidence": ev([(src, title)]),
                                "conflict": False, "conflict_note": ""})
    for key, title, pres, dk, ia, mc, esc, ci, mon, rea, src in PATHWAYS:
        await put(S.MANAGEMENT_PATHWAYS, {"key": key, "title": title, "clinical_scenario": title, "presentation": pres, "disease_key": dk,
                                          "initial_assessment": ia, "management_considerations": mc, "escalation_conditions": esc,
                                          "contraindications": ci, "monitoring": mon, "reassessment": rea,
                                          "evidence": ev([(src, title)]), "conflict": False, "conflict_note": ""})
    for key, name, ctx_, pres, inputs, cond, out, sev, src in RULES:
        await put(S.CLINICAL_RULES, {"key": key, "name": name, "clinical_context": ctx_, "presentation": pres, "required_inputs": inputs,
                                     "conditions": cond, "output": out, "severity": sev, "exceptions": [],
                                     "evidence": ev([(src, name)]), "conflict": False, "conflict_note": ""})
    for key, subj, ctx_, stmt, pop, src in CONTRA:
        await put(S.CONTRAINDICATIONS, {"key": key, "subject": subj, "context": ctx_, "statement": stmt, "population": pop,
                                        "exceptions": [], "evidence": ev([(src, subj)]), "conflict": False, "conflict_note": ""})
    await db[S.CLINICAL_MIGRATIONS].update_one({"migration_id": SEED_ID}, {"$set": {
        "migration_id": SEED_ID, "applied_at": _iso(), "inserted": counts,
        "description": "Part 4: versioned knowledge indexes + GM knowledge seed (awaiting review)"}}, upsert=True)
    return counts
