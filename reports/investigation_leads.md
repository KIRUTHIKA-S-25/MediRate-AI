# MediRate AI — Anonymized MS-DRG Investigation Leads

> **Investigation lead only — rate variation does not establish overpayment.**
> All hospital identifiers below are masked using anonymized peer IDs (`HOSP_001`, ...). Zero real hospital names or CCNs are included.

## 1. Executive Summary

- **Hospitals in CMS Reference Cohort:** 20 (6 with end-to-end ingested MRFs; 14 manifest slots pending/deferred — see `docs/SELECTION_RATIONALE.md`)
- **Total Raw DRG Rows Ingested:** 98,956
- **Stage 1 Quality Gate (`clean_mrf_drg`):** 98,928 passed (28 rejected for ghost/APR-DRG/missing-field rules)
- **Stage 2 `$/Case` Normalization (`fact_drg_rates_normalized`):** 73,827 normalized (25,101 unconvertible quarantined)
- **Total Quarantined (`mrf_quarantine`, Stage 1 + Stage 2):** 25,129 (`73,827 normalized + 25,129 quarantined = 98,956 raw`; zero silent drops)
- **2026 Actual Allowed Rows Populated:** 0 (parsed public files omit or report `count=0` allowed quantiles; supported in schema, `/sandbox`, and `/inspector`)
- **Anomalies Flagged:** 487 (15 High severity)
- **Median Commercial % of Medicare:** 130.6%

## 2. Top MS-DRG Landscape

| MS-DRG | Description | Median Commercial Rate | Median % of Medicare | Flags | Exposure vs. Peer Median |
|---|---|---:|---:|---:|---:|
| `001` | HEART TRANSPLANT OR IMPLANT OF HEART ASSIST SYSTEM WITH MCC | $362,897 | 113.3% | 0 | $0 |
| `470` | MAJOR HIP AND KNEE JOINT REPLACEMENT OR REATTACHMENT OF LOWER EXTREMITY WITHOUT MCC | $29,910 | 189.8% | 13 | $196,249 |
| `871` | SEPTICEMIA OR SEVERE SEPSIS WITHOUT MV >96 HOURS WITH MCC | $28,535 | 162.3% | 11 | $300,276 |
| `018` | CHIMERIC ANTIGEN RECEPTOR (CAR) T-CELL AND OTHER IMMUNOTHERAPIES | $530,623 | 129.7% | 0 | $0 |
| `003` | ECMO OR TRACHEOSTOMY WITH MV >96 HOURS OR PRINCIPAL DIAGNOSIS EXCEPT FACE, MOUTH AND NECK WITH MAJOR O.R. PROCEDURES | $260,812 | 126.8% | 0 | $0 |
| `927` | EXTENSIVE BURNS OR FULL THICKNESS BURNS WITH MV >96 HOURS WITH SKIN GRAFT | $245,084 | 106.2% | 0 | $0 |
| `007` | LUNG TRANSPLANT | $174,500 | 116.4% | 0 | $0 |
| `014` | ALLOGENEIC BONE MARROW TRANSPLANT | $192,131 | 115.4% | 0 | $0 |
| `002` | HEART TRANSPLANT OR IMPLANT OF HEART ASSIST SYSTEM WITHOUT MCC | $157,853 | 121.1% | 0 | $0 |
| `005` | LIVER TRANSPLANT WITH MCC OR INTESTINAL TRANSPLANT | $164,935 | 118.6% | 0 | $0 |
| `999` | MS-DRG 999 | $181,900 | N/A | 0 | $0 |
| `004` | TRACHEOSTOMY WITH MV >96 HOURS OR PRINCIPAL DIAGNOSIS EXCEPT FACE, MOUTH AND NECK WITHOUT MAJOR O.R. PROCEDURES | $163,848 | 118.7% | 0 | $0 |
| `853` | INFECTIOUS AND PARASITIC DISEASES WITH O.R. PROCEDURES WITH MCC | $72,306 | 142.7% | 16 | $1,759,938 |
| `215` | OTHER HEART ASSIST SYSTEM IMPLANT | $114,519 | 109.3% | 0 | $0 |
| `291` | HEART FAILURE AND SHOCK WITH MCC | $19,481 | 153.8% | 20 | $630,602 |

## 3. Top Anonymized Investigation Leads

### 1. `HOSP_011` — MS-DRG `192` (Anthem Indemnity)
- **Anomaly Type:** `PEER_RATE_OUTLIER_HIGH` | **Tier:** `High` (`100.0`) | **ML Score:** `100.0/100` | **Boosted:** `True`
- **Normalized Rate:** $84,914 (`PCT_OF_CHARGES`) | **Wage-Adj Peer Median:** $8,264 | **% Medicare:** 2111%
- **Auditor Explanation:** HOSP_011 reports a normalized Anthem Indemnity rate of $84,914 for MS-DRG 192 via PCT_OF_CHARGES (21.11x Medicare, 2111% of Medicare), compared with a wage-adjusted peer median of $8,264. Its wage-adjusted rate of $65,075 sits at a robust z-score of +16.60 above comparable peers. Multivariate IsolationForest confirmed this pattern (ML score 100.0/100).
- **Root-Cause Hypothesis:** Percent-of-charge contract + inflated chargemaster
- **Disclaimer:** *Investigation lead only — rate variation does not establish overpayment.*

### 2. `HOSP_011` — MS-DRG `177` (Anthem Indemnity)
- **Anomaly Type:** `PEER_RATE_OUTLIER_HIGH` | **Tier:** `High` (`91.9`) | **ML Score:** `97.8/100` | **Boosted:** `True`
- **Normalized Rate:** $183,238 (`PCT_OF_CHARGES`) | **Wage-Adj Peer Median:** $21,970 | **% Medicare:** 993%
- **Auditor Explanation:** HOSP_011 reports a normalized Anthem Indemnity rate of $183,238 for MS-DRG 177 via PCT_OF_CHARGES (9.93x Medicare, 993% of Medicare), compared with a wage-adjusted peer median of $21,970. Its wage-adjusted rate of $140,426 sits at a robust z-score of +9.88 above comparable peers. Multivariate IsolationForest confirmed this pattern (ML score 97.8/100).
- **Root-Cause Hypothesis:** Percent-of-charge contract + inflated chargemaster
- **Disclaimer:** *Investigation lead only — rate variation does not establish overpayment.*

### 3. `HOSP_011` — MS-DRG `191` (Anthem Indemnity)
- **Anomaly Type:** `PEER_RATE_OUTLIER_HIGH` | **Tier:** `High` (`87.29`) | **ML Score:** `99.3/100` | **Boosted:** `True`
- **Normalized Rate:** $89,152 (`PCT_OF_CHARGES`) | **Wage-Adj Peer Median:** $11,852 | **% Medicare:** 1495%
- **Auditor Explanation:** HOSP_011 reports a normalized Anthem Indemnity rate of $89,152 for MS-DRG 191 via PCT_OF_CHARGES (14.95x Medicare, 1495% of Medicare), compared with a wage-adjusted peer median of $11,852. Its wage-adjusted rate of $68,322 sits at a robust z-score of +8.96 above comparable peers. Multivariate IsolationForest confirmed this pattern (ML score 99.3/100).
- **Root-Cause Hypothesis:** Percent-of-charge contract + inflated chargemaster
- **Disclaimer:** *Investigation lead only — rate variation does not establish overpayment.*

### 4. `HOSP_011` — MS-DRG `064` (Anthem Indemnity)
- **Anomaly Type:** `ML_MULTIVARIATE_OUTLIER` | **Tier:** `High` (`84.0`) | **ML Score:** `84.0/100` | **Boosted:** `False`
- **Normalized Rate:** $90,369 (`PCT_OF_CHARGES`) | **Wage-Adj Peer Median:** $26,364 | **% Medicare:** 718%
- **Auditor Explanation:** HOSP_011 shows an unusual multivariate pricing profile for Anthem Indemnity on MS-DRG 064 at $90,369 (PCT_OF_CHARGES) (7.18x Medicare, 718% of Medicare) versus a wage-adjusted peer median of $26,364. IsolationForest scored this combination of Medicare multiple, peer z-score, payer spread, and cost markup as an outlier (ML score 84.0/100).
- **Root-Cause Hypothesis:** Percent-of-charge contract + inflated chargemaster
- **Disclaimer:** *Investigation lead only — rate variation does not establish overpayment.*

### 5. `HOSP_011` — MS-DRG `194` (Anthem Indemnity)
- **Anomaly Type:** `PEER_RATE_OUTLIER_HIGH` | **Tier:** `High` (`83.52`) | **ML Score:** `98.9/100` | **Boosted:** `True`
- **Normalized Rate:** $79,294 (`PCT_OF_CHARGES`) | **Wage-Adj Peer Median:** $11,330 | **% Medicare:** 1402%
- **Auditor Explanation:** HOSP_011 reports a normalized Anthem Indemnity rate of $79,294 for MS-DRG 194 via PCT_OF_CHARGES (14.02x Medicare, 1402% of Medicare), compared with a wage-adjusted peer median of $11,330. Its wage-adjusted rate of $60,767 sits at a robust z-score of +8.20 above comparable peers. Multivariate IsolationForest confirmed this pattern (ML score 98.9/100).
- **Root-Cause Hypothesis:** Percent-of-charge contract + inflated chargemaster
- **Disclaimer:** *Investigation lead only — rate variation does not establish overpayment.*

### 6. `HOSP_011` — MS-DRG `872` (Anthem Indemnity)
- **Anomaly Type:** `PEER_RATE_OUTLIER_HIGH` | **Tier:** `High` (`79.5`) | **ML Score:** `98.5/100` | **Boosted:** `True`
- **Normalized Rate:** $92,581 (`PCT_OF_CHARGES`) | **Wage-Adj Peer Median:** $14,219 | **% Medicare:** 1244%
- **Auditor Explanation:** HOSP_011 reports a normalized Anthem Indemnity rate of $92,581 for MS-DRG 872 via PCT_OF_CHARGES (12.44x Medicare, 1244% of Medicare), compared with a wage-adjusted peer median of $14,219. Its wage-adjusted rate of $70,950 sits at a robust z-score of +7.40 above comparable peers. Multivariate IsolationForest confirmed this pattern (ML score 98.5/100).
- **Root-Cause Hypothesis:** Percent-of-charge contract + inflated chargemaster
- **Disclaimer:** *Investigation lead only — rate variation does not establish overpayment.*

### 7. `HOSP_006` — MS-DRG `190` (UC Ship)
- **Anomaly Type:** `DRG_SEVERITY_INVERSION` | **Tier:** `High` (`78.79`) | **ML Score:** `54.7/100` | **Boosted:** `True`
- **Normalized Rate:** $20,681 (`PCT_OF_CHARGES`) | **Wage-Adj Peer Median:** $15,448 | **% Medicare:** 149%
- **Auditor Explanation:** At HOSP_006 under UC Ship, higher-severity MS-DRG 190 is priced at $20,681 (PCT_OF_CHARGES) (1.49x Medicare, 149% of Medicare), which is lower than less-severe MS-DRG 191 at $21,711. Clinical severity tiers should price monotonically upward (MCC > CC > Without CC/MCC) relative to the peer median of $15,448. Multivariate IsolationForest confirmed this pattern (ML score 54.7/100).
- **Root-Cause Hypothesis:** Contract/fee-schedule inversion across DRG severity tiers
- **Disclaimer:** *Investigation lead only — rate variation does not establish overpayment.*

### 8. `HOSP_011` — MS-DRG `066` (Anthem Indemnity)
- **Anomaly Type:** `PEER_RATE_OUTLIER_HIGH` | **Tier:** `High` (`78.33`) | **ML Score:** `98.3/100` | **Boosted:** `True`
- **Normalized Rate:** $57,494 (`PCT_OF_CHARGES`) | **Wage-Adj Peer Median:** $9,483 | **% Medicare:** 1286%
- **Auditor Explanation:** HOSP_011 reports a normalized Anthem Indemnity rate of $57,494 for MS-DRG 066 via PCT_OF_CHARGES (12.86x Medicare, 1286% of Medicare), compared with a wage-adjusted peer median of $9,483. Its wage-adjusted rate of $44,061 sits at a robust z-score of +7.17 above comparable peers. Multivariate IsolationForest confirmed this pattern (ML score 98.3/100).
- **Root-Cause Hypothesis:** Percent-of-charge contract + inflated chargemaster
- **Disclaimer:** *Investigation lead only — rate variation does not establish overpayment.*

### 9. `HOSP_011` — MS-DRG `190` (Anthem Indemnity)
- **Anomaly Type:** `DRG_SEVERITY_INVERSION` | **Tier:** `High` (`76.97`) | **ML Score:** `97.3/100` | **Boosted:** `True`
- **Normalized Rate:** $86,952 (`PCT_OF_CHARGES`) | **Wage-Adj Peer Median:** $15,448 | **% Medicare:** 1220%
- **Auditor Explanation:** At HOSP_011 under Anthem Indemnity, higher-severity MS-DRG 190 is priced at $86,952 (PCT_OF_CHARGES) (12.20x Medicare, 1220% of Medicare), which is lower than less-severe MS-DRG 191 at $89,152. Clinical severity tiers should price monotonically upward (MCC > CC > Without CC/MCC) relative to the peer median of $15,448. Multivariate IsolationForest confirmed this pattern (ML score 97.3/100).
- **Root-Cause Hypothesis:** Contract/fee-schedule inversion across DRG severity tiers
- **Disclaimer:** *Investigation lead only — rate variation does not establish overpayment.*

### 10. `HOSP_011` — MS-DRG `190` (UC Ship)
- **Anomaly Type:** `DRG_SEVERITY_INVERSION` | **Tier:** `High` (`76.97`) | **ML Score:** `61.3/100` | **Boosted:** `True`
- **Normalized Rate:** $35,129 (`PCT_OF_CHARGES`) | **Wage-Adj Peer Median:** $15,448 | **% Medicare:** 493%
- **Auditor Explanation:** At HOSP_011 under UC Ship, higher-severity MS-DRG 190 is priced at $35,129 (PCT_OF_CHARGES) (4.93x Medicare, 493% of Medicare), which is lower than less-severe MS-DRG 191 at $36,017. Clinical severity tiers should price monotonically upward (MCC > CC > Without CC/MCC) relative to the peer median of $15,448. Multivariate IsolationForest confirmed this pattern (ML score 61.3/100).
- **Root-Cause Hypothesis:** Contract/fee-schedule inversion across DRG severity tiers
- **Disclaimer:** *Investigation lead only — rate variation does not establish overpayment.*

### 11. `HOSP_011` — MS-DRG `190` (UC Care)
- **Anomaly Type:** `DRG_SEVERITY_INVERSION` | **Tier:** `High` (`76.97`) | **ML Score:** `59.9/100` | **Boosted:** `True`
- **Normalized Rate:** $33,998 (`PCT_OF_CHARGES`) | **Wage-Adj Peer Median:** $15,448 | **% Medicare:** 477%
- **Auditor Explanation:** At HOSP_011 under UC Care, higher-severity MS-DRG 190 is priced at $33,998 (PCT_OF_CHARGES) (4.77x Medicare, 477% of Medicare), which is lower than less-severe MS-DRG 191 at $34,858. Clinical severity tiers should price monotonically upward (MCC > CC > Without CC/MCC) relative to the peer median of $15,448. Multivariate IsolationForest confirmed this pattern (ML score 59.9/100).
- **Root-Cause Hypothesis:** Contract/fee-schedule inversion across DRG severity tiers
- **Disclaimer:** *Investigation lead only — rate variation does not establish overpayment.*

### 12. `HOSP_002` — MS-DRG `286` (Anthem Blue Cross)
- **Anomaly Type:** `PEER_RATE_OUTLIER_HIGH` | **Tier:** `High` (`76.5`) | **ML Score:** `74.4/100` | **Boosted:** `True`
- **Normalized Rate:** $115,684 (`PER_DIEM_X_GMLOS`) | **Wage-Adj Peer Median:** $25,969 | **% Medicare:** 487%
- **Auditor Explanation:** HOSP_002 reports a normalized Anthem Blue Cross rate of $115,684 for MS-DRG 286 via PER_DIEM_X_GMLOS (4.87x Medicare, 487% of Medicare), compared with a wage-adjusted peer median of $25,969. Its wage-adjusted rate of $88,655 sits at a robust z-score of +6.80 above comparable peers. Multivariate IsolationForest confirmed this pattern (ML score 74.4/100).
- **Root-Cause Hypothesis:** Legacy per-diem × GMLOS distortion
- **Disclaimer:** *Investigation lead only — rate variation does not establish overpayment.*

### 13. `HOSP_006` — MS-DRG `286` (Anthem Blue Cross)
- **Anomaly Type:** `PEER_RATE_OUTLIER_HIGH` | **Tier:** `High` (`76.5`) | **ML Score:** `70.3/100` | **Boosted:** `True`
- **Normalized Rate:** $115,684 (`PER_DIEM_X_GMLOS`) | **Wage-Adj Peer Median:** $25,969 | **% Medicare:** 355%
- **Auditor Explanation:** HOSP_006 reports a normalized Anthem Blue Cross rate of $115,684 for MS-DRG 286 via PER_DIEM_X_GMLOS (3.55x Medicare, 355% of Medicare), compared with a wage-adjusted peer median of $25,969. Its wage-adjusted rate of $88,655 sits at a robust z-score of +6.80 above comparable peers. Multivariate IsolationForest confirmed this pattern (ML score 70.3/100).
- **Root-Cause Hypothesis:** Legacy per-diem × GMLOS distortion
- **Disclaimer:** *Investigation lead only — rate variation does not establish overpayment.*

### 14. `HOSP_011` — MS-DRG `329` (Anthem Indemnity)
- **Anomaly Type:** `PEER_RATE_OUTLIER_HIGH` | **Tier:** `High` (`75.88`) | **ML Score:** `93.4/100` | **Boosted:** `True`
- **Normalized Rate:** $309,849 (`PCT_OF_CHARGES`) | **Wage-Adj Peer Median:** $58,743 | **% Medicare:** 771%
- **Auditor Explanation:** HOSP_011 reports a normalized Anthem Indemnity rate of $309,849 for MS-DRG 329 via PCT_OF_CHARGES (7.71x Medicare, 771% of Medicare), compared with a wage-adjusted peer median of $58,743. Its wage-adjusted rate of $237,455 sits at a robust z-score of +6.68 above comparable peers. Multivariate IsolationForest confirmed this pattern (ML score 93.4/100).
- **Root-Cause Hypothesis:** Percent-of-charge contract + inflated chargemaster
- **Disclaimer:** *Investigation lead only — rate variation does not establish overpayment.*

### 15. `HOSP_011` — MS-DRG `208` (Anthem Indemnity)
- **Anomaly Type:** `PEER_RATE_OUTLIER_HIGH` | **Tier:** `High` (`75.19`) | **ML Score:** `96.2/100` | **Boosted:** `True`
- **Normalized Rate:** $180,809 (`PCT_OF_CHARGES`) | **Wage-Adj Peer Median:** $35,128 | **% Medicare:** 1095%
- **Auditor Explanation:** HOSP_011 reports a normalized Anthem Indemnity rate of $180,809 for MS-DRG 208 via PCT_OF_CHARGES (10.95x Medicare, 1095% of Medicare), compared with a wage-adjusted peer median of $35,128. Its wage-adjusted rate of $138,564 sits at a robust z-score of +6.54 above comparable peers. Multivariate IsolationForest confirmed this pattern (ML score 96.2/100).
- **Root-Cause Hypothesis:** Percent-of-charge contract + inflated chargemaster
- **Disclaimer:** *Investigation lead only — rate variation does not establish overpayment.*

