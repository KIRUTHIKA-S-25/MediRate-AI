import axios from 'axios';

const API_BASE_URL = import.meta.env.VITE_API_BASE_URL || '/api';

export const apiClient = axios.create({
  baseURL: API_BASE_URL,
  timeout: 120000,
});

export function extractErrorMessage(err) {
  if (err?.response?.data?.detail) {
    return typeof err.response.data.detail === 'string'
      ? err.response.data.detail
      : JSON.stringify(err.response.data.detail);
  }
  if (err?.message) {
    return err.message;
  }
  return 'An unexpected API error occurred.';
}

export const MediRateAPI = {
  health: () => apiClient.get('/health').then((r) => r.data),

  listDatasets: () => apiClient.get('/datasets').then((r) => r.data),

  getCmsReference: () => apiClient.get('/cms-reference').then((r) => r.data),

  getCmsStatus: () => apiClient.get('/cms/status').then((r) => r.data),

  importCmsCsv: (tableName, file, { dataYear = 'FY2025', filterStates = '', filterDrgs = '' } = {}) => {
    const formData = new FormData();
    formData.append('table_name', tableName);
    formData.append('file', file);
    formData.append('data_year', dataYear);
    if (filterStates) formData.append('filter_states', filterStates);
    if (filterDrgs) formData.append('filter_drgs', filterDrgs);
    return apiClient
      .post('/cms/import-csv', formData, { headers: { 'Content-Type': 'multipart/form-data' } })
      .then((r) => r.data);
  },

  syncCmsUrl: (payload) => apiClient.post('/cms/sync-url', payload).then((r) => r.data),

  loadRealCmsDataset: (payload = {}) =>
    apiClient.post('/load-real-cms', payload).then((r) => r.data),

  getTopDrgs: (params = {}) => apiClient.get('/top-drgs', { params }).then((r) => r.data),

  getPs2Charts: (params = {}) => apiClient.get('/ps2-charts', { params }).then((r) => r.data),

  updateDisposition: (anomalyId, payload) =>
    apiClient.patch(`/anomalies/${anomalyId}/disposition`, payload).then((r) => r.data),

  getDispositionHistory: (anomalyId) =>
    apiClient.get(`/anomalies/${anomalyId}/history`).then((r) => r.data),

  getDashboard: (params = {}) =>
    apiClient.get('/dashboard', { params }).then((r) => r.data),

  uploadFile: (file, { isSynthetic = false, notes = '', filterCodes = '', onUploadProgress } = {}) => {
    const formData = new FormData();
    formData.append('file', file);
    formData.append('is_synthetic', String(isSynthetic));
    if (notes) formData.append('notes', notes);
    if (filterCodes) formData.append('filter_codes', filterCodes);
    return apiClient
      .post('/upload', formData, {
        headers: { 'Content-Type': 'multipart/form-data' },
        onUploadProgress,
      })
      .then((r) => r.data);
  },

  ingestLocal: (payload) => apiClient.post('/ingest-local', payload).then((r) => r.data),

  loadSample: () => apiClient.post('/load-sample').then((r) => r.data),

  loadPs2Sample: () => apiClient.post('/load-ps2-sample').then((r) => r.data),

  getPreview: (params = {}) =>
    apiClient.get('/preview', { params }).then((r) => r.data),

  preprocess: (payload = {}) =>
    apiClient.post('/preprocess', payload).then((r) => r.data),

  getBenchmark: (params = {}) =>
    apiClient.get('/benchmark', { params }).then((r) => r.data),

  detectAnomalies: (payload = {}) =>
    apiClient.post('/detect-anomalies', payload).then((r) => r.data),

  getAnomalies: (params = {}) =>
    apiClient.get('/anomalies', { params }).then((r) => r.data),

  getSampleDownloadUrl: (dataset = 'ps2') => `${API_BASE_URL}/sample-data?dataset=${dataset}`,

  getReportDownloadUrl: (params = {}) => {
    const qs = new URLSearchParams();
    Object.entries(params).forEach(([key, val]) => {
      if (val !== undefined && val !== null && val !== '') {
        qs.append(key, String(val));
      }
    });
    const str = qs.toString();
    return `${API_BASE_URL}/report${str ? `?${str}` : ''}`;
  },
};
