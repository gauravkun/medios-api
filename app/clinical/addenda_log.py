"""Change log of one addendum: what was added, changed or removed between starting and finalising it (ADR-027).

Two sources. Append-only rows carry `addendum_id` / `retracted_addendum_id`. Records edited in place are compared
with the snapshot taken at the start; what they became is the next addendum's snapshot, or the current state.
"""

from __future__ import annotations

from typing import Any, Dict, Iterable, List, Optional

from app.data import cardio_data

from . import neuro, pulse_bp
from . import schema as S
from .access import AccessDenied, ClinicalRepo
from .addenda import public, take_snapshot
from .encounter_facts import VITAL_LABELS, format_value

STATE_LABELS = {
    "positive": "Yes / present",
    "negative": "No / absent",
    "unknown": "Unknown",
    "not_assessed": "Not assessed",
    "not_applicable": "Not applicable",
    "unable_to_obtain": "Unable to obtain",
}
ECG_LABELS = {
    "review_status": "ECG review status",
    "clinician_interpretation": "ECG interpretation",
    "clinician_structured": "ECG structured values",
    "comparison": "ECG comparison",
}
ENCOUNTER_LABELS = {
    "setting": "Setting",
    "encounter_at": "Encounter date",
    "context": "Context",
    "history_status": "History collection",
}
PATIENT_LABEL = "Patient"


# ---------------- text of one value ----------------
def text_of(v: Any) -> Optional[str]:
    """Readable text for a stored value; None when there is nothing to show."""
    if v is None or v == "" or v == [] or v == {}:
        return None
    if isinstance(v, bool):
        return "Yes" if v else "No"
    if isinstance(v, dict):
        if {"amount", "unit"} <= set(v):
            return format_value(v)
        if {"value", "unit"} <= set(v):
            return f"{v['value']} {v['unit']}"
        parts = [f"{k.replace('_', ' ')}: {text_of(x)}" for k, x in v.items() if text_of(x) is not None]
        return "; ".join(parts) or None
    if isinstance(v, list):
        return ", ".join(t for t in (text_of(x) for x in v) if t) or None
    return str(v)


def response_text(row: Optional[dict]) -> Optional[str]:
    if not row:
        return None
    parts = [STATE_LABELS.get(row["state"], row["state"]), text_of(row.get("value")), row.get("notes")]
    return " · ".join(p for p in parts if p)


def vital_text(v: dict) -> str:
    second = f"/{v['value_2']:g}" if v.get("value_2") is not None else ""
    return f"{v['value']:g}{second} {v['unit']}"


def medicine_text(m: Optional[dict]) -> Optional[str]:
    if not m or m.get("status") == "removed":
        return None
    parts = [
        " ".join(x for x in (m.get("generic_name"), m.get("strength")) if x),
        m.get("frequency"),
        m.get("duration"),
        ", ".join(m.get("time_of_day") or []) or None,
        m.get("instructions"),
    ]
    return " · ".join(p for p in parts if p)


def lab_report_text(r: dict) -> Optional[str]:
    lines = [
        " ".join(x for x in (f"{x['name']}:", x.get("value") or "not readable", x.get("unit"), x.get("flag")) if x)
        for x in r.get("results") or []
    ]
    return "\n".join([*lines, *([r["notes"]] if r.get("notes") else [])]) or None


def neuro_text(rec: Optional[dict]) -> Optional[str]:
    if not rec or neuro.is_blank(rec):
        return None
    lines = [(rec.get("case_text") or "").strip() or "No findings recorded"]
    lines += [f"Engine: {x}" for x in neuro.support_lines(rec.get("results"))]
    if rec.get("exam_done"):
        lines.append("Examination steps done: " + ", ".join(rec["exam_done"]))
    if rec.get("manual_logics"):
        chosen = [f"{neuro.pretty(k)} {'on' if v else 'off'}" for k, v in rec["manual_logics"].items()]
        lines.append("Diagnostic logics set by the doctor: " + ", ".join(chosen))
    return "\n".join(lines)


def pulse_text(rec: Optional[dict]) -> Optional[str]:
    """Every recorded value, then the note. The note alone is not enough: an edited one keeps its old wording when
    the values change, and the generated one leaves some fields out."""
    if not rec:
        return None
    data = rec.get("data") or {}
    lines = [
        f"{f['label']}: {text_of(data[k])} {f.get('unit') or ''}".rstrip()
        for k, f in pulse_bp.FIELDS.items()
        if text_of(data.get(k)) is not None
    ]
    note = rec.get("note_text") or (None if lines else rec.get("generated_note"))
    return "\n".join([*lines, *([f"Note: {note}"] if note else [])]) or None


def summary_text(s: Optional[dict]) -> Optional[str]:
    return (s.get("clinician_text") or s.get("hpi_ai_text") or s.get("hpi_deterministic")) if s else None


def action_for(before: Any, after: Any) -> str:
    return "added" if before is None else "removed" if after is None else "changed"


def _change(kind: str, label: str, before: Any, after: Any, at: Optional[str] = None, by: Optional[str] = None) -> dict:
    return {
        "at": at,
        "by": by,
        "kind": kind,
        "label": label,
        "action": action_for(before, after),
        "from": before,
        "to": after,
    }


# ---------------- in-place records ----------------
def _cardio_labels(cardio: dict) -> Dict[str, str]:
    schema = cardio_data.get_presentation_schema(cardio.get("presentation") or "") or {}
    return {f["id"]: f["label"] for sec in schema.get("sections", []) for f in sec.get("fields", [])}


def _diff_map(kind: str, before: dict, after: dict, labels: Dict[str, str], keys: Iterable[str]) -> List[dict]:
    out = []
    for k in keys:
        b, a = text_of(before.get(k)), text_of(after.get(k))
        if b != a:
            out.append(_change(kind, labels.get(k, k.replace("_", " ").capitalize()), b, a))
    return out


def _prescription_plan(p: Optional[dict]) -> dict:
    p = p or {}
    return {
        "no_medicines": True if p.get("no_medicines") else None,
        "general_instructions": "\n".join(i.get("text", "") for i in p.get("general_instructions") or []) or None,
    }


def diff_snapshots(before: dict, after: dict) -> List[dict]:
    """Pure: what changed in the records that are edited in place."""
    out: List[dict] = []
    b, a = before.get("encounter") or {}, after.get("encounter") or {}
    out += _diff_map("encounter", b, a, ENCOUNTER_LABELS, ENCOUNTER_LABELS)
    if "patient_id" in b and b["patient_id"] != a.get("patient_id"):
        out.append(_change("encounter", PATIENT_LABEL, b["patient_id"], a.get("patient_id")))
    out += _diff_map(
        "encounter",
        {"complaints": [c["label"] for c in b.get("complaints") or []]},
        {"complaints": [c["label"] for c in a.get("complaints") or []]},
        {"complaints": "Presenting complaints"},
        ("complaints",),
    )
    out += _diff_map(
        "prescription",
        _prescription_plan(b.get("prescription")),
        _prescription_plan(a.get("prescription")),
        {"no_medicines": "No medicines needed", "general_instructions": "General instructions"},
        ("no_medicines", "general_instructions"),
    )

    lb, la = before.get("legacy") or {}, after.get("legacy") or {}
    cb, ca = lb.get("cardio") or {}, la.get("cardio") or {}
    out += _diff_map("heart_workup", cb, ca, {"presentation": "Heart workup presentation"}, ("presentation",))
    ab, aa = cb.get("answers") or {}, ca.get("answers") or {}
    labels = {**_cardio_labels(cb), **_cardio_labels(ca)}
    out += _diff_map("heart_workup", ab, aa, labels, dict.fromkeys([*ab, *aa]))
    out += _diff_map("heart_workup", lb, la, {}, [k for k in dict.fromkeys([*lb, *la]) if k != "cardio"])

    eb, ea = before.get("ecg") or {}, after.get("ecg") or {}
    for sid, study in ea.items():
        if sid not in eb:
            out.append(_change("ecg", "ECG", None, study.get("clinician_interpretation") or "New ECG added"))
        else:
            out += _diff_map("ecg", eb[sid], study, ECG_LABELS, ECG_LABELS)

    known = before.get("files") or {}
    out += [_change("file", "File", None, name) for fid, name in (after.get("files") or {}).items() if fid not in known]

    db_, da = before.get("documents") or {}, after.get("documents") or {}
    for did, d in da.items():
        old = db_.get(did)
        if (old or {}).get("content") != d.get("content") or (old or {}).get("title") != d.get("title"):
            out.append(
                _change("document", d.get("title") or "Document", (old or {}).get("content"), d.get("content") or "")
            )
    out += [
        _change("document", d.get("title") or "Document", d.get("content") or "", None)
        for did, d in db_.items()
        if did not in da
    ]
    return out


# ---------------- append-only rows ----------------
async def _previous(repo: ClinicalRepo, coll: str, rows: List[dict]) -> Dict[str, dict]:
    ids = [r["supersedes"] for r in rows if r.get("supersedes")]
    return {r["id"]: r for r in await repo.find(coll, {"id": {"$in": ids}}, len(ids) or 1)} if ids else {}


async def _stamped(repo: ClinicalRepo, eid: str, aid: str) -> List[dict]:
    out: List[dict] = []
    mine = {"encounter_id": eid, "addendum_id": aid}
    oldest = [("created_at", 1)]

    rows = await repo.find(S.CHECKLIST_RESPONSES, mine, 20000, sort=oldest)
    prev = await _previous(repo, S.CHECKLIST_RESPONSES, rows)
    item_ids = list({r["item_id"] for r in rows})
    names = {i["id"]: i["text"] for i in await repo.find(S.CHECKLIST_ITEMS, {"id": {"$in": item_ids}}, 5000)}
    for r in rows:
        label = names.get(r["item_id"], "Question")
        before = response_text(prev.get(r.get("supersedes") or ""))
        out.append(_change("history", label, before, response_text(r), r["created_at"], r["created_by"]))

    for coll, kind, label, value in (
        (S.ENCOUNTER_VITALS, "vital", lambda r: VITAL_LABELS.get(r["name"], r["name"]), vital_text),
        (S.ENCOUNTER_FINDINGS, "examination", lambda r: neuro.pretty(r["key"]), lambda r: r["detail"]),
        (
            S.ENCOUNTER_HISTORY_ENTRIES,
            "background",
            lambda r: neuro.pretty(r["domain"]),
            lambda r: " · ".join(x for x in (r.get("text"), STATE_LABELS.get(r["state"])) if x),
        ),
        (S.LAB_REPORTS, "lab_report", lambda r: r.get("title") or "Lab report", lab_report_text),
    ):
        for r in await repo.find(coll, mine, 5000, sort=oldest):
            out.append(_change(kind, label(r), None, value(r), r["created_at"], r["created_by"]))
        for r in await repo.find(coll, {"encounter_id": eid, "retracted_addendum_id": aid}, 5000):
            out.append(_change(kind, label(r), value(r), None, r.get("retracted_at"), r.get("retracted_by")))

    obs = await repo.find(S.ENCOUNTER_OBSERVATIONS, mine, 5000, sort=oldest)
    for r in obs:
        if r.get("revision", 1) > 1:
            was = await repo.find(
                S.ENCOUNTER_OBSERVATIONS, {"encounter_id": eid, "kind": r["kind"], "revision": r["revision"] - 1}, 1
            )
        else:
            was = []
        old = was[0] if was else None
        if r["kind"] == neuro.KIND:
            label, before, after = "Neurology findings", neuro_text(old), neuro_text(r)
        else:
            label = "Pulse & blood pressure examination"
            before, after = pulse_text(old), pulse_text(r)
        if before == after and after:
            after += "\nSaved again. Only details that are not shown here changed."
        if before != after:
            out.append(
                _change(
                    "neurology" if r["kind"] == neuro.KIND else "examination",
                    label,
                    before,
                    after,
                    r["created_at"],
                    r["created_by"],
                )
            )

    for r in await repo.find(S.HISTORY_SUMMARIES, mine, 500, sort=oldest):
        was = await repo.find(S.HISTORY_SUMMARIES, {"encounter_id": eid, "version": r["version"] - 1}, 1)
        out.append(
            _change(
                "summary",
                f"History summary (version {r['version']})",
                summary_text(was[0] if was else None),
                summary_text(r),
                r["created_at"],
                r["created_by"],
            )
        )

    meds = await repo.find(S.ENCOUNTER_PRESCRIPTION_ITEMS, mine, 2000, sort=oldest)
    prev = await _previous(repo, S.ENCOUNTER_PRESCRIPTION_ITEMS, meds)
    for m in meds:
        before, after = medicine_text(prev.get(m.get("supersedes") or "")), medicine_text(m)
        out.append(_change("prescription", m["generic_name"], before, after, m["created_at"], m["created_by"]))
    return out


async def _name_patients(repo: ClinicalRepo, changes: List[dict]) -> List[dict]:
    """The snapshot holds the patient's id only; the log shows who that is."""
    rows = [c for c in changes if c["kind"] == "encounter" and c["label"] == PATIENT_LABEL]
    for c in rows:
        for side in ("from", "to"):
            if c[side]:
                p = await repo.db.patients.find_one({"id": c[side], "owner_id": repo.uid}, {"_id": 0}) or {}
                name = " ".join(x for x in (p.get("first_name"), p.get("last_name")) if x)
                c[side] = " · ".join(x for x in (name, p.get("mrn")) if x) or "Patient record not found"
    return changes


async def change_log(repo: ClinicalRepo, enc: dict, aid: str) -> dict:
    items = enc.get("addenda") or []
    at = next((i for i, a in enumerate(items) if a["id"] == aid), None)
    if at is None:
        raise AccessDenied("addendum not found")
    addendum = items[at]
    wanted = [aid] + ([items[at + 1]["id"]] if at + 1 < len(items) else [])
    snaps = {
        s["addendum_id"]: s["before"]
        for s in await repo.find(
            S.ENCOUNTER_ADDENDUM_SNAPSHOTS, {"encounter_id": enc["id"], "addendum_id": {"$in": wanted}}, 2
        )
    }
    changes = await _stamped(repo, enc["id"], aid)
    if aid in snaps:
        after = snaps[wanted[1]] if len(wanted) > 1 and wanted[1] in snaps else await take_snapshot(repo, enc)
        # In-place records have no time per change; they belong to the addendum as a whole.
        changes += [
            {**c, "at": addendum.get("finalised_at"), "by": repo.uid}
            for c in await _name_patients(repo, diff_snapshots(snaps[aid], after))
        ]
    ids = list({c["by"] for c in changes if c["by"]})
    people = {
        u["user_id"]: u.get("name")
        for u in await repo.db.users.find({"user_id": {"$in": ids}}, {"_id": 0, "user_id": 1, "name": 1}).to_list(
            len(ids) or 1
        )
    }
    changes.sort(key=lambda c: c["at"] or "9999")
    return {"addendum": public(addendum), "changes": [{**c, "by_name": people.get(c["by"])} for c in changes]}
