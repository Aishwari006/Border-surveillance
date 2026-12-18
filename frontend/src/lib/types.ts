export type Page<T> = { items: T[]; total: number; limit: number; offset: number };
export type Camera = {
  id: string; camera_key: string; name: string; location?: string; description?: string;
  enabled: boolean; frame_width?: number | null; frame_height?: number | null; fps?: number | null;
  stream_endpoint?: string | null; stream_secret_ref?: string | null; extra_metadata?: Record<string, any>;
};
export type Worker = {
  worker_id: string; name: string; status: string; online: boolean;
  current_analysis_run_id?: string | null; last_heartbeat_at?: string | null; device_info?: Record<string, any>;
};
export type AnalysisRun = {
  id: string; camera_id: string; camera_key?: string; camera_name?: string;
  camera_calibration_asset_id?: string | null;
  zone_config_version_id?: string | null;
  status: 'queued' | 'running' | 'completed' | 'failed' | 'cancelled';
  trigger_type?: string; source_video_uri?: string; source_video_filename?: string;
  source_video_sha256?: string; source_video_size_bytes?: number; fps?: number | null;
  frame_width?: number | null; frame_height?: number | null; total_frames?: number | null;
  duration_ms?: number | null; processing_started_at?: string | null;
  processing_completed_at?: string | null; processing_duration_ms?: number | null;
  pipeline_version?: string | null; summary?: Record<string, any> | null;
  error_code?: string | null; error_message?: string | null; worker_id?: string | null;
  created_at?: string; updated_at?: string;
};
export type AnalysisStep = {
  id: string; step_key: string; title: string; description?: string; step_order: number;
  status: 'pending' | 'queued' | 'running' | 'completed' | 'skipped' | 'failed';
  progress_percent: number; current_value?: number | null; total_value?: number | null;
  message?: string | null; details?: Record<string, any>; started_at?: string | null;
  completed_at?: string | null; duration_ms?: number | null; updated_at?: string | null;
};
export type EventRecord = {
  id: string; analysis_run_id: string; camera_id: string; zone_key_snapshot?: string | null;
  zone_name_snapshot?: string | null; zone_type_snapshot?: string | null; event_source?: string;
  event_type: string; severity: string; trigger_reason?: string | null; class_name?: string | null;
  global_class_id?: number | null; source_model?: string | null; source_track_id?: number | null;
  frame_index?: number | null; frame_number?: number | null; video_timestamp_ms?: number | null;
  registration_number?: string | null; ocr_confidence?: number | null;
  details?: Record<string, any>; original_payload?: Record<string, any>; created_at?: string;
  camera_key?: string; camera_name?: string;
};
export type AlertRecord = {
  id: string; analysis_run_id: string; camera_id: string; zone_key_snapshot?: string | null;
  zone_name_snapshot?: string | null; zone_type_snapshot?: string | null;
  title: string; description?: string; cause?: string; priority: string; status: string;
  occurrence_count: number; first_seen_video_ms?: number | null; last_seen_video_ms?: number | null;
  created_at?: string; updated_at?: string; camera_key?: string; camera_name?: string;
};
export type DashboardOverview = {
  generated_at: string;
  metrics: {
    total_cameras: number; enabled_cameras: number; total_runs: number;
    runs_by_status: Record<string, number>; open_alerts: number; critical_open_alerts: number;
    total_detections: number; total_events: number;
  };
  cameras: Camera[]; workers: Worker[]; recent_runs: AnalysisRun[];
  recent_alerts: AlertRecord[]; recent_events: EventRecord[];
  events_by_type: { name: string; value: number }[];
  events_by_severity: { name: string; value: number }[];
  alerts_by_priority: { name: string; value: number }[];
};
