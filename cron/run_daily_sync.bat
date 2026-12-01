@echo off
REM Sincronizacion diaria AFP Monitor Chile
cd /d "%~dp0\.."
python -c "from src.database import init_db; from src.scraper import extraer_todos_los_fondos_dia; from src.repository import upsert_cuotas; init_db(); reg = extraer_todos_los_fondos_dia(); print(f'Sync completado: {len(reg)} registros.') if reg else print('Sin registros.'); upsert_cuotas(reg) if reg else None"
