"""J-V file parsing and photovoltaic performance metrics."""
from __future__ import annotations

import csv
import io
from typing import Any, Sequence


def parse_jv(data: bytes, filename: str = "curve.csv") -> tuple[list[float], list[float]]:
    text = data.decode("utf-8-sig", errors="replace")
    points: list[tuple[float, float]] = []
    for raw in text.splitlines():
        line = raw.strip()
        if not line:
            continue
        fields = next(csv.reader([line]), [])
        if len(fields) >= 4 and fields[0].strip().upper() == "DATA":
            fields = fields[2:4]
        elif len(fields) < 2:
            continue
        try:
            points.append((float(fields[0].strip()), float(fields[1].strip())))
        except (ValueError, IndexError):
            continue
    if len(points) < 5:
        raise ValueError(f"{filename} must contain at least 5 numeric V,I points")
    points.sort()
    return [p[0] for p in points], [p[1] for p in points]


def _intercept(x0: float, y0: float, x1: float, y1: float) -> float:
    if y1 == y0:
        return x0
    return x0 + (0 - y0) * (x1 - x0) / (y1 - y0)


def analyze_jv(voltage: Sequence[float], current: Sequence[float]) -> dict[str, Any]:
    if len(voltage) != len(current) or len(voltage) < 2:
        raise ValueError("voltage and current must have equal length >= 2")
    pairs = sorted((float(v), float(i)) for v, i in zip(voltage, current))
    v = [p[0] for p in pairs]
    i = [p[1] for p in pairs]
    voc = v[-1]
    isc = i[0]
    for (v0, i0), (v1, i1) in zip(pairs, pairs[1:]):
        if i0 == 0 or i0 * i1 <= 0:
            voc = _intercept(v0, i0, v1, i1)
            break
    if v[0] <= 0 <= v[-1]:
        for (v0, i0), (v1, i1) in zip(pairs, pairs[1:]):
            if v0 == 0 or v0 * v1 <= 0:
                isc = _intercept(i0, v0, i1, v1)
                break
    powers = [vv * ii for vv, ii in pairs]
    idx = max(range(len(powers)), key=powers.__getitem__)
    pmpp = powers[idx]
    return {
        "voc": voc, "isc": isc, "pmpp": pmpp, "pmax": pmpp,
        "vmp": v[idx], "imp": i[idx],
        "ff": pmpp / (voc * isc) if voc * isc else 0.0,
        "fill_factor": pmpp / (voc * isc) if voc * isc else 0.0,
        "points": len(v), "voltage": v, "current": i,
        "power": powers, "warnings": [],
    }
