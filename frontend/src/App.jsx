import React, { useCallback, useEffect, useState } from 'react';
import { Layout } from './components/Layout';
import { DashboardPage } from './pages/DashboardPage';
import { UploadPage } from './pages/UploadPage';
import { BenchmarkPage } from './pages/BenchmarkPage';
import { AnomaliesPage } from './pages/AnomaliesPage';
import { CmsDatabasePage } from './pages/CmsDatabasePage';
import { ReportsPage } from './pages/ReportsPage';
import { MediRateAPI } from './services/api';

export function App() {
  const [activePage, setActivePage] = useState('dashboard');
  const [datasets, setDatasets] = useState([]);
  const [activeDatasetId, setActiveDatasetId] = useState(null);
  const [anonymize, setAnonymize] = useState(false);
  const [refreshKey, setRefreshKey] = useState(0);

  const fetchDatasets = useCallback(async (preferredId) => {
    try {
      const list = await MediRateAPI.listDatasets();
      setDatasets(list || []);
      if (preferredId) {
        setActiveDatasetId(preferredId);
      } else if (list?.length > 0) {
        setActiveDatasetId((curr) =>
          curr && list.some((d) => d.id === curr) ? curr : list[0].id
        );
      } else {
        setActiveDatasetId(null);
      }
    } catch {
      // Child pages render API error states
    }
  }, []);

  useEffect(() => {
    fetchDatasets();
  }, [fetchDatasets]);

  const handleDataChanged = useCallback(
    (newDatasetId) => {
      fetchDatasets(newDatasetId);
      setRefreshKey((k) => k + 1);
    },
    [fetchDatasets]
  );

  const handleRefresh = useCallback(() => {
    fetchDatasets(activeDatasetId);
    setRefreshKey((k) => k + 1);
  }, [fetchDatasets, activeDatasetId]);

  return (
    <Layout
      activePage={activePage}
      onNavigate={setActivePage}
      datasets={datasets}
      activeDatasetId={activeDatasetId}
      onSelectDataset={(id) => {
        setActiveDatasetId(id);
        setRefreshKey((k) => k + 1);
      }}
      anonymize={anonymize}
      onToggleAnonymize={() => setAnonymize((v) => !v)}
      onRefresh={handleRefresh}
    >
      {activePage === 'dashboard' && (
        <DashboardPage
          datasetId={activeDatasetId}
          anonymize={anonymize}
          refreshKey={refreshKey}
          onNavigate={setActivePage}
          onDataChanged={handleDataChanged}
        />
      )}
      {activePage === 'upload' && (
        <UploadPage
          datasetId={activeDatasetId}
          onDataChanged={handleDataChanged}
          onNavigate={setActivePage}
        />
      )}
      {activePage === 'benchmark' && (
        <BenchmarkPage
          datasetId={activeDatasetId}
          anonymize={anonymize}
          refreshKey={refreshKey}
          onNavigate={setActivePage}
        />
      )}
      {activePage === 'anomalies' && (
        <AnomaliesPage
          datasetId={activeDatasetId}
          anonymize={anonymize}
          refreshKey={refreshKey}
          onNavigate={setActivePage}
          onDataChanged={handleDataChanged}
        />
      )}
      {activePage === 'cmsdb' && (
        <CmsDatabasePage
          onDataChanged={handleDataChanged}
          onNavigate={setActivePage}
        />
      )}
      {activePage === 'reports' && (
        <ReportsPage
          datasetId={activeDatasetId}
          anonymize={anonymize}
          refreshKey={refreshKey}
          onNavigate={setActivePage}
        />
      )}
    </Layout>
  );
}

export default App;
