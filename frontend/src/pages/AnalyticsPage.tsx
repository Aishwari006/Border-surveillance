import { useEffect, useState } from 'react';
import { Activity, AlertTriangle, BarChart3, Camera, Database, ShieldCheck, Video } from 'lucide-react';
import { Bar, BarChart, CartesianGrid, Cell, Pie, PieChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts';
import { api, formatDate, titleCase } from '../lib/api';
import type { DashboardOverview } from '../lib/types';
import { Panel } from '../components/Panel';
import { MetricCard } from '../components/MetricCard';
import { Loading } from '../components/Loading';
import { EmptyState } from '../components/EmptyState';

const palette = ['#5bd1bd', '#69a9ff', '#b18bff', '#f1b55f', '#e9798a', '#74c9e6'];
export function AnalyticsPage() {
  const [data, setData] = useState<DashboardOverview | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  useEffect(() => {
    let mounted = true;
    const load = async () => { try { const result = await api<DashboardOverview>('/dashboard/overview'); if (mounted) { setData(result); setError(''); } } catch (e) { if (mounted) setError(e instanceof Error ? e.message : 'Analytics unavailable.'); } finally { if (mounted) setLoading(false); } };
    void load(); const timer = window.setInterval(load, 15000); return () => { mounted = false; window.clearInterval(timer); };
  }, []);
  if (loading && !data) return <Loading label="Aggregating database analytics…" />;
  if (!data) return <div className="error-banner">{error || 'No analytics data available.'}</div>;
  const runData = Object.entries(data.metrics.runs_by_status || {}).map(([name, value]) => ({ name: titleCase(name), value }));
  const eventData = data.events_by_type || [];
  return <div className="page-stack"><section className="page-heading"><div><div className="eyebrow">SYSTEM PERFORMANCE & SECURITY TRENDS</div><h1>Analytics</h1><p>Operational metrics and event distributions calculated from persisted PostgreSQL records.</p></div><div className="heading-icon"><BarChart3 size={24} /></div></section>
    {error && <div className="inline-warning">Refresh failed. Showing the last successful analytics response.</div>}
    <div className="metrics-grid"><MetricCard label="Detection observations" value={data.metrics.total_detections} hint="Stored in analysis runs" icon={Database} tone="cyan" /><MetricCard label="Security events" value={data.metrics.total_events} hint="All event types" icon={Activity} tone="violet" /><MetricCard label="Open alerts" value={data.metrics.open_alerts} hint={`${data.metrics.critical_open_alerts} critical open`} icon={AlertTriangle} tone="rose" /><MetricCard label="Completed analyses" value={data.metrics.runs_by_status.completed || 0} hint={`${data.metrics.runs_by_status.failed || 0} failed runs`} icon={ShieldCheck} tone="amber" /></div>
    <div className="content-grid content-grid-wide"><Panel title="Events by category" subtitle="Most frequent event types in the event table">{eventData.length === 0 ? <EmptyState title="No event data" description="Event categories appear after processing generates events." /> : <ResponsiveContainer width="100%" height={300}><BarChart data={eventData} layout="vertical" margin={{ top: 6, right: 18, left: 24, bottom: 6 }}><CartesianGrid strokeDasharray="3 3" stroke="#20354a" horizontal={false} /><XAxis type="number" allowDecimals={false} tick={{ fill: '#8197ab', fontSize: 11 }} axisLine={false} tickLine={false} /><YAxis type="category" dataKey="name" width={155} tick={{ fill: '#a9bac9', fontSize: 11 }} axisLine={false} tickLine={false} tickFormatter={titleCase} /><Tooltip contentStyle={{ background: '#101f30', border: '1px solid #294057', borderRadius: 10, color: '#eaf3fb' }} /><Bar dataKey="value" fill="#62cdbb" radius={[0, 6, 6, 0]} /></BarChart></ResponsiveContainer>}</Panel>
      <Panel title="Analysis run outcomes" subtitle="Current distribution of run states">{runData.length === 0 ? <EmptyState title="No analysis runs" description="Run outcomes will appear after videos are submitted." /> : <div className="analytics-donut"><ResponsiveContainer width="100%" height={260}><PieChart><Pie data={runData} dataKey="value" nameKey="name" innerRadius={65} outerRadius={100} paddingAngle={3} stroke="none">{runData.map((r, i) => <Cell key={r.name} fill={palette[i % palette.length]} />)}</Pie><Tooltip contentStyle={{ background: '#101f30', border: '1px solid #294057', borderRadius: 10, color: '#eaf3fb' }} /></PieChart></ResponsiveContainer><div className="analytics-legend">{runData.map((r, i) => <div key={r.name}><i style={{ background: palette[i % palette.length] }} /><span>{r.name}</span><b>{r.value}</b></div>)}</div></div>}</Panel>
    </div>
    <div className="content-grid content-grid-wide"><Panel title="Alert priority distribution" subtitle="All alert records, grouped by priority">{data.alerts_by_priority.length === 0 ? <EmptyState title="No alerts yet" description="Alert priorities appear when the event engine creates alerts." /> : <ResponsiveContainer width="100%" height={250}><BarChart data={data.alerts_by_priority} margin={{ top: 10, right: 12, left: -20, bottom: 5 }}><CartesianGrid strokeDasharray="3 3" stroke="#20354a" vertical={false} /><XAxis dataKey="name" tick={{ fill: '#8fa5b9', fontSize: 11 }} axisLine={false} tickLine={false} /><YAxis allowDecimals={false} tick={{ fill: '#8197ab', fontSize: 11 }} axisLine={false} tickLine={false} /><Tooltip contentStyle={{ background: '#101f30', border: '1px solid #294057', borderRadius: 10, color: '#eaf3fb' }} /><Bar dataKey="value" radius={[6, 6, 0, 0]}>{data.alerts_by_priority.map((row) => <Cell key={row.name} fill={row.name === 'critical' ? '#ed7180' : row.name === 'high' ? '#e7a45e' : row.name === 'medium' ? '#62b5d5' : '#58c4ac'} />)}</Bar></BarChart></ResponsiveContainer>}</Panel>
      <Panel title="Data freshness" subtitle="When the overview metrics were last calculated"><div className="freshness-card"><div className="freshness-icon"><Database size={24} /></div><strong>{formatDate(data.generated_at)}</strong><span>Server-generated dashboard snapshot</span><div className="freshness-stats"><div><Camera size={15} /><b>{data.metrics.enabled_cameras}</b><span>enabled cameras</span></div><div><Video size={15} /><b>{data.metrics.total_runs}</b><span>analysis runs</span></div></div></div></Panel>
    </div>
    <div className="data-footnote"><Database size={13} /> These are aggregate counts returned by GET /api/v1/dashboard/overview at {formatDate(data.generated_at)}.</div>
  </div>;
}
