import { useEffect, useRef, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { AlertCircle, CheckCircle2, CloudUpload, Cpu, FileVideo2, FolderUp, HardDrive, Info, ShieldCheck, X } from 'lucide-react';
import { api, formatBytes, uploadVideo } from '../lib/api';
import type { Camera, DashboardOverview } from '../lib/types';
import { StatusPill } from '../components/StatusPill';

export function UploadPage() {
  const [cameras, setCameras] = useState<Camera[]>([]);
  const [cameraKey, setCameraKey] = useState('');
  const [file, setFile] = useState<File | null>(null);
  const [progress, setProgress] = useState(0);
  const [uploading, setUploading] = useState(false);
  const [error, setError] = useState('');
  const [workerOnline, setWorkerOnline] = useState(false);
  const [dragging, setDragging] = useState(false);
  const inputRef = useRef<HTMLInputElement>(null);
  const navigate = useNavigate();

  useEffect(() => {
    api<{ items: Camera[] }>('/cameras?enabled=true').then((result) => {
      setCameras(result.items || []);
      if (result.items?.length) setCameraKey(result.items[0].camera_key);
    }).catch((e) => setError(e.message || 'Unable to load registered cameras.'));
    api<DashboardOverview>('/dashboard/overview').then((result) => setWorkerOnline(result.workers.some((w) => w.online))).catch(() => setWorkerOnline(false));
  }, []);

  const acceptFile = (candidate?: File) => {
    if (!candidate) return;
    const allowed = ['.mp4', '.mov', '.mkv', '.avi', '.m4v'];
    const ext = `.${candidate.name.split('.').pop()?.toLowerCase() || ''}`;
    if (!allowed.includes(ext)) { setError('Unsupported format. Please use MP4, MOV, MKV, AVI or M4V.'); return; }
    if (candidate.size === 0) { setError('The selected file is empty.'); return; }
    setError(''); setFile(candidate); setProgress(0);
  };

  const submit = async () => {
    if (!file || !cameraKey || uploading) return;
    setUploading(true); setError(''); setProgress(0);
    try {
      const result = await uploadVideo(cameraKey, file, setProgress);
      navigate(`/analyses/${result.analysis_run_id}`);
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Video upload failed.');
    } finally { setUploading(false); }
  };

  return <div className="page-stack page-narrow">
    <section className="page-heading"><div><div className="eyebrow">AI VIDEO INTAKE</div><h1>Upload for analysis</h1><p>Submit a CCTV recording, select its source camera and follow every processing stage from upload to final intelligence report.</p></div><div className="heading-icon"><CloudUpload size={24} /></div></section>

    <div className="upload-layout">
      <div className="upload-main panel">
        <div className="section-title-row"><div><h3>Source video</h3><p>Select a recording to process through the surveillance pipeline.</p></div><span className="step-counter">01 / 02</span></div>
        <div className={`dropzone ${dragging ? 'dropzone-active' : ''} ${file ? 'has-file' : ''}`} onDragOver={(e) => { e.preventDefault(); setDragging(true); }} onDragLeave={() => setDragging(false)} onDrop={(e) => { e.preventDefault(); setDragging(false); acceptFile(e.dataTransfer.files?.[0]); }} onClick={() => inputRef.current?.click()} role="button" tabIndex={0} onKeyDown={(e) => { if (e.key === 'Enter' || e.key === ' ') inputRef.current?.click(); }}>
          <input ref={inputRef} type="file" accept="video/mp4,video/quicktime,video/x-matroska,video/x-msvideo,.m4v" hidden onChange={(e) => acceptFile(e.target.files?.[0])} />
          {file ? <><div className="dropzone-icon success"><FileVideo2 size={28} /></div><strong>{file.name}</strong><span>{formatBytes(file.size)} · Ready to upload</span><button className="button button-quiet" type="button" onClick={(e) => { e.stopPropagation(); setFile(null); }}><X size={14} /> Remove file</button></> : <><div className="dropzone-icon"><FolderUp size={28} /></div><strong>Drop your video here</strong><span>or <b>browse files</b> from your computer</span><small>MP4 · MOV · MKV · AVI · M4V</small></>}
        </div>
        {uploading && <div className="upload-progress"><div className="progress-label"><span>Uploading source video</span><strong>{progress}%</strong></div><div className="progress-track"><div className="progress-fill" style={{ width: `${progress}%` }} /></div></div>}
        <div className="form-block"><label htmlFor="camera-select">Associate with camera</label><div className="select-wrap"><select id="camera-select" value={cameraKey} onChange={(e) => setCameraKey(e.target.value)} disabled={uploading}><option value="">Select a registered camera</option>{cameras.map((camera) => <option key={camera.id} value={camera.camera_key}>{camera.name} · {camera.camera_key}{camera.location ? ` · ${camera.location}` : ''}</option>)}</select></div><span className="field-hint">The camera must be registered in PostgreSQL and its matching zone configuration must be available to the GPU worker.</span></div>
        {error && <div className="error-banner compact"><AlertCircle size={16} />{error}</div>}
        <div className="upload-actions"><button className="button button-primary button-large" disabled={!file || !cameraKey || uploading || cameras.length === 0} onClick={submit}>{uploading ? <><span className="button-spinner" /> Uploading…</> : <><CloudUpload size={17} /> Upload & start analysis</>}</button><span className="secure-note"><ShieldCheck size={14} /> Upload stored in persistent server storage</span></div>
      </div>

      <aside className="upload-side">
        <div className="panel worker-ready-panel"><div className="side-panel-heading"><span className="mini-icon"><Cpu size={16} /></span><span>GPU WORKER</span></div><div className="worker-ready-state"><i className={workerOnline ? 'ready-dot' : 'offline-dot'} /><strong>{workerOnline ? 'Ready to process' : 'Worker offline'}</strong></div><p>{workerOnline ? 'Your inference worker is reporting a recent heartbeat and can claim queued jobs.' : 'The upload can still be queued, but processing will wait until the GPU worker starts.'}</p><StatusPill value={workerOnline ? 'online' : 'offline'} /></div>
        <div className="panel process-info"><div className="side-panel-heading"><span className="mini-icon blue"><Info size={16} /></span><span>WHAT HAPPENS NEXT</span></div><ol className="process-mini-list"><li><span>1</span><div><strong>Secure upload</strong><small>File is stored and fingerprinted.</small></div></li><li><span>2</span><div><strong>GPU worker claims job</strong><small>Models are loaded and pipeline starts.</small></div></li><li><span>3</span><div><strong>AI processing</strong><small>Detection, tracking, OCR, zones and analytics.</small></div></li><li><span>4</span><div><strong>Events & anomaly analysis</strong><small>Alerts, classification and evidence.</small></div></li><li><span>5</span><div><strong>Database persistence</strong><small>Results are saved for the dashboard.</small></div></li></ol></div>
        <div className="storage-note"><HardDrive size={15} /><span>Maximum upload size is controlled by the backend's <code>MAX_VIDEO_UPLOAD_BYTES</code> setting.</span></div>
      </aside>
    </div>
  </div>;
}
