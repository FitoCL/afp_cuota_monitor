from pathlib import Path
from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse
from src.database import init_db
from src.api.routes import router as api_router
from src.scheduler import scheduler

BASE_DIR = Path(__file__).resolve().parent.parent.parent

app = FastAPI(
    title="AFP Fondos Monitor Chile",
    description="Monitor en vivo de valores cuota, rentabilidad y patrimonio de las AFP en Chile",
    version="1.0.0"
)

# Inicializar Base de Datos y Scheduler al arrancar
@app.on_event("startup")
def startup_event():
    init_db()
    scheduler.start()

@app.on_event("shutdown")
def shutdown_event():
    scheduler.stop()

# Incluir Rutas API
app.include_router(api_router)

# Montar archivos estáticos
static_dir = BASE_DIR / "static"
if static_dir.exists():
    app.mount("/static", StaticFiles(directory=str(static_dir)), name="static")

# Ruta raíz para servir el dashboard
@app.get("/")
def read_root():
    index_file = BASE_DIR / "templates" / "index.html"
    return FileResponse(str(index_file))
