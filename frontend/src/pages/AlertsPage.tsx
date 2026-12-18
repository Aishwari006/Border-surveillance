import { useEffect, useState } from 'react';
import { useSearchParams } from 'react-router-dom';
import { AlertOctagon, BellRing, CheckCircle2, ChevronRight, Filter, Search, ShieldCheck, X } from 'lucide-react';
import { api, formatDate, formatTimecode, titleCase } from '../lib/api';
import type { AlertRecord, Page } from '../lib/types';
import { Panel } from '../components/Panel';
import { StatusPill } from '../components/StatusPill';
import { Loading } from '../components/Loading';
import { EmptyState } from '../components/EmptyState';

type AlertDetail = AlertRecord & { related_events?: any[]; status_history?: any[] };
const validStatuses = ['new', 'acknowledged', 'investigating', 'resolved', 'dismissed'];

export function AlertsPage() {
  const [searchParams] = useSearchParams();
  const [data, setData] = useState<Page<AlertRecord> | null>(null);
  const [selected, setSelected] = useState<AlertDetail | null>(null);
  const [priority, setPriority] = useState('');
  const [status, setStatus] = useState('');
  const [search, setSearch] = useState('');
  const [loading, setLoading] = useState(true);
  const [detailLoading, setDetailLoading] = useState(false);
  const [error, setError] = useState('');
  const load = async () => {
    setLoading(true);
    try { const params = new URLSearchParams({ limit: '200' }); if (priority) params.set('priority', priority); if (status) params.set('status', status); const result = await api<Page<AlertRecord>>(`/alerts?${params}`); setData(result); setError(''); }
    catch (e) { setError(e instanceof Error ? e.message : 'Unable to load alerts.'); }
    finally { setLoading(false); }
  };
  useEffect(() => { void load(); const timer = window.setInterval(() => { void load(); }, 15000); return () => window.clearInterval(timer); }, [priority, status]);
  const open = async (id: string) => {
    setDetailLoading(true);
    try { const result = await api<AlertDetail>(`/alerts/${id}`); setSelected(result); }
    catch (e) { setError(e instanceof Error ? e.message : 'Unable to load alert details.'); }
    finally { setDetailLoading(false); }
  };
  useEffect(() => { const id = searchParams.get('selected'); if (id) void open(id); }, [searchParams]);
  const changeStatus = async (next: string) => {
    if (!selected) return;
    try {
      await api(`/alerts/${selected.id}/status`, { method: 'PATCH', body: JSON.stringify({ status: next, changed_by: 'dashboard-dev-operator', reason: `Status changed from dashboard to ${next}.`, change_metadata: { source: 'm10_dashboard' } }) });
      await open(selected.id); await load();
    } catch (e) { setError(e instanceof Error ? e.message : 'Unable to update alert status.'); }
  };
  const items = (data?.items || []).filter((alert) => `${alert.title} ${alert.cause || ''} ${alert.camera_key || ''} ${alert.zone_name_snapshot || ''}`.toLowerCase().includes(search.toLowerCase()));

  return <div className="page-stack"><section className="page-heading"><div><div className="eyebrow">OPERATOR RESPONSE</div><h1>Alert centre</h1><p>Prioritized security alerts with cause, related events, timestamps and an auditable review lifecycle.</p></div><div className="heading-icon danger"><BellRing size={23} /></div></section>
    <div className="alert-summary-row"><div><AlertOctagon size={17} /><strong>{data?.items.filter((a) => a.status === 'new' || a.status === 'acknowledged' || a.status === 'investigating').length ?? '—'}</strong><span>active in current result</span></div><div><ShieldCheck size={17} /><strong>{data?.items.filter((a) => a.status === 'resolved').length ?? '—'}</strong><span>resolved in current result</span></div><div><CheckCircle2 size={17} /><strong>{data?.total ?? '—'}</strong><span>total alerts stored</span></div></div>
    <Panel title="Alert queue" subtitle="Select an alert to inspect its cause and complete history.">
      <div className="table-toolbar"><div className="search-box"><Search size={15} /><input value={search} onChange={(e) => setSearch(e.target.value)} placeholder="Search title, cause, camera or zone…" /></div><div className="filter-box"><Filter size={15} /><select value={priority} onChange={(e) => setPriority(e.target.value)}><option value="">All priorities</option><option value="critical">Critical</option><option value="high">High</option><option value="medium">Medium</option><option value="low">Low</option></select></div><div className="filter-box"><select value={status} onChange={(e) => setStatus(e.target.value)}><option value="">All statuses</option>{validStatuses.map((value) => <option key={value} value={value}>{titleCase(value)}</option>)}</select></div></div>
      {error && <div className="error-banner compact">{error}</div>}
      {loading && !data ? <Loading /> : items.length === 0 ? <EmptyState title="No alerts found" description="No alerts match the current filters." icon={<CheckCircle2 size={22} />} /> : <div className="alert-list">{items.map((alert) => <button className="alert-list-card" key={alert.id} onClick={() => void open(alert.id)}><div className={`alert-priority-bar priority-${alert.priority}`} /><div className="alert-list-main"><div className="alert-list-title"><strong>{alert.title}</strong><StatusPill value={alert.priority} /></div><p>{alert.cause || alert.description || 'No cause description provided.'}</p><div className="alert-list-meta"><span>{alert.camera_key || alert.camera_id.slice(0, 8)} · {alert.zone_name_snapshot || alert.zone_key_snapshot || 'No zone'}</span><span>{formatDate(alert.created_at)}</span></div></div><div className="alert-list-side"><StatusPill value={alert.status} /><span>{alert.occurrence_count} occurrence(s)</span></div><ChevronRight size={17} /></button>)}</div>}
      {data && <div className="table-pagination">Showing {items.length} filtered alerts from {data.total.toLocaleString()} records.</div>}
    </Panel>

    {(selected || detailLoading) && <div className="drawer-backdrop" onClick={() => setSelected(null)}><aside className="detail-drawer" onClick={(e) => e.stopPropagation()}>{detailLoading && !selected ? <Loading label="Loading complete alert record…" /> : selected && <><div className="drawer-heading"><div><span className="eyebrow">ALERT DETAIL</span><h2>{selected.title}</h2><span className="drawer-id">{selected.id}</span></div><button className="icon-button" onClick={() => setSelected(null)}><X size={19} /></button></div><div className="drawer-badges"><StatusPill value={selected.priority} /><StatusPill value={selected.status} /></div><div className="alert-cause-card"><span>WHY THIS ALERT WAS GENERATED</span><strong>{selected.cause || 'Cause not provided.'}</strong><p>{selected.description}</p></div><div className="drawer-info-grid"><div><span>Camera</span><strong>{selected.camera_key || selected.camera_id}</strong></div><div><span>Zone</span><strong>{selected.zone_name_snapshot || selected.zone_key_snapshot || '—'}</strong></div><div><span>Zone type</span><strong>{titleCase(selected.zone_type_snapshot)}</strong></div><div><span>Occurrences</span><strong>{selected.occurrence_count}</strong></div><div><span>First video time</span><strong>{formatTimecode(selected.first_seen_video_ms)}</strong></div><div><span>Last video time</span><strong>{formatTimecode(selected.last_seen_video_ms)}</strong></div><div><span>Created</span><strong>{formatDate(selected.created_at)}</strong></div><div><span>Updated</span><strong>{formatDate(selected.updated_at)}</strong></div></div><div className="drawer-section"><h4>Related events ({selected.related_events?.length || 0})</h4>{(selected.related_events || []).map((event) => <div className="drawer-event" key={event.id}><strong>{titleCase(event.event_type)}</strong><span>{event.class_name || 'Object'} · Frame {event.frame_index ?? '—'} · {formatTimecode(event.video_timestamp_ms)}</span><small>{event.trigger_reason || event.event_source}</small></div>)}</div><div className="drawer-section"><h4>Status history</h4>{(selected.status_history || []).map((entry) => <div className="history-row" key={entry.id}><StatusPill value={entry.new_status} /><div><strong>{entry.changed_by || 'System'}</strong><span>{entry.reason || '—'}</span><small>{formatDate(entry.created_at)}</small></div></div>)}</div><div className="drawer-section"><h4>Update alert status</h4><div className="status-actions">{validStatuses.filter((value) => value !== selected.status).map((value) => <button className={`button ${value === 'resolved' ? 'button-primary' : 'button-quiet'}`} key={value} onClick={() => void changeStatus(value)}>{titleCase(value)}</button>)}</div><small className="field-hint">M10 development mode uses a placeholder operator identity. Real operator authentication and role-based permissions are required before production deployment.</small></div></>}</aside></div>}
  </div>;
}
