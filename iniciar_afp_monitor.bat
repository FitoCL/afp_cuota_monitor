@echo off
chcp 65001 >nul
setlocal EnableDelayedExpansion
cd /d "%~dp0"

echo ============================================================
echo   AFP Monitor Chile - Despliegue Automatico (Windows)
echo ============================================================
echo.

REM 0. Verificar si Python 3 esta instalado; si no, instalarlo con winget
set "PY_CMD="
where python >nul 2>&1 && (
    python --version >nul 2>&1 && set "PY_CMD=python"
)
if not defined PY_CMD (
    where py >nul 2>&1 && (
        py -3 --version >nul 2>&1 && set "PY_CMD=py -3"
    )
)
if not defined PY_CMD (
    for /d %%D in ("%LOCALAPPDATA%\Programs\Python\Python3*") do (
        if exist "%%D\python.exe" set "PY_CMD=%%D\python.exe"
    )
)

if not defined PY_CMD (
    echo [0/4] Python 3 no detectado. Intentando instalar Python 3.12 via winget...
    where winget >nul 2>&1
    if errorlevel 1 (
        echo [ERROR] No se encontro Python 3 ni winget en este equipo.
        echo         Descarga Python 3.12 desde https://www.python.org/downloads/
        echo         ^(Marca la casilla "Add Python to PATH" durante la instalacion^).
        pause
        exit /b 1
    )
    winget install -e --id Python.Python.3.12 --accept-package-agreements --accept-source-agreements
    if errorlevel 1 (
        echo [ERROR] No se pudo instalar Python automaticamente con winget.
        echo         Instalalo manualmente desde https://www.python.org/downloads/
        pause
        exit /b 1
    )
    for /d %%D in ("%LOCALAPPDATA%\Programs\Python\Python3*") do (
        if exist "%%D\python.exe" (
            set "PY_CMD=%%D\python.exe"
            set "PATH=%%D;%%D\Scripts;!PATH!"
        )
    )
    if not defined PY_CMD (
        echo [AVISO] Python instalado. Cierra esta ventana y vuelve a ejecutar iniciar_afp_monitor.bat.
        pause
        exit /b 0
    )
)

echo [OK] Python detectado: %PY_CMD%

REM 1. Crear entorno virtual (.venv) e instalar dependencias si no existe
if not exist ".venv\Scripts\python.exe" (
    echo [1/4] Creando entorno virtual .venv...
    %PY_CMD% -m venv .venv
    if errorlevel 1 (
        echo [ERROR] No se pudo crear .venv.
        pause
        exit /b 1
    )
    echo [2/4] Instalando dependencias desde requirements.txt...
    ".venv\Scripts\python.exe" -m pip install --upgrade pip >nul 2>&1
    ".venv\Scripts\python.exe" -m pip install -r requirements.txt
    if errorlevel 1 (
        echo [ERROR] Fallo la instalacion de dependencias.
        pause
        exit /b 1
    )
) else (
    echo [1/4] Entorno virtual .venv detectado.
    echo [2/4] Verificando dependencias...
    ".venv\Scripts\python.exe" -m pip install -q -r requirements.txt
)

REM 2. Inicializar BD y verificar si requiere carga historica 2020-anio actual
echo [3/4] Verificando base de datos local...
".venv\Scripts\python.exe" -c "import sqlite3; from src.database import init_db, DEFAULT_DB_PATH; init_db(); conn = sqlite3.connect(DEFAULT_DB_PATH); count = conn.execute('SELECT COUNT(*) FROM valores_cuota').fetchone()[0]; conn.close(); exit(0 if count > 0 else 2)"
if errorlevel 2 (
    echo       Base de datos vacia. Descargando historico 2020-actualidad ^(Fondos A-E^)...
    ".venv\Scripts\python.exe" -c "from datetime import datetime; from src.database import init_db; from src.scraper import extraer_historico_csv, extraer_todos_los_fondos_dia; from src.repository import upsert_cuotas, sincronizar_historial_inversion; init_db(); y = datetime.now().year; [upsert_cuotas(extraer_historico_csv(f, 2020, y)) for f in ['A','B','C','D','E']]; reg = extraer_todos_los_fondos_dia(); upsert_cuotas(reg) if reg else None; sincronizar_historial_inversion(); print(f'      Historico 2020-{y} cargado correctamente.')"
) else if errorlevel 1 (
    echo [ERROR] No se pudo inicializar o consultar la base de datos.
    pause
    exit /b 1
) else (
    echo       Base de datos con datos historicos. Sincronizando anio actual desde SP...
    ".venv\Scripts\python.exe" -c "from datetime import datetime; from src.scraper import extraer_historico_csv, extraer_todos_los_fondos_dia; from src.repository import upsert_cuotas, sincronizar_historial_inversion; y = datetime.now().year; [upsert_cuotas(extraer_historico_csv(f, y, y)) for f in ['A','B','C','D','E']]; reg = extraer_todos_los_fondos_dia(); upsert_cuotas(reg) if reg else None; sincronizar_historial_inversion(); print(f'      Anio {y} y ultimo dia sincronizados ({len(reg) if reg else 0} registros hoy).')"
)

REM 3. Esperar a que el servidor responda antes de abrir el navegador y levantar Uvicorn
echo [4/4] Iniciando servidor en http://127.0.0.1:8000 ...
echo       (Deja esta ventana abierta mientras uses la aplicacion)
echo.
start "" /B powershell -NoProfile -Command "for($i=0;$i -lt 30;$i++){try{if((Invoke-WebRequest -UseBasicParsing 'http://127.0.0.1:8000/api/status' -TimeoutSec 1).StatusCode -eq 200){Start-Process 'http://127.0.0.1:8000';break}}catch{};Start-Sleep -Milliseconds 500}"
".venv\Scripts\python.exe" -m uvicorn src.api.main:app --host 127.0.0.1 --port 8000

pause
