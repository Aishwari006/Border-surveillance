# Two-stage anomaly / behaviour analysis integration

This package adds the new anomaly-analysis modules without modifying the current
YOLO/ANPR/tracking pipeline files. The actual connection to `main.py` and
`video_pipeline.py` will be done separately, after these modules are reviewed.

## Pipeline logic

1. **Stage 1 – binary screening:** sample 16 frames uniformly across the whole
   video, resize to 224x224, scale to [0, 1], extract ResNet50 ImageNet features,
   then pass the `(1, 16, 2048)` feature sequence to `best_model.keras`.
2. If the sigmoid suspicious score is **>= 0.255**, classify the video as
   `SUSPICIOUS` and continue to Stage 2.
3. If the score is below 0.255, classify it as `NORMAL` and skip VideoMAE.
4. **Stage 2 – 14-class VideoMAE:** use 160-second clips with 50% overlap,
   sample 16 frames per clip, apply 224x224 resize, [0,1] scaling and ImageNet
   mean/std normalization, then average the per-clip class probabilities for
   the overall video result.
5. Save both stages' results to
   `runs/multi_model_tracking/<video_stem>_anomaly_analysis.json`.

## Expected project placement

Copy the files into your existing project as follows:

```text
Border-Surveillance/
├── border-ai-engine/
│   ├── anomaly_pipeline.py       # NEW
│   ├── anomaly_detection.py      # NEW / replaces earlier single-stage file
│   └── binary_classifier.py     # NEW
├── models/
│   ├── binary_classifier/
│   │   └── best_model.keras      # your existing trained checkpoint
│   └── anomaly_detector/
│       ├── model.safetensors     # your existing VideoMAE checkpoint
│       └── config.json           # included in this package
└── runs/
```

Do not put model weights inside `border-ai-engine`. Keep the model files in the
root-level `models` directory shown above.

## Dependencies

From the project virtual environment, install the packages in
`requirements-anomaly.txt`. Do not blindly reinstall PyTorch if your existing
Ultralytics setup is already working; use the PyTorch build appropriate for your
machine/CUDA setup. TensorFlow and PyTorch will both be used by this pipeline.

The first creation of the ResNet50 feature extractor uses
`weights="imagenet"`, so TensorFlow may download/cache the ImageNet ResNet50
weights if they are not already available locally.

## How to test the new module before integration

Run from the `border-ai-engine` directory so the existing `config.py` imports
resolve:

```python
from anomaly_pipeline import TwoStageAnomalyPipeline
from config import VIDEO_PATH

pipeline = TwoStageAnomalyPipeline()
pipeline.process_video(VIDEO_PATH)
```

Both models are loaded once when `TwoStageAnomalyPipeline` is initialized.

## Important compatibility checks

- The binary classifier implementation deliberately follows the supplied
  Colab inference code: 16 RGB frames, 224x224, `[0,1]` frames, ResNet50
  `preprocess_input`, 2048-dimensional pooled features, one sigmoid output,
  threshold 0.255.
- The code validates that the `.keras` model input ends in `(16, 2048)` and
  that its output is one sigmoid probability. If either check fails, stop and
  inspect the training notebook/model rather than guessing at preprocessing.
- The supplied VideoMAE snippet referenced `IMAGE_MEAN` and `IMAGE_STD` but did
  not include their values. This package uses standard ImageNet values:
  mean `[0.485, 0.456, 0.406]`, std `[0.229, 0.224, 0.225]`. Confirm these match
  the exact values used in your working Colab notebook before relying on results.
- The included VideoMAE `config.json` carries the 14 class labels from the
  previously prepared integration package. Keep it beside `model.safetensors`.
- The `0.255` threshold is copied from your friend's example. It is only valid
  if it was selected on a validation set for this exact checkpoint and its
  preprocessing.
- The binary stage samples across the whole video, while VideoMAE uses the
  supplied 160-second sliding windows. This is intentional and mirrors the two
  inference examples you provided.
- The two-stage JSON is separate from existing tracking JSON/JSONL/CSV outputs.

## Current scope

These files add the classification and JSON-logging modules only. They do not
edit `main.py`, `model_loader.py`, `config.py`, or `video_pipeline.py`. Once the
modules are placed and checked, connect the pipeline to the existing backend in
a separate, controlled step.
