import { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { ArrowUpRight, FileVideo, Filter, Search, Video } from 'lucide-react';
import { api, formatDate, formatDuration, formatBytes, titleCase } from '../lib/api';
import type { AnalysisRun, Page } from '../lib/types';
import { Panel } from '../components/Panel';
import { StatusPill } from '../components/StatusPill';
import { Loading } from '../components/Loading';
import { EmptyState } from '../components/EmptyState';

export function AnalysesPage() {
  const [data, setData] = useState<Page<AnalysisRun> | null>(null);
  const [status, setStatus] = useState('');
  const [search, setSearch] = useState('');
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const load = async () => {
    setLoading(true);
    try { const result = await api<Page<AnalysisRun>>(`/analysis-runs?limit=100${status ? `&status=${status}` : ''}`); setData(result); setError(''); }
    catch (e) { setError(e instanceof Error ? e.message : 'Unable to load analysis runs.'); }
    finally { setLoading(false); }
  };
  useEffect(() => { void load(); const timer = window.setInterval(() => { void load(); }, 12000); return () => window.clearInterval(timer); }, [status]);
  const items = (data?.items || []).filter((run) => `${run.source_video_filename || ''} ${run.id} ${run.worker_id || ''}`.toLowerCase().includes(search.toLowerCase()));

  return <div className="page-stack">
    <section className="page-heading"><div><div className="eyebrow">VIDEO INTELLIGENCE</div><h1>Analysis runs</h1><p>Track every submitted video, its processing lifecycle, model results and persisted outputs.</p></div><Link className="button button-primary" to="/upload"><Video size={16} /> New analysis</Link></section>
    <Panel title="Processing history" subtitle={`${data?.total ?? '—'} total analysis runs stored in PostgreSQL`}>
      <div className="table-toolbar"><div className="search-box"><Search size={15} /><input placeholder="Search filename, run ID or worker…" value={search} onChange={(e) => setSearch(e.target.value)} /></div><div className="filter-box"><Filter size={15} /><select value={status} onChange={(e) => setStatus(e.target.value)}><option value="">All statuses</option><option value="queued">Queued</option><option value="running">Running</option><option value="completed">Completed</option><option value="failed">Failed</option><option value="cancelled">Cancelled</option></select></div><button className="button button-quiet" onClick={() => void load()}>Refresh</button></div>
      {error && <div className="error-banner compact">{error}</div>}
      {loading && !data ? <Loading /> : items.length === 0 ? <EmptyState title="No matching analysis runs" description="Upload a video or adjust the selected filters." icon={<FileVideo size={22} />} /> : <div className="table-wrap"><table className="data-table"><thead><tr><th>Source video</th><th>Run ID</th><th>Status</th><th>Video details</th><th>Processing time</th><th>Submitted</th><th /></tr></thead><tbody>{items.map((run) => <tr key={run.id}><td><div className="table-entity"><div className="entity-icon"><FileVideo size={16} /></div><div><strong>{run.source_video_filename || 'Unknown video'}</strong><span>{run.trigger_type || 'manual'} · {run.worker_id || 'Worker pending'}</span></div></div></td><td><code className="id-code">{run.id.slice(0, 8)}…</code></td><td><StatusPill value={run.status} /></td><td><span>{run.total_frames ? `${run.total_frames.toLocaleString()} frames` : 'Frames pending'}</span><span className="table-secondary">{run.fps ? `${run.fps} FPS` : 'FPS n/a'} · {formatBytes(run.source_video_size_bytes)}</span></td><td>{formatDuration(run.processing_duration_ms)}</td><td className="nowrap">{formatDate(run.created_at)}</td><td><Link className="icon-button row-open" to={`/analyses/${run.id}`} aria-label="Open analysis"><ArrowUpRight size={16} /></Link></td></tr>)}</tbody></table></div>}
    </Panel>
  </div>;
}
