<<<<<<< HEAD
import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import {
  AlertTriangle,
  ArrowRight,
  ArrowUpRight,
  Camera,
  CheckCircle2,
  Clock3,
  Database,
  FileVideo,
  ScanEye,
  ShieldAlert,
  Video,
  Zap,
  Activity,
  RadioTower,
} from "lucide-react";
import {
  Cell,
  Pie,
  PieChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
  CartesianGrid,
  Bar,
  BarChart,
} from "recharts";
import { api, formatDate, formatDuration, titleCase } from "../lib/api";
import type { DashboardOverview } from "../lib/types";
import { MetricCard } from "../components/MetricCard";
import { Panel } from "../components/Panel";
import { StatusPill } from "../components/StatusPill";
import { Loading } from "../components/Loading";
import { EmptyState } from "../components/EmptyState";

const chartColors = [
  "#53d6c4",
  "#66a9ff",
  "#b28cff",
  "#f5b85b",
  "#ef7f91",
  "#78c8e8",
];

export function OverviewPage() {
  const [data, setData] = useState<DashboardOverview | null>(null);
  const [error, setError] = useState("");
=======
import { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { AlertTriangle, ArrowRight, ArrowUpRight, Camera, CheckCircle2, Clock3, Database, FileVideo, ScanEye, ShieldAlert, Video, Zap, Activity, RadioTower } from 'lucide-react';
import { Cell, Pie, PieChart, ResponsiveContainer, Tooltip, XAxis, YAxis, CartesianGrid, Bar, BarChart } from 'recharts';
import { api, formatDate, formatDuration, titleCase } from '../lib/api';
import type { DashboardOverview } from '../lib/types';
import { MetricCard } from '../components/MetricCard';
import { Panel } from '../components/Panel';
import { StatusPill } from '../components/StatusPill';
import { Loading } from '../components/Loading';
import { EmptyState } from '../components/EmptyState';

const chartColors = ['#53d6c4', '#66a9ff', '#b28cff', '#f5b85b', '#ef7f91', '#78c8e8'];

export function OverviewPage() {
  const [data, setData] = useState<DashboardOverview | null>(null);
  const [error, setError] = useState('');
>>>>>>> 7019211fd7b0953a3cb8a679155648c535f307c0
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    let mounted = true;
    const load = async () => {
<<<<<<< HEAD
      try {
        const result = await api<DashboardOverview>("/dashboard/overview");
        if (mounted) {
          setData(result);
          setError("");
        }
      } catch (e) {
        if (mounted)
          setError(
            e instanceof Error ? e.message : "Unable to load dashboard data.",
          );
      } finally {
        if (mounted) setLoading(false);
      }
    };
    void load();
    const timer = window.setInterval(load, 10000);
    return () => {
      mounted = false;
      window.clearInterval(timer);
    };
  }, []);

  if (loading)
    return <Loading label="Loading operational overview from PostgreSQL…" />;
  if (error && !data)
    return (
      <div className="error-banner">
        {error}
        <button
          className="button button-quiet"
          onClick={() => window.location.reload()}
        >
          Retry
        </button>
      </div>
    );
  if (!data) return null;
  const m = data.metrics;
  const runData = Object.entries(m.runs_by_status || {}).map(
    ([name, value]) => ({ name: titleCase(name), value }),
  );
  const priorityData = data.alerts_by_priority || [];
  const workerOnline = data.workers.some((w) => w.online);
  const running =
    (m.runs_by_status?.running || 0) + (m.runs_by_status?.queued || 0);

  return (
    <div className="page-stack">
      <section className="page-hero overview-hero">
        <div className="hero-orbit orbit-one" />
        <div className="hero-orbit orbit-two" />
        <div className="hero-copy">
          <div className="eyebrow">
            <span className="eyebrow-pulse" /> LIVE OPERATIONS INTELLIGENCE
          </div>
          <h1>
            Good day, <em>Operator.</em>
          </h1>
          <p>
            Your border surveillance network at a glance. Monitor processing,
            review security events and stay ahead of what matters.
          </p>
          <div className="hero-actions">
            <Link className="button button-primary" to="/upload">
              <FileVideo size={16} /> Analyse a video <ArrowRight size={15} />
            </Link>
            <Link className="button button-glass" to="/alerts">
              Review alerts <ArrowUpRight size={15} />
            </Link>
          </div>
        </div>
        <div className="hero-status-card">
          <div className="status-card-top">
            <span>AI WORKER STATUS</span>
            <span
              className={`live-chip ${workerOnline ? "is-live" : "is-offline"}`}
            >
              <i />
              {workerOnline ? "ONLINE" : "OFFLINE"}
            </span>
          </div>
          <div className="worker-graphic">
            <div className="worker-ring">
              <ScanEye size={38} />
            </div>
            <div className="worker-glow" />
          </div>
          <strong>
            {workerOnline ? "Inference ready" : "Worker not detected"}
          </strong>
          <p>
            {workerOnline
              ? `${data.workers.filter((w) => w.online).length} worker(s) reporting healthy heartbeat`
              : "Start the GPU worker to process uploaded videos."}
          </p>
          <Link to="/upload">
            Open processing queue <ArrowRight size={13} />
          </Link>
        </div>
      </section>

      {error && (
        <div className="inline-warning">
          Dashboard refresh failed: {error}. Showing the last successful
          response.
        </div>
      )}
      <div className="metrics-grid">
        <MetricCard
          label="Registered cameras"
          value={m.total_cameras}
          hint={`${m.enabled_cameras} enabled and monitoring`}
          icon={Camera}
          tone="cyan"
        />
        <MetricCard
          label="Open alerts"
          value={m.open_alerts}
          hint={`${m.critical_open_alerts} critical priority`}
          icon={ShieldAlert}
          tone="rose"
        />
        <MetricCard
          label="Video analyses"
          value={m.total_runs}
          hint={`${running} queued or processing`}
          icon={Video}
          tone="violet"
        />
        <MetricCard
          label="Detections stored"
          value={m.total_detections}
          hint={`${m.total_events.toLocaleString()} recorded events`}
          icon={ScanEye}
          tone="amber"
        />
      </div>

      <div className="content-grid content-grid-wide">
        <Panel
          title="Analysis activity"
          subtitle="Processing state across all submitted video runs"
          action={
            <Link className="text-link" to="/analyses">
              All analyses <ArrowRight size={13} />
            </Link>
          }
        >
          {m.total_runs === 0 ? (
            <EmptyState
              title="No video analyses yet"
              description="Upload a surveillance video to start building your analysis history."
              icon={<Video size={22} />}
            />
          ) : (
            <div className="chart-layout">
              <div className="donut-wrap">
                <ResponsiveContainer width="100%" height={190}>
                  <PieChart>
                    <Pie
                      data={runData}
                      dataKey="value"
                      nameKey="name"
                      innerRadius={55}
                      outerRadius={78}
                      paddingAngle={3}
                      stroke="none"
                    >
                      {runData.map((entry, i) => (
                        <Cell
                          key={entry.name}
                          fill={chartColors[i % chartColors.length]}
                        />
                      ))}
                    </Pie>
                    <Tooltip
                      contentStyle={{
                        background: "#101f30",
                        border: "1px solid #294057",
                        borderRadius: 10,
                        color: "#eaf3fb",
                      }}
                    />
                  </PieChart>
                </ResponsiveContainer>
                <div className="donut-center">
                  <strong>{m.total_runs}</strong>
                  <span>total runs</span>
                </div>
              </div>
              <div className="legend-list">
                {runData.map((item, i) => (
                  <div className="legend-row" key={item.name}>
                    <span
                      className="legend-dot"
                      style={{
                        background: chartColors[i % chartColors.length],
                      }}
                    />
                    <span>{item.name}</span>
                    <strong>{item.value}</strong>
                  </div>
                ))}
              </div>
            </div>
          )}
        </Panel>
        <Panel
          title="Alert priorities"
          subtitle="Distribution of alerts stored in the system"
          action={
            <Link className="text-link" to="/alerts">
              Open alert centre <ArrowRight size={13} />
            </Link>
          }
        >
          {priorityData.length === 0 ? (
            <EmptyState
              title="No alerts recorded"
              description="Generated alerts will appear here as your videos are analysed."
              icon={<ShieldAlert size={22} />}
            />
          ) : (
            <div className="bar-chart-box">
              <ResponsiveContainer width="100%" height={218}>
                <BarChart
                  data={priorityData}
                  margin={{ top: 5, right: 5, left: -22, bottom: 5 }}
                >
                  <CartesianGrid
                    strokeDasharray="3 3"
                    stroke="#20354a"
                    vertical={false}
                  />
                  <XAxis
                    dataKey="name"
                    tick={{ fill: "#8fa5b9", fontSize: 11 }}
                    axisLine={false}
                    tickLine={false}
                  />
                  <YAxis
                    allowDecimals={false}
                    tick={{ fill: "#71879b", fontSize: 11 }}
                    axisLine={false}
                    tickLine={false}
                  />
                  <Tooltip
                    cursor={{ fill: "rgba(117,155,190,.08)" }}
                    contentStyle={{
                      background: "#101f30",
                      border: "1px solid #294057",
                      borderRadius: 10,
                      color: "#eaf3fb",
                    }}
                  />
                  <Bar dataKey="value" radius={[6, 6, 0, 0]}>
                    {priorityData.map((entry) => (
                      <Cell
                        key={entry.name}
                        fill={
                          entry.name === "critical"
                            ? "#ed7180"
                            : entry.name === "high"
                              ? "#e9a45e"
                              : entry.name === "medium"
                                ? "#61b6d5"
                                : "#58c4ac"
                        }
                      />
                    ))}
                  </Bar>
                </BarChart>
              </ResponsiveContainer>
            </div>
          )}
        </Panel>
      </div>

      <div className="content-grid content-grid-wide">
        <Panel
          title="Recent security alerts"
          subtitle="Latest alerts requiring operator attention"
          action={
            <Link className="text-link" to="/alerts">
              View all <ArrowRight size={13} />
            </Link>
          }
        >
          {data.recent_alerts.length === 0 ? (
            <EmptyState
              title="All quiet for now"
              description="No alerts have been generated yet."
              icon={<CheckCircle2 size={22} />}
            />
          ) : (
            <div className="table-wrap">
              <table>
                <thead>
                  <tr>
                    <th>Alert</th>
                    <th>Camera</th>
                    <th>Priority</th>
                    <th>Status</th>
                    <th>Created</th>
                  </tr>
                </thead>
                <tbody>
                  {data.recent_alerts.map((alert) => (
                    <tr key={alert.id}>
                      <td>
                        <Link
                          className="table-primary"
                          to={`/alerts?selected=${alert.id}`}
                        >
                          {alert.title}
                        </Link>
                        <span className="table-secondary">
                          {alert.cause || alert.description}
                        </span>
                      </td>
                      <td>{alert.camera_key || "—"}</td>
                      <td>
                        <StatusPill value={alert.priority} />
                      </td>
                      <td>
                        <StatusPill value={alert.status} />
                      </td>
                      <td className="nowrap">{formatDate(alert.created_at)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </Panel>
        <Panel
          title="Processing queue"
          subtitle="Recent analysis runs and their current state"
          action={
            <Link className="text-link" to="/analyses">
              View runs <ArrowRight size={13} />
            </Link>
          }
        >
          {data.recent_runs.length === 0 ? (
            <EmptyState
              title="No processing runs"
              description="Your submitted videos will show their full lifecycle here."
              icon={<Clock3 size={22} />}
            />
          ) : (
            <div className="run-list">
              {data.recent_runs.map((run) => (
                <Link
                  className="run-list-item"
                  to={`/analyses/${run.id}`}
                  key={run.id}
                >
                  <div className="run-file-icon">
                    <Video size={17} />
                  </div>
                  <div className="run-list-copy">
                    <strong>
                      {run.source_video_filename || run.id.slice(0, 8)}
                    </strong>
                    <span>
                      {run.camera_key || "Camera"} ·{" "}
                      {formatDate(run.created_at)}
                    </span>
                  </div>
                  <StatusPill value={run.status} />
                </Link>
              ))}
            </div>
          )}
        </Panel>
      </div>

      <Panel
        title="Camera network"
        subtitle="Camera registry and latest configuration available in PostgreSQL"
        action={
          <Link className="text-link" to="/cameras">
            Manage cameras <ArrowRight size={13} />
          </Link>
        }
      >
        {data.cameras.length === 0 ? (
          <EmptyState
            title="No cameras registered"
            description="Register or synchronize a camera before uploading videos for analysis."
            icon={<Camera size={22} />}
          />
        ) : (
          <div className="camera-grid">
            {data.cameras.slice(0, 8).map((camera) => (
              <div className="camera-card" key={camera.id}>
                <div className="camera-card-top">
                  <div className="camera-icon">
                    <Camera size={17} />
                  </div>
                  <StatusPill value={camera.enabled ? "online" : "offline"} />
                </div>
                <strong>{camera.name}</strong>
                <span>
                  {camera.camera_key} · {camera.location || "Location not set"}
                </span>
                <div className="camera-specs">
                  <span>
                    {camera.frame_width && camera.frame_height
                      ? `${camera.frame_width}×${camera.frame_height}`
                      : "Resolution n/a"}
                  </span>
                  <span>{camera.fps ? `${camera.fps} FPS` : "FPS n/a"}</span>
                </div>
              </div>
            ))}
          </div>
        )}
      </Panel>

      <div className="content-grid content-grid-wide">
        <Panel
          title="Recent events"
          subtitle="Latest observations from the intelligence engine"
          action={
            <Link className="text-link" to="/events">
              Event log <ArrowRight size={13} />
            </Link>
          }
        >
          {data.recent_events.length === 0 ? (
            <EmptyState
              title="No events recorded"
              description="Intrusion, crowd and loitering observations will be listed here."
              icon={<Activity size={22} />}
            />
          ) : (
            <div className="event-feed">
              {data.recent_events.map((event) => (
                <div className="event-feed-row" key={event.id}>
                  <div
                    className={`event-marker marker-${(event.severity || "").toLowerCase()}`}
                  >
                    <Zap size={14} />
                  </div>
                  <div className="event-feed-copy">
                    <strong>{titleCase(event.event_type)}</strong>
                    <span>
                      {event.camera_key || "Camera"} ·{" "}
                      {event.zone_name_snapshot ||
                        event.zone_key_snapshot ||
                        "No zone"}
                    </span>
                  </div>
                  <div className="event-feed-meta">
                    <StatusPill value={event.severity} />
                    <span>
                      {event.frame_index != null
                        ? `Frame ${event.frame_index}`
                        : formatDate(event.created_at)}
                    </span>
                  </div>
                </div>
              ))}
            </div>
          )}
        </Panel>
        <Panel
          title="Compute workers"
          subtitle="GPU worker heartbeat and current assignment"
        >
          {data.workers.length === 0 ? (
            <EmptyState
              title="No worker heartbeat"
              description="Start border-ai-engine/worker.py in your GPU-enabled container."
              icon={<RadioTower size={22} />}
            />
          ) : (
            <div className="worker-list">
              {data.workers.map((worker) => (
                <div className="worker-item" key={worker.worker_id}>
                  <div
                    className={`worker-status-icon ${worker.online ? "up" : "down"}`}
                  >
                    <Database size={17} />
                  </div>
                  <div className="worker-copy">
                    <strong>{worker.name}</strong>
                    <span>
                      {worker.current_analysis_run_id
                        ? `Processing ${worker.current_analysis_run_id.slice(0, 8)}…`
                        : worker.online
                          ? "Idle and available"
                          : "Heartbeat expired"}
                    </span>
                  </div>
                  <StatusPill value={worker.status} />
                </div>
              ))}
            </div>
          )}
        </Panel>
      </div>
      <div className="data-footnote">
        <Database size={13} /> Live data from PostgreSQL via FastAPI · Last
        refreshed {formatDate(data.generated_at)}
      </div>
    </div>
  );
=======
      try { const result = await api<DashboardOverview>('/dashboard/overview'); if (mounted) { setData(result); setError(''); } }
      catch (e) { if (mounted) setError(e instanceof Error ? e.message : 'Unable to load dashboard data.'); }
      finally { if (mounted) setLoading(false); }
    };
    void load();
    const timer = window.setInterval(load, 10000);
    return () => { mounted = false; window.clearInterval(timer); };
  }, []);

  if (loading) return <Loading label="Loading operational overview from PostgreSQL…" />;
  if (error && !data) return <div className="error-banner">{error}<button className="button button-quiet" onClick={() => window.location.reload()}>Retry</button></div>;
  if (!data) return null;
  const m = data.metrics;
  const runData = Object.entries(m.runs_by_status || {}).map(([name, value]) => ({ name: titleCase(name), value }));
  const priorityData = data.alerts_by_priority || [];
  const workerOnline = data.workers.some((w) => w.online);
  const running = (m.runs_by_status?.running || 0) + (m.runs_by_status?.queued || 0);

  return <div className="page-stack">
    <section className="page-hero overview-hero">
      <div className="hero-orbit orbit-one" /><div className="hero-orbit orbit-two" />
      <div className="hero-copy"><div className="eyebrow"><span className="eyebrow-pulse" /> LIVE OPERATIONS INTELLIGENCE</div><h1>Good day, <em>Operator.</em></h1><p>Your border surveillance network at a glance. Monitor processing, review security events and stay ahead of what matters.</p><div className="hero-actions"><Link className="button button-primary" to="/upload"><FileVideo size={16} /> Analyse a video <ArrowRight size={15} /></Link><Link className="button button-glass" to="/alerts">Review alerts <ArrowUpRight size={15} /></Link></div></div>
      <div className="hero-status-card"><div className="status-card-top"><span>AI WORKER STATUS</span><span className={`live-chip ${workerOnline ? 'is-live' : 'is-offline'}`}><i />{workerOnline ? 'ONLINE' : 'OFFLINE'}</span></div><div className="worker-graphic"><div className="worker-ring"><ScanEye size={38} /></div><div className="worker-glow" /></div><strong>{workerOnline ? 'Inference ready' : 'Worker not detected'}</strong><p>{workerOnline ? `${data.workers.filter((w) => w.online).length} worker(s) reporting healthy heartbeat` : 'Start the GPU worker to process uploaded videos.'}</p><Link to="/upload">Open processing queue <ArrowRight size={13} /></Link></div>
    </section>

    {error && <div className="inline-warning">Dashboard refresh failed: {error}. Showing the last successful response.</div>}
    <div className="metrics-grid">
      <MetricCard label="Registered cameras" value={m.total_cameras} hint={`${m.enabled_cameras} enabled and monitoring`} icon={Camera} tone="cyan" />
      <MetricCard label="Open alerts" value={m.open_alerts} hint={`${m.critical_open_alerts} critical priority`} icon={ShieldAlert} tone="rose" />
      <MetricCard label="Video analyses" value={m.total_runs} hint={`${running} queued or processing`} icon={Video} tone="violet" />
      <MetricCard label="Detections stored" value={m.total_detections} hint={`${m.total_events.toLocaleString()} recorded events`} icon={ScanEye} tone="amber" />
    </div>

    <div className="content-grid content-grid-wide">
      <Panel title="Analysis activity" subtitle="Processing state across all submitted video runs" action={<Link className="text-link" to="/analyses">All analyses <ArrowRight size={13} /></Link>}>
        {m.total_runs === 0 ? <EmptyState title="No video analyses yet" description="Upload a surveillance video to start building your analysis history." icon={<Video size={22} />} /> : <div className="chart-layout"><div className="donut-wrap"><ResponsiveContainer width="100%" height={190}><PieChart><Pie data={runData} dataKey="value" nameKey="name" innerRadius={55} outerRadius={78} paddingAngle={3} stroke="none">{runData.map((entry, i) => <Cell key={entry.name} fill={chartColors[i % chartColors.length]} />)}</Pie><Tooltip contentStyle={{ background: '#101f30', border: '1px solid #294057', borderRadius: 10, color: '#eaf3fb' }} /></PieChart></ResponsiveContainer><div className="donut-center"><strong>{m.total_runs}</strong><span>total runs</span></div></div><div className="legend-list">{runData.map((item, i) => <div className="legend-row" key={item.name}><span className="legend-dot" style={{ background: chartColors[i % chartColors.length] }} /><span>{item.name}</span><strong>{item.value}</strong></div>)}</div></div>}
      </Panel>
      <Panel title="Alert priorities" subtitle="Distribution of alerts stored in the system" action={<Link className="text-link" to="/alerts">Open alert centre <ArrowRight size={13} /></Link>}>
        {priorityData.length === 0 ? <EmptyState title="No alerts recorded" description="Generated alerts will appear here as your videos are analysed." icon={<ShieldAlert size={22} />} /> : <div className="bar-chart-box"><ResponsiveContainer width="100%" height={218}><BarChart data={priorityData} margin={{ top: 5, right: 5, left: -22, bottom: 5 }}><CartesianGrid strokeDasharray="3 3" stroke="#20354a" vertical={false} /><XAxis dataKey="name" tick={{ fill: '#8fa5b9', fontSize: 11 }} axisLine={false} tickLine={false} /><YAxis allowDecimals={false} tick={{ fill: '#71879b', fontSize: 11 }} axisLine={false} tickLine={false} /><Tooltip cursor={{ fill: 'rgba(117,155,190,.08)' }} contentStyle={{ background: '#101f30', border: '1px solid #294057', borderRadius: 10, color: '#eaf3fb' }} /><Bar dataKey="value" radius={[6, 6, 0, 0]}>{priorityData.map((entry) => <Cell key={entry.name} fill={entry.name === 'critical' ? '#ed7180' : entry.name === 'high' ? '#e9a45e' : entry.name === 'medium' ? '#61b6d5' : '#58c4ac'} />)}</Bar></BarChart></ResponsiveContainer></div>}
      </Panel>
    </div>

    <div className="content-grid content-grid-wide">
      <Panel title="Recent security alerts" subtitle="Latest alerts requiring operator attention" action={<Link className="text-link" to="/alerts">View all <ArrowRight size={13} /></Link>}>
        {data.recent_alerts.length === 0 ? <EmptyState title="All quiet for now" description="No alerts have been generated yet." icon={<CheckCircle2 size={22} />} /> : <div className="table-wrap"><table><thead><tr><th>Alert</th><th>Camera</th><th>Priority</th><th>Status</th><th>Created</th></tr></thead><tbody>{data.recent_alerts.map((alert) => <tr key={alert.id}><td><Link className="table-primary" to={`/alerts?selected=${alert.id}`}>{alert.title}</Link><span className="table-secondary">{alert.cause || alert.description}</span></td><td>{alert.camera_key || '—'}</td><td><StatusPill value={alert.priority} /></td><td><StatusPill value={alert.status} /></td><td className="nowrap">{formatDate(alert.created_at)}</td></tr>)}</tbody></table></div>}
      </Panel>
      <Panel title="Processing queue" subtitle="Recent analysis runs and their current state" action={<Link className="text-link" to="/analyses">View runs <ArrowRight size={13} /></Link>}>
        {data.recent_runs.length === 0 ? <EmptyState title="No processing runs" description="Your submitted videos will show their full lifecycle here." icon={<Clock3 size={22} />} /> : <div className="run-list">{data.recent_runs.map((run) => <Link className="run-list-item" to={`/analyses/${run.id}`} key={run.id}><div className="run-file-icon"><Video size={17} /></div><div className="run-list-copy"><strong>{run.source_video_filename || run.id.slice(0, 8)}</strong><span>{run.camera_key || 'Camera'} · {formatDate(run.created_at)}</span></div><StatusPill value={run.status} /></Link>)}</div>}
      </Panel>
    </div>

    <Panel title="Camera network" subtitle="Camera registry and latest configuration available in PostgreSQL" action={<Link className="text-link" to="/cameras">Manage cameras <ArrowRight size={13} /></Link>}>
      {data.cameras.length === 0 ? <EmptyState title="No cameras registered" description="Register or synchronize a camera before uploading videos for analysis." icon={<Camera size={22} />} /> : <div className="camera-grid">{data.cameras.slice(0, 8).map((camera) => <div className="camera-card" key={camera.id}><div className="camera-card-top"><div className="camera-icon"><Camera size={17} /></div><StatusPill value={camera.enabled ? 'online' : 'offline'} /></div><strong>{camera.name}</strong><span>{camera.camera_key} · {camera.location || 'Location not set'}</span><div className="camera-specs"><span>{camera.frame_width && camera.frame_height ? `${camera.frame_width}×${camera.frame_height}` : 'Resolution n/a'}</span><span>{camera.fps ? `${camera.fps} FPS` : 'FPS n/a'}</span></div></div>)}</div>}
    </Panel>

    <div className="content-grid content-grid-wide">
      <Panel title="Recent events" subtitle="Latest observations from the intelligence engine" action={<Link className="text-link" to="/events">Event log <ArrowRight size={13} /></Link>}>
        {data.recent_events.length === 0 ? <EmptyState title="No events recorded" description="Intrusion, crowd and loitering observations will be listed here." icon={<Activity size={22} />} /> : <div className="event-feed">{data.recent_events.map((event) => <div className="event-feed-row" key={event.id}><div className={`event-marker marker-${(event.severity || '').toLowerCase()}`}><Zap size={14} /></div><div className="event-feed-copy"><strong>{titleCase(event.event_type)}</strong><span>{event.camera_key || 'Camera'} · {event.zone_name_snapshot || event.zone_key_snapshot || 'No zone'}</span></div><div className="event-feed-meta"><StatusPill value={event.severity} /><span>{event.frame_index != null ? `Frame ${event.frame_index}` : formatDate(event.created_at)}</span></div></div>)}</div>}
      </Panel>
      <Panel title="Compute workers" subtitle="GPU worker heartbeat and current assignment">
        {data.workers.length === 0 ? <EmptyState title="No worker heartbeat" description="Start border-ai-engine/worker.py in your GPU-enabled container." icon={<RadioTower size={22} />} /> : <div className="worker-list">{data.workers.map((worker) => <div className="worker-item" key={worker.worker_id}><div className={`worker-status-icon ${worker.online ? 'up' : 'down'}`}><Database size={17} /></div><div className="worker-copy"><strong>{worker.name}</strong><span>{worker.current_analysis_run_id ? `Processing ${worker.current_analysis_run_id.slice(0, 8)}…` : worker.online ? 'Idle and available' : 'Heartbeat expired'}</span></div><StatusPill value={worker.status} /></div>)}</div>}
      </Panel>
    </div>
    <div className="data-footnote"><Database size={13} /> Live data from PostgreSQL via FastAPI · Last refreshed {formatDate(data.generated_at)}</div>
  </div>;
>>>>>>> 7019211fd7b0953a3cb8a679155648c535f307c0
}
