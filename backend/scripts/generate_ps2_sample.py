"""Generator script to deterministically build backend/data/sample_ps2_drg_mrf.csv."""

from __future__ import annotations

import csv
import random
from pathlib import Path

DATA_DIR = Path(__file__).resolve().parent.parent / "data"
HOSP_CSV = DATA_DIR / "cms_hospital_metadata.csv"
DRG_CSV = DATA_DIR / "cms_ipps_reference.csv"
OUT_CSV = DATA_DIR / "sample_ps2_drg_mrf.csv"

BASE_RATE = 6624.0
LABOR_SHARE = 0.683
NON_LABOR_SHARE = 0.317

PAYERS = [
    ("BlueCross Demo", 1.55),
    ("Aetna Demo", 1.48),
    ("UnitedHealth Demo", 1.62),
]


def medicare_expected(weight: float, wage_index: float) -> float:
    return weight * (LABOR_SHARE * BASE_RATE * wage_index + NON_LABOR_SHARE * BASE_RATE)


def main() -> None:
    rng = random.Random(2026)

    with HOSP_CSV.open("r", encoding="utf-8") as f:
        hospitals = list(csv.DictReader(f))
    with DRG_CSV.open("r", encoding="utf-8") as f:
        drgs = list(csv.DictReader(f))

    fieldnames = [
        "hospital_name",
        "procedure_code",
        "code_type",
        "procedure_name",
        "payer_name",
        "negotiated_rate",
        "methodology",
        "gross_charge",
        "discounted_cash_price",
        "median_allowed_amount",
        "allowed_p10",
        "allowed_p90",
        "claim_count",
        "billing_class",
        "service_setting",
        "currency",
        "service_date",
        "schema_version",
    ]

    rows = []
    for h in hospitals:
        h_name = h["hospital_name"]
        wage_idx = float(h["wage_index"])
        ccr = float(h["cost_to_charge_ratio"])
        is_teaching = "teaching" in h["teaching_status"].lower() and "non" not in h["teaching_status"].lower()
        hosp_mult = 1.08 if is_teaching else 0.96

        for drg in drgs:
            code = drg["ms_drg"]
            desc = drg["description"]
            weight = float(drg["drg_weight"])
            gmlos = float(drg["gmlos"])
            med_exp = medicare_expected(weight, wage_idx)

            for payer_name, payer_mult in PAYERS:
                noise = rng.uniform(0.92, 1.09)
                case_rate = round(med_exp * payer_mult * hosp_mult * noise, 2)
                gross = round(case_rate / max(ccr * 1.45, 0.20), 2)
                cash = round(case_rate * rng.uniform(0.78, 0.94), 2)
                claims = rng.randint(18, 220)
                med_allowed = round(case_rate * rng.uniform(0.95, 1.04), 2)
                p10 = round(med_allowed * rng.uniform(0.84, 0.92), 2)
                p90 = round(med_allowed * rng.uniform(1.08, 1.20), 2)

                # Assign diverse realistic payment methodologies
                methodology = "case_rate"
                raw_rate = case_rate
                if h["anon_id"] in {"Hospital 03", "Hospital 11"} and code in {"871", "872", "291"}:
                    methodology = "per_diem"
                    raw_rate = round(case_rate / gmlos, 2)
                elif h["anon_id"] in {"Hospital 06", "Hospital 13"} and code in {"470", "065"}:
                    methodology = "percent_of_charges"
                    raw_rate = round((case_rate / gross) * 100.0, 2)

                rows.append(
                    {
                        "hospital_name": h_name,
                        "procedure_code": code,
                        "code_type": "MS-DRG",
                        "procedure_name": desc,
                        "payer_name": payer_name,
                        "negotiated_rate": raw_rate,
                        "methodology": methodology,
                        "gross_charge": gross,
                        "discounted_cash_price": cash,
                        "median_allowed_amount": med_allowed,
                        "allowed_p10": p10,
                        "allowed_p90": p90,
                        "claim_count": claims,
                        "billing_class": "inpatient",
                        "service_setting": "inpatient",
                        "currency": "USD",
                        "service_date": "2026-01-15",
                        "schema_version": "cms_v3_2026",
                    }
                )

    def find_row(anon_hospital_name: str, code: str, payer: str):
        for r in rows:
            if r["hospital_name"] == anon_hospital_name and r["procedure_code"] == code and r["payer_name"] == payer:
                return r
        return None

    # --- Inject deliberate PS2 payment integrity anomalies ---
    # 1. Extreme high rate outlier on MS-DRG 871 (Sepsis w/ MCC)
    r = find_row("Redwood Valley Regional [DEMO]", "871", "BlueCross Demo")
    if r:
        r["methodology"] = "case_rate"
        r["negotiated_rate"] = 69500.00
        r["median_allowed_amount"] = 68100.00
        r["allowed_p90"] = 74200.00

    # 2. Extreme high rate outlier on MS-DRG 470 (Joint Replacement w/o MCC) + high charge inflation
    r = find_row("Bluebonnet Medical Center [DEMO]", "470", "UnitedHealth Demo")
    if r:
        r["methodology"] = "case_rate"
        r["negotiated_rate"] = 48900.00
        r["gross_charge"] = 342000.00  # ~7x negotiated rate!
        r["median_allowed_amount"] = 47200.00

    # 3. Severe low negotiated outlier on MS-DRG 291 (Heart Failure w/ MCC) -> triggers SEVERITY INVERSION (< 292 & 293!)
    r = find_row("Harbor City Medical [DEMO]", "291", "Aetna Demo")
    if r:
        r["negotiated_rate"] = 5800.00
        r["median_allowed_amount"] = 6100.00

    # 4. Severity inversion on MS-DRG 469 (Joint Replacement w/ MCC priced below 470 w/o MCC!)
    r469 = find_row("Pecan Creek Hospital [DEMO]", "469", "BlueCross Demo")
    r470 = find_row("Pecan Creek Hospital [DEMO]", "470", "BlueCross Demo")
    if r469 and r470:
        r469["negotiated_rate"] = round(float(r470["negotiated_rate"]) * 0.72, 2)
        r469["median_allowed_amount"] = round(r469["negotiated_rate"] * 0.98, 2)

    # 5. Severity inversion on MS-DRG 064 (Stroke w/ MCC priced below 065 w/ CC)
    r064 = find_row("Gulf Plains Memorial [DEMO]", "064", "UnitedHealth Demo")
    r065 = find_row("Gulf Plains Memorial [DEMO]", "065", "UnitedHealth Demo")
    if r064 and r065:
        r064["negotiated_rate"] = round(float(r065["negotiated_rate"]) * 0.78, 2)

    # 6. Extreme high charge-to-allowed inflation (chargemaster distortion)
    r = find_row("Mesa Verde Health Center [DEMO]", "872", "Aetna Demo")
    if r:
        r["gross_charge"] = round(float(r["negotiated_rate"]) * 9.8, 2)

    # 7. Ghost / sentinel placeholder rates (data quality traps)
    r = find_row("Central Coast Community [DEMO]", "293", "Aetna Demo")
    if r:
        r["negotiated_rate"] = 9999999.00
    r = find_row("Trinity River General [DEMO]", "066", "BlueCross Demo")
    if r:
        r["negotiated_rate"] = 0.01

    # 8. APR-DRG mix-up row inside an MS-DRG file
    rows.append(
        {
            "hospital_name": "Oakwood Teaching Hospital [DEMO]",
            "procedure_code": "720",
            "code_type": "APR-DRG",
            "procedure_name": "Septicemia and Disseminated Infections (APR-DRG mix-up)",
            "payer_name": "BlueCross Demo",
            "negotiated_rate": 24800.00,
            "methodology": "case_rate",
            "gross_charge": 98500.00,
            "discounted_cash_price": 19200.00,
            "median_allowed_amount": 24100.00,
            "allowed_p10": 20500.00,
            "allowed_p90": 28900.00,
            "claim_count": 14,
            "billing_class": "inpatient",
            "service_setting": "inpatient",
            "currency": "USD",
            "service_date": "2026-01-15",
            "schema_version": "cms_v3_2026",
        }
    )

    # 9. Exact duplicates + missing/zero rows for data quality transparency
    rows.append(dict(rows[0]))
    rows.append(dict(rows[1]))
    rows.append(
        {
            "hospital_name": "Sierra Ridge Medical Center [DEMO]",
            "procedure_code": "470",
            "code_type": "MS-DRG",
            "procedure_name": "Major Hip and Knee Joint Replacement or Reattachment w/o MCC",
            "payer_name": "Aetna Demo",
            "negotiated_rate": "",
            "methodology": "case_rate",
            "gross_charge": 82000.00,
            "discounted_cash_price": "",
            "median_allowed_amount": "",
            "allowed_p10": "",
            "allowed_p90": "",
            "claim_count": "",
            "billing_class": "inpatient",
            "service_setting": "inpatient",
            "currency": "USD",
            "service_date": "2026-01-15",
            "schema_version": "cms_v3_2026",
        }
    )
    rows.append(
        {
            "hospital_name": "Brazos Regional Medical [DEMO]",
            "procedure_code": "871",
            "code_type": "MS-DRG",
            "procedure_name": "Septicemia or Severe Sepsis w/o MV >96 Hours w MCC",
            "payer_name": "UnitedHealth Demo",
            "negotiated_rate": 0,
            "methodology": "case_rate",
            "gross_charge": 115000.00,
            "discounted_cash_price": "",
            "median_allowed_amount": "",
            "allowed_p10": "",
            "allowed_p90": "",
            "claim_count": "",
            "billing_class": "inpatient",
            "service_setting": "inpatient",
            "currency": "USD",
            "service_date": "2026-01-15",
            "schema_version": "cms_v3_2026",
        }
    )

    with OUT_CSV.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)

    print(f"Generated {len(rows)} rows -> {OUT_CSV}")


if __name__ == "__main__":
    main()
