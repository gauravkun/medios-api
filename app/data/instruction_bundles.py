"""General-instruction bundles offered with a prescription (ADR-029). DRAFT patient advice for a doctor to review.

Every item names the guidance it is based on; each source below was opened when the item was written (December 2026).
Indian food and tobacco examples are ours, not the source's. No doses or personal targets, and no drug names
except the two that change how low sugar is treated.
When wording changes, raise the bundle's `version`; keep item ids. Saved prescriptions keep their own copy of the text.
"""

from __future__ import annotations

from typing import List, TypedDict

EASL = "EASL-EASD-EASO clinical practice guidelines on MASLD, 2024 (doi:10.1007/s00125-024-06196-3)"
RSSDI = "RSSDI-ESI recommendations for type 2 diabetes in India, 2020 (doi:10.4103/ijem.IJEM_225_20)"
WHO_DIET = "WHO fact sheet: Healthy diet, 26 January 2026"
WHO_BP = "WHO fact sheet: Hypertension, 25 September 2025"
WHO_ACTIVITY = "WHO guidelines on physical activity and sedentary behaviour, 2020 (doi:10.1136/bjsports-2020-102955)"
WHO_TOBACCO = "WHO fact sheet: Tobacco, 26 June 2026"
CDC_FEET = "CDC: Your feet and diabetes, 2024"
CDC_LOW_SUGAR = "CDC: Treatment of low blood sugar, 2024"
ACARBOSE_LABEL = "Acarbose tablets, US label (DailyMed), 2026: treat low sugar with glucose, not table sugar"
CDC_MEASURE_BP = "CDC: Measuring your blood pressure, 2026"
NHS_SPRAIN = "NHS: Sprains and strains, reviewed April 2024"
NHS_HEAT = "WWL Teaching Hospitals NHS Foundation Trust leaflet Phy 050: Heat therapy, 2026"
NHS_HEAT_COLD = "Royal Devon and Exeter NHS Foundation Trust leaflet RDE 21 084 001: Heat and cold for hand pain, 2021"


class Instruction(TypedDict):
    id: str
    text: str
    basis: str


class Bundle(TypedDict):
    key: str
    version: int
    title: str
    review_status: str
    items: List[Instruction]


def _item(item_id: str, text: str, *basis: str) -> Instruction:
    return {"id": item_id, "text": text, "basis": "; ".join(basis)}


# The same advice keeps one id and one wording in every bundle, so the app can drop repeats.
WALK_MOST_DAYS = _item(
    "walk_most_days",
    "Walk briskly for about 30 minutes on most days (at least 150 minutes a week). Start with a few minutes and "
    "build up slowly.",
    WHO_ACTIVITY,
)
STOP_IF_UNWELL = _item(
    "stop_if_unwell",
    "Stop exercising and get medical help if you have chest pain, unusual breathlessness or dizziness.",
    f"{WHO_ACTIVITY}: see a health worker about new symptoms on exertion (the examples and the urgency are ours)",
)
NO_TOBACCO = _item(
    "no_tobacco",
    "Do not smoke, and do not use bidi, gutkha, khaini or any other tobacco. Ask your doctor for help to stop.",
    WHO_TOBACCO,
)
LESS_SALT = _item(
    "less_salt",
    "Keep salt below 5 g a day in total, about one level teaspoon. Go easy on pickle, papad, namkeen and packaged "
    "food, and do not add salt at the table.",
    WHO_DIET,
)
TAKE_MEDICINES = _item(
    "take_medicines",
    "Take your medicines as prescribed, even when you feel well. Do not stop them without asking your doctor, and "
    "never share them.",
    WHO_BP,
)
MORE_PLANTS = _item(
    "more_vegetables",
    "Eat vegetables, fruit, dal and whole grains every day. If you have kidney disease, ask your doctor first which "
    "of these suit you.",
    f"{WHO_DIET} (the kidney disease caution is ours)",
)


BUNDLES: List[Bundle] = [
    {
        "key": "masld",
        "version": 1,
        "title": "Fatty liver disease (MASLD)",
        "review_status": "draft",
        "items": [
            _item(
                "lose_weight",
                "If you are overweight, lose weight slowly through food and activity. Agree with your doctor how much.",
                EASL,
            ),
            _item(
                "home_food",
                "Eat simple home-cooked food with plenty of vegetables, dal and whole grains. Limit packaged, fried "
                "and sweet food.",
                f"{EASL}: improve diet quality, limit ultra-processed food",
            ),
            _item("no_sugary_drinks", "Do not drink soft drinks or other drinks with added sugar.", EASL),
            _item(
                "no_alcohol",
                "Avoid alcohol. If you have been told you have liver scarring or cirrhosis, stop it completely and "
                "for good.",
                EASL,
            ),
            WALK_MOST_DAYS,
            STOP_IF_UNWELL,
            _item(
                "no_liver_tonics",
                "Do not take herbal products, liver tonics or supplements for your liver without asking your doctor. "
                "They are not proven to work or to be safe.",
                EASL,
            ),
            _item(
                "cirrhosis_diet",
                "If you have cirrhosis or are losing muscle, do not cut down food on your own. Ask for a diet plan.",
                EASL,
            ),
            NO_TOBACCO,
        ],
    },
    {
        "key": "type_2_diabetes",
        "version": 1,
        "title": "Type 2 diabetes",
        "review_status": "draft",
        "items": [
            _item(
                "whole_grains",
                "Choose whole grains, dal and vegetables. Take smaller helpings of white rice and avoid maida.",
                RSSDI,
            ),
            _item(
                "no_sweets",
                "Avoid sweets, soft drinks and fruit juice, except to treat low blood sugar.",
                RSSDI,
                WHO_DIET,
            ),
            WALK_MOST_DAYS,
            STOP_IF_UNWELL,
            _item(
                "check_feet",
                "Look at both feet every day, including the soles. Show your doctor any cut, blister, sore or colour "
                "change soon, without waiting for your next visit.",
                CDC_FEET,
            ),
            _item(
                "wash_feet",
                "Wash your feet daily in lukewarm water and dry well between the toes. Use moisturiser on dry skin, "
                "but not between the toes.",
                RSSDI,
                CDC_FEET,
            ),
            _item(
                "never_barefoot",
                "Never walk barefoot, not even at home or at places of worship. Check inside your shoes before "
                "wearing them.",
                RSSDI,
                CDC_FEET,
            ),
            _item(
                "no_heat_on_feet",
                "Do not use hot water bags or heating pads on your feet. You may not feel a burn.",
                f"{NHS_HEAT}: no heat where hot and cold cannot be told apart",
                NHS_HEAT_COLD,
            ),
            _item(
                "treat_low_sugar",
                "If your blood sugar is below 70 mg/dL, or you feel shaky or sweaty and cannot test, take 3 to 4 glucose "
                "tablets if you are fully awake. Check again after 15 minutes, repeat if still low, then eat a snack "
                "or meal.",
                f"{CDC_LOW_SUGAR} (what to do without a meter is ours)",
                RSSDI,
            ),
            _item(
                "low_sugar_table_sugar",
                "If you have no glucose tablets, take 1 tablespoon of sugar or half a cup of fruit juice. This does not "
                "work well enough if you take acarbose or voglibose: keep glucose with you.",
                CDC_LOW_SUGAR,
                f"{ACARBOSE_LABEL} (voglibose belongs to the same class)",
            ),
            _item(
                "low_sugar_emergency",
                "Family: if the person is not fully awake or cannot swallow, give nothing by mouth and go to hospital "
                "at once.",
                f"{CDC_LOW_SUGAR}: sugar by mouth only when awake and able to swallow (wording for families is ours)",
            ),
            _item("carry_sugar", "Always carry glucose tablets or glucose powder with you.", CDC_LOW_SUGAR),
            _item(
                "ask_before_fasting",
                "Talk to your doctor before any religious fast. End the fast at once if your sugar goes low.",
                RSSDI,
            ),
            TAKE_MEDICINES,
            NO_TOBACCO,
        ],
    },
    {
        "key": "hypertension",
        "version": 1,
        "title": "High blood pressure",
        "review_status": "draft",
        "items": [
            LESS_SALT,
            _item(
                "salt_substitute",
                "Do not use low-sodium (potassium) salt unless your doctor says it is safe for you, above all if you "
                "have kidney disease.",
                f"{WHO_DIET}: lower-sodium salt suits people not at risk of high potassium (this wording is stricter)",
            ),
            MORE_PLANTS,
            WALK_MOST_DAYS,
            STOP_IF_UNWELL,
            _item("weight_and_bp", "If you are overweight, losing weight helps to bring blood pressure down.", WHO_BP),
            _item(
                "limit_alcohol",
                "It is best to avoid alcohol. If you drink, tell your doctor how much.",
                f"{WHO_BP}: do not drink too much alcohol (this wording is stricter)",
            ),
            NO_TOBACCO,
            TAKE_MEDICINES,
            _item(
                "measure_at_home",
                "If you measure at home: sit with your back supported and feet flat for 5 minutes, keep the arm at "
                "chest height, do not talk, and write down two readings taken 1 to 2 minutes apart.",
                CDC_MEASURE_BP,
            ),
            _item(
                "bp_emergency",
                "Go to hospital at once for a severe headache, chest pain, trouble breathing, confusion or a change "
                "in vision, above all if your reading is 180/120 or higher.",
                WHO_BP,
            ),
        ],
    },
    {
        "key": "chronic_general",
        "version": 1,
        "title": "Long-term illness: general advice",
        "review_status": "draft",
        "items": [
            TAKE_MEDICINES,
            _item("keep_visits", "Come for your check-ups on the dates given.", WHO_BP),
            MORE_PLANTS,
            LESS_SALT,
            _item("less_sugar", "Cut down on sugar, sweets, soft drinks and fruit juice.", WHO_DIET),
            _item(
                "active_as_able",
                "Stay as active as your health allows. Some activity is better than none; start small and build up "
                "slowly.",
                WHO_ACTIVITY,
            ),
            _item("sit_less", "Avoid sitting for long periods. Even light activity helps.", WHO_ACTIVITY),
            STOP_IF_UNWELL,
            NO_TOBACCO,
        ],
    },
    {
        "key": "home_measures",
        "version": 1,
        "title": "Simple home measures: hot and cold fomentation, walking",
        "review_status": "draft",
        "items": [
            _item(
                "hot_use",
                "For a stiff joint or tight muscle, use a warm pack or hot water bag wrapped in a towel for 10 to 15 "
                "minutes. It should feel warm, not hot.",
                NHS_HEAT,
                NHS_HEAT_COLD,
            ),
            _item(
                "hot_water_bag",
                "Fill the hot water bag with hot tap water, never boiling water, and do not lie or rest your weight "
                "on it.",
                NHS_HEAT,
            ),
            _item(
                "hot_avoid",
                "Do not use heat on numb skin, on a wound or infected skin, or on a new injury.",
                NHS_HEAT,
                NHS_SPRAIN,
            ),
            _item(
                "cold_use",
                "For a new sprain or swelling, hold ice wrapped in a cloth on it for up to 20 minutes, every 2 to 3 "
                "hours, for the first 2 to 3 days. Check the skin every few minutes.",
                f"{NHS_SPRAIN} ({NHS_HEAT_COLD} gives 10 minutes at most)",
            ),
            _item(
                "cold_avoid",
                "Never put ice straight on the skin. Do not use cold on numb skin or where the blood flow is poor.",
                NHS_HEAT_COLD,
            ),
            _item(
                "fomentation_stop",
                "Stop hot or cold packs if the pain gets worse. See a doctor if the skin blisters or stays red.",
                NHS_HEAT,
                NHS_HEAT_COLD,
            ),
            _item(
                "injury_emergency",
                "Go to hospital at once if an injured part is out of shape, numb, cold or blue, or if you heard a "
                "crack.",
                NHS_SPRAIN,
            ),
            _item(
                "walk_start",
                "Start with a short, easy walk on level ground and add a few minutes at a time as you get used to it.",
                f"{WHO_ACTIVITY}: start small and increase gradually (level ground is ours)",
            ),
            STOP_IF_UNWELL,
        ],
    },
]
