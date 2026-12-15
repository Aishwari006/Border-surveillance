from paddleocr import TextRecognition


class PlateOCR:

    def __init__(self):
        # Initialize the pretrained PaddleOCR recognition model
        self.recognizer = TextRecognition(
            model_name="PP-OCRv5_server_rec",
            device="cpu"
        )

    def recognize_plate(self, plate_crop):
        """
        Accepts a cropped license plate image (NumPy array).

        Returns:
            recognized_text: Detected registration number
            confidence: OCR confidence score
        """

        # Handle empty or invalid crops
        if plate_crop is None or plate_crop.size == 0:
            return "", 0.0

        # Run OCR on the cropped plate
        prediction = self.recognizer.predict(
            input=plate_crop,
            batch_size=1
        )

        # Extract recognition result
        result = prediction[0].json["res"]

        recognized_text = result.get("rec_text", "")
        confidence = float(result.get("rec_score", 0.0))

        return recognized_text, confidence
