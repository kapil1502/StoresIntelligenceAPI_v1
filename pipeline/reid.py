"""Re-ID embedding extraction using ResNet18 as feature extractor."""

from __future__ import annotations

import logging
from typing import Optional

import cv2
import numpy as np
import torch
import torch.nn as nn
from torchvision import models, transforms

logger = logging.getLogger(__name__)

_model = None
_device = None

# Standard Re-ID preprocessing: 256x128 input, ImageNet normalization
_transform = transforms.Compose([
    transforms.ToTensor(),
    transforms.Normalize(mean=[0.485, 0.456, 0.406], std=[0.229, 0.224, 0.225]),
])

EMBEDDING_DIM = 512


def _load_model(device: str = "cpu"):
    """Lazy-load ResNet18 as a 512-dim feature extractor."""
    global _model, _device
    if _model is not None and _device == device:
        return _model

    logger.info("Loading ResNet18 Re-ID feature extractor...")
    base = models.resnet18(weights=models.ResNet18_Weights.DEFAULT)
    # Remove the final classification layer to get 512-dim features
    _model = nn.Sequential(*list(base.children())[:-1], nn.Flatten())
    _model.eval()
    _device = device

    if device != "cpu":
        try:
            _model = _model.to(device)
        except Exception:
            logger.warning(f"Failed to move model to {device}, falling back to CPU")
            _device = "cpu"

    logger.info(f"ResNet18 feature extractor loaded on {_device}")
    return _model


def extract_embedding(
    crop: np.ndarray,
    device: str = "cpu",
) -> Optional[np.ndarray]:
    """Extract a 512-dim L2-normalized embedding from a person crop.

    Args:
        crop: BGR image (from cv2) of a person bounding box.
        device: torch device string.

    Returns:
        512-dim numpy array (L2-normalized), or None on failure.
    """
    if crop is None or crop.size == 0:
        return None

    try:
        model = _load_model(device)

        # Resize to 256x128 (height x width, Re-ID convention)
        resized = cv2.resize(crop, (128, 256))
        # Convert BGR -> RGB
        rgb = cv2.cvtColor(resized, cv2.COLOR_BGR2RGB)
        # Apply transforms
        tensor = _transform(rgb).unsqueeze(0)  # (1, 3, 256, 128)

        if _device != "cpu":
            tensor = tensor.to(_device)

        with torch.no_grad():
            features = model(tensor)  # (1, 512)

        embedding = features.cpu().numpy().flatten()

        # L2 normalize
        norm = np.linalg.norm(embedding)
        if norm > 0:
            embedding = embedding / norm

        return embedding

    except Exception as e:
        logger.warning(f"Embedding extraction failed: {e}")
        return None


def extract_crop(frame: np.ndarray, bbox: tuple) -> Optional[np.ndarray]:
    """Extract a person crop from a frame given a bounding box.

    Args:
        frame: Full BGR frame.
        bbox: (x1, y1, x2, y2) bounding box coordinates.

    Returns:
        Cropped BGR image, or None if bbox is invalid.
    """
    x1, y1, x2, y2 = map(int, bbox)
    h, w = frame.shape[:2]

    # Clamp to frame boundaries
    x1 = max(0, x1)
    y1 = max(0, y1)
    x2 = min(w, x2)
    y2 = min(h, y2)

    if x2 <= x1 or y2 <= y1:
        return None

    return frame[y1:y2, x1:x2].copy()
