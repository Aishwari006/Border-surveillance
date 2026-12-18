import { useEffect, useState } from 'react';
import {
  Camera, ChevronDown, ChevronUp, MapPin, Plus, RadioTower,
  RefreshCw, Settings2, X,
} from 'lucide-react';
import { api } from '../lib/api';
import type { Camera as CameraRecord } from '../lib/types';
import { Panel } from '../components/Panel';
import { StatusPill } from '../components/StatusPill';
import { Loading } from '../components/Loading';
import { EmptyState } from '../components/EmptyState';
import { CameraZoneEditor } from '../components/CameraZoneEditor';

type Zone = {
  id: string;
  zone_key: string;
  name: string;
  zone_type: 'restricted' | 'monitored' | 'permitted';
  polygon_normalized: number[][];
  enabled: boolean;
  monitored_global_class_ids: number[];
  monitored_classes?: Array<Record<string, any>>;
  current_config_version: number;
};

export function CamerasPage() {
  const [cameras, setCameras] = useState<CameraRecord[]>([]);
  const [zones, setZones] = useState<Record<string, Zone[]>>({});
  const [expanded, setExpanded] = useState('');
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [editorCamera, setEditorCamera] = useState<CameraRecord | null | undefined>(undefined);

  const load = async () => {
    setLoading(true);
    try {
      const result = await api<{ items: CameraRecord[] }>('/cameras?limit=200');
      setCameras(result.items || []);
      setError('');
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Unable to load cameras.');
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => { void load(); }, []);

  const toggle = async (key: string) => {
    if (expanded === key) { setExpanded(''); return; }
    setExpanded(key);
    try {
      const result = await api<{ items: Zone[] }>(`/cameras/${encodeURIComponent(key)}/zones`);
      setZones((old) => ({ ...old, [key]: result.items || [] }));
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Unable to load camera zones.');
    }
  };

  const onSaved = async (cameraKey: string) => {
    setEditorCamera(undefined);
    setExpanded(cameraKey);
    await load();
    try {
      const result = await api<{ items: Zone[] }>(`/cameras/${encodeURIComponent(cameraKey)}/zones`);
      setZones((old) => ({ ...old, [cameraKey]: result.items || [] }));
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Camera saved, but zones could not be refreshed.');
    }
  };

  return <div className="page-stack">
    <section className="page-heading">
      <div>
        <div className="eyebrow">INFRASTRUCTURE</div>
        <h1>Cameras & zones</h1>
        <p>Register cameras, calibrate a reference frame, draw polygon zones and choose monitored classes. PostgreSQL is the source of truth.</p>
      </div>
      <button className="button button-primary" onClick={() => setEditorCamera(null)}><Plus size={16} /> Register camera</button>
    </section>

    <div className="camera-summary-strip">
      <div><Camera size={17} /><strong>{cameras.length}</strong><span>registered cameras</span></div>
      <div><RadioTower size={17} /><strong>{cameras.filter((c) => c.enabled).length}</strong><span>enabled cameras</span></div>
      <div><MapPin size={17} /><strong>{Object.values(zones).reduce((n, z) => n + z.length, 0)}</strong><span>zones loaded</span></div>
    </div>

    <Panel title="Camera registry" subtitle="Open a camera to inspect its active spatial configuration, or edit its details and zones directly in this dashboard." action={<button className="button button-quiet" onClick={() => void load()}><RefreshCw size={14} /> Refresh</button>}>
      {error && <div className="error-banner compact">{error}</div>}
      {loading ? <Loading /> : cameras.length === 0 ? (
        <EmptyState title="No cameras registered" description="Register a camera, upload a calibration video, capture its reference frame and draw your first zone." icon={<Camera size={22} />} />
      ) : (
        <div className="camera-registry-list">
          {cameras.map((camera) => (
            <div className={`camera-registry-card ${expanded === camera.camera_key ? 'expanded' : ''}`} key={camera.id}>
              <div className="camera-registry-head camera-registry-head-static">
                <button className="camera-registry-expand" onClick={() => void toggle(camera.camera_key)} aria-label={`Inspect ${camera.name}`}>
                  <div className="camera-registry-icon"><Camera size={20} /></div>
                  <div className="camera-registry-info">
                    <strong>{camera.name}</strong>
                    <span>{camera.camera_key} · {camera.location || 'Location not specified'}</span>
                  </div>
                  <div className="camera-registry-specs">
                    <span>{camera.frame_width && camera.frame_height ? `${camera.frame_width}×${camera.frame_height}` : 'Calibration needed'}</span>
                    <span>{camera.fps ? `${camera.fps} FPS` : 'FPS not specified'}</span>
                  </div>
                  <StatusPill value={camera.enabled ? 'enabled' : 'disabled'} />
                  {expanded === camera.camera_key ? <ChevronUp size={17} /> : <ChevronDown size={17} />}
                </button>
                <button className="button button-quiet camera-edit-button" onClick={() => setEditorCamera(camera)}><Settings2 size={14} /> Configure</button>
              </div>
              {expanded === camera.camera_key && (
                <div className="camera-zones-expanded">
                  <div className="section-title-row">
                    <div><h4>Configured zones</h4><p>Polygons use normalized [0, 1] coordinates and are versioned in PostgreSQL.</p></div>
                  </div>
                  {!zones[camera.camera_key] ? <Loading label="Loading zones…" /> : zones[camera.camera_key].length === 0 ? (
                    <EmptyState title="No zones stored" description="Use Configure to add restricted, monitored or permitted polygons." />
                  ) : (
                    <div className="zone-grid">
                      {zones[camera.camera_key].map((zone) => (
                        <div className={`zone-mini-card ${!zone.enabled ? 'zone-disabled' : ''}`} key={zone.id}>
                          <div className={`zone-color zone-${zone.zone_type}`} />
                          <div className="zone-mini-main">
                            <strong>{zone.name}</strong>
                            <span>{zone.zone_key} · Version {zone.current_config_version}{zone.enabled ? '' : ' · Disabled'}</span>
                            <small>{zone.polygon_normalized.length} polygon vertices · {zone.monitored_global_class_ids?.length || 0} classes selected</small>
                          </div>
                          <ZonePolygonPreview points={zone.polygon_normalized} zoneType={zone.zone_type} />
                          <StatusPill value={zone.zone_type} />
                        </div>
                      ))}
                    </div>
                  )}
                </div>
              )}
            </div>
          ))}
        </div>
      )}
    </Panel>

    {editorCamera !== undefined && (
      <CameraZoneEditor
        camera={editorCamera || undefined}
        onClose={() => setEditorCamera(undefined)}
        onSaved={onSaved}
      />
    )}
  </div>;
}

function ZonePolygonPreview({ points, zoneType }: { points: number[][]; zoneType: string }) {
  const safePoints = (points || []).filter((point) => Array.isArray(point) && point.length >= 2 && point.every((value) => Number.isFinite(value)));
  if (safePoints.length < 3) return <div className="zone-preview-empty">No polygon</div>;
  const svgPoints = safePoints.map(([x, y]) => `${Math.max(0, Math.min(1, x)) * 100},${Math.max(0, Math.min(1, y)) * 72}`).join(' ');
  return <svg className={`zone-polygon-preview zone-preview-${zoneType}`} viewBox="0 0 100 72" role="img" aria-label={`${zoneType} zone polygon preview`}>
    <rect x="1" y="1" width="98" height="70" rx="5" className="zone-preview-grid" />
    <path d="M 0 18 H 100 M 0 36 H 100 M 0 54 H 100 M 25 0 V 72 M 50 0 V 72 M 75 0 V 72" className="zone-preview-guides" />
    <polygon points={svgPoints} className="zone-preview-shape" />
  </svg>;
}
