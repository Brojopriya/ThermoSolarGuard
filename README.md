# PV Fault Analyzer

Local FastAPI application for photovoltaic thermal inspection, J-V diagnostics,
corner-selected panel regions, annotated output images, and analysis history.
The supplied MATLAB `auto.m` thresholds are retained: 33.6–62.6 °C calibration,
12×12 virtual grid, robust modified-z moderate threshold 2.5 and severe
threshold 3.5. Both hot and cold anomalies are detected.

## Windows installation and run

Open **Command Prompt**:

```bat
cd /d C:\path\to\app
py -3 -m venv .venv
.venv\Scripts\activate
python -m pip install -r requirements.txt
python -m uvicorn app:app --reload
```

Then open `http://127.0.0.1:8000`. PowerShell activation is:
`.venv\Scripts\Activate.ps1` (if execution policy permits).

## Features

- Create named PV panels and retain their history in SQLite.
- Upload thermal images and optionally select four panel corners on the canvas.
- Upload a CSV with `V,I` columns or text logs containing `DATA,<code>,<V>,<I>`.
  At least five numeric points are required; headers and unrelated log lines
  are ignored.
- Enter the image colour-bar `Tmin` and `Tmax`; the app stores only uploaded
  file paths in `uploads/` and keeps measurements/metrics in `pv.db`.
- View J-V `Voc`, `Isc`, `Pmpp`, `Vmp`, `Imp`, fill factor, healthy-vs-faulty
  power loss, and responsive I-V/P-V Plotly curves.
- Inspect annotated 12×12 output images, compare two historical analyses, and
  filter history by panel.

## MATLAB compatibility assumptions

The supplied script's exact colour-bar pixel coordinates are camera-overlay
specific and cannot be inferred safely from an arbitrary upload. The web app
therefore maps the uploaded image luminance into the user-entered `Tmin`/`Tmax`
range, while preserving the MATLAB robust median/MAD thresholds and peak/min
cell rules. Four clicks are perspective-rectified with OpenCV before gridding.
The MATLAB script's optional reticle removal and connected-component blob
diagnostics are not persisted; the required cell-level hot/cold results are.

## Tests

```bat
.venv\Scripts\python -m pytest -q
```
