# MS-DRG Rate Normalization Formulas, Fallbacks & Limitations

This document specifies how `src/normalization/normalize_rates.py` converts heterogeneous commercial hospital MRF payment methodologies into a comparable **dollars-per-case (`normalized_dollars_per_case`)** unit in `fact_drg_rates_normalized`.

## 1. Conversion Formulas by Payment Method

| Payment Method (`rate_type`) | `conversion_method` | Primary Formula (`normalized_dollars_per_case`) | Sensitivity Bounds | Assumption Flag |
|---|---|---|---|---|
| Case Rate / Fixed DRG (`negotiated_dollar`) | `CASE_RATE` | `standard_charge_dollar` (`multiplier = 1.0`) | `low = high = normalized_dollars_per_case` | `None` |
| Per Diem (`per_diem`) | `PER_DIEM_X_GMLOS` | `standard_charge_dollar * gmlos` (joined from `dim_drg_reference.gmlos`; fallback `4.0` days if absent) | `low = standard_charge_dollar * min(2.0, gmlos)`<br>`high = standard_charge_dollar * amlos` (or `1.25 * gmlos` if AMLOS absent) | `CMS_IPPS_GMLOS` or `ASSUMED_DEFAULT_GMLOS` |
| Percent of Charges (`negotiated_pct`) | `PCT_OF_CHARGES` | `(standard_charge_percentage / 100.0) * gross_charge` | `low = 0.85 * normalized`<br>`high = 1.15 * normalized` | `MRF_GROSS_CHARGE` or `FALLBACK_CMS_GROSS` |
| Algorithm / Other (`algorithm`, `other`) with `estimated_allowed_amount` | `ESTIMATED_ALLOWED` | `estimated_allowed_amount` (`multiplier = 1.0`) | `low = 0.85 * normalized`<br>`high = 1.15 * normalized` | `ESTIMATED_ALLOWED` |

## 2. Gross Charge Resolution & Unconvertible Quarantine Rules

1. **MRF Gross Charge Priority (`PCT_OF_CHARGES`):**
   - Uses the row's own `gross_charge` if positive, otherwise joins the hospital's own `gross` MRF row for the same `(hospital_id, ms_drg)` in `clean_mrf_drg`.
2. **CMS Covered Charges Fallback (`FALLBACK_CMS_GROSS`):**
   - If the hospital's MRF omits a gross charge for that MS-DRG, falls back to `dim_medicare_provider_drg.avg_covered_charges` for `(provider_ccn, ms_drg)` and tags `assumption_flag = 'FALLBACK_CMS_GROSS'`.
3. **Quarantine on Unconvertible Rows:**
   - `% of charges` rows with no MRF or CMS gross charge are quarantined in `mrf_quarantine` with `quarantine_reason = 'UNCONVERTIBLE_PCT_NO_GROSS'`.
   - `algorithm` / `other` rows lacking a positive `estimated_allowed_amount` are quarantined with `quarantine_reason = 'UNCONVERTIBLE_METHOD'`.

## 3. Side-by-Side Comparison Fields

Every row in `fact_drg_rates_normalized` preserves:
- `gross_charge` and `discounted_cash_price` (`cash_price`) from the MRF (or resolved hospital+DRG reference)
- `estimated_cost = gross_charge * hospital_ccr` using the hospital's Cost-to-Charge Ratio (`dim_hospitals.ccr` from HCRIS)
- `charge_to_allowed_ratio = gross_charge / normalized_dollars_per_case`
- **2026 Actual Allowed Fields:** `median_allowed_amount`, `allowed_p10`, `allowed_p90`, and `claim_count`

## 4. Analytical Limitations

- **GMLOS vs. Patient-Specific LOS:** Per-diem conversions multiply daily contracted rates by Medicare IPPS geometric mean length of stay (`GMLOS`). Commercial patient stays may be shorter (`sensitivity_low_rate`) or longer (`sensitivity_high_rate`, anchored to `AMLOS`).
- **Chargemaster Volatility:** `% of charges` contracts yield high dollar estimates when a hospital maintains inflated chargemaster prices; `FALLBACK_CMS_GROSS` relies on historical Medicare average covered charges rather than current commercial chargemaster prices.
- **HCRIS CCR Lag & Hospital-Wide Aggregation:** `estimated_cost` applies a hospital-wide Medicare cost-to-charge ratio (`ccr`) from HCRIS cost reports, which lags current pricing cycles and blends routine and ancillary cost centers.
- **Estimated Allowed Amounts:** `ESTIMATED_ALLOWED` rows reflect hospital-computed payer estimates when contracted formulas (`algorithm`) cannot be parsed directly into a closed-form dollar amount.
