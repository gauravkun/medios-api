"""Educational content, viva questions and adult reference ranges for the Pulse & BP module.

Teaching content only — never used to make a diagnosis. Sources: standard clinical-examination
texts (Macleod's, Hutchison's, Talley & O'Connor), 2017 ACC/AHA BP guideline, AHA 2019 BP
measurement statement (cuff sizes), consensus definition of orthostatic hypotension (2011).
"""

# Per-section learning content. `tip` is the one-liner shown while examining.
EDU = {
    "prelim": {
        "tip": "Explain the examination, take consent, expose the forearms and let the patient rest for 5 minutes.",
        "definition": "Preparation that makes pulse and BP readings comparable and reliable.",
        "technique": [
            "Introduce yourself, confirm identity, explain and obtain consent.",
            "Patient sitting or reclining at 45°, relaxed, after 5 minutes rest.",
            "Note recent exertion, pain, anxiety, caffeine or smoking — all raise rate and BP.",
        ],
        "normal": "Resting state, comfortable position, documented before readings.",
        "abnormal": ["Readings taken after exertion or while in pain are not resting values — document the state."],
    },
    "radial": {
        "tip": "Palpate with index + middle fingers for 30–60 s (a full minute if irregular).",
        "definition": "The pulse is the palpable pressure wave produced by left-ventricular ejection travelling along the arterial tree.",
        "technique": [
            "Use the pads of the index and middle fingers over the radial artery, lateral to the flexor carpi radialis tendon.",
            "Count for 30 s and double, or 60 s if the rhythm is irregular.",
            "Assess rate, rhythm, volume, character and arterial wall — character and volume are best judged at the carotid or brachial.",
            "Never use your thumb (it has its own pulse).",
        ],
        "normal": "Adult rate 60–100/min, regular rhythm (mild sinus arrhythmia with respiration is normal in the young), normal volume and character, soft compressible wall.",
        "abnormal": [
            "Rate <60 bradycardia: athletes, beta-blockers, hypothyroidism, heart block, raised ICP.",
            "Rate >100 tachycardia: fever, pain, anaemia, hypovolaemia, sepsis, thyrotoxicosis, arrhythmia.",
            "Irregularly irregular: atrial fibrillation (confirm with ECG; pulse deficit common).",
            "Regularly irregular: ectopics in bigeminy/trigeminy, second-degree heart block.",
            "Low volume / thready: shock, heart failure, aortic stenosis.",
            "Bounding: hyperdynamic states, CO2 retention, aortic regurgitation.",
        ],
    },
    "bilateral": {
        "tip": "Palpate both radials together, then right radial with right femoral.",
        "definition": "Comparison of timing and volume between paired or proximal–distal arteries.",
        "technique": [
            "Palpate both radial arteries simultaneously and compare timing and volume.",
            "Then palpate the right radial and right femoral arteries together for radio-femoral delay.",
        ],
        "normal": "Pulses synchronous and equal in volume; no radio-femoral delay.",
        "abnormal": [
            "Radio-radial delay or volume difference: subclavian stenosis, aortic dissection, Takayasu arteritis, cervical rib.",
            "Radio-femoral delay with weak femorals: coarctation of the aorta (check upper-limb hypertension).",
        ],
    },
    "peripheral": {
        "tip": "Palpate each pulse on both sides and compare. Never press both carotids at once.",
        "definition": "Systematic palpation of upper and lower limb arteries to detect obstruction.",
        "technique": [
            "Compare right and left at each site.",
            "Carotid: one side at a time, gently, never massage (risk of bradycardia/syncope).",
            "Popliteal: both hands, fingertips deep in the fossa with knee slightly flexed.",
            "Dorsalis pedis may be congenitally absent in a small proportion of people.",
        ],
        "normal": "All pulses palpable and symmetrical.",
        "abnormal": [
            "Diminished or absent distal pulses: peripheral arterial disease, embolism, dissection.",
            "Asymmetry: proximal stenosis or occlusion on the weaker side.",
        ],
    },
    "special": {
        "tip": "Collapsing: palm over radial, raise the arm briskly. Paradoxus: compare inspiratory vs expiratory SBP.",
        "definition": "Bedside tests that bring out specific abnormal pulse waveforms.",
        "technique": [
            "Collapsing pulse: confirm no shoulder pain, palpate the radial with your palm, then raise the patient's arm above the head — a tapping, rapidly collapsing impulse is positive.",
            "Pulsus paradoxus: inflate the cuff above SBP, deflate slowly. Note the pressure where sounds are first heard only in expiration, then where they are heard throughout. Difference = paradoxus.",
            "Pulsus alternans: best detected while deflating the cuff — only alternate beats heard at first.",
        ],
        "normal": "Inspiratory fall in SBP ≤10 mmHg; no collapsing, bisferiens or alternating character.",
        "abnormal": [
            "Paradoxus >10 mmHg: cardiac tamponade, severe acute asthma/COPD, constrictive pericarditis.",
            "Collapsing: aortic regurgitation, PDA, AV fistula, hyperdynamic states.",
            "Bisferiens: AR, mixed aortic valve disease, HOCM.",
            "Alternans: severe LV systolic dysfunction.",
        ],
    },
    "bp": {
        "tip": "Cuff bladder ≈40% width and 80–100% length of arm circumference; inflate 20–30 mmHg above palpatory SBP, deflate 2–3 mmHg/s.",
        "definition": "Blood pressure is the lateral pressure exerted by blood on the arterial wall — systolic during ventricular ejection, diastolic during relaxation.",
        "technique": [
            "Patient seated, back supported, feet flat, arm supported at heart level, cuff on bare skin.",
            "Choose the cuff by arm circumference: 22–26 cm small adult, 27–34 cm adult, 35–44 cm large adult, 45–52 cm thigh.",
            "Estimate SBP by palpating the radial while inflating; then inflate 20–30 mmHg above that.",
            "Deflate 2–3 mmHg per second. SBP = Korotkoff phase I, DBP = phase V (disappearance).",
            "Take ≥2 readings 1–2 min apart and average. One raised reading does not establish hypertension.",
        ],
        "normal": "Adult (ACC/AHA 2017): normal <120/<80; elevated 120–129/<80; stage 1 130–139 or 80–89; stage 2 ≥140 or ≥90.",
        "abnormal": [
            "Too small a cuff over-reads; too large a cuff under-reads.",
            "Arm below heart level over-reads; unsupported back or crossed legs raise readings.",
            "≥180 and/or ≥120 mmHg: severe hypertension — assess urgently for target-organ damage.",
            "SBP <90 mmHg or MAP <65 mmHg: hypotension — assess perfusion.",
        ],
    },
    "interarm": {
        "tip": "Measure both arms at the first visit; use the higher arm thereafter.",
        "definition": "Comparison of BP between the two arms.",
        "technique": [
            "Measure both arms (simultaneously if possible, otherwise sequentially).",
            "Repeat if the difference is >10 mmHg to exclude measurement variability.",
        ],
        "normal": "Systolic difference ≤10 mmHg.",
        "abnormal": [
            "Persistent difference >10–15 mmHg: subclavian stenosis, aortic dissection, coarctation proximal to left subclavian; associated with higher cardiovascular risk."
        ],
    },
    "ortho": {
        "tip": "Supine after 5 min rest, then standing at 1 and 3 minutes — record BP and pulse each time.",
        "definition": "Change in BP and heart rate on moving from lying to standing.",
        "technique": [
            "Lie the patient flat for 5 minutes, measure BP and pulse.",
            "Stand the patient (support them — risk of falling) and measure at 1 and 3 minutes.",
            "Note symptoms such as dizziness during standing.",
        ],
        "normal": "SBP fall <20 mmHg and DBP fall <10 mmHg; small compensatory rise in heart rate.",
        "abnormal": [
            "Orthostatic hypotension: SBP fall ≥20 or DBP fall ≥10 mmHg within 3 min — volume depletion, autonomic failure, drugs.",
            "Little or no heart-rate rise with a BP fall suggests autonomic (neurogenic) failure.",
            "Heart-rate rise ≥30/min without hypotension (adults): consider postural tachycardia.",
        ],
    },
    "gap": {
        "tip": "Always estimate SBP by palpation first so an auscultatory gap is not mistaken for the systolic pressure.",
        "definition": "A silent interval between Korotkoff phase I and the return of sounds during deflation.",
        "technique": [
            "Palpatory estimate first, then inflate above it.",
            "Record where sounds first appear, disappear and reappear.",
        ],
        "normal": "No auscultatory gap.",
        "abnormal": [
            "Gap present: SBP can be under-read (or DBP over-read) if inflation is inadequate; associated with arterial stiffness and hypertension."
        ],
    },
}

# Viva / self-test questions. Answers are revealed on tap in the app.
VIVA = [
    {
        "section": "radial",
        "q": "Why do you count an irregular pulse for a full minute?",
        "a": "Beat-to-beat variation makes a 15 or 30 s count inaccurate; in AF a full minute (ideally with apical rate for pulse deficit) is needed.",
    },
    {
        "section": "radial",
        "q": "What is a pulse deficit and what does it suggest?",
        "a": "Apical (auscultated) rate minus radial rate. Seen in AF and frequent ectopics because some beats are too weak to reach the periphery.",
    },
    {
        "section": "radial",
        "q": "Name causes of bradycardia.",
        "a": "Physiological (athletes, sleep), drugs (beta-blockers, digoxin, verapamil), hypothyroidism, hypothermia, heart block / sick sinus, raised intracranial pressure, obstructive jaundice.",
    },
    {
        "section": "radial",
        "q": "Where is pulse character best assessed and why?",
        "a": "At the carotid (or brachial) — it is closest to the aortic root so the waveform is least distorted.",
    },
    {
        "section": "bilateral",
        "q": "What does radio-femoral delay indicate?",
        "a": "Coarctation of the aorta distal to the left subclavian artery; look for upper-limb hypertension and weak femoral pulses.",
    },
    {
        "section": "peripheral",
        "q": "Why must you never palpate both carotids together?",
        "a": "Bilateral pressure can reduce cerebral perfusion and stimulate the carotid sinus, causing bradycardia, hypotension or syncope.",
    },
    {
        "section": "special",
        "q": "Define pulsus paradoxus. Why is it 'paradoxical'?",
        "a": "An inspiratory fall in SBP >10 mmHg. It is an exaggeration of the normal fall; Kussmaul called it paradoxical because heart sounds persist while the pulse disappears.",
    },
    {
        "section": "special",
        "q": "Causes of a collapsing pulse?",
        "a": "Aortic regurgitation, patent ductus arteriosus, AV fistula, and hyperdynamic states (anaemia, pregnancy, thyrotoxicosis, fever).",
    },
    {
        "section": "special",
        "q": "What does pulsus alternans signify?",
        "a": "Alternating strong and weak beats in regular rhythm — severe left-ventricular systolic dysfunction.",
    },
    {
        "section": "special",
        "q": "Which valve lesion gives a slow-rising pulse?",
        "a": "Aortic stenosis (pulsus parvus et tardus — small volume, delayed peak).",
    },
    {
        "section": "bp",
        "q": "What happens if the cuff is too small?",
        "a": "BP is over-estimated. A too-large cuff under-estimates it. Bladder should be ~40% width and 80–100% length of arm circumference.",
    },
    {
        "section": "bp",
        "q": "Why estimate SBP by palpation first?",
        "a": "To avoid missing an auscultatory gap and under-reading SBP, and to avoid unnecessary over-inflation.",
    },
    {
        "section": "bp",
        "q": "What are the Korotkoff phases?",
        "a": "I first clear tapping (SBP); II swishing; III crisper, louder; IV muffling; V disappearance (DBP in adults). Phase IV is used when sounds persist to zero (pregnancy, children, high-output states).",
    },
    {
        "section": "bp",
        "q": "How do you calculate MAP and pulse pressure? What are normal values?",
        "a": "Pulse pressure = SBP − DBP (normal ~40 mmHg). MAP ≈ DBP + ⅓ pulse pressure (normal ~70–100 mmHg; <65 mmHg suggests inadequate organ perfusion).",
    },
    {
        "section": "bp",
        "q": "Classify BP by the 2017 ACC/AHA guideline.",
        "a": "Normal <120/<80; elevated 120–129/<80; stage 1 130–139 or 80–89; stage 2 ≥140 or ≥90; severe ≥180 and/or ≥120.",
    },
    {
        "section": "bp",
        "q": "Causes of a wide pulse pressure?",
        "a": "Aortic regurgitation, arterial stiffness in the elderly, hyperdynamic circulation (thyrotoxicosis, anaemia, pregnancy, fever), AV fistula, PDA.",
    },
    {
        "section": "bp",
        "q": "Causes of a narrow pulse pressure?",
        "a": "Reduced stroke volume: aortic stenosis, heart failure, cardiac tamponade, hypovolaemic shock, constrictive pericarditis.",
    },
    {
        "section": "interarm",
        "q": "Significance of an inter-arm SBP difference >10 mmHg?",
        "a": "May indicate subclavian stenosis, aortic dissection or coarctation; it is also associated with peripheral vascular disease and higher cardiovascular mortality. Use the higher arm for future readings.",
    },
    {
        "section": "ortho",
        "q": "Define orthostatic hypotension.",
        "a": "A sustained fall in SBP ≥20 mmHg or DBP ≥10 mmHg within 3 minutes of standing (or head-up tilt).",
    },
    {
        "section": "ortho",
        "q": "How do you tell neurogenic from volume-related orthostatic hypotension at the bedside?",
        "a": "In hypovolaemia the heart rate rises markedly; in autonomic failure the BP falls with little or no compensatory heart-rate rise.",
    },
    {
        "section": "gap",
        "q": "What is an auscultatory gap and why does it matter?",
        "a": "A silent interval between phase I and the return of sounds. If not recognised, SBP is under-read. Common in elderly hypertensive patients with stiff arteries.",
    },
]

# Adult reference ranges displayed in the app.
REFERENCE = [
    {
        "param": "Pulse rate",
        "normal": "60–100 /min",
        "abnormal": "<60 bradycardia · >100 tachycardia · <40 or >130 marked",
    },
    {
        "param": "Systolic BP",
        "normal": "<120 mmHg",
        "abnormal": "120–129 elevated · 130–139 stage 1 · ≥140 stage 2 · ≥180 severe · <90 low",
    },
    {"param": "Diastolic BP", "normal": "<80 mmHg", "abnormal": "80–89 stage 1 · ≥90 stage 2 · ≥120 severe · <60 low"},
    {"param": "Mean arterial pressure", "normal": "70–100 mmHg", "abnormal": "<65 inadequate perfusion · >100 raised"},
    {"param": "Pulse pressure", "normal": "~40 mmHg (25% of SBP – 60)", "abnormal": "<25% of SBP narrow · >60 wide"},
    {"param": "Inter-arm SBP difference", "normal": "≤10 mmHg", "abnormal": ">10 repeat & investigate"},
    {"param": "Pulsus paradoxus", "normal": "≤10 mmHg", "abnormal": ">10 abnormal · >20 marked"},
    {
        "param": "Orthostatic change (≤3 min)",
        "normal": "SBP fall <20 · DBP fall <10",
        "abnormal": "SBP fall ≥20 or DBP fall ≥10 · HR rise ≥30 noteworthy",
    },
    {
        "param": "Child heart rate (AHA PALS 2020, awake)",
        "normal": "<1 y 85–205 · 1–2 y 100–190 · 2–10 y 60–140 · >10 y 60–100",
        "abnormal": "Outside band for age flagged",
    },
    {
        "param": "Child BP screening (AAP 2017 simplified table)",
        "normal": "Below age/sex screening value (e.g. 4 y boy 102/60, girl 103/62; ≥13 y 120/80)",
        "abnormal": "At/above = needs further evaluation with full percentile tables",
    },
    {
        "param": "Child hypotension (PALS)",
        "normal": "SBP ≥70 (infant) · ≥70+2×age (1–10 y) · ≥90 (>10 y)",
        "abnormal": "Below threshold = urgent review",
    },
    {
        "param": "Cuff for arm circumference",
        "normal": "22–26 small adult · 27–34 adult · 35–44 large adult · 45–52 thigh",
        "abnormal": "Wrong cuff size gives inaccurate readings",
    },
]
