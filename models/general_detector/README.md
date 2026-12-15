
# General Object Detection Model

## Model: YOLO26n

**Expected checkpoint:** `yolo26n.pt`

This directory contains the pretrained YOLO26 Nano model
used for general-purpose object detection.

The model uses the original 80 COCO classes.

### Responsibilities
- Detect people.
- Detect cars, motorcycles, buses and trucks.
- Detect other supported COCO objects.
- Provide bounding boxes and confidence scores.
- Supply general object detections to the multi-model
  surveillance pipeline.

### Model Weights
The `yolo26n.pt` checkpoint is intentionally excluded
from this repository.

Place the authorized model checkpoint in this directory
before running the detection pipeline.

Expected path:

`models/general_detector/yolo26n.pt`
