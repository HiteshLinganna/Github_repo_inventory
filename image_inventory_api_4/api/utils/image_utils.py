import cv2
import numpy as np
from typing import List, Dict, Any

def draw_predictions_on_image(image_bytes: bytes, predictions: List[Dict[str, Any]]) -> np.ndarray:
    """
    Decodes an image from bytes and draws bounding box predictions on it.

    Args:
        image_bytes: The raw image file as bytes.
        predictions: A list of prediction dictionaries from the aml_result.

    Returns:
        A NumPy array representing the image with overlays.
    """
    # ---- 1. Decode image from bytes into a NumPy array ----
    nparr = np.frombuffer(image_bytes, np.uint8)
    img = cv2.imdecode(nparr, cv2.IMREAD_COLOR)

    # ---- 2. Draw shapes from predictions ----
    for shape in predictions:
        label = shape.get("class_name", "unknown")
        bbox = shape.get("bbox")

        if not bbox:
            continue

        # Convert bbox coordinates to integers for drawing
        # # Changed keys from x1, y1, x2, y2 to x_min, y_min, x_max, y_max
        x_min, y_min, x_max, y_max = [
            int(bbox.get("x_min", 0)),
            int(bbox.get("y_min", 0)),
            int(bbox.get("x_max", 0)),
            int(bbox.get("y_max", 0)),
        ]

        # ---- 3. Generate a deterministic color based on the label ----
        # This ensures the same class always has the same color
        color_seed = abs(hash(label)) % (256 * 256 * 256)
        b = color_seed & 0xFF
        g = (color_seed >> 8) & 0xFF
        r = (color_seed >> 16) & 0xFF
        color = (b, g, r)

        # ---- 4. Draw the bounding box rectangle ----
        cv2.rectangle(img, (x_min, y_min), (x_max, y_max), color, thickness=2)

        # ---- 5. Prepare and draw the label text with a background ----
        text_x = max(0, x_min)
        text_y = max(20, y_min - 8)

        # Add a filled background for readability
        (tw, th), _ = cv2.getTextSize(label, cv2.FONT_HERSHEY_SIMPLEX, 0.6, 2)
        cv2.rectangle(
            img, (text_x, text_y - th - 6), (text_x + tw + 6, text_y + 4), color, -1
        )
        cv2.putText(
            img,
            label,
            (text_x + 3, text_y),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.6,
            (255, 255, 255),
            2,
            cv2.LINE_AA,
        )

    return img