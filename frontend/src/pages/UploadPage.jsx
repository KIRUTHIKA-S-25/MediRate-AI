import React, { useCallback, useEffect, useRef, useState } from 'react';
import {
  AlertCircle,
  CheckCircle2,
  Download,
  FileJson,
  FileSpreadsheet,
  HardDrive,
  Loader2,
  Play,
  Sparkles,
  UploadCloud,
} from 'lucide-react';
import { MediRateAPI, extractErrorMessage } from '../services/api';
import { formatLabel, formatNumber } from '../utils/format';

export function UploadPage({ datasetId, onDataChanged, onNavigate }) {
  const fileInputRef = useRef(null);
  const [selectedFile, setSelectedFile] = useState(null);
  const [isSynthetic, setIsSynthetic] = useState(false);
  const [notes, setNotes] = useState('');
  const [filterCodes, setFilterCodes] = useState('');
  const [dragActive, setDragActive] = useState(false);

  const [localPath, setLocalPath] = useState('');
  const [localFilterCodes, setLocalFilterCodes] = useState('871,872,469,470,291,292,293,064,065,066');
  const [streamingLocal, setStreamingLocal] = useState(false);

  const [uploading, setUploading] = useState(false);
  const [progress, setProgress] = useState(0);
  const [processing, setProcessing] = useState(false);
  const [loadingSample, setLoadingSample] = useState(false);

  const [error, setError] = useState('');
  const [statusMessage, setStatusMessage] = useState('');
  const [uploadWarnings, setUploadWarnings] = useState([]);

  const [preview, setPreview] = useState(null);
  const [previewView, setPreviewView] = useState('processed');
  const [previewLoading, setPreviewLoading] = useState(false);

  const loadPreview = useCallback(async (targetId, viewMode) => {
    if (!targetId) return;
    setPreviewLoading(true);
    try {
      const res = await MediRateAPI.getPreview({
        dataset_id: targetId,
        view: viewMode,
        limit: 40,
      });
      setPreview(res);
    } catch (err) {
      setError(extractErrorMessage(err));
    } finally {
      setPreviewLoading(false);
    }
  }, []);

  const prevDatasetIdRef = useRef(datasetId);
  useEffect(() => {
    if (prevDatasetIdRef.current !== datasetId) {
      prevDatasetIdRef.current = datasetId;
      setError('');
      setStatusMessage('');
      setUploadWarnings([]);
    }
    if (datasetId) {
      loadPreview(datasetId, previewView);
    }
  }, [datasetId, previewView, loadPreview]);

  const validateClientFile = (file) => {
    if (!file) return 'Please choose a CSV or JSON file.';
    const lower = file.name.toLowerCase();
    if (!lower.endsWith('.csv') && !lower.endsWith('.json')) {
      return `Unsupported file type for "${file.name}". Please select a .csv or .json file.`;
    }
    if (file.size === 0) return 'Selected file is empty.';
    if (file.size > 250 * 1024 * 1024) {
      return 'File exceeds 250 MB browser limit. Use the Stream Local Multi-GB File panel below.';
    }
    return null;
  };

  const handleFilePick = (file) => {
    setError('');
    setStatusMessage('');
    const err = validateClientFile(file);
    if (err) {
      setSelectedFile(null);
      setError(err);
      return;
    }
    setSelectedFile(file);
  };

  const handleDrop = (e) => {
    e.preventDefault();
    setDragActive(false);
    const file = e.dataTransfer?.files?.[0];
    if (file) handleFilePick(file);
  };

  const handleUploadAndAnalyze = async () => {
    const err = validateClientFile(selectedFile);
    if (err) {
      setError(err);
      return;
    }
    setError('');
    setStatusMessage('');
    setUploadWarnings([]);
    setUploading(true);
    setProgress(0);

    try {
      const upRes = await MediRateAPI.uploadFile(selectedFile, {
        isSynthetic,
        notes,
        filterCodes,
        onUploadProgress: (evt) => {
          if (evt.total) setProgress(Math.round((evt.loaded * 100) / evt.total));
        },
      });
      setUploading(false);
      setProgress(100);

      const warnings = [...(upRes.warnings || [])];
      if (upRes.missing_required_fields?.length > 0) {
        setUploadWarnings(warnings);
        setStatusMessage(upRes.message);
        onDataChanged(upRes.dataset_id);
        await loadPreview(upRes.dataset_id, 'raw');
        return;
      }

      setProcessing(true);
      const prepRes = await MediRateAPI.preprocess({ dataset_id: upRes.dataset_id });
      const detRes = await MediRateAPI.detectAnomalies({ dataset_id: upRes.dataset_id });
      setProcessing(false);

      setUploadWarnings([...warnings, ...(prepRes.warnings || [])]);
      setStatusMessage(`${prepRes.message} ${detRes.message}`);
      setSelectedFile(null);
      setNotes('');
      if (fileInputRef.current) fileInputRef.current.value = '';
      setPreviewView('processed');
      onDataChanged(upRes.dataset_id);
      await loadPreview(upRes.dataset_id, 'processed');
    } catch (apiErr) {
      setUploading(false);
      setProcessing(false);
      setError(extractErrorMessage(apiErr));
    }
  };

  const handleStreamLocal = async () => {
    if (!localPath.trim()) {
      setError('Enter the absolute path to a local CSV or JSON MRF file.');
      return;
    }
    setError('');
    setStatusMessage('');
    setUploadWarnings([]);
    setStreamingLocal(true);
    try {
      const codes = localFilterCodes
        .split(',')
        .map((s) => s.trim())
        .filter(Boolean);
      const res = await MediRateAPI.ingestLocal({
        file_path: localPath.trim(),
        filter_codes: codes.length > 0 ? codes : null,
        run_pipeline: true,
      });
      setUploadWarnings([
        ...(res.upload?.warnings || []),
        ...(res.preprocess?.warnings || []),
      ]);
      setStatusMessage(
        `${res.upload?.message || ''} ${res.preprocess?.message || ''} ${res.detection?.message || ''}`
      );
      setPreviewView('processed');
      onDataChanged(res.dataset_id);
      await loadPreview(res.dataset_id, 'processed');
    } catch (err) {
      setError(extractErrorMessage(err));
    } finally {
      setStreamingLocal(false);
    }
  };

  const handleLoadSample = async (type = 'ps2') => {
    setError('');
    setStatusMessage('');
    setLoadingSample(true);
    try {
      const res = type === 'ps2' ? await MediRateAPI.loadPs2Sample() : await MediRateAPI.loadSample();
      setUploadWarnings(res.preprocess?.warnings || []);
      setStatusMessage(
        `Loaded ${type === 'ps2' ? 'PS2 Top-DRG' : 'Basic CPT'} demo (#${res.dataset_id}). ${res.preprocess.message} ${res.detection.message}`
      );
      setPreviewView('processed');
      onDataChanged(res.dataset_id);
      await loadPreview(res.dataset_id, 'processed');
    } catch (err) {
      setError(extractErrorMessage(err));
    } finally {
      setLoadingSample(false);
    }
  };

  const ds = preview?.dataset;
  const qs = preview?.quality_summary || {};
  const previewRows = preview?.rows || [];
  const previewCols = previewRows.length > 0 ? Object.keys(previewRows[0]) : [];

  return (
    <div className="space-y-6">
      {/* Upload Card */}
      <div className="card p-6">
        <div className="flex flex-wrap items-start justify-between gap-4 mb-5">
          <div>
            <h3 className="text-base font-semibold text-navy-900">
              Upload Hospital Machine-Readable File (MRF)
            </h3>
            <p className="text-xs text-slate-500 mt-1">
              Chunked streaming ingestion for CSV and JSON (CMS v2.x &amp; v3.0 2026 allowed-amount fields). Up to 250 MB via browser.
            </p>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <a
              href={MediRateAPI.getSampleDownloadUrl('ps2')}
              className="inline-flex items-center gap-1.5 rounded-lg border border-slate-300 bg-white px-3 py-2 text-xs font-semibold text-slate-700 hover:bg-slate-50"
            >
              <Download className="h-3.5 w-3.5" />
              <span>PS2 Sample CSV</span>
            </a>
            <button
              onClick={() => handleLoadSample('basic')}
              disabled={loadingSample}
              className="inline-flex items-center gap-1.5 rounded-lg border border-slate-300 bg-white px-3 py-2 text-xs font-semibold text-slate-700 hover:bg-slate-50 disabled:opacity-60"
            >
              <span>Load Basic CPT Demo</span>
            </button>
            <button
              onClick={() => handleLoadSample('ps2')}
              disabled={loadingSample || uploading || processing}
              className="inline-flex items-center gap-1.5 rounded-lg bg-navy-900 px-3 py-2 text-xs font-semibold text-white hover:bg-navy-800 disabled:opacity-60"
            >
              {loadingSample ? (
                <Loader2 className="h-3.5 w-3.5 animate-spin" />
              ) : (
                <Sparkles className="h-3.5 w-3.5" />
              )}
              <span>Load PS2 Top-DRG Demo</span>
            </button>
          </div>
        </div>

        {/* Dropzone */}
        <div
          onDragOver={(e) => {
            e.preventDefault();
            setDragActive(true);
          }}
          onDragLeave={() => setDragActive(false)}
          onDrop={handleDrop}
          onClick={() => fileInputRef.current?.click()}
          className={`cursor-pointer rounded-xl border-2 border-dashed p-7 text-center transition-colors ${
            dragActive
              ? 'border-teal-500 bg-teal-50'
              : 'border-slate-300 bg-slate-50/70 hover:border-teal-500 hover:bg-teal-50/30'
          }`}
        >
          <input
            ref={fileInputRef}
            type="file"
            accept=".csv,.json"
            className="hidden"
            onChange={(e) => handleFilePick(e.target.files?.[0])}
          />
          <div className="mx-auto h-11 w-11 rounded-full bg-white border border-slate-200 flex items-center justify-center text-teal-600 shadow-sm">
            {selectedFile ? (
              selectedFile.name.toLowerCase().endsWith('.json') ? (
                <FileJson className="h-5 w-5" />
              ) : (
                <FileSpreadsheet className="h-5 w-5" />
              )
            ) : (
              <UploadCloud className="h-5 w-5" />
            )}
          </div>
          {selectedFile ? (
            <div className="mt-2.5">
              <p className="text-sm font-semibold text-navy-900">{selectedFile.name}</p>
              <p className="text-xs text-slate-500">
                {(selectedFile.size / 1024).toFixed(1)} KB — click to change
              </p>
            </div>
          ) : (
            <div className="mt-2.5">
              <p className="text-sm font-semibold text-navy-900">
                Drop your CSV or JSON MRF file here, or click to browse
              </p>
              <p className="text-xs text-slate-500 mt-0.5">
                Supports case_rate, per_diem, percent_of_charges, gross/cash, and 2026 median/p10/p90 allowed amounts
              </p>
            </div>
          )}
        </div>

        {/* Options & Submit */}
        <div className="mt-4 flex flex-col lg:flex-row lg:items-center justify-between gap-4">
          <div className="flex flex-wrap items-center gap-3">
            <label className="inline-flex items-center gap-2 text-xs text-slate-700 cursor-pointer">
              <input
                type="checkbox"
                checked={isSynthetic}
                onChange={(e) => setIsSynthetic(e.target.checked)}
                className="rounded border-slate-300 text-teal-600 focus:ring-teal-500"
              />
              <span>Synthetic data</span>
            </label>
            <input
              type="text"
              value={filterCodes}
              onChange={(e) => setFilterCodes(e.target.value)}
              placeholder="Optional filter codes (e.g. 871,470,291,064)"
              className="rounded-lg border border-slate-300 px-3 py-1.5 text-xs text-slate-700 focus:border-teal-600 focus:outline-none w-60"
            />
            <input
              type="text"
              value={notes}
              onChange={(e) => setNotes(e.target.value)}
              placeholder="Optional notes..."
              className="rounded-lg border border-slate-300 px-3 py-1.5 text-xs text-slate-700 focus:border-teal-600 focus:outline-none w-48"
            />
          </div>

          <button
            onClick={handleUploadAndAnalyze}
            disabled={!selectedFile || uploading || processing}
            className="inline-flex items-center justify-center gap-2 rounded-lg bg-teal-600 px-5 py-2.5 text-sm font-semibold text-white hover:bg-teal-700 disabled:opacity-50"
          >
            {uploading || processing ? (
              <Loader2 className="h-4 w-4 animate-spin" />
            ) : (
              <Play className="h-4 w-4" />
            )}
            <span>
              {uploading
                ? `Uploading (${progress}%)...`
                : processing
                ? 'Normalizing & Detecting...'
                : 'Stream Upload & Analyze'}
            </span>
          </button>
        </div>

        {(uploading || processing) && (
          <div className="mt-4">
            <div className="h-2 w-full bg-slate-200 rounded-full overflow-hidden">
              <div
                className={`h-full bg-teal-600 transition-all duration-300 ${
                  processing ? 'w-full animate-pulse' : ''
                }`}
                style={!processing ? { width: `${progress}%` } : undefined}
              />
            </div>
          </div>
        )}

        {error && (
          <div className="mt-4 rounded-lg border border-rose-200 bg-rose-50 px-4 py-3 flex items-start gap-2.5 text-xs text-rose-800">
            <AlertCircle className="h-4 w-4 text-rose-600 shrink-0 mt-0.5" />
            <span>{error}</span>
          </div>
        )}

        {statusMessage && (
          <div className="mt-4 rounded-lg border border-teal-200 bg-teal-50 px-4 py-3 flex flex-wrap items-start justify-between gap-2 text-xs text-teal-900">
            <div className="flex items-start gap-2.5">
              <CheckCircle2 className="h-4 w-4 text-teal-600 shrink-0 mt-0.5" />
              <span>{statusMessage}</span>
            </div>
            <button
              onClick={() => onNavigate('dashboard')}
              className="font-semibold text-teal-700 underline hover:text-teal-900"
            >
              View Dashboard
            </button>
          </div>
        )}

        {uploadWarnings.length > 0 && (
          <div className="mt-3 rounded-lg border border-amber-200 bg-amber-50 px-4 py-3 space-y-1 text-xs text-amber-900">
            <p className="font-semibold">Data Quality, Methodology &amp; Schema Notices:</p>
            <ul className="list-disc list-inside space-y-0.5">
              {uploadWarnings.map((w, i) => (
                <li key={i}>{w}</li>
              ))}
            </ul>
          </div>
        )}
      </div>

      {/* Multi-GB Local File Streaming Panel */}
      <div className="card p-5">
        <div className="flex items-center gap-2 mb-2">
          <HardDrive className="h-4 w-4 text-teal-600" />
          <h3 className="text-sm font-semibold text-navy-900">
            Stream Multi-GB Local MRF Directly From Disk (Laptop-Friendly)
          </h3>
        </div>
        <p className="text-xs text-slate-500 mb-3">
          For real multi-gigabyte hospital MRF files, enter a local path to stream-parse in 10,000-row chunks and filter directly to top MS-DRGs without loading the whole file into memory.
        </p>
        <div className="grid grid-cols-1 md:grid-cols-12 gap-3">
          <input
            type="text"
            value={localPath}
            onChange={(e) => setLocalPath(e.target.value)}
            placeholder="C:\data\hospital_mrf.csv"
            className="md:col-span-6 rounded-lg border border-slate-300 px-3 py-2 text-xs focus:border-teal-600 focus:outline-none"
          />
          <input
            type="text"
            value={localFilterCodes}
            onChange={(e) => setLocalFilterCodes(e.target.value)}
            placeholder="Top MS-DRG filter codes"
            className="md:col-span-4 rounded-lg border border-slate-300 px-3 py-2 text-xs focus:border-teal-600 focus:outline-none"
          />
          <button
            onClick={handleStreamLocal}
            disabled={streamingLocal}
            className="md:col-span-2 inline-flex items-center justify-center gap-1.5 rounded-lg bg-navy-900 px-4 py-2 text-xs font-semibold text-white hover:bg-navy-800 disabled:opacity-60"
          >
            {streamingLocal && <Loader2 className="h-3.5 w-3.5 animate-spin" />}
            <span>Stream Ingest</span>
          </button>
        </div>
      </div>

      {/* Data Quality Summary & Column Mapping */}
      {ds && (
        <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
          <div className="card p-5">
            <div className="flex items-center justify-between mb-3">
              <h3 className="text-sm font-semibold text-navy-900">
                Data Quality &amp; Normalization — {ds.filename}
              </h3>
              <span className="rounded-full bg-navy-900/10 px-2.5 py-0.5 text-[11px] font-mono font-semibold text-navy-900">
                {ds.schema_version}
              </span>
            </div>
            <div className="grid grid-cols-2 sm:grid-cols-4 gap-3 mb-3">
              <div className="rounded-lg bg-slate-50 border border-slate-200 p-3">
                <p className="text-[11px] text-slate-500 font-medium">Raw Rows</p>
                <p className="text-lg font-bold text-navy-900">{formatNumber(ds.raw_row_count)}</p>
              </div>
              <div className="rounded-lg bg-teal-50 border border-teal-200 p-3">
                <p className="text-[11px] text-teal-700 font-medium">Valid Clean</p>
                <p className="text-lg font-bold text-teal-800">{formatNumber(ds.valid_row_count)}</p>
              </div>
              <div className="rounded-lg bg-amber-50 border border-amber-200 p-3">
                <p className="text-[11px] text-amber-700 font-medium">Duplicates</p>
                <p className="text-lg font-bold text-amber-800">{formatNumber(ds.duplicate_count)}</p>
              </div>
              <div className="rounded-lg bg-rose-50 border border-rose-200 p-3">
                <p className="text-[11px] text-rose-700 font-medium">Invalid Excl.</p>
                <p className="text-lg font-bold text-rose-800">{formatNumber(ds.excluded_count)}</p>
              </div>
            </div>
            <div className="grid grid-cols-3 gap-2 mb-3">
              <div className="rounded-lg bg-slate-50 border border-slate-200 px-3 py-2 text-xs">
                <span className="text-slate-500">$/Case Converted:</span>{' '}
                <strong className="text-teal-700">{ds.methodology_converted_count || 0}</strong>
              </div>
              <div className="rounded-lg bg-slate-50 border border-slate-200 px-3 py-2 text-xs">
                <span className="text-slate-500">Ghost Rates:</span>{' '}
                <strong className="text-slate-900">{ds.ghost_rate_count || 0}</strong>
              </div>
              <div className="rounded-lg bg-slate-50 border border-slate-200 px-3 py-2 text-xs">
                <span className="text-slate-500">APR-DRG Mix-ups:</span>{' '}
                <strong className="text-indigo-700">{ds.code_mixup_count || 0}</strong>
              </div>
            </div>

            {qs.methodology_counts && Object.keys(qs.methodology_counts).length > 0 && (
              <div className="text-xs text-slate-600 flex flex-wrap gap-2">
                {Object.entries(qs.methodology_counts).map(([m, c]) => (
                  <span
                    key={m}
                    className="rounded-full bg-teal-50 border border-teal-200 px-2.5 py-0.5 text-[11px] text-teal-800"
                  >
                    {formatLabel(m)}: <strong>{c}</strong>
                  </span>
                ))}
              </div>
            )}
          </div>

          <div className="card p-5">
            <h3 className="text-sm font-semibold text-navy-900 mb-3">Automatic Column Mapping</h3>
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-2 max-h-56 overflow-y-auto">
              {Object.entries(ds.column_mapping || {}).map(([std, src]) => (
                <div
                  key={std}
                  className="flex items-center justify-between rounded-lg bg-slate-50 border border-slate-200 px-3 py-1.5 text-xs"
                >
                  <span className="font-mono font-medium text-navy-900">{std}</span>
                  <span className="text-slate-400 px-1">←</span>
                  <span className="font-mono text-teal-700 truncate max-w-[120px]" title={src}>
                    {src}
                  </span>
                </div>
              ))}
            </div>
          </div>
        </div>
      )}

      {/* Preview Table */}
      {ds && (
        <div className="card overflow-hidden">
          <div className="px-5 py-4 border-b border-slate-200 flex flex-wrap items-center justify-between gap-3">
            <div>
              <h3 className="text-sm font-semibold text-navy-900">Data Preview</h3>
              <p className="text-xs text-slate-500">
                Showing {previewRows.length} of {formatNumber(preview?.total_rows || 0)} records
              </p>
            </div>
            <div className="inline-flex rounded-lg border border-slate-200 bg-slate-100 p-0.5">
              {[
                { id: 'processed', label: 'Processed' },
                { id: 'ghost', label: 'Ghost / Mix-ups' },
                { id: 'excluded', label: 'Excluded / Dup' },
                { id: 'raw', label: 'Original Raw' },
              ].map((tab) => (
                <button
                  key={tab.id}
                  onClick={() => setPreviewView(tab.id)}
                  className={`px-3 py-1 text-xs font-semibold rounded-md transition-colors ${
                    previewView === tab.id
                      ? 'bg-white text-navy-900 shadow-sm'
                      : 'text-slate-600 hover:text-navy-900'
                  }`}
                >
                  {tab.label}
                </button>
              ))}
            </div>
          </div>

          {previewLoading ? (
            <div className="p-10 text-center text-sm text-slate-500 flex items-center justify-center gap-2">
              <Loader2 className="h-4 w-4 animate-spin text-teal-600" />
              Loading preview rows...
            </div>
          ) : previewRows.length === 0 ? (
            <div className="p-10 text-center text-sm text-slate-500">No records in this view.</div>
          ) : (
            <div className="overflow-x-auto max-h-[420px]">
              <table className="min-w-full">
                <thead className="sticky top-0 z-10">
                  <tr>
                    {previewCols.map((col) => (
                      <th key={col} className="table-header-cell">
                        {col}
                      </th>
                    ))}
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {previewRows.map((row, idx) => (
                    <tr key={idx} className="hover:bg-slate-50/70">
                      {previewCols.map((col) => (
                        <td key={col} className="table-cell whitespace-nowrap text-xs">
                          {row[col] === null || row[col] === undefined || row[col] === ''
                            ? '—'
                            : String(row[col])}
                        </td>
                      ))}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>
      )}
    </div>
  );
}
