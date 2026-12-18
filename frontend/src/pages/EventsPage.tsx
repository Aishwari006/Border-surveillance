import { useEffect, useState } from 'react';
import { Activity, Filter, Search, ShieldAlert } from 'lucide-react';
import { api, formatDate, formatTimecode, titleCase } from '../lib/api';
import type { EventRecord, Page } from '../lib/types';
import { Panel } from '../components/Panel';
import { StatusPill } from '../components/StatusPill';
import { Loading } from '../components/Loading';
import { EmptyState } from '../components/EmptyState';

export function EventsPage() {
  const [data, setData] = useState<Page<EventRecord> | null>(null);
  const [severity, setSeverity] = useState('');
  const [eventType, setEventType] = useState('');
  const [search, setSearch] = useState('');
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const load = async () => {
    setLoading(true);
    try { const params = new URLSearchParams({ limit: '200' }); if (severity) params.set('severity', severity); if (eventType) params.set('event_type', eventType); const result = await api<Page<EventRecord>>(`/events?${params}`); setData(result); setError(''); }
    catch (e) { setError(e instanceof Error ? e.message : 'Unable to load events.'); }
    finally { setLoading(false); }
  };
  useEffect(() => { void load(); const timer = window.setInterval(() => { void load(); }, 15000); return () => window.clearInterval(timer); }, [severity, eventType]);
  const items = (data?.items || []).filter((event) => `${event.event_type} ${event.camera_key || ''} ${event.zone_name_snapshot || ''} ${event.class_name || ''} ${event.registration_number || ''}`.toLowerCase().includes(search.toLowerCase()));
  const uniqueTypes = Array.from(new Set(data?.items.map((e) => e.event_type) || []));

  return <div className="page-stack"><section className="page-heading"><div><div className="eyebrow">SECURITY OBSERVATIONS</div><h1>Event intelligence</h1><p>Every persisted detector event, with its camera, zone, frame position, severity and source context.</p></div><div className="heading-icon"><Activity size={23} /></div></section>
    <Panel title="Event ledger" subtitle={`${data?.total ?? '—'} events available in the database`}>
      <div className="table-toolbar"><div className="search-box"><Search size={15} /><input value={search} onChange={(e) => setSearch(e.target.value)} placeholder="Search event, camera, zone, object or plate…" /></div><div className="filter-box"><Filter size={15} /><select value={severity} onChange={(e) => setSeverity(e.target.value)}><option value="">All severities</option><option value="critical">Critical</option><option value="high">High</option><option value="medium">Medium</option><option value="low">Low</option></select></div><div className="filter-box"><select value={eventType} onChange={(e) => setEventType(e.target.value)}><option value="">All event types</option>{uniqueTypes.map((type) => <option key={type} value={type}>{titleCase(type)}</option>)}</select></div></div>
      {error && <div className="error-banner compact">{error}</div>}
      {loading && !data ? <Loading /> : items.length === 0 ? <EmptyState title="No events match these filters" description="Try a different severity or event type." icon={<ShieldAlert size={22} />} /> : <div className="table-wrap"><table><thead><tr><th>Event</th><th>Camera / zone</th><th>Object</th><th>Severity</th><th>Video position</th><th>Recorded</th></tr></thead><tbody>{items.map((event) => <tr key={event.id}><td><strong>{titleCase(event.event_type)}</strong><span className="table-secondary">{event.event_source || event.source_model || 'Detector'} · {event.trigger_reason || 'No trigger detail supplied'}</span></td><td><strong>{event.camera_key || event.camera_id.slice(0, 8)}</strong><span className="table-secondary">{event.zone_name_snapshot || event.zone_key_snapshot || 'No zone'}{event.zone_type_snapshot ? ` · ${titleCase(event.zone_type_snapshot)}` : ''}</span></td><td>{event.class_name || '—'}{event.source_track_id != null && <span className="table-secondary">Track {event.source_track_id}</span>}{event.registration_number && <span className="table-secondary">{event.registration_number}</span>}</td><td><StatusPill value={event.severity} /></td><td>{event.frame_index != null ? `Frame ${event.frame_index}` : '—'}<span className="table-secondary">{formatTimecode(event.video_timestamp_ms)}</span></td><td className="nowrap">{formatDate(event.created_at)}</td></tr>)}</tbody></table></div>}
      {data && <div className="table-pagination">Showing {items.length} filtered events from {data.total.toLocaleString()} records. Results are limited to the first {data.limit} API records.</div>}
    </Panel>
  </div>;
}
