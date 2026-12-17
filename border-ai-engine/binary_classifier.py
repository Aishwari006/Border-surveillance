"""Stage 1: binary NORMAL/SUSPICIOUS video screening.

This follows the supplied training/inference example:
- 16 uniformly sampled RGB frames per video
- 224x224 resize, float values in [0, 1]
- ResNet50 ImageNet feature extraction
- trained Keras temporal-attention classifier over (16, 2048) features
"""

from pathlib import Path

import cv2
import numpy as np
import tensorflow as tf
from tensorflow.keras import layers
from tensorflow.keras.applications import ResNet50
from tensorflow.keras.applications.resnet50 import preprocess_input


NUM_FRAMES = 16
IMAGE_SIZE = 224
THRESHOLD = 0.255


@tf.keras.utils.register_keras_serializable(package="CriminalDetector")
class TemporalAttention(layers.Layer):
    """Custom attention layer required to deserialize the supplied .keras model."""

    def __init__(self, **kwargs):
        # Keras may pass serialized score_config from the friend's get_config.
        kwargs.pop("score_config", None)
        super().__init__(**kwargs)
        self.score = layers.Dense(1, use_bias=True)

    def call(self, x, training=None):
        weights = tf.nn.softmax(self.score(x), axis=1)
        return tf.reduce_sum(weights * x, axis=1)

    def get_config(self):
        config = super().get_config()
        config["score_config"] = self.score.get_config()
        return config

    @classmethod
    def from_config(cls, config):
        config.pop("score_config", None)
        return cls(**config)


class BinaryVideoClassifier:
    def __init__(self, model_path: Path, threshold: float = THRESHOLD):
        self.model_path = Path(model_path)
        self.threshold = float(threshold)
        if not self.model_path.is_file():
            raise FileNotFoundError(
                f"Binary classifier checkpoint not found: {self.model_path}"
            )

        print("\nLoading binary NORMAL/SUSPICIOUS classifier...")
        self.model = tf.keras.models.load_model(
            self.model_path,
            custom_objects={"TemporalAttention": TemporalAttention},
            compile=False,
        )
        print("Binary classifier loaded:", self.model_path)

        # Same ImageNet ResNet50 feature extractor as the supplied code.
        self.feature_extractor = ResNet50(
            include_top=False,
            weights="imagenet",
            pooling="avg",
            input_shape=(IMAGE_SIZE, IMAGE_SIZE, 3),
        )
        self.feature_extractor.trainable = False
        print("ResNet50 feature extractor loaded successfully.")

        self._validate_model_shape()

    def _validate_model_shape(self):
        """Fail early if the checkpoint does not accept the expected sequence."""
        input_shape = self.model.input_shape
        if isinstance(input_shape, list):
            raise ValueError(
                "Expected a single-input binary Keras model, but the checkpoint "
                "has multiple inputs: " + str(input_shape)
            )
        expected_tail = (NUM_FRAMES, 2048)
        if tuple(input_shape[-2:]) != expected_tail:
            raise ValueError(
                "The loaded .keras model input shape does not match the supplied "
                f"inference code. Expected trailing shape {expected_tail}, got "
                f"{input_shape}. Do not change preprocessing until the training "
                "notebook/model architecture is checked."
            )

    @staticmethod
    def _load_frames(video_path: Path):
        video_path = Path(video_path)
        if not video_path.is_file():
            raise FileNotFoundError(f"Video not found: {video_path}")

        cap = cv2.VideoCapture(str(video_path))
        if not cap.isOpened():
            raise ValueError(f"Could not open video: {video_path}")
        try:
            total_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
            fps = float(cap.get(cv2.CAP_PROP_FPS))
            if total_frames < 1:
                raise ValueError("Video contains no readable frames.")

            indices = np.linspace(0, total_frames - 1, NUM_FRAMES, dtype=int)
            frames = []
            for index in indices:
                cap.set(cv2.CAP_PROP_POS_FRAMES, int(index))
                ok, frame = cap.read()
                if not ok:
                    continue
                frame = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
                frame = cv2.resize(
                    frame,
                    (IMAGE_SIZE, IMAGE_SIZE),
                    interpolation=cv2.INTER_AREA,
                )
                frames.append(frame.astype(np.float32) / 255.0)
        finally:
            cap.release()

        if not frames:
            raise ValueError("Could not extract any video frames.")
        while len(frames) < NUM_FRAMES:
            frames.append(frames[-1].copy())
        return np.stack(frames[:NUM_FRAMES]), total_frames, fps

    def predict(self, video_path: Path):
        frames, total_frames, fps = self._load_frames(Path(video_path))

        # Exact preprocessing sequence from the supplied Colab code.
        resnet_input = preprocess_input(frames * 255.0)
        features = self.feature_extractor.predict(
            resnet_input, batch_size=NUM_FRAMES, verbose=0
        ).astype(np.float32)
        if features.shape != (NUM_FRAMES, 2048):
            raise ValueError(
                f"Unexpected ResNet50 feature shape {features.shape}; "
                f"expected {(NUM_FRAMES, 2048)}."
            )

        model_input = np.expand_dims(features, axis=0)
        raw_output = np.asarray(self.model.predict(model_input, verbose=0))
        if raw_output.size != 1:
            raise ValueError(
                "Expected the binary model to return one sigmoid score, "
                f"but received output shape {raw_output.shape}."
            )
        suspicious_score = float(raw_output.reshape(-1)[0])
        if not np.isfinite(suspicious_score) or not 0.0 <= suspicious_score <= 1.0:
            raise ValueError(
                "Binary model output is not a valid sigmoid probability: "
                f"{suspicious_score}. Check the model's output activation."
            )

        normal_score = 1.0 - suspicious_score
        prediction = "SUSPICIOUS" if suspicious_score >= self.threshold else "NORMAL"

        print("\n" + "=" * 58)
        print("          STAGE 1 - BINARY VIDEO CLASSIFICATION")
        print("=" * 58)
        print(f"Normal score     : {normal_score * 100:.2f}%")
        print(f"Suspicious score : {suspicious_score * 100:.2f}%")
        print(f"Decision threshold: {self.threshold}")
        print("Predicted category:", prediction)

        return {
            "prediction": prediction,
            "normal_score": normal_score,
            "suspicious_score": suspicious_score,
            "threshold": self.threshold,
            "sampled_frames": NUM_FRAMES,
            "frame_size": [IMAGE_SIZE, IMAGE_SIZE],
            "source_total_frames": total_frames,
            "source_fps": fps,
            "feature_shape": list(features.shape),
        }
