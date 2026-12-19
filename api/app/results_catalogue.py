"""Pick lists for blood and radiology results.

The web and phone apps load these lists from ``GET /results/catalogue``, so
every dropdown shows the same options and the flags (high, low, critical)
are worked out in one place.

Reference ranges are typical adult ranges used by South African private labs
(Lancet, PathCare, Ampath) and the NHLS. Each lab prints its own range on the
report, so the range is only a default: staff can change it per result, and
the flag follows whatever range is saved.
"""

from dataclasses import asdict, dataclass


@dataclass(frozen=True)
class Analyte:
    code: str
    name: str
    unit: str
    low: float | None = None
    high: float | None = None
    # Sex-specific ranges, used when the patient's sex is recorded.
    low_f: float | None = None
    high_f: float | None = None
    low_m: float | None = None
    high_m: float | None = None
    # Values beyond these need a phone call today.
    critical_low: float | None = None
    critical_high: float | None = None
    note: str = ""


def _a(code, name, unit, low=None, high=None, **kw) -> Analyte:
    return Analyte(code, name, unit, low, high, **kw)


LAB_PANELS: dict[str, list[Analyte]] = {
    "FBC (full blood count)": [
        _a("hb", "Haemoglobin", "g/dL", low_f=12.0, high_f=15.0, low_m=13.0, high_m=17.0,
           critical_low=7.0, critical_high=20.0),
        _a("wcc", "White cell count", "×10⁹/L", 4.0, 10.0, critical_low=1.0, critical_high=30.0),
        _a("plt", "Platelets", "×10⁹/L", 150, 400, critical_low=50, critical_high=1000),
        _a("mcv", "MCV", "fL", 80, 100),
        _a("neut", "Neutrophils", "×10⁹/L", 2.0, 7.0, critical_low=0.5),
    ],
    "U&E (kidney function)": [
        _a("na", "Sodium", "mmol/L", 136, 145, critical_low=120, critical_high=160),
        _a("k", "Potassium", "mmol/L", 3.5, 5.1, critical_low=2.8, critical_high=6.2),
        _a("urea", "Urea", "mmol/L", 2.1, 7.1),
        _a("creat", "Creatinine", "µmol/L", low_f=49, high_f=90, low_m=64, high_m=104,
           critical_high=500),
        _a("egfr", "eGFR", "mL/min/1.73m²", 60, None, critical_low=15),
    ],
    "LFT (liver function)": [
        _a("alt", "ALT", "U/L", None, 40),
        _a("ast", "AST", "U/L", None, 40),
        _a("alp", "ALP", "U/L", 53, 128),
        _a("ggt", "GGT", "U/L", None, 40),
        _a("bili", "Total bilirubin", "µmol/L", 5, 21),
        _a("alb", "Albumin", "g/L", 35, 52),
    ],
    "Lipogram (cholesterol)": [
        _a("tchol", "Total cholesterol", "mmol/L", None, 5.0),
        _a("ldl", "LDL cholesterol", "mmol/L", None, 3.0, note="Target depends on cardiovascular risk"),
        _a("hdl", "HDL cholesterol", "mmol/L", low_f=1.2, low_m=1.0),
        _a("tg", "Triglycerides", "mmol/L", None, 1.7),
    ],
    "Diabetes": [
        _a("hba1c", "HbA1c", "%", None, 5.7, note="6.5% or more suggests diabetes"),
        _a("fgluc", "Fasting glucose", "mmol/L", 3.9, 5.5, critical_low=2.5, critical_high=25),
    ],
    "Thyroid": [
        _a("tsh", "TSH", "mIU/L", 0.27, 4.2),
        _a("ft4", "Free T4", "pmol/L", 12, 22),
    ],
    "Inflammation": [
        _a("crp", "CRP", "mg/L", None, 5),
        _a("esr", "ESR", "mm/h", None, 20),
    ],
    "Iron studies": [
        _a("ferritin", "Ferritin", "µg/L", low_f=13, high_f=150, low_m=30, high_m=400),
        _a("iron", "Serum iron", "µmol/L", 9, 30),
    ],
    "Prostate": [
        _a("psa", "PSA", "ng/mL", None, 4.0),
    ],
    "HIV monitoring": [
        _a("cd4", "CD4 count", "cells/µL", 500, None, critical_low=200),
        _a("vl", "HIV viral load", "copies/mL", None, 50, note="Under 50 means suppressed"),
    ],
    "Other": [],
}

LABS = ["Lancet", "PathCare", "Ampath", "NHLS", "Other"]
RESULT_STATUSES = ["received", "reviewed"]

MODALITIES = ["X-ray", "CT", "MRI", "Ultrasound", "Mammogram", "DEXA (bone density)",
              "Fluoroscopy", "Nuclear medicine", "ECG", "Echocardiogram", "Other"]
BODY_REGIONS = ["Chest", "Abdomen", "Pelvis", "Head / brain", "Neck / thyroid", "Cervical spine",
                "Thoracic spine", "Lumbar spine", "Shoulder", "Elbow", "Wrist / hand", "Hip",
                "Knee", "Ankle / foot", "Breast", "Obstetric", "Kidneys / bladder (KUB)",
                "Heart", "Other"]
LATERALITY = ["Not applicable", "Left", "Right", "Both sides"]
# How the doctor rates a radiology report. Lab results are rated from the values.
FINDINGS = {"normal": "Normal", "abnormal": "Abnormal, not urgent", "urgent": "Abnormal, urgent"}

# What the patient sees once the doctor releases a result.
PATIENT_FLAGS = {
    "normal": "Normal",
    "no_action": "Slightly outside the normal range, no action needed",
    "see_doctor": "The doctor would like to see you",
}

_ANALYTES = {a.code: a for panel in LAB_PANELS.values() for a in panel}


def analyte(code: str) -> Analyte | None:
    return _ANALYTES.get(code)


def default_range(a: Analyte, sex: str | None) -> tuple[float | None, float | None]:
    if sex == "female" and (a.low_f is not None or a.high_f is not None):
        return a.low_f, a.high_f
    if sex == "male" and (a.low_m is not None or a.high_m is not None):
        return a.low_m, a.high_m
    if a.low is not None or a.high is not None:
        return a.low, a.high
    # Sex unknown: use the widest of the two ranges so nothing normal is flagged.
    lows = [x for x in (a.low_f, a.low_m) if x is not None]
    highs = [x for x in (a.high_f, a.high_m) if x is not None]
    return (min(lows) if lows else None), (max(highs) if highs else None)


def flag(value: float, low: float | None, high: float | None, code: str | None = None) -> str:
    """'' (normal), 'L', 'H', 'LL' or 'HH' (critical)."""
    a = analyte(code) if code else None
    if a and a.critical_low is not None and value < a.critical_low:
        return "LL"
    if a and a.critical_high is not None and value > a.critical_high:
        return "HH"
    if low is not None and value < low:
        return "L"
    if high is not None and value > high:
        return "H"
    return ""


def catalogue() -> dict:
    return {
        "lab_panels": [
            {"name": name, "analytes": [asdict(a) for a in items]} for name, items in LAB_PANELS.items()
        ],
        "labs": LABS,
        "modalities": MODALITIES,
        "body_regions": BODY_REGIONS,
        "laterality": LATERALITY,
        "findings": [{"value": k, "label": v} for k, v in FINDINGS.items()],
        "patient_flags": [{"value": k, "label": v} for k, v in PATIENT_FLAGS.items()],
    }
