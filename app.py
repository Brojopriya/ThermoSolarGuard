from __future__ import annotations
import json, sqlite3, uuid
from pathlib import Path
from typing import Optional
from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import HTMLResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from jv import analyze_jv, parse_jv
from thermal import analyze_image

BASE = Path(__file__).parent
DB_PATH = BASE / "pv.db"
UPLOADS = BASE / "uploads"
UPLOADS.mkdir(exist_ok=True)
app = FastAPI(title="PV Fault Analyzer", version="2.0.0")
app.mount("/static", StaticFiles(directory=BASE / "static"), name="static")
templates = Jinja2Templates(directory=BASE / "templates")

def connection():
    con = sqlite3.connect(DB_PATH); con.row_factory = sqlite3.Row; con.execute("PRAGMA foreign_keys=ON"); return con

def init_db():
    with connection() as con:
        con.executescript("""CREATE TABLE IF NOT EXISTS panels (
            id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, rated_power_w REAL,
            healthy_image_path TEXT, healthy_jv_path TEXT, healthy_pmpp REAL, description TEXT DEFAULT '',
            created_at TEXT DEFAULT CURRENT_TIMESTAMP);
        CREATE TABLE IF NOT EXISTS analyses (
            id INTEGER PRIMARY KEY AUTOINCREMENT, panel_id INTEGER, image_path TEXT, jv_path TEXT,
            thermal_filename TEXT NOT NULL, jv_filename TEXT, notes TEXT DEFAULT '', corners_json TEXT DEFAULT '{}',
            tmin REAL, tmax REAL, pmpp REAL, voc REAL, isc REAL, ff REAL, loss_percent REAL,
            irradiance REAL, panel_temp REAL,
            result_json TEXT NOT NULL, overlay_png BLOB, created_at TEXT DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY(panel_id) REFERENCES panels(id) ON DELETE SET NULL);
        CREATE TABLE IF NOT EXISTS thermal_cells (
            id INTEGER PRIMARY KEY AUTOINCREMENT, analysis_id INTEGER NOT NULL, row_num INTEGER NOT NULL,
            col_num INTEGER NOT NULL, temperature REAL NOT NULL, delta REAL NOT NULL, score REAL NOT NULL,
            severity TEXT NOT NULL, fault_type TEXT NOT NULL, FOREIGN KEY(analysis_id) REFERENCES analyses(id) ON DELETE CASCADE);
        CREATE TABLE IF NOT EXISTS jv_measurements (
            id INTEGER PRIMARY KEY AUTOINCREMENT, analysis_id INTEGER NOT NULL, voltage REAL NOT NULL,
            current REAL NOT NULL, FOREIGN KEY(analysis_id) REFERENCES analyses(id) ON DELETE CASCADE);
        CREATE TABLE IF NOT EXISTS jv_metrics (
            analysis_id INTEGER PRIMARY KEY, voc REAL, isc REAL, pmax REAL, vmp REAL, imp REAL,
            fill_factor REAL, warnings_json TEXT, FOREIGN KEY(analysis_id) REFERENCES analyses(id) ON DELETE CASCADE);""")

@app.on_event("startup")
def startup(): init_db()

@app.middleware("http")
async def disable_html_cache(request: Request, call_next):
    response = await call_next(request)
    if request.url.path in {"/", "/history", "/compare", "/about"}:
        response.headers["Cache-Control"] = "no-cache, no-store, must-revalidate"
        response.headers["Pragma"] = "no-cache"
        response.headers["Expires"] = "0"
    return response

@app.get("/", response_class=HTMLResponse)
def home(request: Request, page: str = "analyze"):
    with connection() as con:
        panels = con.execute("SELECT * FROM panels ORDER BY name").fetchall()
        analysis_ids = [row["id"] for row in con.execute("SELECT id FROM analyses ORDER BY id DESC LIMIT 50")]
    analyses = [get_analysis(analysis_id) for analysis_id in analysis_ids]
    return templates.TemplateResponse("index.html", {"request": request, "panels": panels, "analyses": analyses, "page": page})

@app.get("/history", response_class=HTMLResponse)
def history_page(request: Request):
    return home(request, "history")

@app.get("/compare", response_class=HTMLResponse)
def compare_page(request: Request):
    return home(request, "compare")

@app.get("/about", response_class=HTMLResponse)
def about_page(request: Request):
    return home(request, "about")

@app.post("/api/panels")
def create_panel(name: str = Form(...), description: str = Form("")):
    if not name.strip(): raise HTTPException(400, "Panel name is required")
    with connection() as con:
        cur = con.execute("INSERT INTO panels(name,description) VALUES (?,?)", (name.strip(), description))
        return {"id": cur.lastrowid, "name": name.strip(), "description": description}

@app.get("/api/panels")
def list_panels():
    with connection() as con: return [dict(r) for r in con.execute("SELECT * FROM panels ORDER BY name")]

@app.post("/api/analyses")
async def create_analysis(thermal_image: UploadFile = File(...), panel_id: Optional[int] = Form(None),
                           jv_file: Optional[UploadFile] = File(None), healthy_jv_file: Optional[UploadFile] = File(None),
                           healthy_image: Optional[UploadFile] = File(None), corners: str = Form("{}"),
                           tmin: float = Form(33.6), tmax: float = Form(62.6), irradiance: Optional[float] = Form(None),
                           panel_temp: Optional[float] = Form(None), notes: str = Form("")):
    if not thermal_image.filename: raise HTTPException(400, "Thermal image is required")
    try: corner_data = json.loads(corners or "{}")
    except json.JSONDecodeError: raise HTTPException(400, "corners must be JSON")
    def store(upload: UploadFile, data: bytes) -> str:
        suffix = Path(upload.filename or "").suffix.lower()
        if suffix not in {".jpg", ".jpeg", ".png", ".csv", ".txt"}:
            raise HTTPException(400, "Unsupported upload file type")
        path = UPLOADS / f"{uuid.uuid4().hex}{suffix}"
        path.write_bytes(data)
        return str(path.relative_to(BASE))
    thermal_data = await thermal_image.read()
    if not thermal_image.content_type or not thermal_image.content_type.startswith("image/"):
        raise HTTPException(400, "Thermal image must be JPG or PNG")
    try: result = analyze_image(thermal_data, thermal_image.filename, corner_data, tmin, tmax)
    except Exception as exc: raise HTTPException(400, f"Could not decode thermal image: {exc}") from exc
    jv_metrics, jv_points, jv_name = None, [], None
    jv_data = b""
    if jv_file and jv_file.filename:
        try:
            jv_data = await jv_file.read()
            v, i = parse_jv(jv_data, jv_file.filename); jv_metrics = analyze_jv(v, i); jv_points = list(zip(v, i)); jv_name = jv_file.filename
        except ValueError as exc: raise HTTPException(400, str(exc)) from exc
    healthy_metrics = None
    healthy_jv_path = None
    healthy_image_path = None
    if healthy_image and healthy_image.filename:
        healthy_image_path = store(healthy_image, await healthy_image.read())
    if healthy_jv_file and healthy_jv_file.filename:
        try:
            hv, hi = parse_jv(await healthy_jv_file.read(), healthy_jv_file.filename)
            healthy_metrics = analyze_jv(hv, hi)
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
    loss = None
    if healthy_metrics and jv_metrics and healthy_metrics["pmpp"]:
        loss = (healthy_metrics["pmpp"] - jv_metrics["pmpp"]) / healthy_metrics["pmpp"] * 100
    image_path = store(thermal_image, thermal_data)
    jv_path = store(jv_file, jv_data) if jv_file and jv_file.filename else None
    overlay = result.pop("overlay_png")
    result["jv"] = jv_metrics
    result["healthy_jv"] = healthy_metrics
    result["loss_percent"] = loss
    with connection() as con:
        cur = con.execute("""INSERT INTO analyses(panel_id,image_path,jv_path,thermal_filename,jv_filename,notes,corners_json,
            tmin,tmax,pmpp,voc,isc,ff,loss_percent,irradiance,panel_temp,result_json,overlay_png)
            VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (panel_id, image_path, jv_path, result["filename"], jv_name, notes, json.dumps(corner_data), tmin, tmax,
             jv_metrics["pmpp"] if jv_metrics else None, jv_metrics["voc"] if jv_metrics else None,
             jv_metrics["isc"] if jv_metrics else None, jv_metrics["ff"] if jv_metrics else None, loss,
             irradiance, panel_temp, json.dumps(result), overlay))
        aid = cur.lastrowid
        con.executemany("INSERT INTO thermal_cells(analysis_id,row_num,col_num,temperature,delta,score,severity,fault_type) VALUES (?,?,?,?,?,?,?,?)",
                        [(aid,f["row"],f["col"],f["temperature"],f["delta"],f["score"],f["severity"],f["type"]) for f in result["faults"]])
        if jv_metrics:
            con.executemany("INSERT INTO jv_measurements(analysis_id,voltage,current) VALUES (?,?,?)", [(aid,*p) for p in jv_points])
            con.execute("INSERT INTO jv_metrics VALUES (?,?,?,?,?,?,?,?)", (aid,jv_metrics["voc"],jv_metrics["isc"],jv_metrics["pmax"],jv_metrics["vmp"],jv_metrics["imp"],jv_metrics["fill_factor"],json.dumps(jv_metrics["warnings"])))
    result.update(id=aid, jv=jv_metrics, healthy_jv=healthy_metrics, loss_percent=loss)
    return JSONResponse(result)

@app.get("/api/analyses")
def analyses(panel_id: Optional[int] = None):
    query = "SELECT a.id FROM analyses a"
    args = ()
    if panel_id: query += " WHERE a.panel_id=?"; args = (panel_id,)
    query += " ORDER BY a.id DESC"
    with connection() as con:
        ids = [row["id"] for row in con.execute(query, args)]
    return [get_analysis(analysis_id) for analysis_id in ids]

@app.get("/api/analyses/compare")
def compare_analyses(ids: str):
    try:
        analysis_ids = [int(value) for value in ids.split(",") if value.strip()]
    except ValueError:
        raise HTTPException(400, "ids must be comma-separated integers")
    if len(analysis_ids) < 2:
        raise HTTPException(400, "Provide at least two analysis ids")
    return {"analyses": [get_analysis(value) for value in analysis_ids]}

@app.get("/api/analyses/{analysis_id}")
def get_analysis(analysis_id: int):
    with connection() as con:
        row = con.execute("SELECT a.*,p.name panel_name,m.voc,m.isc,m.pmax,m.vmp,m.imp,m.fill_factor,m.warnings_json FROM analyses a LEFT JOIN panels p ON p.id=a.panel_id LEFT JOIN jv_metrics m ON m.analysis_id=a.id WHERE a.id=?", (analysis_id,)).fetchone()
    if not row: raise HTTPException(404, "Analysis not found")
    item = dict(row); item.pop("overlay_png", None); result = json.loads(item.pop("result_json"))
    image_path = BASE / item.get("image_path", "")
    if image_path.is_file():
        try:
            current = analyze_image(image_path.read_bytes(), item.get("thermal_filename", image_path.name),
                                    json.loads(item.get("corners_json") or "{}"),
                                    item.get("tmin") or 33.6, item.get("tmax") or 62.6)
            current.pop("overlay_png", None)
            result.update(current)
        except (OSError, ValueError, TypeError, json.JSONDecodeError):
            pass
    item.update(result)
    with connection() as con:
        points = con.execute("SELECT voltage,current FROM jv_measurements WHERE analysis_id=? ORDER BY voltage", (analysis_id,)).fetchall()
    if points:
        item["curve"] = {"voltage": [p["voltage"] for p in points], "current": [p["current"] for p in points],
                         "power": [p["voltage"] * p["current"] for p in points]}
    if item.get("warnings_json") is not None:
        jv = {k:item.pop(k) for k in ("voc","isc","pmax","vmp","imp","fill_factor")}
        jv["pmpp"] = jv["pmax"]
        jv["ff"] = jv["fill_factor"]
        jv["warnings"] = json.loads(item.pop("warnings_json"))
        item["jv"] = jv
    return item

@app.get("/api/analyses/{analysis_id}/image")
def analysis_image(analysis_id: int):
    with connection() as con:
        row = con.execute("SELECT overlay_png,image_path,thermal_filename,corners_json,tmin,tmax FROM analyses WHERE id=?", (analysis_id,)).fetchone()
    if not row: raise HTTPException(404, "Analysis not found")
    image_path = BASE / (row["image_path"] or "")
    if image_path.is_file():
        try:
            current = analyze_image(image_path.read_bytes(), row["thermal_filename"], json.loads(row["corners_json"] or "{}"),
                                    row["tmin"] or 33.6, row["tmax"] or 62.6)
            return Response(current["overlay_png"], media_type="image/png")
        except (OSError, ValueError, TypeError, json.JSONDecodeError):
            pass
    return Response(row["overlay_png"], media_type="image/png")

# Backwards-compatible alias.
@app.post("/api/analyze")
async def legacy(file: UploadFile = File(...), notes: str = Form("")):
    return await create_analysis(file, None, None, None, None, "{}", 33.6, 62.6, None, None, notes)
