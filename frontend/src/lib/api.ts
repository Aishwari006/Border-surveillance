export class ApiError extends Error {
  status: number;
  detail: unknown;
  constructor(message: string, status: number, detail?: unknown) {
    super(message);
    this.name = 'ApiError';
    this.status = status;
    this.detail = detail;
  }
}

export async function api<T>(path: string, init: RequestInit = {}): Promise<T> {
  const headers = new Headers(init.headers || {});
  if (init.body && !(init.body instanceof FormData) && !headers.has('Content-Type')) {
    headers.set('Content-Type', 'application/json');
  }
  const requestPath = path.startsWith('/health') || path.startsWith('/api/')
    ? path
    : `/api/v1/${path.replace(/^\/+/, '')}`;
  const response = await fetch(requestPath, {
    ...init,
    headers,
    credentials: 'same-origin',
  });
  const text = await response.text();
  let payload: any = null;
  if (text) {
    try { payload = JSON.parse(text); } catch { payload = text; }
  }
  if (!response.ok) {
    if (response.status === 401 && !path.includes('/auth/login') && !path.includes('/auth/me')) {
      window.dispatchEvent(new Event('auth:unauthorized'));
    }
    const detail = payload?.detail ?? payload?.message ?? payload;
    const message = typeof detail === 'string' ? detail : `Request failed (${response.status})`;
    throw new ApiError(message, response.status, detail);
  }
  return payload as T;
}

export type UploadResult = {
  analysis_run_id: string;
  status: string;
  camera_key: string;
  source_video_filename: string;
  source_video_size_bytes: number;
  zone_config_version?: number;
  camera_calibration_version?: number;
  message: string;
};

export function uploadVideo(
  cameraKey: string,
  file: File,
  onProgress: (percent: number) => void,
): Promise<UploadResult> {
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    const body = new FormData();
    body.append('camera_key', cameraKey);
    body.append('file', file);
    xhr.open('POST', '/api/v1/analysis-runs/upload');
    xhr.withCredentials = true;
    xhr.upload.onprogress = (event) => {
      if (event.lengthComputable) onProgress(Math.round((event.loaded / event.total) * 100));
    };
    xhr.onerror = () => reject(new Error('Network error while uploading the video.'));
    xhr.onabort = () => reject(new Error('Upload was cancelled.'));
    xhr.onload = () => {
      let payload: any;
      try { payload = JSON.parse(xhr.responseText); } catch { payload = xhr.responseText; }
      if (xhr.status >= 200 && xhr.status < 300) resolve(payload as UploadResult);
      else {
        if (xhr.status === 401) window.dispatchEvent(new Event('auth:unauthorized'));
        reject(new ApiError(payload?.detail || `Upload failed (${xhr.status})`, xhr.status, payload));
      }
    };
    xhr.send(body);
  });
}

export function usePollingInterval(active: boolean, intervalMs = 2500) {
  return active ? intervalMs : null;
}

export function formatDate(value?: string | null) {
  if (!value) return '—';
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return value;
  return new Intl.DateTimeFormat(undefined, { dateStyle: 'medium', timeStyle: 'short' }).format(date);
}

export function formatDuration(ms?: number | null) {
  if (ms == null || !Number.isFinite(ms)) return '—';
  const total = Math.max(0, Math.floor(ms / 1000));
  const hours = Math.floor(total / 3600);
  const minutes = Math.floor((total % 3600) / 60);
  const seconds = total % 60;
  if (hours) return `${hours}h ${minutes}m ${seconds}s`;
  if (minutes) return `${minutes}m ${seconds}s`;
  return `${seconds}s`;
}

export function formatBytes(bytes?: number | null) {
  if (bytes == null || !Number.isFinite(bytes)) return '—';
  if (bytes < 1024) return `${bytes} B`;
  const units = ['KB', 'MB', 'GB', 'TB'];
  let value = bytes / 1024;
  let index = 0;
  while (value >= 1024 && index < units.length - 1) { value /= 1024; index += 1; }
  return `${value.toFixed(1)} ${units[index]}`;
}

export function formatTimecode(ms?: number | null) {
  if (ms == null || !Number.isFinite(ms)) return '—';
  const seconds = Math.floor(ms / 1000);
  const h = Math.floor(seconds / 3600);
  const m = Math.floor((seconds % 3600) / 60);
  const s = seconds % 60;
  const fraction = Math.floor(ms % 1000).toString().padStart(3, '0');
  return `${h.toString().padStart(2, '0')}:${m.toString().padStart(2, '0')}:${s.toString().padStart(2, '0')}.${fraction}`;
}

export function titleCase(value?: string | null) {
  if (!value) return 'Unknown';
  return value.replace(/[_-]+/g, ' ').replace(/\b\w/g, (char) => char.toUpperCase());
}

export function classNames(...values: Array<string | false | null | undefined>) {
  return values.filter(Boolean).join(' ');
}
