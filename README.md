# Border Surveillance Intelligence Platform

**Live dashboard:** https://border-surveillance-three.vercel.app/

An AI-powered CCTV video intelligence platform for border and perimeter surveillance. It combines multi-model object detection, tracking, ANPR, face detection, zone-based intrusion monitoring, temporal analysis, crowd and vehicle monitoring, video-level anomaly classification, and detailed event/alert management.

## 1. Architecture

The application uses a hybrid cloud/local-GPU deployment. The web application, API, database and media storage are hosted in the cloud. The owner's Windows laptop runs the GPU worker and performs AI inference locally when it is switched on.

```text
Operator
   |
   v
Vercel - React dashboard
   |
   v
Render - FastAPI backend and job coordination
   |                         |
   v                         v
Neon - PostgreSQL        Cloudinary - videos and evidence
   ^                         ^
   |                         |
   +------ HTTPS results ----+
              ^
              |
Windows laptop - local GPU worker (worker.py)
   |-- YOLO26 object detector
   |-- License-plate detector + PaddleOCR
   |-- Face detector
   |-- Binary video classifier
   |-- VideoMAE 14-class classifier
   |-- Tracking, spatial/temporal analysis, events and alerts
```

**Responsibilities**

| Component | Responsibility |
|---|---|
| Vercel | Hosts the React dashboard. |
| Render | Runs FastAPI, authentication, upload/job APIs, progress updates and database coordination. |
| Neon | Hosts PostgreSQL records: cameras, zones, analysis runs, detections, tracks, events, alerts and progress. |
| Cloudinary | Stores uploaded videos, annotated videos, snapshots and evidence media. |
| Local GPU worker | Runs `border-ai-engine/worker.py`, loads the models and processes queued videos using the laptop GPU. |
| Hugging Face (optional) | Private distribution/storage for model files; it is not the inference host in this architecture. |

The worker connects outbound to the deployed Render API over HTTPS. It does not connect directly to Neon. If the laptop or worker is offline, jobs remain queued until the worker is available. The laptop must remain powered on, connected to the internet and awake while processing.

## 2. AI models

The project uses five primary model checkpoints:

| Model file | Framework | Purpose |
|---|---|---|
| `yolo26n.pt` | Ultralytics / PyTorch | General object detection using the 80 COCO classes. |
| `plate_best.pt` | Ultralytics / PyTorch | Custom license-plate localization. OCR is handled separately. |
| `best_face_detection.pt` | Ultralytics / PyTorch | Face detection only; it does not identify a person's identity. |
| `best_model.keras` | TensorFlow / Keras | Binary video screening: `NORMAL` or `SUSPICIOUS`. |
| `model.safetensors` + `config.json` | Transformers / PyTorch | VideoMAE classification into the 14 configured UCF-Crime categories. |

### Model directory

The current engine configuration expects the following repository-relative layout:

```text
models/
├── general_detector/yolo26n.pt
├── license_plate_detector/plate_best.pt
├── face_detector/best_face_detection.pt
├── binary_classifier/best_model.keras
└── anomaly_detector/
    ├── model.safetensors
    └── config.json
```

Model weights are private assets and must not be committed to GitHub. The current `model_loader.py` expects the model files locally; it does not automatically download them from Hugging Face. If Hugging Face is used for distribution, download the required files to the paths above before starting the worker. Keep the VideoMAE `config.json` with its checkpoint.

The binary classifier samples 16 frames and predicts `NORMAL` or `SUSPICIOUS`. VideoMAE runs only when Stage 1 predicts `SUSPICIOUS` and predicts one of these 14 configured labels: Arson, Burglary, Vandalism, Explosion, NormalVideos, Abuse, Robbery, Arrest, RoadAccidents, Shooting, Stealing, Shoplifting, Assault and Fighting. VideoMAE currently produces a video-level result; it does not localize the exact crime frame.

PaddleOCR provides license-plate text recognition and uses its own pretrained OCR assets/cache. The ResNet50 ImageNet feature extractor used by the Keras binary classifier also requires its pretrained weights to be available in the Keras cache or downloadable on first use.

### Detection class catalog

| Global IDs | Source | Classes |
|---|---|---:|
| `0–79` | YOLO26 COCO | 80 |
| `80` | License-plate detector | 1 (`license_plate`) |
| `81` | Face detector | 1 (`face`) |

This produces 82 selectable classes for zone configuration.

## 3. Processing workflow

1. An operator signs in to the React dashboard, selects a registered camera and uploads a video.
2. Render/FastAPI creates an analysis run and records its selected camera, calibration and zone-configuration versions.
3. The source video is stored in Cloudinary; the run is queued in Neon through the backend.
4. The local worker polls Render, sends heartbeats and claims an available job.
5. The worker downloads the source video, processes it using the local models and existing video pipeline, then sends progress and results to FastAPI.
6. FastAPI persists detections, tracks, occupancy, events, alerts and anomaly assessments in Neon. Generated media and evidence are stored in Cloudinary.
7. The dashboard reads the analysis status and results from the backend. Videos and images are previewed in the browser through the media endpoint.

The worker loads models once at startup and reuses them across jobs. VideoMAE runs only when the binary classifier flags a video as suspicious. The current frame pipeline uses `VIDEO_STRIDE = 1`.

## 4. Surveillance features

- **Object detection and tracking:** YOLO26 with ByteTrack across the 80 COCO classes.
- **ANPR:** custom plate localization, vehicle/plate association and PaddleOCR text extraction.
- **Face detection:** face bounding boxes; no face recognition or identity matching.
- **Camera and zones:** multiple polygon zones per camera, configured through the dashboard.
- **Intrusion detection:** entry, exit and presence rules for restricted and monitored zones.
- **Temporal analysis:** per-track movement, trajectory, speed, direction changes and stationary duration.
- **Loitering:** restricted/monitored-zone dwell and unusual vehicle-stop events.
- **Crowd analysis:** unique tracked-person counts and sustained crowd-buildup events.
- **Vehicle presence:** zone occupancy, vehicle class/count, dwell, stationary status and ANPR association.
- **Anomaly classification:** binary screening followed by 14-class VideoMAE classification when suspicious.
- **Events and alerts:** detailed cause, camera, zone, video-relative time, frame, track/class information, OCR data and available evidence. Related observations are grouped to reduce duplicate alerts.
- **Processing timeline:** queued, running, completed, skipped and failed processing stages are persisted and shown in the dashboard.

### Zone behaviour

| Zone type | Intrusion/loitering rules | Crowd analytics | Vehicle analytics | Red object overlay |
|---|---|---|---|---|
| `restricted` | Yes | Yes | Yes | Yes |
| `monitored` | Yes | Yes | Yes | No |
| `permitted` | No | Yes | Yes | No |

Analytics also depend on each zone's selected classes. Crowd analysis needs person class `0`. Vehicle analysis uses COCO IDs `2`, `3`, `5`, `7` and/or the relevant plate class `80`.

Speeds and distances from temporal analysis are measured in pixels and pixels/second, not metres or km/h. Crowd density is an image-area proxy, not people per square metre.

## 5. Repository structure

```text
border-surveillance/
├── frontend/                 # React + TypeScript + Vite dashboard
├── backend/                  # FastAPI, SQLAlchemy, Alembic and API routes
├── border-ai-engine/         # GPU worker and AI/video intelligence modules
├── models/                   # Local model weights (not committed)
├── camera_configs/           # Legacy/local camera and zone JSON compatibility
├── runs/                     # Local generated processing outputs
├── test_videos/              # Local sample videos (not committed)
├── .env                      # Local secrets (not committed)
├── .env.example              # Safe environment-variable template
└── README.md
```

## 6. Cloud deployment configuration

The deployed services are configured independently:

| Platform | Configure |
|---|---|
| Vercel | Set the frontend root to `frontend`, build with `npm run build`, output `dist`, and configure the API/health rewrites to the Render service. |
| Render | Deploy the FastAPI application from `backend`. Configure its environment variables and `/health` health-check path. |
| Neon | Provide PostgreSQL runtime and migration connection URLs to the backend. Apply schema changes using Alembic. |
| Cloudinary | Configure credentials for the backend and the trusted worker, which uploads generated videos and evidence. |

### Important environment variables

Set secrets in the Render service's private environment settings and in the laptop's repository-root `.env` as appropriate. Use `.env.example` for variable names and placeholders; never commit real values.

**Render backend:**

- `DATABASE_URL` — Neon runtime connection URL.
- `DATABASE_MIGRATION_URL` — migration-capable Neon connection URL.
- `DB_TARGET=host` — use the host/cloud database configuration.
- `API_INTERNAL_KEY` — secret used to authenticate the trusted worker.
- `API_CORS_ORIGINS` — allowed frontend origin(s).
- `AUTH_SESSION_SECRET` — session-signing secret.
- `AUTH_USER_1` / `AUTH_PASSWORD_1` — configured operator login; add additional supported accounts as required.
- `AUTH_COOKIE_SECURE=true` — secure cookie setting for HTTPS.
- `CLOUDINARY_CLOUD_NAME`, `CLOUDINARY_API_KEY`, `CLOUDINARY_API_SECRET` — media-storage credentials.

**Laptop worker:**

- `BORDER_API_BASE_URL=https://<your-render-service>.onrender.com` — public Render API URL; do not use the local Docker hostname in cloud-connected worker mode.
- `API_INTERNAL_KEY` — must match the trusted worker key configured on Render.
- `BORDER_WORKER_ID` / `BORDER_WORKER_NAME` — optional worker identity settings.
- `BORDER_WORKER_API_TIMEOUT_SECONDS` — worker API timeout.
- `BORDER_DB_SYNC_ENABLED=true` — enable database synchronization through FastAPI.
- `BORDER_DB_SYNC_BATCH_FRAMES=25` — frame batch size.
- `BORDER_DB_SYNC_TIMEOUT_SECONDS=30` — database-sync API timeout.
- `CLOUDINARY_CLOUD_NAME`, `CLOUDINARY_API_KEY`, `CLOUDINARY_API_SECRET` — worker media-upload credentials.

The local worker reads the repository-root `.env`. Environment variables supplied by the process/container take precedence over values loaded from the file. Never put `API_INTERNAL_KEY`, database credentials or Cloudinary secrets in `VITE_*` variables or frontend source code. Rotate any credential that has been exposed.

## 7. Camera and zone management

Camera registration and zone configuration are performed in **Cameras & Zones** in the React dashboard:

1. Register a camera with its unique camera key, name and location.
2. Add/select a calibration frame and save its dimensions and calibration metadata.
3. Draw one or more polygons on the frame.
4. Select a zone type: `restricted`, `monitored` or `permitted`.
5. Select detection classes for each zone (all classes, COCO, plate, face or individual classes).
6. Save the camera, calibration asset and versioned zone configuration to the backend/PostgreSQL.

The analysis run is pinned to the selected camera and zone/calibration versions when the upload is created. Later edits should not silently change the configuration of an already queued run.

The legacy `camera_registry.py`, `zone_manager.py` and `camera_zone_editor.py` remain available for local/manual compatibility. Dashboard uploads use the configuration returned by the backend; they should not require a terminal synchronization script.

## 8. Run the local GPU worker with Docker

**Recommended:** Docker keeps the existing Linux/CUDA/Python worker environment consistent. The cloud frontend, backend and database remain deployed; Docker is only used on the laptop to run local inference.

### Prerequisites

- Windows 10/11, WSL2 and Docker Desktop.
- NVIDIA driver and Docker GPU support.
- Repository mounted at `/workspace` in the worker container.
- All five model files in the expected `models/` paths.
- Repository-root `.env` containing the Render API URL, worker key and Cloudinary credentials.

### Start the existing container

Open PowerShell:

```powershell
docker start -ai border-surveillance-dev
```

Inside the container:

```bash
cd /workspace
python -m pip install -r border-ai-engine/requirements-cloudinary.txt
python -c "import torch; print('CUDA:', torch.cuda.is_available()); print(torch.cuda.get_device_name(0) if torch.cuda.is_available() else 'CPU')"
cd /workspace/border-ai-engine
python worker.py
```

The worker should print its worker ID/device, load the detection and anomaly components, initialize OCR, send a heartbeat and wait for jobs. VideoMAE is loaded when Stage 1 identifies a suspicious video.

If the existing container is unavailable, create a compatible GPU container using the previously used image:

```powershell
docker run --name border-surveillance-dev `
  -it `
  --gpus all `
  --ipc=host `
  -v "D:\border-surveillance project:/workspace" `
  -w /workspace `
  pytorch/pytorch:2.14.1-cuda12.6-cudnn9-runtime `
  bash
```

A newly created base container does not contain all project dependencies. Install the complete, previously validated worker dependency lock before running `worker.py`. `requirements-cloudinary.txt` is an additional Cloudinary dependency file, not a complete worker requirements file.

### Stop the worker

Use `Ctrl+C` in the worker terminal to request a graceful shutdown. Avoid force-stopping the container while a video is being processed. Exit the container shell with `exit` when finished. Start it again later with `docker start -ai border-surveillance-dev`.

## 9. Run the local GPU worker without Docker

This is an alternative for running inference directly on Windows. Docker is recommended because the existing CUDA worker environment was developed and used there. Native Windows dependency compatibility must be maintained separately.

### Prerequisites

- 64-bit Python 3.12.
- NVIDIA driver and a compatible CUDA-enabled PyTorch build.
- Compatible TensorFlow CPU configuration, Ultralytics, OpenCV, Transformers, PaddleOCR/PaddlePaddle and Cloudinary dependencies.
- All five models in the local `models/` directory.
- Repository-root `.env` with the deployed Render URL and worker credentials.

### Create a virtual environment

From PowerShell at the repository root:

```powershell
py -3.12 -m venv .venv-worker
.\.venv-worker\Scripts\Activate.ps1
python -m pip install --upgrade pip
```

Install the full, validated Windows worker dependency lock if available. The current `requirements-cloudinary.txt` alone is not sufficient to install the AI environment. Keep Windows and Linux dependency locks separate because their wheels and CUDA packages can differ.

Check the GPU and required imports:

```powershell
python -c "import torch; print('CUDA:', torch.cuda.is_available()); print(torch.cuda.get_device_name(0) if torch.cuda.is_available() else 'CPU')"
python -c "from ultralytics import YOLO; from paddleocr import TextRecognition; from transformers import VideoMAEForVideoClassification; print('Worker imports OK')"
```

Start the worker:

```powershell
python border-ai-engine\worker.py
```

The worker uses local model files and connects to the deployed Render API. Stop it with `Ctrl+C` after the current job completes.

## 10. Operations and troubleshooting

- **Worker appears offline:** power on the laptop, ensure it has internet access, start Docker or activate the native environment, and run `worker.py`.
- **DNS error for `border-surveillance-api`:** this is a local Docker hostname. When the worker connects to the deployed backend, set `BORDER_API_BASE_URL` to the Render HTTPS URL.
- **HTTP 401 or missing API key:** check that `API_INTERNAL_KEY` is present in the worker's root `.env` and matches the trusted worker key on Render.
- **CUDA unavailable:** verify NVIDIA drivers, Docker `--gpus all`, and `torch.cuda.is_available()` inside the exact worker environment. The worker intentionally keeps TensorFlow on CPU while PyTorch/YOLO can use CUDA.
- **Model not found:** confirm filenames and paths under `models/`, including `config.json` beside `model.safetensors`.
- **Video remains queued:** confirm the worker heartbeat is current and the selected camera/configuration is available.
- **Media preview fails:** check the Cloudinary asset, its database metadata and the backend media endpoint. Browser codec support varies; MP4/H.264 is generally the safest playback format.

## 11. Security and implementation notes

- Keep the GitHub repository private unless all source code and configuration are approved for public release.
- Never commit model weights, `.env`, worker/API keys, database URLs, Cloudinary secrets, database backups, real CCTV videos or private camera URLs.
- Commit `.env.example` with placeholders only. Add actual model files to local storage or a private model repository, not Git.
- The browser must never receive the worker's internal API key, database credentials or Cloudinary API secret.
- Keep Cloudinary media private and serve it through authorized backend access or short-lived signed URLs.
- The worker makes outbound HTTPS calls; do not expose its local worker port publicly.
- Start with one worker and one video at a time. GPU memory and system RAM limit concurrency.
- Prevent Windows sleep and keep the laptop plugged in while processing.
- Face detection is not face recognition. VideoMAE classification is video-level, not frame-localized. Temporal speed is measured in pixels/second, not physical units.
- The current workflow processes uploaded videos. Continuous RTSP ingestion, automatic reconnection and always-on multi-camera stream processing are separate future capabilities.

## License and ownership

Add the project's applicable license, contributor information and contact details before making the repository public. Do not publish proprietary model weights, secrets or private surveillance footage.
