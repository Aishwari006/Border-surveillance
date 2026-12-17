"""Two-stage anomaly/behaviour analysis entry point.

Stage 1: Binary NORMAL/SUSPICIOUS screening.
Stage 2: Local 14-class VideoMAE classification,
         loaded and executed only when Stage 1 predicts SUSPICIOUS.

VideoMAE is loaded only once and reused for subsequent suspicious videos.
"""

import json
from datetime import datetime, timezone
from pathlib import Path

from binary_classifier import BinaryVideoClassifier

from config import (
    BINARY_MODEL_PATH,
    ANOMALY_MODEL_PATH,
    ANOMALY_OUTPUT_DIR,
)


# VideoMAE checkpoint directory.
VIDEOMAE_MODEL_DIR = ANOMALY_MODEL_PATH.parent


class TwoStageAnomalyPipeline:

    def __init__(self):

        print("\nInitializing Two-Stage Anomaly Pipeline...")

        # ====================================================
        # STAGE 1: LOAD BINARY CLASSIFIER IMMEDIATELY
        # ====================================================

        self.binary_classifier = BinaryVideoClassifier(
            BINARY_MODEL_PATH
        )

        # ====================================================
        # STAGE 2: DO NOT LOAD VIDEOMAE YET
        # ====================================================

        self.crime_classifier = None

        print("\nBinary classifier initialized successfully.")

        print(
            "VideoMAE is not loaded yet. "
            "It will be loaded only if a video is classified as SUSPICIOUS."
        )

    # ========================================================
    # PROCESS VIDEO
    # ========================================================

    def process_video(
        self,
        video_path: Path,
        output_dir: Path = ANOMALY_OUTPUT_DIR
    ):

        video_path = Path(video_path).resolve()

        if not video_path.is_file():

            raise FileNotFoundError(
                f"Video not found: {video_path}"
            )

        print(
            "\nProcessing video through two-stage anomaly pipeline:"
        )

        print(video_path)

        # ====================================================
        # STAGE 1: BINARY CLASSIFICATION
        # ====================================================

        binary_result = self.binary_classifier.predict(
            video_path
        )

        report = {

            "video": str(video_path),

            "processed_at_utc": datetime.now(
                timezone.utc
            ).isoformat(),

            "pipeline": "binary_screening_then_14_class_videomae",

            "stage_1_binary_classification": binary_result,

            "stage_2_videomae_classification": None,
        }

        # ====================================================
        # STAGE 2: 14-CLASS VIDEOMAE CLASSIFICATION
        # ====================================================

        if binary_result["prediction"] == "SUSPICIOUS":

            print(
                "\nStage 1 flagged the video as SUSPICIOUS."
            )

            # Load VideoMAE only when the first suspicious
            # video is encountered.
            if self.crime_classifier is None:

                print(
                    "\nLoading VideoMAE for the first time..."
                )

                from anomaly_detection import VideoMAECrimeClassifier

                self.crime_classifier = VideoMAECrimeClassifier(
                    VIDEOMAE_MODEL_DIR
                )

                print(
                    "\nVideoMAE initialized successfully."
                )

            else:

                print(
                    "\nReusing the already loaded VideoMAE model."
                )

            print(
                "Passing the video to the 14-class VideoMAE classifier..."
            )

            report["stage_2_videomae_classification"] = (
                self.crime_classifier.predict(video_path)
            )

            report["stage_2_status"] = "completed"

        else:

            print(
                "\nStage 1 classified the video as NORMAL."
            )

            print(
                "Skipping 14-class VideoMAE classification."
            )

            print(
                "VideoMAE was not loaded or executed."
            )

            report["stage_2_status"] = (
                "skipped_normal_video"
            )

        # ====================================================
        # SAVE JSON REPORT
        # ====================================================

        output_dir = Path(output_dir)

        output_dir.mkdir(
            parents=True,
            exist_ok=True
        )

        output_path = (
            output_dir /
            f"{video_path.stem}_anomaly_analysis.json"
        )

        with output_path.open(
            "w",
            encoding="utf-8"
        ) as file:

            json.dump(
                report,
                file,
                indent=4,
                ensure_ascii=False
            )

        print(
            "\nAnomaly analysis JSON saved to:",
            output_path
        )

        return report


# ============================================================
# CONVENIENCE FUNCTION
# ============================================================

def run_anomaly_pipeline(
    video_path: Path,
    pipeline=None
):
    """Reuse an existing pipeline to avoid reloading models."""

    if pipeline is None:

        pipeline = TwoStageAnomalyPipeline()

    return pipeline.process_video(video_path)