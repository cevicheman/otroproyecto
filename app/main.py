
from fastapi import FastAPI, Body
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles
from jinja2 import Environment, FileSystemLoader, select_autoescape
import os, logging
from .core_system import SistemaRutasEmergenciaGuayaquil

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger("app")

app = FastAPI(title="Emergency Routes Guayaquil (FW)")

# Jinja2 for index
templates = Environment(
    loader=FileSystemLoader(os.path.join(os.path.dirname(__file__), "..", "frontend")),
    autoescape=select_autoescape(["html", "xml"]),
)

# Serve assets
app.mount("/assets", StaticFiles(directory=os.path.join(os.path.dirname(__file__), "..", "frontend", "assets")), name="assets")

SYSTEM = None
def get_system():
    global SYSTEM
    if SYSTEM is None:
        SYSTEM = SistemaRutasEmergenciaGuayaquil()
    return SYSTEM

@app.get("/api/health")
def health():
    return {"status": "ok"}

@app.get("/", response_class=HTMLResponse)
def root():
    tpl = templates.get_template("index.html")
    return HTMLResponse(tpl.render())

@app.get("/api/ubicaciones")
def ubicaciones():
    sys = get_system()
    return {"ubicaciones": sorted(list(sys.ubicaciones_referencia.keys()))}

@app.get("/api/tipos_servicio")
def tipos_servicio():
    sys = get_system()
    return {"tipos": sorted(list(sys.servicios_emergencia.keys()))}

@app.post("/api/init")
def api_init(payload: dict = Body(...)):
    solo = bool(payload.get("solo_ceibos", True))
    sys = get_system()
    logger.info("INIT begin solo_ceibos=%s", solo)
    ok = sys.cargar_red_vial(solo_ceibos=solo)
    if not ok:
        return {"error": "no se pudo cargar red"}
    ok2 = sys.preparar_floyd_warshall()
    if not ok2:
        return {"error": "no se pudo preparar FW (grafo muy grande para FW)"}
    num_nodos = len(sys.red_vial["nodos"])
    num_aristas = len(sys.red_vial["aristas"])
    logger.info("INIT done nodos=%d aristas=%d", num_nodos, num_aristas)
    return {"message": "Red cargada y Floyd–Warshall preparado",
            "num_nodos": num_nodos, "num_aristas": num_aristas}

@app.post("/api/buscar")
def buscar(payload: dict = Body(...)):
    lat = float(payload.get("lat"))
    lon = float(payload.get("lon"))
    tipo = payload.get("tipo", "Hospital")
    k = int(payload.get("k", 3))
    sys = get_system()
    if not sys.fw_preparado:
        return {"error": "FW no preparado"}
    resultados = sys.encontrar_servicios_cercanos((lat, lon), tipo, max_resultados=k)
    data = []
    for r in resultados:
        s = r["servicio"]
        data.append({
            "servicio": {
                "nombre": s.nombre,
                "tipo": s.tipo,
                "lat": s.coordenadas[0],
                "lon": s.coordenadas[1],
                "telefono": s.telefono,
            },
            "distancia_km": r["distancia_km"],
            "tiempo_min": r["tiempo_min"],
            "ruta": r["ruta_coordenadas"],
        })
    return {"resultados": data}
