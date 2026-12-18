import { ChangeEvent, MouseEvent, PointerEvent as ReactPointerEvent, useEffect, useMemo, useRef, useState } from 'react';
import {
  Camera, Check, ChevronDown, ChevronUp, CircleHelp, Crosshair,
  ImagePlus, Pencil, Plus, RotateCcw, Save, Search, Trash2, Upload,
  Video, X,
} from 'lucide-react';
import { api } from '../lib/api';
import type { Camera as CameraRecord } from '../lib/types';

type ClassCatalogItem = {
  selection_key: string;
  global_class_id: number;
  model_class_id: number;
  source_model: 'coco' | 'license_plate' | 'face_detection';
  class_name: string;
  display_label: string;
  group?: string;
};

type ZoneDraft = {
  zone_id: string;
  name: string;
  zone_type: 'restricted' | 'monitored' | 'permitted';
  polygon_normalized: number[][];
  monitored_classes: Array<Record<string, any>>;
  monitored_global_class_ids: number[];
  enabled: boolean;
};

type Calibration = {
  id: string;
  calibration_version: number;
  frame_width: number;
  frame_height: number;
  fps?: number | null;
  frame_index?: number | null;
  frame_time_ms?: number | null;
  frame_url: string;
};

const ZONE_COLORS: Record<string, string> = {
  restricted: '#ff647c',
  monitored: '#f6bd60',
  permitted: '#50d8b1',
};

export function CameraZoneEditor({
  camera,
  onClose,
  onSaved,
}: {
  camera?: CameraRecord;
  onClose: () => void;
  onSaved: (cameraKey: string) => Promise<void>;
}) {
  const [catalog, setCatalog] = useState<ClassCatalogItem[]>([]);
  const [catalogLoading, setCatalogLoading] = useState(true);
  const [catalogError, setCatalogError] = useState('');
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState('');
  const [success, setSuccess] = useState('');
  const [form, setForm] = useState({
    camera_key: camera?.camera_key || '',
    name: camera?.name || '',
    location: camera?.location || '',
    description: camera?.description || '',
    enabled: camera?.enabled ?? true,
    stream_endpoint: camera?.stream_endpoint || '',
    stream_secret_ref: camera?.stream_secret_ref || '',
  });
  const [frameWidth, setFrameWidth] = useState(camera?.frame_width || 0);
  const [frameHeight, setFrameHeight] = useState(camera?.frame_height || 0);
  const [fps, setFps] = useState(camera?.fps ? String(camera.fps) : '');
  const [calibration, setCalibration] = useState<Calibration | null>(null);
  const [calibrationVideo, setCalibrationVideo] = useState<File | null>(null);
  const [videoUrl, setVideoUrl] = useState('');
  const [frameTimeSeconds, setFrameTimeSeconds] = useState(0);
  const [frameDuration, setFrameDuration] = useState(0);
  const [frameBlob, setFrameBlob] = useState<Blob | null>(null);
  const [framePreview, setFramePreview] = useState('');
  const [frameIndex, setFrameIndex] = useState<number | null>(null);
  const [zones, setZones] = useState<ZoneDraft[]>([]);
  const [configVersion, setConfigVersion] = useState(0);
  const [zoneName, setZoneName] = useState('');
  const [zoneType, setZoneType] = useState<'restricted' | 'monitored' | 'permitted'>('restricted');
  const [zoneEnabled, setZoneEnabled] = useState(true);
  const [selectedClassIds, setSelectedClassIds] = useState<number[]>([]);
  const [classSearch, setClassSearch] = useState('');
  const [classesExpanded, setClassesExpanded] = useState(false);
  const [activePoints, setActivePoints] = useState<number[][]>([]);
  const [drawing, setDrawing] = useState(false);
  const [editingZoneId, setEditingZoneId] = useState('');
  const [draggingVertex, setDraggingVertex] = useState<number | null>(null);
  const [activeTab, setActiveTab] = useState<'camera' | 'zones'>('camera');
  const videoRef = useRef<HTMLVideoElement>(null);
  const svgRef = useRef<SVGSVGElement>(null);
  const ignoreNextClick = useRef(false);

  useEffect(() => {
    let active = true;
    api<{ catalog_version: number; total_classes: number; items: ClassCatalogItem[] }>('/cameras/class-catalog')
      .then((result) => {
        if (!active) return;
        if (result.total_classes !== 82 || result.items?.length !== 82) {
          throw new Error(`Expected the 82-class catalog; received ${result.items?.length ?? 0}.`);
        }
        setCatalog(result.items);
        setSelectedClassIds(result.items.map((item) => item.global_class_id));
      })
      .catch((e) => setCatalogError(e instanceof Error ? e.message : 'Unable to load detection classes.'))
      .finally(() => { if (active) setCatalogLoading(false); });
    return () => { active = false; };
  }, []);

  useEffect(() => {
    if (!calibrationVideo) { setVideoUrl(''); return; }
    const url = URL.createObjectURL(calibrationVideo);
    setVideoUrl(url);
    setFrameBlob(null);
    setFramePreview('');
    return () => URL.revokeObjectURL(url);
  }, [calibrationVideo]);

  useEffect(() => {
    if (!camera) return;
    let active = true;
    const load = async () => {
      try {
        const [zoneResult, calibrationResult] = await Promise.all([
          api<{ items: Array<any> }>(`/cameras/${encodeURIComponent(camera.camera_key)}/zones`),
          api<Calibration>(`/cameras/${encodeURIComponent(camera.camera_key)}/calibration`).catch(() => null),
        ]);
        if (!active) return;
        const fetchedZones: ZoneDraft[] = (zoneResult.items || []).map((zone) => ({
          zone_id: zone.zone_key,
          name: zone.name,
          zone_type: zone.zone_type,
          polygon_normalized: zone.polygon_normalized || [],
          monitored_classes: zone.monitored_classes || [],
          monitored_global_class_ids: zone.monitored_global_class_ids || [],
          enabled: Boolean(zone.enabled),
        }));
        setZones(fetchedZones);
        setConfigVersion(Math.max(0, ...(zoneResult.items || []).map((zone: any) => Number(zone.current_config_version || 0))));
        if (calibrationResult) {
          setCalibration(calibrationResult);
          setFrameWidth(calibrationResult.frame_width);
          setFrameHeight(calibrationResult.frame_height);
          setFps(calibrationResult.fps ? String(calibrationResult.fps) : (camera.fps ? String(camera.fps) : ''));
          setFrameIndex(calibrationResult.frame_index ?? null);
          setFrameTimeSeconds((calibrationResult.frame_time_ms || 0) / 1000);
          setFramePreview(calibrationResult.frame_url);
        }
      } catch (e) {
        if (active) setError(e instanceof Error ? e.message : 'Unable to load camera configuration.');
      }
    };
    void load();
    return () => { active = false; };
  }, [camera]);

  useEffect(() => {
    if (!frameBlob) return;
    const url = URL.createObjectURL(frameBlob);
    setFramePreview(url);
    return () => URL.revokeObjectURL(url);
  }, [frameBlob]);

  const filteredClasses = useMemo(() => {
    const term = classSearch.trim().toLowerCase();
    return catalog.filter((item) => !term || item.class_name.toLowerCase().includes(term)
      || item.display_label.toLowerCase().includes(term)
      || String(item.global_class_id).includes(term));
  }, [catalog, classSearch]);

  const selectedClassRecords = useMemo(
    () => catalog.filter((item) => selectedClassIds.includes(item.global_class_id)).map((item) => ({
      global_class_id: item.global_class_id,
      model_class_id: item.model_class_id,
      source_model: item.source_model,
      class_name: item.class_name,
      selection_key: item.selection_key,
    })),
    [catalog, selectedClassIds],
  );

  const handleVideoSelect = (event: ChangeEvent<HTMLInputElement>) => {
    const file = event.target.files?.[0] || null;
    if (!file) return;
    setError('');
    setCalibrationVideo(file);
    setFrameTimeSeconds(0);
    setFrameDuration(0);
  };

  const captureCurrentFrame = () => {
    const video = videoRef.current;
    if (!video || !video.videoWidth || !video.videoHeight) {
      setError('Wait for the calibration video to load before capturing a frame.');
      return;
    }
    const canvas = document.createElement('canvas');
    canvas.width = video.videoWidth;
    canvas.height = video.videoHeight;
    const context = canvas.getContext('2d');
    if (!context) {
      setError('Your browser could not create a calibration canvas.');
      return;
    }
    context.drawImage(video, 0, 0, canvas.width, canvas.height);
    canvas.toBlob((blob) => {
      if (!blob) {
        setError('Could not capture the selected calibration frame.');
        return;
      }
      setFrameBlob(blob);
      setFrameWidth(canvas.width);
      setFrameHeight(canvas.height);
      setFrameIndex(fps && Number(fps) > 0 ? Math.round(video.currentTime * Number(fps)) : null);
      setFrameTimeSeconds(video.currentTime);
      setCalibration(null);
      setSuccess('Calibration frame captured. Draw the camera zones below.');
      setActiveTab('zones');
    }, 'image/jpeg', 0.92);
  };

  const normalizedPoint = (event: ReactPointerEvent<SVGSVGElement>) => {
    const rect = event.currentTarget.getBoundingClientRect();
    return [
      Math.min(1, Math.max(0, (event.clientX - rect.left) / rect.width)),
      Math.min(1, Math.max(0, (event.clientY - rect.top) / rect.height)),
    ];
  };

  const handleCanvasClick = (event: MouseEvent<SVGSVGElement>) => {
    if (ignoreNextClick.current) { ignoreNextClick.current = false; return; }
    if (!drawing || editingZoneId || draggingVertex !== null) return;
    const point = normalizedPoint(event as unknown as ReactPointerEvent<SVGSVGElement>);
    setActivePoints((old) => [...old, point]);
    setError('');
  };

  const handleVertexPointerDown = (event: ReactPointerEvent<SVGCircleElement>, index: number) => {
    if (!editingZoneId) return;
    event.preventDefault();
    event.stopPropagation();
    ignoreNextClick.current = true;
    setDraggingVertex(index);
    event.currentTarget.setPointerCapture(event.pointerId);
  };

  const handleCanvasPointerMove = (event: ReactPointerEvent<SVGSVGElement>) => {
    if (draggingVertex === null || !editingZoneId) return;
    const point = normalizedPoint(event);
    setActivePoints((old) => old.map((value, index) => index === draggingVertex ? point : value));
  };

  const handleCanvasPointerUp = () => setDraggingVertex(null);

  const startNewZone = () => {
    setEditingZoneId('');
    setActivePoints([]);
    setZoneName('');
    setZoneType('restricted');
    setZoneEnabled(true);
    setSelectedClassIds(catalog.map((item) => item.global_class_id));
    setDrawing(true);
    setActiveTab('zones');
  };

  const editZone = (zone: ZoneDraft) => {
    setEditingZoneId(zone.zone_id);
    setActivePoints(zone.polygon_normalized.map((point) => [...point]));
    setZoneName(zone.name);
    setZoneType(zone.zone_type);
    setZoneEnabled(zone.enabled);
    setSelectedClassIds(zone.monitored_global_class_ids || []);
    setDrawing(false);
    setActiveTab('zones');
  };

  const saveZoneDraft = () => {
    const name = zoneName.trim();
    if (!name) { setError('Enter a zone name.'); return; }
    if (activePoints.length < 3) { setError('A zone polygon needs at least three vertices.'); return; }
    if (selectedClassIds.length === 0) { setError('Select at least one detection class for this zone.'); return; }
    if (editingZoneId) {
      setZones((old) => old.map((zone) => zone.zone_id === editingZoneId ? {
        ...zone,
        name,
        zone_type: zoneType,
        enabled: zoneEnabled,
        polygon_normalized: activePoints,
        monitored_classes: selectedClassRecords,
        monitored_global_class_ids: [...selectedClassIds].sort((a, b) => a - b),
      } : zone));
      setSuccess(`${editingZoneId} changes saved to the pending configuration.`);
    } else {
      const used = zones.map((zone) => Number(zone.zone_id.match(/^ZONE_(\d+)$/)?.[1] || 0));
      const nextId = `ZONE_${String(Math.max(0, ...used) + 1).padStart(3, '0')}`;
      setZones((old) => [...old, {
        zone_id: nextId,
        name,
        zone_type: zoneType,
        enabled: zoneEnabled,
        polygon_normalized: activePoints,
        monitored_classes: selectedClassRecords,
        monitored_global_class_ids: [...selectedClassIds].sort((a, b) => a - b),
      }]);
      setSuccess(`${nextId} added to the pending configuration.`);
    }
    setActivePoints([]);
    setEditingZoneId('');
    setDrawing(false);
    setZoneName('');
    setError('');
  };

  const deleteZone = (zoneId: string) => {
    if (!window.confirm(`Remove ${zoneId} from the new configuration? Previous saved versions remain in the database.`)) return;
    setZones((old) => old.filter((zone) => zone.zone_id !== zoneId));
    if (editingZoneId === zoneId) {
      setEditingZoneId(''); setActivePoints([]); setDrawing(false);
    }
  };

  const setClassGroup = (group: 'all' | 'coco' | 'plates' | 'faces') => {
    const ids = group === 'all' ? catalog.map((item) => item.global_class_id)
      : group === 'coco' ? catalog.filter((item) => item.source_model === 'coco').map((item) => item.global_class_id)
      : group === 'plates' ? [80] : [81];
    setSelectedClassIds(ids);
  };

  const toggleClass = (id: number) => {
    setSelectedClassIds((old) => old.includes(id) ? old.filter((value) => value !== id) : [...old, id]);
  };

  const saveConfiguration = async () => {
    setError(''); setSuccess('');
    if (!/^[A-Za-z0-9_-]{1,64}$/.test(form.camera_key.trim())) { setError('Camera key can contain letters, numbers, underscores and hyphens only.'); return; }
    if (!form.name.trim()) { setError('Camera name is required.'); return; }
    if (!frameWidth || !frameHeight || !framePreview) { setError('Upload a representative calibration video and capture a reference frame.'); return; }
    if (!camera && !frameBlob) { setError('A calibration frame is required when registering a new camera.'); return; }
    if (zones.some((zone) => zone.polygon_normalized.length < 3 || zone.monitored_global_class_ids.length === 0)) {
      setError('Every zone must have a valid polygon and at least one monitored detection class.'); return;
    }
    if (form.stream_endpoint && form.stream_endpoint.includes('@')) {
      setError('Do not include stream credentials in the endpoint. Store credentials in a secret manager and enter a secret reference instead.'); return;
    }

    const fpsValue = fps.trim() ? Number(fps) : null;
    if (fpsValue !== null && (!Number.isFinite(fpsValue) || fpsValue <= 0)) { setError('FPS must be a positive number or left empty.'); return; }
    const cameraPayload = {
      camera_key: form.camera_key.trim(),
      name: form.name.trim(),
      location: form.location.trim(),
      description: form.description.trim(),
      frame_width: frameWidth,
      frame_height: frameHeight,
      fps: fpsValue,
      enabled: form.enabled,
      stream_endpoint: form.stream_endpoint.trim() || null,
      stream_secret_ref: form.stream_secret_ref.trim() || null,
      extra_metadata: { calibration_source: 'frontend_video_frame', calibration_frame_index: frameIndex, calibration_time_ms: Math.round(frameTimeSeconds * 1000) },
    };
    const zonePayload = {
      config_version: configVersion + 1,
      schema_version: 2,
      class_catalog_version: 1,
      coordinate_space: 'normalized_0_1',
      created_by: 'dashboard_operator',
      zones: zones.map((zone) => ({
        zone_id: zone.zone_id,
        name: zone.name,
        zone_type: zone.zone_type,
        polygon_normalized: zone.polygon_normalized,
        monitored_classes: zone.monitored_classes,
        monitored_global_class_ids: zone.monitored_global_class_ids,
        enabled: zone.enabled,
      })),
    };
    const body = new FormData();
    body.append('camera_json', JSON.stringify(cameraPayload));
    body.append('zone_config_json', JSON.stringify(zonePayload));
    if (frameBlob) body.append('calibration_frame', frameBlob, 'calibration-frame.jpg');
    if (frameIndex !== null) body.append('calibration_frame_index', String(frameIndex));
    body.append('calibration_time_ms', String(Math.round(frameTimeSeconds * 1000)));

    setSaving(true);
    try {
      const result = camera
        ? await api<{ camera: CameraRecord }>(`/cameras/${encodeURIComponent(camera.camera_key)}/configuration`, { method: 'PUT', body })
        : await api<{ camera: CameraRecord }>('/cameras/onboard', { method: 'POST', body });
      await onSaved(result.camera.camera_key);
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Could not save camera and zone configuration.');
    } finally {
      setSaving(false);
    }
  };

  const frameTimeLabel = `${frameTimeSeconds.toFixed(3)} s${frameIndex !== null ? ` · frame ${frameIndex}` : ''}`;

  return <div className="modal-backdrop camera-editor-backdrop" onMouseDown={(event) => { if (event.target === event.currentTarget) onClose(); }}>
    <section className="camera-editor-modal" role="dialog" aria-modal="true" aria-labelledby="camera-editor-title">
      <header className="camera-editor-header">
        <div className="camera-editor-brand"><div className="camera-editor-mark"><Camera size={20} /></div><div><div className="eyebrow">CAMERA CONFIGURATION</div><h2 id="camera-editor-title">{camera ? 'Edit camera & zones' : 'Register a new camera'}</h2><p>Calibrate the camera, draw zones and choose the exact detection classes saved to PostgreSQL.</p></div></div>
        <button className="icon-button" onClick={onClose} aria-label="Close editor"><X size={19} /></button>
      </header>

      <div className="camera-editor-tabs">
        <button className={activeTab === 'camera' ? 'active' : ''} onClick={() => setActiveTab('camera')}><span>01</span> Camera & calibration</button>
        <button className={activeTab === 'zones' ? 'active' : ''} onClick={() => setActiveTab('zones')}><span>02</span> Polygon zones <b>{zones.length}</b></button>
      </div>

      <div className="camera-editor-body">
        {error && <div className="error-banner compact">{error}</div>}
        {success && <div className="camera-editor-success"><Check size={15} />{success}</div>}
        {catalogError && <div className="error-banner compact">Class catalog: {catalogError}</div>}

        {activeTab === 'camera' ? <div className="camera-editor-grid">
          <div className="camera-editor-form-column">
            <div className="camera-form-section"><div className="camera-form-section-title"><span>01</span><div><strong>Camera identity</strong><small>Stable identifier used by uploads, events and analysis runs.</small></div></div>
              <div className="form-grid camera-form-grid">
                <div className="form-block"><label>Camera key</label><input required disabled={Boolean(camera)} maxLength={64} pattern="[A-Za-z0-9_-]+" value={form.camera_key} onChange={(e) => setForm({ ...form, camera_key: e.target.value })} placeholder="CAM_003" /></div>
                <div className="form-block"><label>Camera name</label><input required maxLength={160} value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} placeholder="Northern Gate Camera" /></div>
                <div className="form-block full"><label>Physical / logical location</label><input value={form.location} onChange={(e) => setForm({ ...form, location: e.target.value })} placeholder="Northern checkpoint · Sector 4" /></div>
                <div className="form-block full"><label>Description</label><textarea value={form.description} onChange={(e) => setForm({ ...form, description: e.target.value })} placeholder="Camera coverage and operational notes" /></div>
                <div className="form-block"><label>RTSP / stream endpoint <span className="subtle-label">Optional</span></label><input value={form.stream_endpoint} onChange={(e) => setForm({ ...form, stream_endpoint: e.target.value })} placeholder="rtsp://camera-host:554/stream" /></div>
                <div className="form-block"><label>Stream secret reference <span className="subtle-label">Optional</span></label><input value={form.stream_secret_ref} onChange={(e) => setForm({ ...form, stream_secret_ref: e.target.value })} placeholder="secret-manager/camera-03" /></div>
                <label className="camera-enabled-toggle"><input type="checkbox" checked={form.enabled} onChange={(e) => setForm({ ...form, enabled: e.target.checked })} /> Camera enabled for video processing</label>
              </div>
            </div>
            <div className="camera-form-section"><div className="camera-form-section-title"><span>02</span><div><strong>Calibration source</strong><small>Upload a representative video from this exact camera and choose a frame for polygon drawing.</small></div></div>
              <label className="calibration-upload-zone"><input type="file" accept="video/mp4,video/quicktime,video/x-matroska,video/x-msvideo,.mp4,.mov,.mkv,.avi,.m4v" onChange={handleVideoSelect} /><Upload size={20} /><strong>{calibrationVideo?.name || 'Choose calibration video'}</strong><small>MP4, MOV, MKV or AVI · Video is previewed in your browser; only the selected calibration frame is uploaded.</small></label>
              {videoUrl && <div className="calibration-video-wrap"><video ref={videoRef} src={videoUrl} controls preload="metadata" onLoadedMetadata={(event) => { const video = event.currentTarget; setFrameWidth(video.videoWidth); setFrameHeight(video.videoHeight); setFrameDuration(video.duration || 0); setFrameTimeSeconds(video.currentTime || 0); }} onTimeUpdate={(event) => setFrameTimeSeconds(event.currentTarget.currentTime)} /><div className="calibration-video-meta"><span>{frameWidth && frameHeight ? `${frameWidth} × ${frameHeight}` : 'Reading video dimensions…'}</span><span>{frameDuration ? `${frameDuration.toFixed(2)} seconds` : 'Duration —'}</span></div><div className="form-block calibration-fps"><label>Video FPS <span className="subtle-label">Enter if known; otherwise leave blank</span></label><input type="number" min="0.1" step="0.01" value={fps} onChange={(e) => { setFps(e.target.value); const value = Number(e.target.value); setFrameIndex(value > 0 ? Math.round(frameTimeSeconds * value) : null); }} placeholder="e.g. 25 or 30" /></div><div className="calibration-actions"><span>Selected position: {frameTimeLabel}</span><button type="button" className="button button-primary" onClick={captureCurrentFrame}><ImagePlus size={15} /> Use current frame</button></div></div>}
              {framePreview && <div className="calibration-dimensions"><Check size={14} /> Calibration frame: {frameWidth} × {frameHeight}{calibration?.calibration_version ? ` · saved version ${calibration.calibration_version}` : ' · new frame ready'}</div>}
            </div>
          </div>
          <aside className="camera-editor-side-note"><div className="side-note-icon"><CircleHelp size={18} /></div><strong>Why calibration matters</strong><p>Zones are stored as normalized polygon coordinates from 0 to 1. The selected frame establishes the camera resolution and aspect ratio used to apply those polygons to later videos.</p><div className="calibration-fact"><span>Frame width</span><b>{frameWidth || '—'} px</b></div><div className="calibration-fact"><span>Frame height</span><b>{frameHeight || '—'} px</b></div><div className="calibration-fact"><span>FPS</span><b>{fps || 'Not specified'}</b></div><div className="calibration-fact"><span>Saved calibration</span><b>{calibration ? `v${calibration.calibration_version}` : frameBlob ? 'New frame' : 'Not selected'}</b></div></aside>
        </div> : <div className="zone-editor-layout">
          <div className="zone-editor-main">
            <div className="zone-editor-toolbar"><div><strong>Camera zone canvas</strong><small>Left-click to add vertices. Right-click to undo the last point. Drag vertices while editing.</small></div><div className="zone-editor-toolbar-actions"><button type="button" className="button button-quiet" onClick={startNewZone}><Plus size={14} /> New zone</button><button type="button" className="button button-quiet" onClick={() => { setActivePoints([]); setDrawing(false); setEditingZoneId(''); }}><RotateCcw size={14} /> Clear drawing</button></div></div>
            {!framePreview ? <div className="zone-no-frame"><Video size={28} /><strong>No calibration frame selected</strong><p>Go to Camera & calibration, upload a representative video, seek to the desired frame and click “Use current frame”.</p><button className="button button-primary" onClick={() => setActiveTab('camera')}>Choose calibration video</button></div> : <div className="zone-canvas-shell">
              <div className="zone-canvas-stage" style={{ aspectRatio: `${frameWidth || 16}/${frameHeight || 9}` }}>
                <img src={framePreview} alt="Camera calibration frame" className="zone-calibration-image" />
                <svg ref={svgRef} className={`zone-drawing-svg ${drawing || editingZoneId ? 'is-drawing' : ''}`} viewBox={`0 0 ${frameWidth || 16} ${frameHeight || 9}`} preserveAspectRatio="none" onClick={handleCanvasClick} onContextMenu={(event) => { event.preventDefault(); if (activePoints.length) setActivePoints((old) => old.slice(0, -1)); }} onPointerMove={handleCanvasPointerMove} onPointerUp={handleCanvasPointerUp} onPointerCancel={handleCanvasPointerUp}>
                  {zones.filter((zone) => zone.zone_id !== editingZoneId && zone.polygon_normalized.length >= 3).map((zone) => <g key={zone.zone_id} className="zone-svg-group">
                    <polygon points={zone.polygon_normalized.map(([x, y]) => `${x * frameWidth},${y * frameHeight}`).join(' ')} fill={ZONE_COLORS[zone.zone_type]} fillOpacity={zone.enabled ? 0.18 : 0.06} stroke={ZONE_COLORS[zone.zone_type]} strokeWidth={Math.max(2, frameWidth / 600)} strokeDasharray={zone.enabled ? undefined : '8 6'} />
                    <text x={zone.polygon_normalized[0][0] * frameWidth + 8} y={zone.polygon_normalized[0][1] * frameHeight - 8} fill="#ffffff" fontSize={Math.max(18, frameWidth / 55)} stroke="#08121a" strokeWidth={Math.max(3, frameWidth / 220)} paintOrder="stroke">{zone.name}</text>
                  </g>)}
                  {activePoints.length > 0 && <g>
                    {activePoints.length >= 3 && <polygon points={activePoints.map(([x, y]) => `${x * frameWidth},${y * frameHeight}`).join(' ')} fill={ZONE_COLORS[zoneType]} fillOpacity="0.24" stroke={ZONE_COLORS[zoneType]} strokeWidth={Math.max(3, frameWidth / 500)} strokeDasharray={editingZoneId ? undefined : '10 7'} />}
                    {activePoints.length >= 2 && <polyline points={activePoints.map(([x, y]) => `${x * frameWidth},${y * frameHeight}`).join(' ')} fill="none" stroke="#55e4d0" strokeWidth={Math.max(3, frameWidth / 500)} />}
                    {activePoints.map(([x, y], index) => <circle key={index} cx={x * frameWidth} cy={y * frameHeight} r={Math.max(7, frameWidth / 100)} fill="#55e4d0" stroke="#09231f" strokeWidth={Math.max(2, frameWidth / 700)} className={editingZoneId ? 'zone-vertex draggable' : 'zone-vertex'} onPointerDown={(event) => handleVertexPointerDown(event, index)} />)}
                  </g>}
                </svg>
              </div>
              <div className="zone-canvas-footer"><span><Crosshair size={14} /> {activePoints.length} vertices {editingZoneId ? `· editing ${editingZoneId}` : drawing ? '· drawing new zone' : '· select New zone to draw'}</span><span>Coordinates are normalized to [0, 1]</span></div>
            </div>}

            <div className="zone-metadata-editor">
              <div className="zone-metadata-heading"><div><strong>{editingZoneId ? `Edit ${editingZoneId}` : 'New zone definition'}</strong><small>Choose the zone behaviour and which model classes should be evaluated inside it.</small></div><label className="zone-enabled-inline"><input type="checkbox" checked={zoneEnabled} onChange={(e) => setZoneEnabled(e.target.checked)} /> Enabled</label></div>
              <div className="zone-metadata-fields"><div className="form-block"><label>Zone name</label><input value={zoneName} onChange={(e) => setZoneName(e.target.value)} placeholder="Border restricted area" /></div><div className="form-block"><label>Zone type</label><select value={zoneType} onChange={(e) => setZoneType(e.target.value as typeof zoneType)}><option value="restricted">Restricted zone</option><option value="monitored">Monitored zone</option><option value="permitted">Permitted zone</option></select></div></div>
              <div className="zone-type-explainer"><span className={`zone-type-dot zone-type-${zoneType}`} />{zoneType === 'restricted' ? 'Restricted: unauthorized presence, entry and loitering can generate security events. Objects are highlighted red.' : zoneType === 'monitored' ? 'Monitored: observe activity and apply configured loitering/crowd/vehicle analytics without restricted-zone highlighting.' : 'Permitted: retain occupancy and movement analytics without intrusion or loitering alerts.'}</div>
              <div className="class-picker-head"><div><strong>Detection classes</strong><small>{selectedClassIds.length} of 82 classes selected</small></div><button className="button button-quiet" onClick={() => setClassesExpanded((v) => !v)}>{classesExpanded ? <ChevronUp size={14} /> : <ChevronDown size={14} />}{classesExpanded ? 'Hide classes' : 'Choose classes'}</button></div>
              {classesExpanded && <div className="class-picker">
                <div className="class-picker-actions"><button onClick={() => setClassGroup('all')}>All 82</button><button onClick={() => setClassGroup('coco')}>COCO 80</button><button onClick={() => setClassGroup('plates')}>License plate</button><button onClick={() => setClassGroup('faces')}>Face</button><button onClick={() => setSelectedClassIds([])}>Clear</button></div>
                <label className="class-search"><Search size={14} /><input value={classSearch} onChange={(e) => setClassSearch(e.target.value)} placeholder="Search by class name or global ID" /></label>
                {catalogLoading ? <div className="class-picker-loading">Loading model class catalog…</div> : <div className="class-option-grid">{filteredClasses.map((item) => <label key={item.global_class_id} className="class-option"><input type="checkbox" checked={selectedClassIds.includes(item.global_class_id)} onChange={() => toggleClass(item.global_class_id)} /><span className="class-option-id">{String(item.global_class_id).padStart(2, '0')}</span><span>{item.class_name}</span><small>{item.source_model === 'coco' ? 'COCO' : item.source_model === 'license_plate' ? 'PLATE' : 'FACE'}</small></label>)}</div>}
              </div>}
              <div className="zone-edit-actions">
                <button className="button button-quiet" onClick={() => { setActivePoints([]); setEditingZoneId(''); setDrawing(false); }}>Cancel zone edit</button>
                <button className="button button-primary" disabled={!framePreview || activePoints.length < 3 || catalogLoading} onClick={saveZoneDraft}><Check size={14} />{editingZoneId ? 'Apply zone changes' : 'Finish & add zone'}</button>
              </div>
            </div>
          </div>

          <aside className="zone-list-sidebar"><div className="zone-list-title"><div><strong>Zones in this camera</strong><small>{zones.length} configured polygons · Version {configVersion || 'new'}</small></div><button className="icon-button" onClick={startNewZone} title="Add zone"><Plus size={17} /></button></div>
            {zones.length === 0 ? <div className="zone-list-empty">No zones yet. Draw your first polygon on the calibration frame.</div> : <div className="zone-list-items">{zones.map((zone) => <div key={zone.zone_id} className={`zone-list-item ${editingZoneId === zone.zone_id ? 'selected' : ''}`}><div className="zone-list-item-top"><i style={{ background: ZONE_COLORS[zone.zone_type] }} /><strong>{zone.name}</strong><span>{zone.zone_id}</span></div><div className="zone-list-item-meta"><span className={`zone-type-label ${zone.zone_type}`}>{zone.zone_type}</span><span>{zone.monitored_global_class_ids.length} classes</span><span>{zone.enabled ? 'Enabled' : 'Disabled'}</span></div><div className="zone-list-item-actions"><button onClick={() => editZone(zone)}><Pencil size={13} /> Edit</button><button className="danger" onClick={() => deleteZone(zone.zone_id)}><Trash2 size={13} /> Remove</button></div></div>)}</div>}
            <div className="zone-list-note"><strong>Configuration is versioned</strong><p>Saving creates a new immutable zone snapshot. Existing analysis runs keep the configuration version they were submitted with.</p></div>
          </aside>
        </div>}
      </div>

      <footer className="camera-editor-footer"><div className="camera-save-summary"><span>{zones.length} zones</span><span>{zones.filter((zone) => zone.enabled).length} enabled</span><span>{frameWidth && frameHeight ? `${frameWidth}×${frameHeight}` : 'No calibration'}</span></div><div><button className="button button-quiet" onClick={onClose}>Cancel</button><button className="button button-primary" disabled={saving || catalogLoading || !catalog.length} onClick={() => void saveConfiguration()}><Save size={15} />{saving ? 'Saving configuration…' : camera ? 'Save camera & zones' : 'Register camera & zones'}</button></div></footer>
    </section>
  </div>;
}
