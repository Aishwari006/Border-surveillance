import { useCallback, useEffect, useMemo, useState } from 'react';
import { Link, useParams } from 'react-router-dom';
import { Activity, AlertCircle, ArrowLeft, CheckCircle2, Clock3, Database, Eye, FileVideo, Gauge, Layers3, RefreshCw, ScanEye, ShieldAlert, SkipForward, Timer, Video, XCircle } from 'lucide-react';
import { api, formatBytes, formatDate, formatDuration, formatTimecode, titleCase } from '../lib/api';
import type { AlertRecord, AnalysisRun, AnalysisStep, EventRecord, Page } from '../lib/types';
import { Panel } from '../components/Panel';
import { StatusPill } from '../components/StatusPill';
import { Loading } from '../components/Loading';
import { EmptyState } from '../components/EmptyState';
import { MediaPreviewModal } from '../components/MediaPreviewModal';

type Detection = {
  raw_payload: any; id: number; class_name: string; global_class_id: number; source_model: string; confidence: number; frame_index: number; video_timestamp_ms: number; bbox_xyxy: number[]; registration_number?: string | null; ocr_confidence?: number | null 
};
type Track = { id: string; tracker_track_id: number; class_name: string; global_class_id: number; source_model: string; first_seen_frame?: number; last_seen_frame?: number; best_registration_number?: string | null; summary?: Record<string, any> };
type Occupancy = { id: number; zone_key: string; zone_name_snapshot: string; zone_type_snapshot: string; frame_index: number; person_count: number; vehicle_count: number; occupied: boolean; vehicles?: any[] };
type MediaAsset = { id: string; asset_type: string; storage_provider: string; original_filename?: string; size_bytes?: number; content_type?: string; frame_index?: number | null; video_timestamp_ms?: number | null; width?: number | null; height?: number | null };
type Anomaly = { binary_prediction: string; normal_score?: number | null; suspicious_score?: number | null; stage2_status: string; stage2_predicted_category?: string | null; stage2_confidence?: number | null; stage2_probabilities?: Record<string, number>; sampled_frames?: number; source_total_frames?: number };

type Tab = 'steps' | 'detections' | 'tracks' | 'occupancy' | 'events' | 'anomaly' | 'media';
const tabs: { key: Tab; label: string; icon: typeof Activity }[] = [
  { key: 'steps', label: 'Processing steps', icon: Layers3 }, { key: 'detections', label: 'Detections', icon: ScanEye },
  { key: 'tracks', label: 'Tracks', icon: Activity }, { key: 'occupancy', label: 'Zone occupancy', icon: Gauge },
  { key: 'events', label: 'Events', icon: ShieldAlert }, { key: 'anomaly', label: 'Anomaly analysis', icon: AlertCircle },
  { key: 'media', label: 'Media & evidence', icon: FileVideo },
];

export function AnalysisDetailPage() {
  const { runId = '' } = useParams();
  const [run, setRun] = useState<AnalysisRun | null>(null);
  const [steps, setSteps] = useState<AnalysisStep[]>([]);
  const [detections, setDetections] = useState<Detection[]>([]);
  const [detectionTotal, setDetectionTotal] = useState(0);
  const [tracks, setTracks] = useState<Track[]>([]);
  const [trackTotal, setTrackTotal] = useState(0);
  const [occupancy, setOccupancy] = useState<Occupancy[]>([]);
  const [events, setEvents] = useState<EventRecord[]>([]);
  const [anomaly, setAnomaly] = useState<Anomaly | null>(null);
  const [media, setMedia] = useState<MediaAsset[]>([]);
  const [previewAsset, setPreviewAsset] = useState<MediaAsset | null>(null);
  const [tab, setTab] = useState<Tab>('steps');
  const [error, setError] = useState('');
  const [loading, setLoading] = useState(true);
  const [clock, setClock] = useState(Date.now());

  const loadLive = useCallback(async () => {
    const [runResult, stepResult] = await Promise.all([
      api<AnalysisRun>(`/analysis-runs/${runId}`),
      api<{ items: AnalysisStep[] }>(`/analysis-runs/${runId}/steps`),
    ]);
    setRun(runResult); setSteps(stepResult.items || []);
  }, [runId]);

  const loadDetails = useCallback(async () => {
    const settled = await Promise.allSettled([
      api<{ items: Detection[]; total: number }>(`/analysis-runs/${runId}/detections?limit=2000`),
      api<{ items: Track[]; total: number }>(`/analysis-runs/${runId}/tracks?limit=2000`),
      api<{ items: Occupancy[] }>(`/analysis-runs/${runId}/zone-occupancy?limit=2000`),
      api<Page<EventRecord>>(`/events?analysis_run_id=${runId}&limit=200`),
      api<Anomaly>(`/analysis-runs/${runId}/anomaly-assessment`),
      api<{ items: MediaAsset[] }>(`/analysis-runs/${runId}/media-assets`),
    ]);
    const [d, t, o, e, a, m] = settled;
    if (d.status === 'fulfilled') { setDetections(d.value.items || []); setDetectionTotal(d.value.total || 0); }
    if (t.status === 'fulfilled') { setTracks(t.value.items || []); setTrackTotal(t.value.total || 0); }
    if (o.status === 'fulfilled') setOccupancy(o.value.items || []);
    if (e.status === 'fulfilled') setEvents(e.value.items || []);
    if (a.status === 'fulfilled') setAnomaly(a.value);
    if (m.status === 'fulfilled') setMedia(m.value.items || []);
  }, [runId]);

  useEffect(() => {
    let mounted = true;
    const refresh = async () => {
      try { await loadLive(); if (mounted) setError(''); }
      catch (e) { if (mounted) setError(e instanceof Error ? e.message : 'Unable to load analysis run.'); }
      finally { if (mounted) setLoading(false); }
    };
    void refresh();
    const timer = (run?.status === 'queued' || run?.status === 'running' || !run)
      ? window.setInterval(refresh, 2500)
      : null;
    return () => { mounted = false; if (timer) window.clearInterval(timer); };
  }, [loadLive, run?.status]);

  useEffect(() => {
    const timer = window.setInterval(() => setClock(Date.now()), 1000);
    return () => window.clearInterval(timer);
  }, []);

  useEffect(() => {
    if (run && ['completed', 'failed', 'cancelled'].includes(run.status)) void loadDetails();
  }, [run?.status, loadDetails]);

  const closeMediaPreview = useCallback(() => setPreviewAsset(null), []);

  const sortedSteps = useMemo(() => [...steps].sort((a, b) => a.step_order - b.step_order), [steps]);
  const currentStep = sortedSteps.find((step) => step.status === 'running') || sortedSteps.find((step) => step.status === 'queued');
  const completedSteps = sortedSteps.filter((step) => step.status === 'completed' || step.status === 'skipped').length;
  const elapsedMs = run?.processing_started_at ? Math.max(0, clock - new Date(run.processing_started_at).getTime()) : 0;
  const isActive = run?.status === 'running' || run?.status === 'queued';

  // Refresh event records less frequently than stage progress while a long video is running.
  useEffect(() => {
    if (!isActive) return;
    let mounted = true;
    const refreshEvents = async () => {
      try {
        const result = await api<Page<EventRecord>>(`/events?analysis_run_id=${runId}&limit=200`);
        if (mounted) setEvents(result.items || []);
      } catch {
        // Keep the last successful event list; the main run/step poll surfaces connection errors.
      }
    };
    void refreshEvents();
    const timer = window.setInterval(() => void refreshEvents(), 8000);
    return () => { mounted = false; window.clearInterval(timer); };
  }, [isActive, runId]);

  if (loading && !run) return <Loading label="Loading analysis run and processing timeline…" />;
  if (!run) return <div className="error-banner">{error || 'Analysis run was not found.'}<Link className="button button-quiet" to="/analyses">Back to runs</Link></div>;

  return <div className="page-stack">
    <div className="detail-back-row"><Link to="/analyses" className="back-link"><ArrowLeft size={15} /> All analysis runs</Link><span className="refresh-note"><RefreshCw size={12} className={isActive ? 'spin-slow' : ''} /> {isActive ? 'Live updates · 2.5s' : 'Final run snapshot'}</span></div>
    <section className="analysis-hero panel">
      <div className="analysis-hero-main"><div className="eyebrow">ANALYSIS RUN · {run.id.slice(0, 8).toUpperCase()}</div><div className="analysis-title-line"><h1>{run.source_video_filename || 'Video analysis'}</h1><StatusPill value={run.status} /></div><p>{run.camera_key || run.camera_id} · Submitted {formatDate(run.created_at)} · {formatBytes(run.source_video_size_bytes)}</p><div className="analysis-quick-facts"><span><Video size={14} /> {run.total_frames ? `${run.total_frames.toLocaleString()} frames` : 'Frame count pending'}</span><span><Gauge size={14} /> {run.fps ? `${run.fps.toFixed(2)} FPS` : 'FPS pending'}</span><span><Clock3 size={14} /> {run.duration_ms ? formatDuration(run.duration_ms) : 'Duration pending'}</span><span><CpuIcon /> {run.worker_id || 'Worker not assigned'}</span></div></div>
      <div className="analysis-progress-card"><div className="progress-card-head"><span>{run.status === 'queued' ? 'QUEUE STATUS' : run.status === 'running' ? 'CURRENT PROCESSING STAGE' : 'PROCESSING RESULT'}</span><strong>{run.status === 'running' ? `${Math.round(currentStep?.progress_percent || 0)}%` : run.status === 'completed' ? '100%' : run.status === 'queued' ? 'Queued' : titleCase(run.status)}</strong></div><div className="progress-track large"><div className="progress-fill" style={{ width: `${run.status === 'completed' ? 100 : currentStep?.progress_percent || 0}%` }} /></div><strong className="current-stage-name">{currentStep?.title || (run.status === 'queued' ? 'Waiting for GPU worker' : run.status === 'completed' ? 'Analysis complete' : run.error_message || 'No active stage')}</strong><span className="current-stage-message">{currentStep?.message || (run.status === 'queued' ? 'This job will start when a worker claims it.' : run.status === 'running' ? 'Waiting for the next stage update…' : run.error_message || 'Pipeline finished.')}</span><div className="progress-card-foot"><span>{completedSteps} stages completed</span><span><Timer size={13} /> {formatDuration(run.processing_duration_ms ?? elapsedMs)}</span></div></div>
    </section>

    {error && <div className="inline-warning">Latest refresh failed: {error}. Previously loaded run information is retained.</div>}
    {run.status === 'failed' && <div className="error-banner"><XCircle size={17} /><div><strong>Processing failed · {run.error_code || 'UNKNOWN'}</strong><span>{run.error_message || 'The worker reported a processing failure.'}</span></div></div>}

    <div className="detail-mini-grid"><div className="mini-stat"><span>Stages completed</span><strong>{completedSteps}<small> / {sortedSteps.length}</small></strong></div><div className="mini-stat"><span>Detections stored</span><strong>{detectionTotal.toLocaleString()}</strong></div><div className="mini-stat"><span>Unique tracks</span><strong>{trackTotal.toLocaleString()}</strong></div><div className="mini-stat"><span>Events generated</span><strong>{events.length.toLocaleString()}</strong></div></div>

    <section className="panel detail-tabs-panel">
      <div className="detail-tabs">{tabs.map(({ key, label, icon: Icon }) => <button key={key} onClick={() => setTab(key)} className={`detail-tab ${tab === key ? 'selected' : ''}`}><Icon size={15} />{label}{key === 'events' && events.length > 0 && <b>{events.length}</b>}</button>)}</div>
      <div className="tab-content">
        {tab === 'steps' && <div className="timeline-section"><div className="section-title-row"><div><h3>Processing timeline</h3><p>Every stage is read from the analysis run's persisted progress records.</p></div><span className="stage-count">{completedSteps} / {sortedSteps.length} done</span></div>{sortedSteps.length === 0 ? <EmptyState title="Waiting for worker progress" description="The upload is registered. Stage updates will appear as soon as the GPU worker starts the job." icon={<Clock3 size={22} />} /> : <div className="processing-timeline">{sortedSteps.map((step, index) => <div className={`timeline-step timeline-${step.status}`} key={step.step_key}><div className="timeline-rail"><div className="timeline-node">{step.status === 'completed' ? <CheckCircle2 size={16} /> : step.status === 'skipped' ? <SkipForward size={15} /> : step.status === 'failed' ? <XCircle size={16} /> : step.status === 'running' ? <span className="node-pulse" /> : <span>{index + 1}</span>}</div>{index !== sortedSteps.length - 1 && <div className="timeline-line" />}</div><div className="timeline-body"><div className="timeline-head"><div><strong>{step.title}</strong><span>{step.description}</span></div><StatusPill value={step.status} /></div>{step.status === 'running' && <div className="step-progress"><div className="progress-track"><div className="progress-fill" style={{ width: `${step.progress_percent || 0}%` }} /></div><strong>{Math.round(step.progress_percent || 0)}%</strong></div>}{step.message && <p className="timeline-message">{step.message}</p>}{Array.isArray(step.details?.components) && <div className="pipeline-components"><span>Components in this frame-processing pass</span><div>{step.details.components.map((component: string) => <i key={component}>{titleCase(component)}</i>)}</div></div>}{step.details && Object.keys(step.details).filter((key) => key !== 'components' && key !== 'planned').length > 0 && step.status !== 'pending' && <details className="step-details"><summary>Stage details</summary><pre>{JSON.stringify(step.details, null, 2)}</pre></details>}{step.current_value != null && step.total_value != null && <span className="step-count-label">{step.current_value.toLocaleString()} / {step.total_value.toLocaleString()} processed</span>}{step.duration_ms != null && <span className="step-duration">Duration · {formatDuration(step.duration_ms)}</span>}</div></div>)}</div>}</div>}
        {tab === 'detections' && <div><div className="section-title-row"><div><h3>Detection observations</h3><p>Frame-level records stored by the YOLO, plate and face detectors.</p></div><span className="stage-count">Showing {detections.length.toLocaleString()} / {detectionTotal.toLocaleString()}</span></div>{detections.length === 0 ? <EmptyState title="No detection records available" description="Detection observations appear after the frame batch is persisted." icon={<ScanEye size={22} />} /> : <div className="table-wrap"><table><thead><tr><th>Frame</th><th>Timecode</th><th>Object / class</th><th>Source model</th><th>Confidence</th><th>Track</th><th>ANPR</th></tr></thead><tbody>{detections.slice(0, 250).map((d) => <tr key={d.id}><td>#{d.frame_index}</td><td>{formatTimecode(d.video_timestamp_ms)}</td><td><strong>{d.class_name}</strong><span className="table-secondary">Global ID {d.global_class_id}</span></td><td>{titleCase(d.source_model)}</td><td><div className="confidence-cell"><span className="confidence-track"><i style={{ width: `${d.confidence * 100}%` }} /></span>{(d.confidence * 100).toFixed(1)}%</div></td><td>{d.raw_payload?.track_id ?? '—'}</td><td>{d.registration_number || '—'}</td></tr>)}</tbody></table></div>}{detectionTotal > detections.length && <div className="table-pagination">Showing the first {detections.length} of {detectionTotal.toLocaleString()} records. Use the paginated API for the complete detection set.</div>}</div>}
        {tab === 'tracks' && <div><div className="section-title-row"><div><h3>Tracked objects</h3><p>Unique track identities are scoped to this analysis run.</p></div><span className="stage-count">{trackTotal.toLocaleString()} tracks</span></div>{tracks.length === 0 ? <EmptyState title="No tracks persisted" description="Track summaries will appear after the first tracked detections are saved." icon={<Activity size={22} />} /> : <div className="table-wrap"><table><thead><tr><th>Tracker ID</th><th>Class</th><th>Global ID</th><th>Model</th><th>First frame</th><th>Last frame</th><th>ANPR registration</th></tr></thead><tbody>{tracks.map((t) => <tr key={t.id}><td><code className="id-code">#{t.tracker_track_id}</code></td><td><strong>{t.class_name}</strong></td><td>{t.global_class_id}</td><td>{titleCase(t.source_model)}</td><td>{t.first_seen_frame ?? '—'}</td><td>{t.last_seen_frame ?? '—'}</td><td>{t.best_registration_number || '—'}</td></tr>)}</tbody></table></div>}</div>}
        {tab === 'occupancy' && <div><div className="section-title-row"><div><h3>Zone occupancy snapshots</h3><p>Per-frame person and vehicle occupancy records.</p></div><span className="stage-count">{occupancy.length.toLocaleString()} loaded</span></div>{occupancy.length === 0 ? <EmptyState title="No occupancy snapshots" description="Crowd and vehicle-zone snapshots are persisted during frame processing." icon={<Gauge size={22} />} /> : <div className="table-wrap"><table><thead><tr><th>Frame</th><th>Zone</th><th>Type</th><th>People</th><th>Vehicles</th><th>Occupancy</th></tr></thead><tbody>{occupancy.slice(0, 300).map((o) => <tr key={`${o.id}-${o.frame_index}`}><td>#{o.frame_index}</td><td><strong>{o.zone_name_snapshot}</strong><span className="table-secondary">{o.zone_key}</span></td><td><StatusPill value={o.zone_type_snapshot} /></td><td>{o.person_count}</td><td>{o.vehicle_count}</td><td>{o.occupied ? <StatusPill value="occupied" /> : <StatusPill value="clear" />}</td></tr>)}</tbody></table></div>}</div>}
        {tab === 'events' && <div><div className="section-title-row"><div><h3>Generated events</h3><p>Intrusion, loitering, crowd and other observations for this run.</p></div><span className="stage-count">{events.length} events loaded</span></div>{events.length === 0 ? <EmptyState title="No events generated" description="Events will appear when the pipeline detects an event condition." icon={<ShieldAlert size={22} />} /> : <div className="event-table-list">{events.map((event) => <div className="event-row-card" key={event.id}><div className="event-row-icon"><AlertCircle size={17} /></div><div className="event-row-main"><strong>{titleCase(event.event_type)}</strong><span>{event.zone_name_snapshot || event.zone_key_snapshot || 'No zone'} · {event.class_name || 'Object'}{event.source_track_id != null ? ` · Track ${event.source_track_id}` : ''}</span><small>{event.trigger_reason || 'Detector-generated event'}</small></div><div className="event-row-meta"><StatusPill value={event.severity} /><span>Frame {event.frame_index ?? '—'} · {formatTimecode(event.video_timestamp_ms)}</span></div></div>)}</div>}</div>}
        {tab === 'anomaly' && <div><div className="section-title-row"><div><h3>Two-stage anomaly analysis</h3><p>Video-level classification report stored for this run.</p></div>{anomaly && <StatusPill value={anomaly.binary_prediction.toLowerCase()} />}</div>{!anomaly ? <EmptyState title="No anomaly assessment" description="The report may not have been generated yet, or the pipeline did not submit an assessment for this run." icon={<AlertCircle size={22} />} /> : <div className="anomaly-grid"><div className="anomaly-stage-card"><span>STAGE 1 · BINARY SCREENING</span><strong className={anomaly.binary_prediction === 'SUSPICIOUS' ? 'text-danger' : 'text-good'}>{anomaly.binary_prediction}</strong><div className="score-line"><span>Suspicious score</span><b>{anomaly.suspicious_score != null ? `${(anomaly.suspicious_score * 100).toFixed(1)}%` : '—'}</b></div><div className="score-line"><span>Normal score</span><b>{anomaly.normal_score != null ? `${(anomaly.normal_score * 100).toFixed(1)}%` : '—'}</b></div></div><div className="anomaly-stage-card"><span>STAGE 2 · VIDEOMAE 14-CLASS</span><strong>{anomaly.stage2_status === 'completed' ? titleCase(anomaly.stage2_predicted_category) : 'Skipped'}</strong><div className="score-line"><span>Classifier confidence</span><b>{anomaly.stage2_confidence != null ? `${(anomaly.stage2_confidence * 100).toFixed(1)}%` : '—'}</b></div><div className="score-line"><span>Sampled frames</span><b>{anomaly.sampled_frames ?? '—'} / {anomaly.source_total_frames ?? '—'}</b></div></div>{Object.keys(anomaly.stage2_probabilities || {}).length > 0 && <div className="anomaly-probabilities"><h4>14-class probability distribution</h4>{Object.entries(anomaly.stage2_probabilities || {}).sort((a, b) => b[1] - a[1]).map(([label, value]) => <div className="probability-row" key={label}><span>{titleCase(label)}</span><div className="probability-track"><i style={{ width: `${value * 100}%` }} /></div><b>{(value * 100).toFixed(1)}%</b></div>)}</div>}</div>}</div>}
        {tab === 'media' && <div><div className="section-title-row"><div><h3>Media assets & evidence</h3><p>Preview source recordings, processed videos and evidence files without leaving this analysis.</p></div><span className="stage-count">{media.length} assets</span></div>{media.length === 0 ? <EmptyState title="No media assets registered" description="Media references will be listed here when the pipeline registers its outputs." icon={<FileVideo size={22} />} /> : <div className="media-grid">{media.map((asset) => <div className="media-card" key={asset.id}><div className="media-card-icon"><FileVideo size={22} /></div><div><strong>{titleCase(asset.asset_type)}</strong><span>{asset.original_filename || asset.id}</span><small>{formatBytes(asset.size_bytes)} · {asset.storage_provider}</small></div><button type="button" className="button button-quiet media-open-button" onClick={() => setPreviewAsset(asset)} aria-label={`Open preview for ${asset.original_filename || asset.asset_type}`}>Open <Eye size={13} /></button></div>)}</div>}</div>}
      </div>
    </section>
    {previewAsset && <MediaPreviewModal asset={previewAsset} onClose={closeMediaPreview} />}
  </div>;
}

function CpuIcon() { return <span className="cpu-icon-small">GPU</span>; }
