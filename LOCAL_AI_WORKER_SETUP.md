# Run the Border Surveillance AI worker locally

This setup keeps the four existing deployments unchanged:

- Frontend: Vercel
- FastAPI backend: Render
- PostgreSQL: Neon
- Media/evidence storage: Cloudinary

Only the AI inference worker runs on the laptop being used for the demonstration.
The FastAPI backend does **not** need to be started locally for this workflow.

## 1. Required repository layout

Keep the existing folders in the repository root. In particular, the model files
must remain outside `border-ai-engine`:

```text
Border-Surveillance/
├── backend/
├── border-ai-engine/
│   ├── worker.py
│   ├── worker_client.py
│   ├── model_loader.py
│   └── ...
├── models/
│   ├── general_detector/
│   │   └── yolo26n.pt
│   ├── license_plate_detector/
│   │   └── plate_best.pt
│   ├── face_detector/
│   │   └── best_face_detection.pt
│   ├── binary_classifier/
│   │   └── best_model.keras
│   └── anomaly_detector/
│       ├── model.safetensors
│       └── config.json
├── runs/
├── camera_configs/
└── .env
```

## 2. Configure the repository-root `.env` on each laptop

Use the existing root `.env` on that laptop. Update the existing values rather
than creating duplicate keys. The worker needs these settings:

```env
BORDER_API_BASE_URL=https://border-surveillance-backend.onrender.com
API_INTERNAL_KEY=YOUR_EXISTING_RENDER_API_INTERNAL_KEY
BORDER_DB_SYNC_ENABLED=true
BORDER_DB_SYNC_BATCH_FRAMES=25
BORDER_DB_SYNC_TIMEOUT_SECONDS=30

CLOUDINARY_CLOUD_NAME=YOUR_CLOUDINARY_CLOUD_NAME
CLOUDINARY_API_KEY=YOUR_CLOUDINARY_API_KEY
CLOUDINARY_API_SECRET=YOUR_CLOUDINARY_API_SECRET
```

Important:

- `BORDER_API_BASE_URL` must be the deployed Render URL above, **not** the old
  Docker-only address `http://border-surveillance-api:8000`.
- `API_INTERNAL_KEY` must exactly match the private `API_INTERNAL_KEY` configured
  in the Render backend environment.
- Use the existing Cloudinary credentials for the same Cloudinary account used
  by the deployed application.
- Do not put Neon database URLs or database passwords into the worker setup just
  for inference. The worker sends data through the backend API; the backend owns
  database access.
- Do not copy the example placeholders literally. Keep the real `.env` private
  and excluded from Git.
- If `.env` already contains any of these keys, edit those existing lines. Do not
  leave an old Docker URL later in the file that could confuse future edits.

`BORDER_WORKER_ID` is optional. If you set it, give each laptop a different value,
for example `saumya-laptop` on one machine and a different ID on the other. If it
is omitted, the worker uses the computer's hostname automatically.

## 3. Make sure the local model files exist

Before starting the worker, verify that all five model locations shown in the
repository layout above exist on that laptop. Model weights are not included in
this setup patch and should remain in the existing root-level `models` folder.

The worker checks the YOLO weight files during startup. The two-stage anomaly
pipeline also loads the binary `.keras` model and ResNet50 feature extractor;
VideoMAE is initialized only when the binary stage classifies a video as
suspicious.

## 4. Install the worker dependencies

Activate the Python virtual environment that already runs the AI engine on that
laptop. The Cloudinary SDK is installed with:

```powershell
python -m pip install -r border-ai-engine/requirements-cloudinary.txt
```

The uploaded AI-engine folder does not contain a complete pinned requirements
file for the full inference stack. Keep using the working versions of PyTorch,
Ultralytics, TensorFlow, OpenCV, PaddleOCR/PaddlePaddle, Transformers and the
other packages already required by your current pipeline. Do not blindly replace
a working CUDA-enabled PyTorch installation with a generic CPU build.

## 5. Start the local worker

Open PowerShell at the repository root, activate that laptop's virtual
environment, and run:

```powershell
cd border-ai-engine
python worker.py
```

Leave this terminal running during the demonstration. The worker loads the local
models once, registers its heartbeat with Render, and polls for queued uploads.
To stop it, press `Ctrl+C` in that terminal.

The worker automatically uses the laptop's CUDA GPU for PyTorch/Ultralytics when
CUDA is available; otherwise those models run on CPU. This worker deliberately
keeps TensorFlow on CPU. Performance will therefore depend on the laptop's
hardware.

## 6. What happens during a demonstration

1. Start the worker on the laptop being used.
2. Open the existing Vercel website and sign in as usual.
3. Upload a video through the dashboard.
4. Render creates/queues the analysis run in Neon.
5. The local worker claims the queued job and downloads its source video through
   the Render API from Cloudinary-backed storage.
6. The worker runs the models from that laptop's local `models` directory.
7. Results and evidence are uploaded/registered through the existing backend and
   Cloudinary integration and appear in the deployed dashboard.

Stopping the worker does not stop the four deployments. New uploads can remain
queued until a worker comes online, subject to the backend's existing queue and
job-state behavior.

## 7. Using either laptop (or both)

Each laptop needs its own clone/working copy, Python environment, local model
weights and private root `.env`. No source-code edits should be needed just to
switch laptops; the API URL and credentials are machine-local configuration.

The current backend claims jobs using PostgreSQL row locking with `SKIP LOCKED`.
This lets two workers claim different queued jobs rather than both claiming the
same queued row. Give the workers distinct IDs if setting `BORDER_WORKER_ID`.

For a single demonstration, it is simplest to run the worker on the laptop doing
the demonstration. If both workers are running, either laptop may receive the
next queued job; the worker that claims a job processes it locally.

## 8. Security reminders

- Never commit `.env`, model credentials, or API secrets to GitHub.
- The worker uses the backend's internal API key; it is not either operator's
  dashboard username/password and is not the auth-session secret.
- If any real credentials were previously committed to a public repository,
  rotate them in the relevant service and update the private `.env` files.
