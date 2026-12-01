# Resumen del Proyecto y Conversación: AFP Fondos Monitor Chile

## 1. Contexto y Objetivos
- **Problema:** Monitorear en vivo valores cuota, rentabilidad diaria/mensual/anual y patrimonio de multifondos de AFP en Chile (Capital, Cuprum, Habitat, Modelo, Planvital, Provida, Uno) desde la Superintendencia de Pensiones (spensiones.cl).
- **Decisión de Arquitectura (Opción B):** 
  - Extracción HTML ligera diaria vía `vcfAFP.php?tf={FONDO}` (maneja valores provisorios vs confirmados).
  - Backfill histórico masivo vía endpoint CSV `vcfAFPxls.php?aaaaini={Y}&aaaafin={Y}&tf={FONDO}&fecconf={YYYYMMDD}`.
  - Almacenamiento en SQLite en modo WAL para lecturas concurrentes sin bloqueo.
  - Backend en FastAPI sirviendo API REST + dashboard interactivo con Chart.js.

---

## 2. Estructura del Proyecto
```text
afp_monitor/
├── cron/
│   └── run_daily_sync.sh     # Script para cron diario
├── data/
│   └── afp_monitor.db        # SQLite con datos 2026 y tabla valores_cuota
├── src/
│   ├── api/
│   │   ├── main.py           # FastAPI app & static mount
│   │   └── routes.py         # Endpoints /api/resumen, /api/historico, etc.
│   ├── database.py           # Conexión SQLite WAL y creación de índices
│   ├── models.py             # Modelos Pydantic
│   ├── repository.py         # Operaciones UPSERT y cálculos financieros
│   └── scraper.py            # Scraper con BeautifulSoup y parser CSV
├── static/
│   ├── css/style.css         # Dark theme UI responsivo
│   └── js/app.js             # Lógica cliente y Chart.js
├── templates/
│   └── index.html            # Dashboard principal
├── requirements.txt          # Dependencias (fastapi, uvicorn, requests, bs4, etc.)
└── README.md                 # Documentación completa
```

---

## 3. Puesta en marcha en tu máquina local

1. **Descomprimir el archivo descargado desde Drive:**
   ```bash
   tar -xzf afp_monitor_completo.tar.gz
   cd afp_monitor
   ```

2. **Crear entorno virtual e instalar dependencias:**
   ```bash
   python3 -m venv .venv
   source .venv/bin/activate
   pip install -r requirements.txt
   ```

3. **Iniciar el servidor:**
   ```bash
   uvicorn src.api.main:app --host 0.0.0.0 --port 8000 --reload
   ```
   Abrir en el navegador: `http://localhost:8000` (Dashboard) y `http://localhost:8000/docs` (Swagger API).

4. **Sincronización diaria:**
   ```bash
   ./cron/run_daily_sync.sh
   ```
