/**
 * In-browser TypeScript port of MediRate Quality Gate (src/quality/validator.py)
 * and $/Case Normalizer (src/normalization/normalize_rates.py) for the /inspector tool.
 * Runs 100% client-side with zero server upload or storage.
 */

export const MAX_INSPECTOR_BYTES = 5 * 1024 * 1024; // 5 MB

const DRG_GMLOS_REF: Record<string, { gmlos: number; amlos: number; desc: string }> = {
  "064": { gmlos: 4.4, amlos: 5.8, desc: "Intracranial Hemorrhage or Cerebral Infarction w MCC" },
  "065": { gmlos: 2.9, amlos: 3.7, desc: "Intracranial Hemorrhage or Cerebral Infarction w CC" },
  "066": { gmlos: 2.0, amlos: 2.5, desc: "Intracranial Hemorrhage or Cerebral Infarction w/o CC/MCC" },
  "291": { gmlos: 4.1, amlos: 5.2, desc: "Heart Failure and Shock w MCC" },
  "292": { gmlos: 3.2, amlos: 4.0, desc: "Heart Failure and Shock w CC" },
  "293": { gmlos: 2.3, amlos: 2.8, desc: "Heart Failure and Shock w/o CC/MCC" },
  "469": { gmlos: 3.4, amlos: 4.4, desc: "Major Hip and Knee Joint Replacement w MCC" },
  "470": { gmlos: 1.6, amlos: 2.0, desc: "Major Hip and Knee Joint Replacement w/o MCC" },
  "871": { gmlos: 5.1, amlos: 6.5, desc: "Septicemia or Severe Sepsis w/o MV >96 Hours w MCC" },
  "872": { gmlos: 3.5, amlos: 4.3, desc: "Septicemia or Severe Sepsis w/o MV >96 Hours w/o MCC" },
};

const REPEATING_NINES = new Set([
  99_999,
  99_999.99,
  999_999,
  999_999.99,
  9_999_999,
  9_999_999.99,
  99_999_999,
  999_999_999,
]);

export interface InspectorParsedRow {
  rowIndex: number;
  billing_code: string;
  billing_code_type: string;
  description: string;
  setting: string;
  payer_name: string;
  plan_name: string;
  rate_type: string;
  standard_charge_dollar: number | null;
  standard_charge_percentage: number | null;
  gross_charge: number | null;
  estimated_amount: number | null;
  median_allowed: number | null;
  p10_allowed: number | null;
  p90_allowed: number | null;
  claim_count: number | null;
}

export interface QuarantinedInspectorRow {
  rowIndex: number;
  billing_code: string;
  payer_name: string;
  category: "ghost_rate" | "apr_drg_mixup" | "missing_fields" | "paid_data_integrity" | "unconvertible_rate";
  reason: string;
  rawSummary: string;
}

export interface NormalizedInspectorRow {
  rowIndex: number;
  ms_drg: string;
  description: string;
  payer_name: string;
  conversion_method: string;
  normalized_dollars_per_case: number;
  formula: string;
  sensitivity_low: number;
  sensitivity_high: number;
  median_allowed: number | null;
  claim_count: number | null;
}

export interface InspectorResult {
  layoutDetected: string;
  rowsScanned: number;
  drgRowsEvaluated: number;
  quarantinedCount: number;
  ghostRateCount: number;
  aprMixupCount: number;
  missingFieldCount: number;
  paidIntegrityCount: number;
  unconvertibleCount: number;
  normalizedCount: number;
  summaryBanner: string;
  quarantinedRows: QuarantinedInspectorRow[];
  normalizedRows: NormalizedInspectorRow[];
}

export const BUILTIN_MESSY_SNIPPETS: Record<
  string,
  { label: string; format: "csv" | "json"; content: string }
> = {
  messy_tall_csv: {
    label: "Tall CMS CSV (Ghost Rates + APR-DRG 383-4 + Mixed Methods)",
    format: "csv",
    content: [
      "description,code|1,code|1|type,setting,payer_name,plan_name,standard_charge|negotiated_dollar,standard_charge|negotiated_percentage,standard_charge|methodology,standard_charge|gross,median_amount,10th_percentile,90th_percentile,count",
      "Septicemia w MCC,871,MS-DRG,inpatient,Aetna,PPO,38500,,case rate,110000,37200,31000,44000,24",
      "Septicemia w MCC,871,MS-DRG,inpatient,BlueCross,HMO,7200,,per diem,110000,35000,28000,42000,18",
      "Septicemia w MCC,871,MS-DRG,inpatient,Cigna,POS,,42,percent of charges,110000,,,,",
      "Major Hip/Knee w/o MCC,470,MS-DRG,inpatient,United,Choice,29400,,case rate,85000,28900,24000,33000,31",
      "Heart Failure w MCC,291,MS-DRG,inpatient,Kaiser,HMO,9999999,,case rate,75000,,,,",
      "Stroke w MCC,64,MS-DRG,inpatient,Humana,PPO,0.01,,case rate,95000,,,,",
      "Sepsis Sentinel Million,871,MS-DRG,inpatient,Molina,HMO,1000000,,case rate,110000,,,,",
      "Cellulitis SOI 4,383-4,MS-DRG,inpatient,Aetna,PPO,21500,,case rate,60000,,,,",
      "Neonatal APR Mixup,6402,MS-DRG,inpatient,Cigna,PPO,19500,,case rate,55000,,,,",
      "Bad Quantile Order,871,MS-DRG,inpatient,HealthNet,PPO,36000,,case rate,110000,31000,45000,52000,15",
      "Missing Payer Row,872,MS-DRG,inpatient,,PPO,24000,,case rate,70000,,,,",
      "Outpatient Attached to DRG,291,MS-DRG,outpatient,Aetna,PPO,25000,,case rate,75000,,,,",
      "Pct Missing Gross,292,MS-DRG,inpatient,United,PPO,,45,percent of charges,,,,,",
      "Routine Office Visit,99213,CPT,outpatient,Aetna,PPO,185,,fee schedule,350,,,,",
    ].join("\n"),
  },
  messy_wide_csv: {
    label: "Wide CMS v2.0 CSV (2-Row Hospital Banner + Unpivoting)",
    format: "csv",
    content: [
      "hospital_name,last_updated_on,version,hospital_location",
      "Demo Audit Medical Center,2026-02-01,2.0.0,California",
      "description,code|1,code|1|type,setting,standard_charge|gross,standard_charge|Aetna|PPO|negotiated_dollar,standard_charge|Aetna|PPO|methodology,standard_charge|BlueCross|HMO|negotiated_dollar,standard_charge|BlueCross|HMO|methodology,standard_charge|Cigna|POS|negotiated_percentage,standard_charge|Cigna|POS|methodology",
      "Septicemia w MCC,871,MS-DRG,inpatient,120000,41000,case rate,8000,per diem,38,percent of charges",
      "Septicemia w/o MCC,872,MS-DRG,inpatient,90000,0,case rate,999999,case rate,35,percent of charges",
      "APR Disguised Row,383-4,MS-DRG,inpatient,65000,22000,case rate,,,,",
      "Outpatient CPT,99214,CPT,outpatient,400,190,fee schedule,,,,",
    ].join("\n"),
  },
  messy_v3_json: {
    label: "CMS v3.0 Nested JSON (code_information + 2026 Allowed Fields)",
    format: "json",
    content: JSON.stringify(
      {
        hospital_name: "Demo Audit JSON Hospital",
        version: "3.0.0",
        standard_charge_information: [
          {
            description: "Septicemia w MCC",
            code_information: [{ code: "871", type: "MS-DRG" }],
            standard_charges: [
              {
                setting: "inpatient",
                gross_charge: 115000,
                payers_information: [
                  {
                    payer_name: "Aetna",
                    plan_name: "PPO",
                    standard_charge_dollar: 40500,
                    methodology: "case rate",
                    median_amount: 39800,
                    "10th_percentile": 32000,
                    "90th_percentile": 47500,
                    count: 22,
                  },
                  {
                    payer_name: "Kaiser",
                    plan_name: "HMO",
                    standard_charge_dollar: 9999999,
                    methodology: "case rate",
                  },
                ],
              },
            ],
          },
          {
            description: "APR-DRG Pneumonia SOI 3",
            code_information: [{ code: "139-3", type: "MS-DRG" }],
            standard_charges: [
              {
                setting: "inpatient",
                gross_charge: 58000,
                payers_information: [
                  {
                    payer_name: "Cigna",
                    plan_name: "Open Access",
                    standard_charge_dollar: 18500,
                    methodology: "case rate",
                  },
                ],
              },
            ],
          },
        ],
      },
      null,
      2
    ),
  },
};

function toNum(v: unknown): number | null {
  if (v === null || v === undefined) return null;
  if (typeof v === "number") return Number.isFinite(v) ? v : null;
  const cleaned = String(v).trim().replace(/[$,%\s]/g, "").replace(/,/g, "");
  if (!cleaned || ["nan", "none", "null", "n/a", "na", "*"].includes(cleaned.toLowerCase())) {
    return null;
  }
  const n = Number(cleaned);
  return Number.isFinite(n) ? n : null;
}

function parseCsvLine(line: string): string[] {
  const out: string[] = [];
  let cur = "";
  let inQuotes = false;
  for (let i = 0; i < line.length; i++) {
    const ch = line[i];
    if (ch === '"') {
      if (inQuotes && line[i + 1] === '"') {
        cur += '"';
        i++;
      } else {
        inQuotes = !inQuotes;
      }
    } else if (ch === "," && !inQuotes) {
      out.push(cur.trim());
      cur = "";
    } else {
      cur += ch;
    }
  }
  out.push(cur.trim());
  return out;
}

function normalizeRateType(meth: string, hasDollar: boolean, hasPct: boolean): string {
  const m = meth.trim().toLowerCase();
  if (m.includes("per diem") || m.includes("per_diem")) return "per_diem";
  if (m.includes("percent") || m.includes("pct") || (hasPct && !hasDollar)) return "negotiated_pct";
  if (hasDollar || m.includes("case") || m.includes("drg") || m.includes("fee") || m.includes("fixed")) {
    return "negotiated_dollar";
  }
  return "other";
}

function isDrgCandidate(codeType: string, code: string, desc: string, setting: string): boolean {
  if (!code.trim()) return false;
  if (/(?:^|[^A-Z0-9])(MS-?DRG|APR-?DRG|DRG)(?:$|[^A-Z0-9])/i.test(codeType)) return true;
  if (/^(?:MS-?DRG|APR-?DRG|DRG)[-\s:]*\d{1,4}/i.test(code)) return true;
  if (/^\d{3}-\d$/.test(code.trim())) return true;
  if (/^\d{3}$/.test(code.trim()) && (setting.toLowerCase().includes("inpatient") || /MCC|CC|SEPTICEMIA/i.test(desc))) {
    return true;
  }
  return false;
}

function parseRowsFromCsv(text: string): { layout: string; rowsScanned: number; candidates: InspectorParsedRow[] } {
  const lines = text.split(/\r?\n/).filter((l) => l.trim().length > 0);
  if (lines.length === 0) {
    throw new Error("CSV input is empty.");
  }

  let headerIdx = 0;
  for (let i = 0; i < Math.min(5, lines.length); i++) {
    const cols = parseCsvLine(lines[i]).map((c) => c.toLowerCase());
    const hasCode = cols.some((c) => ["code|1", "billing_code", "procedure_code", "ms_drg", "code"].includes(c));
    const hasCharge = cols.some((c) => c.startsWith("standard_charge|") || c === "negotiated_rate" || c === "description");
    if (hasCode && hasCharge) {
      headerIdx = i;
      break;
    }
  }

  const headers = parseCsvLine(lines[headerIdx]);
  const hMap = new Map<string, number>();
  headers.forEach((h, idx) => hMap.set(h.toLowerCase(), idx));

  // Detect wide standard_charge|<payer>|<plan>|<metric>
  const wideGroups = new Map<string, { payer: string; plan: string; cols: Record<string, number> }>();
  const wideRegex = /^standard_charge\|([^|]+)\|([^|]+)\|(negotiated_dollar|negotiated_percentage|methodology|estimated_amount|median_amount|10th_percentile|90th_percentile|count)$/i;
  headers.forEach((h, idx) => {
    const m = wideRegex.exec(h);
    if (m) {
      const key = `${m[1].trim()}|${m[2].trim()}`;
      const g = wideGroups.get(key) ?? { payer: m[1].trim(), plan: m[2].trim(), cols: {} };
      g.cols[m[3].toLowerCase()] = idx;
      wideGroups.set(key, g);
    }
  });

  const isWide = wideGroups.size > 0;
  const layout = isWide ? "cms_v2_wide_csv" : headerIdx > 0 ? "cms_v2_tall_csv" : "generic_tall_csv";

  const getVal = (cells: string[], ...aliases: string[]) => {
    for (const a of aliases) {
      const idx = hMap.get(a.toLowerCase());
      if (idx !== undefined && idx < cells.length && cells[idx]) return cells[idx];
    }
    return "";
  };

  const candidates: InspectorParsedRow[] = [];
  let rowsScanned = 0;

  for (let i = headerIdx + 1; i < lines.length; i++) {
    const cells = parseCsvLine(lines[i]);
    rowsScanned += 1;

    const code = getVal(cells, "code|1", "billing_code", "procedure_code", "ms_drg", "code");
    const ctype = getVal(cells, "code|1|type", "billing_code_type", "code_type");
    const desc = getVal(cells, "description", "procedure_name");
    const setting = getVal(cells, "setting", "service_setting") || "inpatient";

    if (!isDrgCandidate(ctype, code, desc, setting)) continue;

    const gross = toNum(getVal(cells, "standard_charge|gross", "gross_charge"));

    if (isWide) {
      for (const grp of wideGroups.values()) {
        const dollar = grp.cols.negotiated_dollar !== undefined ? toNum(cells[grp.cols.negotiated_dollar]) : null;
        const pct = grp.cols.negotiated_percentage !== undefined ? toNum(cells[grp.cols.negotiated_percentage]) : null;
        const meth = grp.cols.methodology !== undefined ? (cells[grp.cols.methodology] || "") : "";
        const est = grp.cols.estimated_amount !== undefined ? toNum(cells[grp.cols.estimated_amount]) : null;
        const med = grp.cols.median_amount !== undefined ? toNum(cells[grp.cols.median_amount]) : null;
        const p10 = grp.cols["10th_percentile"] !== undefined ? toNum(cells[grp.cols["10th_percentile"]]) : null;
        const p90 = grp.cols["90th_percentile"] !== undefined ? toNum(cells[grp.cols["90th_percentile"]]) : null;
        const cnt = grp.cols.count !== undefined ? toNum(cells[grp.cols.count]) : null;
        if (dollar === null && pct === null && est === null && med === null) continue;
        candidates.push({
          rowIndex: i + 1,
          billing_code: code,
          billing_code_type: ctype,
          description: desc,
          setting: setting.toLowerCase(),
          payer_name: grp.payer,
          plan_name: grp.plan,
          rate_type: normalizeRateType(meth, dollar !== null, pct !== null),
          standard_charge_dollar: dollar,
          standard_charge_percentage: pct,
          gross_charge: gross,
          estimated_amount: est,
          median_allowed: med,
          p10_allowed: p10,
          p90_allowed: p90,
          claim_count: cnt,
        });
      }
    } else {
      const dollar = toNum(getVal(cells, "standard_charge|negotiated_dollar", "negotiated_dollar", "negotiated_rate"));
      const pct = toNum(getVal(cells, "standard_charge|negotiated_percentage", "negotiated_percentage"));
      const meth = getVal(cells, "standard_charge|methodology", "methodology");
      candidates.push({
        rowIndex: i + 1,
        billing_code: code,
        billing_code_type: ctype,
        description: desc,
        setting: setting.toLowerCase(),
        payer_name: getVal(cells, "payer_name", "payer"),
        plan_name: getVal(cells, "plan_name", "plan"),
        rate_type: normalizeRateType(meth, dollar !== null, pct !== null),
        standard_charge_dollar: dollar,
        standard_charge_percentage: pct,
        gross_charge: gross,
        estimated_amount: toNum(getVal(cells, "estimated_amount")),
        median_allowed: toNum(getVal(cells, "median_amount", "median_allowed")),
        p10_allowed: toNum(getVal(cells, "10th_percentile", "p10_allowed")),
        p90_allowed: toNum(getVal(cells, "90th_percentile", "p90_allowed")),
        claim_count: toNum(getVal(cells, "count", "claim_count")),
      });
    }
  }

  return { layout, rowsScanned, candidates };
}

function parseRowsFromJson(text: string): { layout: string; rowsScanned: number; candidates: InspectorParsedRow[] } {
  const parsed = JSON.parse(text) as Record<string, unknown> | unknown[];
  const items = Array.isArray(parsed)
    ? parsed
    : Array.isArray((parsed as Record<string, unknown>).standard_charge_information)
    ? ((parsed as Record<string, unknown>).standard_charge_information as unknown[])
    : [];

  const layout = Array.isArray(parsed) ? "legacy_json_array" : "cms_v3_2026_json";
  const candidates: InspectorParsedRow[] = [];
  let idx = 0;

  for (const rawItem of items) {
    if (!rawItem || typeof rawItem !== "object") continue;
    idx += 1;
    const item = rawItem as Record<string, unknown>;
    const desc = String(item.description || item.procedure_name || "");
    const codeInfos = Array.isArray(item.code_information) ? (item.code_information as Record<string, unknown>[]) : [];
    let code = String(item.billing_code || item.code || "");
    let ctype = String(item.billing_code_type || item.code_type || "");
    for (const ci of codeInfos) {
      const c = String(ci.code || "");
      const t = String(ci.type || "");
      if (isDrgCandidate(t, c, desc, "")) {
        code = c;
        ctype = t;
        break;
      }
    }
    if (!isDrgCandidate(ctype, code, desc, String(item.setting || ""))) continue;

    const stdCharges = Array.isArray(item.standard_charges) ? (item.standard_charges as Record<string, unknown>[]) : null;
    if (!stdCharges) {
      const dollar = toNum(item.standard_charge_dollar ?? item.negotiated_rate);
      const pct = toNum(item.standard_charge_percentage);
      candidates.push({
        rowIndex: idx,
        billing_code: code,
        billing_code_type: ctype,
        description: desc,
        setting: String(item.setting || "inpatient").toLowerCase(),
        payer_name: String(item.payer_name || ""),
        plan_name: String(item.plan_name || ""),
        rate_type: normalizeRateType(String(item.methodology || ""), dollar !== null, pct !== null),
        standard_charge_dollar: dollar,
        standard_charge_percentage: pct,
        gross_charge: toNum(item.gross_charge),
        estimated_amount: toNum(item.estimated_amount),
        median_allowed: toNum(item.median_amount),
        p10_allowed: toNum(item["10th_percentile"]),
        p90_allowed: toNum(item["90th_percentile"]),
        claim_count: toNum(item.count),
      });
      continue;
    }

    for (const ch of stdCharges) {
      const setting = String(ch.setting || "inpatient").toLowerCase();
      const gross = toNum(ch.gross_charge);
      const payers = Array.isArray(ch.payers_information) ? (ch.payers_information as Record<string, unknown>[]) : [];
      for (const p of payers) {
        const dollar = toNum(p.standard_charge_dollar ?? p.negotiated_rate);
        const pct = toNum(p.standard_charge_percentage);
        const meth = String(p.methodology || ch.methodology || "");
        candidates.push({
          rowIndex: idx,
          billing_code: code,
          billing_code_type: ctype,
          description: desc,
          setting,
          payer_name: String(p.payer_name || ""),
          plan_name: String(p.plan_name || ""),
          rate_type: normalizeRateType(meth, dollar !== null, pct !== null),
          standard_charge_dollar: dollar,
          standard_charge_percentage: pct,
          gross_charge: gross,
          estimated_amount: toNum(p.estimated_amount),
          median_allowed: toNum(p.median_amount),
          p10_allowed: toNum(p["10th_percentile"]),
          p90_allowed: toNum(p["90th_percentile"]),
          claim_count: toNum(p.count),
        });
      }
    }
  }

  return { layout, rowsScanned: idx, candidates };
}

export function runInBrowserMrfInspector(rawText: string, formatHint?: "csv" | "json"): InspectorResult {
  const trimmed = rawText.trim();
  if (!trimmed) {
    throw new Error("Input snippet is empty.");
  }
  const byteSize = new Blob([trimmed]).size;
  if (byteSize > MAX_INSPECTOR_BYTES) {
    throw new Error(`Input exceeds 5 MB browser inspector limit (${(byteSize / (1024 * 1024)).toFixed(2)} MB).`);
  }

  const isJson = formatHint === "json" || trimmed.startsWith("{") || trimmed.startsWith("[");
  const { layout, rowsScanned, candidates } = isJson
    ? parseRowsFromJson(trimmed)
    : parseRowsFromCsv(trimmed);

  // Build gross lookup by DRG for sibling % of charge resolution
  const grossByDrg = new Map<string, number>();
  for (const c of candidates) {
    if (c.gross_charge && c.gross_charge > 0) {
      const clean = c.billing_code.replace(/^(?:MS-?DRG|DRG)[-\s:]*/i, "").padStart(3, "0");
      grossByDrg.set(clean, c.gross_charge);
    }
  }

  const quarantinedRows: QuarantinedInspectorRow[] = [];
  const normalizedRows: NormalizedInspectorRow[] = [];
  let ghostRateCount = 0;
  let aprMixupCount = 0;
  let missingFieldCount = 0;
  let paidIntegrityCount = 0;
  let unconvertibleCount = 0;

  for (const row of candidates) {
    const code = row.billing_code.trim();
    const ctype = row.billing_code_type.trim();
    const desc = row.description.trim();

    // 1. APR-DRG Mixup check
    const isApr =
      ctype.toUpperCase().includes("APR") ||
      /^\d{3}-\d$/.test(code) ||
      /^\d{4}$/.test(code) ||
      /\b(APR-?DRG|SOI\s*[1-4]|ROM\s*[1-4])\b/i.test(desc);

    let msDrg: string | null = null;
    if (!isApr) {
      const cleaned = code.replace(/^(?:MS-?DRG|DRG)[-\s:]*/i, "").trim();
      if (/^\d{1,3}$/.test(cleaned) && cleaned !== "0") {
        msDrg = cleaned.padStart(3, "0");
      }
    }

    // 2. Ghost rate check
    let ghostReason: string | null = null;
    if (row.standard_charge_dollar !== null) {
      const d = row.standard_charge_dollar;
      if (d <= 0) ghostReason = "GHOST_RATE_NON_POSITIVE";
      else if (d <= 1.0) ghostReason = "GHOST_RATE_LOW_SENTINEL";
      else if (REPEATING_NINES.has(d) || /^9{5,}/.test(String(Math.trunc(d)))) {
        ghostReason = "GHOST_RATE_REPEATING_NINES";
      } else if (d >= 999_999) ghostReason = "GHOST_RATE_HIGH_SENTINEL";
    }
    if (!ghostReason && row.standard_charge_percentage !== null) {
      if (row.standard_charge_percentage < 1 || row.standard_charge_percentage > 200) {
        ghostReason = "GHOST_RATE_PCT_OUT_OF_RANGE";
      }
    }

    // 3. Missing fields check
    let missingReason: string | null = null;
    if (row.setting === "outpatient") missingReason = "NON_INPATIENT_SETTING_FOR_DRG";
    else if (!row.rate_type || row.rate_type === "other") missingReason = "MISSING_OR_AMBIGUOUS_RATE_TYPE";
    else if (!row.payer_name.trim()) missingReason = "MISSING_PAYER_NAME";
    else if (row.standard_charge_dollar === null && row.standard_charge_percentage === null) {
      missingReason = "MISSING_RATE_VALUES";
    }

    // 4. 2026 Paid Integrity check
    let paidReason: string | null = null;
    if (row.p10_allowed !== null && row.median_allowed !== null && row.p10_allowed > row.median_allowed) {
      paidReason = "INVALID_QUANTILE_ORDER_P10_GT_MEDIAN";
    } else if (row.median_allowed !== null && row.p90_allowed !== null && row.median_allowed > row.p90_allowed) {
      paidReason = "INVALID_QUANTILE_ORDER_MEDIAN_GT_P90";
    } else if (
      (row.p10_allowed !== null || row.median_allowed !== null || row.p90_allowed !== null) &&
      row.claim_count !== null &&
      row.claim_count <= 0
    ) {
      paidReason = "INVALID_CLAIM_COUNT_NON_POSITIVE";
    }

    if (isApr || msDrg === null) {
      aprMixupCount += 1;
      quarantinedRows.push({
        rowIndex: row.rowIndex,
        billing_code: code,
        payer_name: row.payer_name || "—",
        category: "apr_drg_mixup",
        reason: isApr ? "APR_DRG_CONTAMINATION" : "INVALID_DRG_CODE_FORMAT",
        rawSummary: `${ctype || "DRG"} ${code} (${desc.slice(0, 40)})`,
      });
      continue;
    }

    if (ghostReason) {
      ghostRateCount += 1;
      quarantinedRows.push({
        rowIndex: row.rowIndex,
        billing_code: msDrg,
        payer_name: row.payer_name || "—",
        category: "ghost_rate",
        reason: ghostReason,
        rawSummary: `dollar=${row.standard_charge_dollar ?? "—"}, pct=${row.standard_charge_percentage ?? "—"}`,
      });
      continue;
    }

    if (missingReason) {
      missingFieldCount += 1;
      quarantinedRows.push({
        rowIndex: row.rowIndex,
        billing_code: msDrg,
        payer_name: row.payer_name || "—",
        category: "missing_fields",
        reason: missingReason,
        rawSummary: `setting=${row.setting}, rate_type=${row.rate_type}`,
      });
      continue;
    }

    if (paidReason) {
      paidIntegrityCount += 1;
      quarantinedRows.push({
        rowIndex: row.rowIndex,
        billing_code: msDrg,
        payer_name: row.payer_name || "—",
        category: "paid_data_integrity",
        reason: paidReason,
        rawSummary: `p10=${row.p10_allowed ?? "—"}, med=${row.median_allowed ?? "—"}, p90=${row.p90_allowed ?? "—"}`,
      });
      continue;
    }

    // 5. Normalization ($/case)
    const ref = DRG_GMLOS_REF[msDrg];
    const gmlos = ref?.gmlos ?? 4.0;
    const amlos = ref?.amlos ?? gmlos * 1.25;

    if (row.rate_type === "negotiated_dollar" && row.standard_charge_dollar !== null) {
      const val = Number(row.standard_charge_dollar.toFixed(2));
      normalizedRows.push({
        rowIndex: row.rowIndex,
        ms_drg: msDrg,
        description: desc || ref?.desc || `MS-DRG ${msDrg}`,
        payer_name: row.payer_name,
        conversion_method: "CASE_RATE",
        normalized_dollars_per_case: val,
        formula: `case_rate = $${val.toLocaleString()}`,
        sensitivity_low: val,
        sensitivity_high: val,
        median_allowed: row.median_allowed,
        claim_count: row.claim_count,
      });
    } else if (row.rate_type === "per_diem" && row.standard_charge_dollar !== null) {
      const d = row.standard_charge_dollar;
      const val = Number((d * gmlos).toFixed(2));
      normalizedRows.push({
        rowIndex: row.rowIndex,
        ms_drg: msDrg,
        description: desc || ref?.desc || `MS-DRG ${msDrg}`,
        payer_name: row.payer_name,
        conversion_method: "PER_DIEM_X_GMLOS",
        normalized_dollars_per_case: val,
        formula: `$${d.toLocaleString()}/day × ${gmlos}d GMLOS`,
        sensitivity_low: Number((d * Math.min(2, gmlos)).toFixed(2)),
        sensitivity_high: Number((d * amlos).toFixed(2)),
        median_allowed: row.median_allowed,
        claim_count: row.claim_count,
      });
    } else if (row.rate_type === "negotiated_pct" && row.standard_charge_percentage !== null) {
      const gross = row.gross_charge ?? grossByDrg.get(msDrg) ?? null;
      if (!gross || gross <= 0) {
        unconvertibleCount += 1;
        quarantinedRows.push({
          rowIndex: row.rowIndex,
          billing_code: msDrg,
          payer_name: row.payer_name,
          category: "unconvertible_rate",
          reason: "UNCONVERTIBLE_PCT_NO_GROSS",
          rawSummary: `${row.standard_charge_percentage}% of charges without gross_charge`,
        });
      } else {
        const val = Number(((row.standard_charge_percentage / 100) * gross).toFixed(2));
        normalizedRows.push({
          rowIndex: row.rowIndex,
          ms_drg: msDrg,
          description: desc || ref?.desc || `MS-DRG ${msDrg}`,
          payer_name: row.payer_name,
          conversion_method: "PCT_OF_CHARGES",
          normalized_dollars_per_case: val,
          formula: `${row.standard_charge_percentage}% × $${gross.toLocaleString()} gross`,
          sensitivity_low: Number((val * 0.85).toFixed(2)),
          sensitivity_high: Number((val * 1.15).toFixed(2)),
          median_allowed: row.median_allowed,
          claim_count: row.claim_count,
        });
      }
    }
  }

  const totalEvaluated = candidates.length;
  const quarantinedCount = quarantinedRows.length;
  const normalizedCount = normalizedRows.length;
  const summaryBanner = `${totalEvaluated} DRG rows scanned → ${ghostRateCount} ghost rate(s) quarantined, ${aprMixupCount} APR-DRG mix-up(s) caught, ${missingFieldCount + paidIntegrityCount + unconvertibleCount} other rejection(s), ${normalizedCount} converted to $/case.`;

  return {
    layoutDetected: layout,
    rowsScanned,
    drgRowsEvaluated: totalEvaluated,
    quarantinedCount,
    ghostRateCount,
    aprMixupCount,
    missingFieldCount,
    paidIntegrityCount,
    unconvertibleCount,
    normalizedCount,
    summaryBanner,
    quarantinedRows,
    normalizedRows,
  };
}
