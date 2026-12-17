
"""Stage 2: 14-class VideoMAE classification.

Uses the exact preprocessing and inference logic from the
validated standalone VideoMAE implementation.

Processing:
1. Sample 16 uniformly distributed frames across the entire video.
2. Convert BGR to RGB.
3. Resize to 224 x 224.
4. Convert to float32 and divide by 255.
5. Shape: [1, 16, 3, 224, 224].
6. Run VideoMAE inference and calculate softmax probabilities.

No additional ImageNet normalization is applied.
"""

from pathlib import Path

import cv2
import numpy as np
import torch

from transformers import VideoMAEForVideoClassification


# ============================================================
# CONFIGURATION
# ============================================================

NUM_FRAMES = 16
IMAGE_SIZE = 224


# ============================================================
# VIDEOMAE CRIME CLASSIFIER
# ============================================================

class VideoMAECrimeClassifier:

    def __init__(self, model_dir: Path):

        self.model_dir = Path(model_dir)

        self.weights_path = self.model_dir / "model.safetensors"
        self.config_path = self.model_dir / "config.json"

        if not self.weights_path.is_file():
            raise FileNotFoundError(
                f"VideoMAE weights not found: {self.weights_path}"
            )

        if not self.config_path.is_file():
            raise FileNotFoundError(
                f"VideoMAE config not found: {self.config_path}. "
                "Keep config.json beside model.safetensors."
            )

        self.device = torch.device(
            "cuda" if torch.cuda.is_available() else "cpu"
        )

        print("\nLoading local 14-class VideoMAE checkpoint...")

        self.model = VideoMAEForVideoClassification.from_pretrained(
            str(self.model_dir),
            local_files_only=True,
            use_safetensors=True
        )

        self.model.to(self.device)
        self.model.eval()

        self.id2label = {
            int(index): label
            for index, label in self.model.config.id2label.items()
        }

        if len(self.id2label) != 14:
            raise ValueError(
                f"Expected 14 VideoMAE labels, "
                f"found {len(self.id2label)}."
            )

        print("VideoMAE loaded on:", self.device)
        print("Classes:", self.id2label)

    # ========================================================
    # VIDEO METADATA
    # ========================================================

    @staticmethod
    def _video_metadata(video_path: Path):

        cap = cv2.VideoCapture(str(video_path))

        if not cap.isOpened():
            raise ValueError(
                f"Could not open video: {video_path}"
            )

        fps = float(
            cap.get(cv2.CAP_PROP_FPS)
        )

        total_frames = int(
            cap.get(cv2.CAP_PROP_FRAME_COUNT)
        )

        cap.release()

        if fps <= 0 or total_frames <= 0:
            raise ValueError(
                "Invalid video metadata (FPS/frame count)."
            )

        return fps, total_frames

    # ========================================================
    # EXTRACT VIDEO FRAMES
    # EXACT STANDALONE VIDEOMAE PREPROCESSING
    # ========================================================

    @staticmethod
    def _extract_video_frames(video_path: Path):

        cap = cv2.VideoCapture(str(video_path))

        if not cap.isOpened():
            raise ValueError(
                f"Could not open video: {video_path}"
            )

        total_frames = int(
            cap.get(cv2.CAP_PROP_FRAME_COUNT)
        )

        if total_frames <= 0:
            cap.release()
            raise ValueError(
                "Unable to read video."
            )

        # EXACT standalone frame sampling.
        frame_indices = np.linspace(
            0,
            total_frames - 1,
            NUM_FRAMES,
            dtype=int
        )

        frames = []

        for idx in frame_indices:

            cap.set(
                cv2.CAP_PROP_POS_FRAMES,
                int(idx)
            )

            ret, frame = cap.read()

            if not ret:
                continue

            # BGR -> RGB
            frame = cv2.cvtColor(
                frame,
                cv2.COLOR_BGR2RGB
            )

            # EXACT standalone resizing.
            # Default interpolation is INTER_LINEAR.
            frame = cv2.resize(
                frame,
                (IMAGE_SIZE, IMAGE_SIZE)
            )

            frames.append(frame)

        cap.release()

        if not frames:
            raise ValueError(
                "No video frames could be extracted."
            )

        # Pad if some frames could not be read.
        while len(frames) < NUM_FRAMES:
            frames.append(frames[-1])

        frames = np.stack(frames)

        # EXACT standalone tensor conversion.
        frames = torch.tensor(
            frames,
            dtype=torch.float32
        )

        # Shape: [1, 16, 3, 224, 224]
        frames = (
            frames
            .permute(0, 3, 1, 2)
            .unsqueeze(0) / 255.0
        )

        return frames

    # ========================================================
    # VIDEO PREDICTION
    # ========================================================

    def predict(self, video_path: Path):

        video_path = Path(video_path).resolve()

        if not video_path.is_file():
            raise FileNotFoundError(
                f"Video not found: {video_path}"
            )

        # Read video metadata.
        fps, total_frames = self._video_metadata(
            video_path
        )

        duration = total_frames / fps

        print("\n" + "=" * 62)
        print("          STAGE 2 - 14-CLASS VIDEOMAE CLASSIFICATION")
        print("=" * 62)

        print(
            "Video duration:",
            round(duration, 2),
            "seconds"
        )

        print("Total frames:", total_frames)

        # One full-video clip, exactly like standalone inference.
        total_clips = 1

        print("Total clips:", total_clips)
        print("Selected source frames:", NUM_FRAMES)

        # Extract frames using the standalone preprocessing.
        video_tensor = self._extract_video_frames(
            video_path
        )

        # Transfer tensor to the model's device.
        video_tensor = video_tensor.to(
            self.device
        )

        print(
            f"Clip 1/1 Tensor shape: "
            f"{tuple(video_tensor.shape)}"
        )

        # ====================================================
        # VIDEOMAE INFERENCE
        # ====================================================

        self.model.eval()

        with torch.inference_mode():

            outputs = self.model(
                pixel_values=video_tensor
            )

            probabilities = torch.softmax(
                outputs.logits.float(),
                dim=-1
            )[0]

        # Move probabilities to CPU for reporting.
        probabilities = probabilities.cpu()

        probability_array = probabilities.numpy()

        # ====================================================
        # FINAL CLASSIFICATION
        # ====================================================

        clip_probabilities = [
            probability_array
        ]

        probability_matrix = np.asarray(
            clip_probabilities,
            dtype=np.float32
        )

        average_probabilities = np.mean(
            probability_matrix,
            axis=0
        )

        final_index = int(
            np.argmax(average_probabilities)
        )

        final_category = self.id2label[final_index]

        final_confidence = float(
            average_probabilities[final_index]
        )

        # ====================================================
        # CLIP RESULTS
        # ====================================================

        clip_predicted_index = int(
            np.argmax(probability_array)
        )

        clip_result = {

            "clip": 1,

            "start_seconds": 0.0,

            "end_seconds": round(duration, 2),

            "predicted_class": self.id2label[
                clip_predicted_index
            ],

            "confidence": float(
                probability_array[clip_predicted_index]
            ),

            "class_probabilities": {
                self.id2label[index]: float(score)
                for index, score in enumerate(
                    probability_array
                )
            }
        }

        clip_results = [clip_result]

        # ====================================================
        # PRINT RESULTS
        # ====================================================

        print(
            "\nFINAL VIDEO CLASSIFICATION:",
            final_category
        )

        print(
            f"CONFIDENCE: {final_confidence * 100:.2f}%"
        )

        print("\nAVERAGED CLASS PROBABILITIES:")

        for index in np.argsort(
            average_probabilities
        )[::-1]:

            print(
                f"{self.id2label[int(index)]:20s}: "
                f"{average_probabilities[index] * 100:.2f}%"
            )

        # Top 3 predictions.
        print("\n========== TOP 3 PREDICTIONS ==========")

        top3_indices = np.argsort(
            average_probabilities
        )[::-1][:3]

        for index in top3_indices:

            print(
                f"{self.id2label[int(index)]:20s}: "
                f"{average_probabilities[index] * 100:.2f}%"
            )

        # ====================================================
        # RETURN RESULTS FOR JSON EXPORT
        # ====================================================

        return {

            "clip_duration_seconds": round(duration, 2),

            "overlap": 0.0,

            "num_clips": total_clips,

            "sampling_strategy": "uniform_16_frames_over_entire_video",

            "final_category": final_category,

            "final_confidence": final_confidence,

            "average_class_probabilities": {
                self.id2label[index]: float(score)
                for index, score in enumerate(
                    average_probabilities
                )
            },

            "clips": clip_results
        }
