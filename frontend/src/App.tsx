import { BrowserRouter, Navigate, Route, Routes } from 'react-router-dom';
import { Layout } from './components/Layout';
import { OverviewPage } from './pages/OverviewPage';
import { UploadPage } from './pages/UploadPage';
import { AnalysesPage } from './pages/AnalysesPage';
import { AnalysisDetailPage } from './pages/AnalysisDetailPage';
import { CamerasPage } from './pages/CamerasPage';
import { EventsPage } from './pages/EventsPage';
import { AlertsPage } from './pages/AlertsPage';
import { AnalyticsPage } from './pages/AnalyticsPage';

export default function App() {
  return <BrowserRouter><Routes><Route element={<Layout />}>
    <Route path="/" element={<OverviewPage />} />
    <Route path="/upload" element={<UploadPage />} />
    <Route path="/analyses" element={<AnalysesPage />} />
    <Route path="/analyses/:runId" element={<AnalysisDetailPage />} />
    <Route path="/cameras" element={<CamerasPage />} />
    <Route path="/events" element={<EventsPage />} />
    <Route path="/alerts" element={<AlertsPage />} />
    <Route path="/analytics" element={<AnalyticsPage />} />
    <Route path="*" element={<Navigate to="/" replace />} />
  </Route></Routes></BrowserRouter>;
}
