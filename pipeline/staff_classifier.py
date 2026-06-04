"""Staff classification via multi-signal scoring.

Combines three signals to distinguish staff from customers:
1. Color: dark uniform detection via HSV histogram
2. Duration: staff are present throughout the video (working a shift)
3. Position: staff stay behind the billing counter

A person needs at least 2 signals to be classified as staff.
"""

from __future__ import annotations

import logging
from typing import Optional

import cv2
import numpy as np

logger = logging.getLogger(__name__)

# Rebalanced HSV range — catches dark uniforms without flagging every dark outfit
STAFF_UNIFORM_PROFILES = {
    "STORE_BLR_002": [
        (0, 0, 0, 180, 60, 50),
    ],
    "STORE_MUM_001": [
        (0, 0, 0, 180, 60, 50),
    ],
}

COLOR_THRESHOLD = 0.60  # >60% of torso must be dark


def _compute_dark_ratio(crop: np.ndarray, store_id: str) -> float:
    """Compute what fraction of the torso region matches the dark uniform profile."""
    h, w = crop.shape[:2]
    if h < 20 or w < 10:
        return 0.0

    # Extract torso region (middle 40% vertically, center 60% horizontally)
    y_start = int(h * 0.25)
    y_end = int(h * 0.65)
    x_start = int(w * 0.20)
    x_end = int(w * 0.80)
    torso = crop[y_start:y_end, x_start:x_end]

    if torso.size == 0:
        return 0.0

    hsv = cv2.cvtColor(torso, cv2.COLOR_BGR2HSV)
    total_pixels = hsv.shape[0] * hsv.shape[1]
    if total_pixels == 0:
        return 0.0

    profiles = STAFF_UNIFORM_PROFILES.get(
        store_id, STAFF_UNIFORM_PROFILES.get("STORE_BLR_002", [])
    )

    max_ratio = 0.0
    for h_lo, s_lo, v_lo, h_hi, s_hi, v_hi in profiles:
        lower = np.array([h_lo, s_lo, v_lo])
        upper = np.array([h_hi, s_hi, v_hi])
        mask = cv2.inRange(hsv, lower, upper)
        ratio = np.count_nonzero(mask) / total_pixels
        max_ratio = max(max_ratio, ratio)

    return max_ratio


def classify_staff(
    crop: np.ndarray,
    store_id: str,
    duration_ratio: float = 0.0,
    billing_zone_ratio: float = 0.0,
) -> bool:
    """Classify whether a person is staff using multi-signal scoring.

    Args:
        crop: BGR image of a person.
        store_id: Store identifier for uniform profile lookup.
        duration_ratio: Fraction of total video duration this person was tracked
                        (0.0-1.0). Staff work shifts so they're present >40%.
        billing_zone_ratio: Fraction of frames where person was in the BILLING zone
                            (0.0-1.0). Staff behind the counter are >80%.

    Returns:
        True if likely staff, False otherwise.
    """
    if crop is None or crop.size == 0:
        return False

    try:
        score = 0.0

        # Signal 1: Color (dark uniform)
        color_ratio = _compute_dark_ratio(crop, store_id)
        if color_ratio > COLOR_THRESHOLD:
            score += 0.4

        # Signal 2: Duration (strongest indicator — staff work their shift)
        if duration_ratio > 0.40:
            score += 0.4
        elif duration_ratio > 0.25:
            score += 0.2

        # Signal 3: Billing counter position (behind counter = staff)
        if billing_zone_ratio > 0.80:
            score += 0.3

        return score >= 0.5

    except Exception as e:
        logger.warning(f"Staff classification failed: {e}")
        return False
