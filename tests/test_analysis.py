from io import BytesIO

import numpy as np
from PIL import Image

from jv import analyze_jv
from thermal import analyze_grid, analyze_image


def test_grid_detects_hot_cell():
    grid = np.full((12, 12), 40.0)
    grid[3, 5] = 60
    faults = analyze_grid(grid)
    assert any(f.row == 4 and f.col == 6 and f.type == "hotspot" for f in faults)


def test_image_analysis():
    image = Image.fromarray(np.tile(np.arange(120, dtype=np.uint8), (120, 1)))
    result = analyze_image(BytesIO().getvalue() if False else image_to_bytes(image))
    assert result["fault_count"] >= 0
    assert len(result["grid"]) == 12


def image_to_bytes(image):
    stream = BytesIO()
    image.save(stream, format="PNG")
    return stream.getvalue()


def test_jv_metrics():
    result = analyze_jv([0, 5, 10], [8, 7, 0])
    assert result["voc"] == 10
    assert result["pmax"] == 35
