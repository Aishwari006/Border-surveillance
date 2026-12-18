import { useEffect, useRef, useState } from 'react';
import {
  AlertTriangle,
  Download,
  FileImage,
  FileVideo,
  Maximize2,
  RotateCcw,
  X,
  ZoomIn,
  ZoomOut,
} from 'lucide-react';
import { formatBytes, formatTimecode, titleCase } from '../lib/api';

export type PreviewMediaAsset = {
  id: string;
  asset_type: string;
  storage_provider: string;
  original_filename?: string;
  size_bytes?: number;
  content_type?: string;
  frame_index?: number | null;
  video_timestamp_ms?: number | null;
  width?: number | null;
  height?: number | null;
};

type MediaKind = 'video' | 'image' | 'unsupported';

function resolveMediaKind(asset: PreviewMediaAsset): MediaKind {
  const contentType = (asset.content_type || '').split(';', 1)[0].trim().toLowerCase();
  const name = (asset.original_filename || '').toLowerCase();
  const assetType = (asset.asset_type || '').toLowerCase();
  const extension = name.includes('.') ? name.slice(name.lastIndexOf('.')) : '';

  if (
    contentType.startsWith('video/') ||
    ['.mp4', '.mov', '.m4v', '.webm', '.ogv', '.avi', '.mkv'].includes(extension) ||
    ['source_video', 'annotated_video', 'event_clip'].includes(assetType)
  ) return 'video';

  if (
    contentType.startsWith('image/') ||
    ['.jpg', '.jpeg', '.png', '.webp', '.gif', '.bmp', '.avif'].includes(extension) ||
    ['alert_frame', 'event_frame'].includes(assetType)
  ) return 'image';

  return 'unsupported';
}

export function MediaPreviewModal({
  asset,
  onClose,
}: {
  asset: PreviewMediaAsset;
  onClose: () => void;
}) {
  const closeButtonRef = useRef<HTMLButtonElement>(null);
  const [previewError, setPreviewError] = useState(false);
  const [zoom, setZoom] = useState(1);
  const kind = resolveMediaKind(asset);
  const contentUrl = `/api/v1/media-assets/${encodeURIComponent(asset.id)}/content`;
  const downloadUrl = `${contentUrl}?download=true`;
  const filename = asset.original_filename || `${asset.asset_type}-${asset.id}`;

  useEffect(() => {
    const previousOverflow = document.body.style.overflow;
    document.body.style.overflow = 'hidden';
    closeButtonRef.current?.focus();

    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') onClose();
    };
    window.addEventListener('keydown', handleKeyDown);

    return () => {
      document.body.style.overflow = previousOverflow;
      window.removeEventListener('keydown', handleKeyDown);
    };
  }, [onClose]);

  useEffect(() => {
    setPreviewError(false);
    setZoom(1);
  }, [asset.id]);

  const increaseZoom = () => setZoom((current) => Math.min(4, Number((current + 0.25).toFixed(2))));
  const decreaseZoom = () => setZoom((current) => Math.max(1, Number((current - 0.25).toFixed(2))));

  return (
    <div
      className="media-viewer-backdrop"
      role="presentation"
      onMouseDown={(event) => {
        if (event.target === event.currentTarget) onClose();
      }}
    >
      <section
        className="media-viewer-dialog"
        role="dialog"
        aria-modal="true"
        aria-labelledby="media-viewer-title"
      >
        <header className="media-viewer-header">
          <div className="media-viewer-heading-icon">
            {kind === 'image' ? <FileImage size={19} /> : <FileVideo size={19} />}
          </div>
          <div className="media-viewer-title-block">
            <span className="media-viewer-eyebrow">MEDIA & EVIDENCE · {titleCase(asset.asset_type)}</span>
            <h2 id="media-viewer-title" title={filename}>{filename}</h2>
            <div className="media-viewer-meta">
              <span>{formatBytes(asset.size_bytes)}</span>
              {asset.content_type && <span>{asset.content_type}</span>}
              {asset.width && asset.height && <span>{asset.width} × {asset.height}</span>}
              {asset.frame_index != null && <span>Frame #{asset.frame_index}</span>}
              {asset.video_timestamp_ms != null && <span>{formatTimecode(asset.video_timestamp_ms)}</span>}
            </div>
          </div>
          <div className="media-viewer-header-actions">
            {kind === 'image' && !previewError && (
              <div className="media-viewer-zoom-controls" aria-label="Image zoom controls">
                <button type="button" onClick={decreaseZoom} disabled={zoom <= 1} title="Zoom out" aria-label="Zoom out">
                  <ZoomOut size={16} />
                </button>
                <button type="button" onClick={() => setZoom(1)} title="Reset zoom" aria-label="Reset zoom">
                  <RotateCcw size={15} />
                </button>
                <button type="button" onClick={increaseZoom} disabled={zoom >= 4} title="Zoom in" aria-label="Zoom in">
                  <ZoomIn size={16} />
                </button>
              </div>
            )}
            <a className="media-viewer-download" href={downloadUrl} title="Download original file">
              <Download size={15} /> <span>Download</span>
            </a>
            <button
              ref={closeButtonRef}
              type="button"
              className="media-viewer-close"
              onClick={onClose}
              aria-label="Close media preview"
              title="Close"
            >
              <X size={19} />
            </button>
          </div>
        </header>

        <div className={`media-viewer-stage media-viewer-stage-${kind}`}>
          {previewError ? (
            <div className="media-viewer-error">
              <AlertTriangle size={28} />
              <strong>Preview could not be loaded</strong>
              <p>The media file may be unavailable, or its format may not be supported by this browser.</p>
              <a className="button button-primary" href={downloadUrl}>Download file <Download size={14} /></a>
            </div>
          ) : kind === 'video' ? (
            <video
              key={asset.id}
              className="media-viewer-video"
              src={contentUrl}
              controls
              autoPlay
              playsInline
              preload="metadata"
              onError={() => setPreviewError(true)}
              aria-label={`Video preview: ${filename}`}
            />
          ) : kind === 'image' ? (
            <div className="media-viewer-image-scroll">
              <img
                key={asset.id}
                className="media-viewer-image"
                src={contentUrl}
                alt={filename}
                draggable={false}
                onError={() => setPreviewError(true)}
                onClick={() => setZoom((current) => current === 1 ? 2 : 1)}
                style={{
                  width: zoom === 1 ? 'auto' : `${zoom * 100}%`,
                  maxWidth: zoom === 1 ? '100%' : 'none',
                  maxHeight: zoom === 1 ? '100%' : 'none',
                }}
                title="Click image to toggle zoom"
              />
            </div>
          ) : (
            <div className="media-viewer-error">
              <Maximize2 size={28} />
              <strong>Preview is not available for this file type</strong>
              <p>This asset can still be downloaded in its original format.</p>
              <a className="button button-primary" href={downloadUrl}>Download file <Download size={14} /></a>
            </div>
          )}
        </div>

        <footer className="media-viewer-footer">
          <span><i /> Secure media preview · Original file remains unchanged</span>
          <span>{kind === 'video' ? 'Use the player controls to seek and adjust playback.' : kind === 'image' ? `Zoom ${(zoom * 100).toFixed(0)}% · Click the image to toggle zoom.` : 'Original file download available.'}</span>
        </footer>
      </section>
    </div>
  );
}
