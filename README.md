# AFP Monitor Chile 🇨🇱

Web app ligera y automatizada para monitorear en tiempo real los valores cuota, rentabilidad diaria/mensual/YTD y cuota de mercado del sistema de pensiones en Chile (AFPs: **Capital, Cuprum, Habitat, Modelo, Planvital, Provida, Uno**).

Datos extraídos directamente de la [Superintendencia de Pensiones](https://www.spensiones.cl/apps/valoresCuotaFondo/vcfAFP.php).

![AFP Monitor Chile — Vista Principal](static/img/dashboard-preview.png)

---

## 🏗️ Arquitectura y Tecnologías

- **Backend:** FastAPI (Python 3.12)
- **Base de Datos:** SQLite con modo `WAL` (Write-Ahead Logging) para lecturas concurrentes sin bloqueo.
- **Frontend:** HTML5 semántico + CSS moderno en modo oscuro + Vanilla JavaScript.
- **Gráficos:** Chart.js (evolución temporal de valor cuota + distribución de patrimonio).
- **Ingesta:**
  - Consulta diaria y liviana a `vcfAFP.php` con BeautifulSoup.
  - Backfill masivo ultrarrápido vía CSV estructurado `vcfAFPxls.php`.
  - Mecanismo **UPSERT** con control de bandera `es_provisorio`.

---

## 📁 Estructura del Proyecto

```text
afp_monitor/
├── cron/
│   └── run_daily_sync.sh     # Script para Cloud Scheduler / Cron diario
├── data/
│   └── afp_monitor.db        # Base SQLite con índices optimizados
├── src/
│   ├── api/
│   │   ├── main.py           # Aplicación FastAPI y servidor de estáticos
│   │   └── routes.py         # Endpoints REST (/api/resumen, /api/historico, etc.)
│   ├── database.py           # Conexión SQLite y DDL
│   ├── models.py             # Modelos de datos Pydantic
│   ├── repository.py         # Operaciones UPSERT y analítica financiera
│   └── scraper.py            # Extractor diario y parser de CSV histórico
├── static/
│   ├── css/style.css         # Estilos UI (Dark mode responsive)
│   └── js/app.js             # Lógica cliente y Chart.js
├── templates/
│   └── index.html            # Dashboard principal
└── requirements.txt
```

---

## 🚀 Puesta en Marcha Local

### ⚡ Inicio Rápido en Windows (1 clic)
Haz doble clic en [iniciar_afp_monitor.bat](iniciar_afp_monitor.bat) (o ejecútalo desde CMD/PowerShell):
- Crea `.venv` e instala `requirements.txt` automáticamente si es la primera vez (sin depender de `ExecutionPolicy` de PowerShell).
- Si la base de datos está vacía, descarga automáticamente el histórico **2020–2026**; si ya tiene datos, sincroniza el último día publicado.
- Levanta `uvicorn` en `http://127.0.0.1:8000` y abre el navegador.

---

### 1. Crear entorno e instalar dependencias (Manual)

**¿Para qué sirve el entorno virtual (`.venv`)?**
- **Evita conflictos:** Aísla las librerías de este proyecto para que no choquen con las de otros proyectos Python en el mismo equipo.
- **Mantiene el orden:** Todo lo que instalas con `pip install -r requirements.txt` queda guardado solo dentro de `.venv` sin ensuciar el Python global.
- **Fácil de limpiar o replicar:** Si borras la carpeta `.venv` no queda rastro en el sistema, y en otro PC creas un `.venv` nuevo y queda exactamente igual.

**Windows (PowerShell):**
```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

> **Nota sobre PowerShell en Windows:** Si al activar el entorno aparece el error *"la ejecución de scripts está deshabilitada en este sistema"* (`PSSecurityException`), es solo la política de seguridad por defecto de PowerShell. Puedes resolverlo con cualquiera de estas 3 opciones:
>
> - **Opción 1 — Solo para esta ventana (recomendada y rápida):**
>   ```powershell
>   Set-ExecutionPolicy -ExecutionPolicy Bypass -Scope Process
>   .\.venv\Scripts\Activate.ps1
>   ```
> - **Opción 2 — Permitir scripts locales de forma permanente para tu usuario:**
>   ```powershell
>   Set-ExecutionPolicy -ExecutionPolicy RemoteSigned -Scope CurrentUser
>   .\.venv\Scripts\Activate.ps1
>   ```
> - **Opción 3 — Sin activar el entorno (llamando directo al `.venv`):**
>   ```powershell
>   .\.venv\Scripts\python.exe -m pip install -r requirements.txt
>   .\.venv\Scripts\uvicorn.exe src.api.main:app --host 127.0.0.1 --port 8000
>   ```

**Linux / macOS:**
```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

### 2. Inicializar y sincronizar datos
La base de datos local (`data/afp_monitor.db`) no se incluye en el repositorio, por lo que al clonar por primera vez en un equipo nuevo parte vacía.

- **Carga inicial completa (Histórico 2020–2026 de todos los multifondos `A`–`E`):**
  ```powershell
  .\.venv\Scripts\python.exe -c "from src.database import init_db; from src.scraper import extraer_historico_csv, extraer_todos_los_fondos_dia; from src.repository import upsert_cuotas; init_db(); [upsert_cuotas(extraer_historico_csv(f, 2020, 2026)) for f in ['A','B','C','D','E']]; upsert_cuotas(extraer_todos_los_fondos_dia()); print('Historico 2020-2026 cargado!')"
  ```
- **Sincronización diaria rápida (solo último día publicado):**
  - **Windows:** `.\cron\run_daily_sync.bat`
  - **Linux / macOS:** `./cron/run_daily_sync.sh`

### 3. Iniciar el servidor de desarrollo
```bash
uvicorn src.api.main:app --host 127.0.0.1 --port 8000 --reload
```
Abre tu navegador en `http://127.0.0.1:8000` o consulta la documentación interactiva OpenAPI en `http://127.0.0.1:8000/docs`.

> Para ver el detalle de funcionalidades de la versión actual, consulta [RELEASE_NOTES.md](RELEASE_NOTES.md).

---

## ⏰ Automatización y Sincronización Automática

La aplicación cuenta con sincronización automática configurada para la ventana en que la Superintendencia de Pensiones publica y actualiza las cuotas (**Lunes a Viernes entre 15:30 y 18:30 hrs de Chile Continental**, zona horaria `America/Santiago`).

### 1. Programador Integrado en FastAPI (Automático)
El servidor incluye un planificador asíncrono (`src/scheduler.py`) que se activa automáticamente al arrancar FastAPI. Durante la ventana de 15:30 a 18:30 hrs consulta y actualiza periódicamente los valores provisorios y definitivos sin requerir herramientas externas.

Puedes verificar el estado del scheduler en cualquier momento en el endpoint:
`GET /api/status`

### 2. Sincronización a nivel de Sistema Operativo (Opcional)

- **Windows (Programador de Tareas):**
  Puedes programar la ejecución del script batch:
  [cron/run_daily_sync.bat](file:///c:/Users/HP/.gemini/antigravity/scratch/afp_cuota_monitor/cron/run_daily_sync.bat)

- **Linux / Servidores Cloud (Crontab):**
  ```cron
  # Ejecutar de lunes a viernes en la ventana de publicación
  30 15,16,17,18 * * 1-5 /ruta/afp_monitor/cron/run_daily_sync.sh >> /var/log/afp_cron.log 2>&1
  ```
