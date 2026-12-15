# Border Surveillance Intelligence Platform

**An AI-powered, multi-model computer vision platform for intelligent border surveillance, object tracking, spatial analysis and security event detection.**

The Border Surveillance Intelligence Platform aims to transform conventional CCTV monitoring into an intelligent, automated surveillance system. It combines deep learning-based object detection, multi-object tracking, spatial analysis and behavioural intelligence to assist security personnel in monitoring critical border infrastructure.

The platform is being developed using a modular architecture that allows multiple specialized AI models and analytical components to operate within a unified video-processing pipeline.

---

## Project Overview

Conventional CCTV systems primarily provide video recording and live monitoring, requiring continuous human observation to identify potentially important activities.

This project aims to address these limitations by developing an intelligent surveillance platform capable of detecting objects, maintaining their identities across video frames, understanding their movement patterns and identifying events that may require security personnel's attention.

The system follows a layered architecture, separating video ingestion, AI perception, tracking, spatial and temporal intelligence, event analysis, alert management and application-level functionality.

## Current Implementation

The initial implementation focuses on integrating general-purpose object detection with specialized license plate detection and multi-object tracking.

### 1. General Object Detection

- **Model:** YOLO26 Nano (`yolo26n.pt`)
- **Dataset:** COCO
- **Classes:** Original 80 COCO classes.
- Detects people, cars, motorcycles, buses, trucks and other supported object categories.
- Provides bounding boxes, class labels and confidence scores.

### 2. Custom License Plate Detection

- **Model:** Custom-trained YOLO26 Nano.
- **Checkpoint:** `plate_best.pt`
- **Classes:** 1 (License Plate).
- Independently trained using a license plate dataset.
- Localizes number plates in CCTV footage and generates bounding boxes with confidence scores.

### 3. Multi-Model Integration

Both detection models are integrated into a unified video-processing pipeline.

- Processes the same video frames using both models.
- Combines general object and license plate detections.
- Maintains a common detection representation.
- Preserves the source model associated with each detection.

### 4. Multi-Object Tracking

- **Tracking Algorithm:** ByteTrack.
- Maintains persistent track IDs across consecutive frames.
- Tracks people and vehicles using selected COCO classes.
- Maintains track histories and object trajectories.
- Visualizes object movement through trajectory overlays.

### 5. Vehicle–License Plate Association

A geometric association mechanism connects independently detected license plates with tracked vehicles.

- Identifies candidate vehicle bounding boxes.
- Checks whether the plate's center lies within a vehicle bounding box.
- Associates the plate with the corresponding vehicle track when a match is found.
- Preserves association metadata for downstream processing.

### 6. Video Analytics and Export

The current pipeline generates:

- Annotated MP4 videos with detection and tracking visualizations.
- Frame-level JSONL records containing detections and tracking information.
- CSV files containing detection-level information.
- JSON summaries containing track statistics, class counts and processing performance.

---

## System Architecture

The platform follows a modular, eight-layer architecture.

| Layer | Component | Responsibilities |
|---|---|---|
| 1 | Input and Video Ingestion | Video uploads, camera registry and analysis sessions |
| 2 | Video Processing | Frame extraction, timestamps and preprocessing |
| 3 | AI Perception | YOLO26, specialized detectors and detection aggregation |
| 4 | Spatial and Temporal Intelligence | Object tracking, trajectory analysis, virtual fencing and intrusion detection |
| 5 | Event and Anomaly Intelligence | Rule-based event detection and behavioural anomaly analysis |
| 6 | Alert Management | Event classification, severity assignment and alert handling |
| 7 | Storage and Evidence Management | Structured records, video storage and event evidence |
| 8 | Application and Dashboard | APIs, video monitoring, analytics and security dashboard |

### Planned Processing Pipeline

```text
                 CCTV Video Input
                        |
                        v
                Video Ingestion
                        |
                        v
                 Frame Extraction
                        |
                        v
              Image Preprocessing
                        |
                        v
              Multi-Model Detection
                 /           \
                v             v
          YOLO26 COCO     License Plate
           Detector         Detector
                \             /
                 v           v
                Detection Aggregation
                        |
                        v
                 ByteTrack Tracking
                        |
                        v
             Vehicle-Plate Association
                        |
                        v
              Spatial and Temporal
                   Analysis
                        |
                        v
               Event Intelligence
                        |
                        v
                Alert Management
                        |
                        v
              Database and Evidence
                        |
                        v
                 Web Dashboard
```

---

## Technology Stack

| Category | Technologies |
|---|---|
| Programming Language | Python |
| Object Detection | Ultralytics YOLO26 |
| Object Tracking | ByteTrack |
| Computer Vision | OpenCV |
| Deep Learning | PyTorch |
| Video Processing | OpenCV, FFmpeg |
| Data Processing | NumPy, Pandas |
| Backend (Planned) | FastAPI, Node.js, Express |
| Frontend (Planned) | React |
| Database (Planned) | PostgreSQL |
| Containerization (Planned) | Docker |

**YOLO implementation reference:** [Ultralytics GitHub Repository](https://github.com/ultralytics/ultralytics)

---

## Project Structure

```text
border-surveillance/
│
└── border-ai-engine/
    │
    ├── multi_model_tracking.py
    ├── multi_model_video.py
    │
    ├── models/
    │   ├── general_detector/
    │   │   └── README.md
    │   │
    │   └── license_plate_detector/
    │       └── README.md
    │
    ├── plate_yolo26n_final_weights/
    │   └── pretrained/
    │
    ├── runs/                  # Generated outputs (ignored)
    │
    ├── test_videos/
    │   └── nighttime.mp4
    │
    ├── documentation.docx
    ├── requirements.txt
    └── README.md
```

*Model checkpoints and generated training/inference artifacts are intentionally excluded from version control.*

---

## Installation and Setup

### 1. Clone the Repository

```bash
git clone https://github.com/<your-username>/<your-repository>.git

cd border-surveillance/border-ai-engine
```

### 2. Create a Virtual Environment

```bash
python -m venv .venv
```

Activate the environment:

**Windows:**

```bash
.venv\Scripts\activate
```

**Linux / macOS:**

```bash
source .venv/bin/activate
```

### 3. Install Dependencies

```bash
pip install -r requirements.txt
```

Ensure that PyTorch is installed with a compatible CUDA configuration if GPU acceleration is required.

### 4. Configure Model Weights

The proprietary model checkpoints are not distributed through this repository.

Obtain the authorized model weights separately and place them in the following locations:

```text
models/
│
├── general_detector/
│   └── yolo26n.pt
│
└── license_plate_detector/
    └── plate_best.pt
```

Refer to the README files inside the respective model directories for model-specific information.

### 5. Configure Test Videos

Place the CCTV footage you want to process inside:

```text
test_videos/
```

Update the video path in the relevant pipeline configuration before execution.

### 6. Run the Tracking Pipeline

```bash
python multi_model_tracking.py
```

The pipeline processes the input video and generates annotated video, detection records, tracking information and summary statistics.

---

## Output Files

The processing pipeline generates the following artifacts inside the `runs/` directory:

| Output | Description |
|---|---|
| Annotated MP4 | Video containing detection bounding boxes, track IDs and trajectories |
| JSONL | Frame-level detection and tracking records |
| CSV | Structured detection-level data |
| Track Summary JSON | Track statistics, class counts and processing metrics |

These outputs are generated locally and excluded from GitHub to keep the repository focused on source code and documentation.

---

## Development Roadmap

The platform is under active development. The following components represent the planned extensions to the existing implementation.

- [x] General object detection using YOLO26 COCO.
- [x] Custom license plate detection using YOLO26.
- [x] Integrated multi-model video processing.
- [x] ByteTrack-based object tracking.
- [x] Vehicle–license plate association.
- [x] Trajectory visualization and structured output generation.
- [ ] Camera registry and persistent camera configuration.
- [ ] Polygon-based virtual fencing and zone management.
- [ ] Restricted-zone entry and exit detection.
- [ ] Temporal analysis, dwell-time calculation and loitering detection.
- [ ] Optical character recognition (OCR) for automatic number plate recognition.
- [ ] Face detection integration.
- [ ] Crowd analysis and behavioural anomaly detection.
- [ ] Rule-based event classification and alert management.
- [ ] PostgreSQL integration and evidence management.
- [ ] FastAPI AI service and background video-processing worker.
- [ ] React-based surveillance dashboard.
- [ ] Docker-based deployment and system integration.

---

## Design Principles

The platform is being developed around the following principles:

**Modularity:** Each detection, tracking and intelligence component operates as an independent module with clearly defined interfaces.

**Extensibility:** New specialized detection models and analytical components can be integrated without redesigning the entire pipeline.

**Scalability:** The architecture separates AI processing, backend services, data persistence and frontend functionality.

**Data Consistency:** Shared video, camera, frame, timestamp and tracking identifiers maintain consistency across the processing pipeline.

**Responsible Event Classification:** Object detection confidence is not treated as threat confidence. Security events are determined through spatial analysis, temporal patterns, configurable rules and human review.

---

## Model Weights and Intellectual Property

Model checkpoints (`.pt` files), proprietary trained weights and training artifacts are intentionally excluded from this repository.

The repository contains documentation describing the required models, their responsibilities and their expected locations.

Authorized model checkpoints must be obtained separately before running the detection pipeline.

---

## Future Vision

The long-term objective is to develop a unified Border Surveillance Intelligence Platform capable of processing multiple CCTV sources, detecting and tracking objects, analysing movement patterns, identifying configured security events and providing actionable information through a centralized dashboard.

By combining specialized computer vision models with spatial intelligence, temporal analytics and event-driven processing, the platform aims to reduce dependence on continuous manual video monitoring and support more informed surveillance operations.

---

**Project Status:** Active Development

**Primary Focus:** AI-Based Border Surveillance and Intelligent Video Analytics