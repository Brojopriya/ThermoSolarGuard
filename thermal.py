"""Thermal colour decoding, perspective rectification, and MATLAB-style faults."""
from __future__ import annotations

from dataclasses import dataclass
from io import BytesIO
from typing import Any, Mapping, Optional, Sequence

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFilter

GRID_ROWS = GRID_COLS = 12
Z_LOW, Z_HIGH = 2.5, 3.5


@dataclass
class Fault:
    row: int
    col: int
    temperature: float
    delta: float
    score: float
    severity: str
    type: str


def _ordered(points: Sequence[Sequence[float]]) -> np.ndarray:
    p = np.asarray(points, dtype=np.float32)
    if p.shape != (4, 2):
        raise ValueError("Exactly four panel corners are required")
    s, d = p.sum(axis=1), np.diff(p, axis=1).ravel()
    return np.array([p[np.argmin(s)], p[np.argmin(d)], p[np.argmax(s)], p[np.argmax(d)]], dtype=np.float32)


def rectify(image: Image.Image, corners: Optional[Mapping[str, Any]]) -> Image.Image:
    if not corners:
        return image
    points = corners.get("points", corners) if isinstance(corners, Mapping) else corners
    if not isinstance(points, (list, tuple)) or len(points) != 4:
        raise ValueError("Exactly four panel corners are required")
    xy = []
    for point in points:
        x, y = (float(point["x"]), float(point["y"])) if isinstance(point, Mapping) else (float(point[0]), float(point[1]))
        if 0 <= x <= 1 and 0 <= y <= 1:
            x, y = x * image.width, y * image.height
        xy.append((x, y))
    src = _ordered(xy)
    width = max(np.linalg.norm(src[1] - src[0]), np.linalg.norm(src[2] - src[3]))
    height = max(np.linalg.norm(src[3] - src[0]), np.linalg.norm(src[2] - src[1]))
    w, h = max(120, int(width)), max(120, int(height))
    dst = np.array([[0, 0], [w - 1, 0], [w - 1, h - 1], [0, h - 1]], dtype=np.float32)
    matrix = cv2.getPerspectiveTransform(src, dst)
    arr = cv2.warpPerspective(np.asarray(image.convert("RGB")), matrix, (w, h))
    return Image.fromarray(arr)


def auto_panel_crop(image: Image.Image) -> Image.Image:
    """Find the largest warm rectangular panel in a colour-mapped screenshot."""
    rgb = np.asarray(image.convert("RGB"))
    red, green, blue = [rgb[:, :, i].astype(np.int16) for i in range(3)]
    mask = ((red > blue + 18) & (red >= green - 8) & (red > 90)).astype(np.uint8) * 255
    kernel = np.ones((9, 9), np.uint8)
    mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, kernel)
    contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    if not contours:
        return image
    contour = max(contours, key=cv2.contourArea)
    x, y, w, h = cv2.boundingRect(contour)
    image_area = image.width * image.height
    if w * h < image_area * 0.08 or w < image.width * 0.25 or h < image.height * 0.25:
        return image
    pad_x, pad_y = max(1, int(w * 0.02)), max(1, int(h * 0.02))
    return image.crop((max(0, x - pad_x), max(0, y - pad_y),
                       min(image.width, x + w + pad_x), min(image.height, y + h + pad_y)))


def decode_temperature(image: Image.Image, tmin: float, tmax: float) -> np.ndarray:
    if tmax <= tmin:
        raise ValueError("Tmax must be greater than Tmin")
    rgb = np.asarray(image.convert("RGB"), dtype=np.float32)
    hsv = cv2.cvtColor(rgb.astype(np.uint8), cv2.COLOR_RGB2HSV)
    mask = ((hsv[:, :, 1] > 45) & (np.indices(hsv.shape[:2])[1] > image.width * 0.58)).astype(np.uint8) * 255
    contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    bars = [cv2.boundingRect(c) for c in contours]
    bars = [b for b in bars if b[3] > image.height * 0.25 and b[3] > b[2] * 3 and b[0] > image.width * 0.55]
    if bars:
        x, y, w, h = max(bars, key=lambda b: b[3])
        samples = rgb[y:y+h, x + w // 2, :]
        lut = samples[::max(1, len(samples) // 128)]
        pixels = rgb.reshape(-1, 3)
        distances = ((pixels[:, None, :] - lut[None, :, :]) ** 2).sum(axis=2)
        indices = distances.argmin(axis=1)
        values = np.linspace(tmax, tmin, len(lut), dtype=np.float32)
        return values[indices].reshape(rgb.shape[:2])
    gray = np.asarray(image.convert("L").filter(ImageFilter.GaussianBlur(1)), dtype=np.float32)
    lo, hi = float(gray.min()), float(gray.max())
    return np.full_like(gray, (tmin + tmax) / 2) if hi <= lo else tmin + (gray - lo) / (hi - lo) * (tmax - tmin)


def grid_temperatures(temperature: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    h, w = temperature.shape
    means = np.empty((12, 12)); peaks = np.empty((12, 12)); mins = np.empty((12, 12))
    for r, c in np.ndindex(12, 12):
        y0, y1 = round(r*h/12), round((r+1)*h/12)
        x0, x1 = round(c*w/12), round((c+1)*w/12)
        block = temperature[y0:y1, x0:x1]
        means[r, c], peaks[r, c], mins[r, c] = block.mean(), block.max(), block.min()
    return means, peaks, mins, temperature


def analyze_grid(means: np.ndarray, peaks: Optional[np.ndarray] = None, mins: Optional[np.ndarray] = None, z_low=Z_LOW, z_high=Z_HIGH) -> list[Fault]:
    if peaks is None:
        peaks = np.asarray(means, dtype=float)
    if mins is None:
        mins = np.asarray(means, dtype=float)
    peak_med, peak_mad = np.median(peaks), np.median(np.abs(peaks - np.median(peaks)))
    min_med, min_mad = np.median(mins), np.median(np.abs(mins - np.median(mins)))
    peak_scale, min_scale = max(1.4826*peak_mad, 1e-6), max(1.4826*min_mad, 1e-6)
    faults: list[Fault] = []
    for r, c in np.ndindex(12, 12):
        hot_z = (peaks[r, c] - peak_med) / peak_scale
        cold_z = (min_med - mins[r, c]) / min_scale
        if hot_z >= z_low:
            faults.append(Fault(r+1, c+1, float(peaks[r,c]), float(peaks[r,c]-peak_med), float(hot_z),
                                 "severe" if hot_z >= z_high else "moderate",
                                 "hotspot" if hot_z >= z_high else "thermal anomaly"))
        elif cold_z >= z_low:
            faults.append(Fault(r+1, c+1, float(mins[r,c]), float(mins[r,c]-min_med), float(cold_z),
                                 "severe" if cold_z >= z_high else "moderate", "cold cell"))
    return faults


def overlay_image(image: Image.Image, faults: list[Fault]) -> bytes:
    out = image.convert("RGB")
    draw = ImageDraw.Draw(out)
    w, h = out.size
    lookup = {(f.row, f.col): f for f in faults}
    for r in range(12):
        for c in range(12):
            x0, x1, y0, y1 = c*w//12, (c+1)*w//12, r*h//12, (r+1)*h//12
            f = lookup.get((r+1, c+1))
            draw.rectangle((x0, y0, x1, y1), outline="white", width=1)
            if f:
                draw.rectangle((x0+2, y0+2, x1-2, y1-2), outline="#ed1c24" if f.delta > 0 else "#1677ff", width=4)
                draw.text((x0+3, y0+3), f"R{r+1}C{c+1}", fill="white", stroke_width=2, stroke_fill="black")
    stream = BytesIO(); out.save(stream, format="PNG"); return stream.getvalue()


def analyze_image(data: bytes, filename="thermal.png", corners=None, tmin=33.6, tmax=62.6) -> dict[str, Any]:
    image = Image.open(BytesIO(data)).convert("RGB")
    image = rectify(image, corners) if corners else auto_panel_crop(image)
    temperatures = decode_temperature(image, float(tmin), float(tmax))
    means, peaks, mins, _ = grid_temperatures(temperatures)
    faults = analyze_grid(means, peaks, mins) if corners else []
    rgb = np.asarray(image)
    red, green, blue = [rgb[:, :, i].astype(np.int16) for i in range(3)]
    cold_mask = ((blue > red + 25) & (blue > green + 10)).astype(np.uint8)
    count, labels, stats, centers = cv2.connectedComponentsWithStats(cold_mask, 8)
    h, w = cold_mask.shape
    known = {(fault.row, fault.col) for fault in faults}
    for stat, center in zip(stats[1:], centers[1:]):
        area = int(stat[cv2.CC_STAT_AREA])
        cx, cy = center
        if (area < max(20, int(h * w * 0.003)) or area > int(h * w * 0.08)
                or not (0.15*w < cx < 0.85*w and 0.25*h < cy < 0.85*h)):
            continue
        row = min(12, int(cy * 12 / h) + 1)
        col = min(12, int(cx * 12 / w) + 1)
        if (row, col) not in known:
            faults.append(Fault(row, col, float(mins[row-1, col-1]), float(mins[row-1, col-1] - np.median(mins)),
                                3.5, "severe", "cold cell"))
            known.add((row, col))
    return {"filename": filename, "width": image.width, "height": image.height,
            "temperature_min": float(temperatures.min()), "temperature_max": float(temperatures.max()),
            "panel_average": float(means.mean()), "grid": np.round(means, 2).tolist(),
            "faults": [f.__dict__ for f in faults], "fault_count": len(faults),
            "overlay_png": overlay_image(image, faults)}
