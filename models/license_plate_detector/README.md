
# License Plate Detection Model

## Model: Custom-Trained YOLO26n

**Expected checkpoint:** `plate_best.pt`

This directory contains the custom-trained YOLO26 Nano
model for license plate localization.

The model has one custom class:

- License Plate

### Responsibilities
- Detect license plates in CCTV footage.
- Generate license plate bounding boxes.
- Provide confidence scores.
- Supply plate detections to the vehicle-plate
  association pipeline.
- Provide localized plate regions for future OCR
  integration.

### Model Weights
The `plate_best.pt` checkpoint is intentionally excluded
from this repository because it is a custom-trained
model artifact.

Place the authorized model checkpoint in this directory
before running the detection pipeline.

Expected path:

`models/license_plate_detector/plate_best.pt`
