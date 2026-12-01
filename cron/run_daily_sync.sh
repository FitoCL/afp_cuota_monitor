#!/usr/bin/env bash
set -e

# Directorio del proyecto
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(dirname "$SCRIPT_DIR")"

cd "$PROJECT_ROOT"

echo "=== [$(date -u +%Y-%m-%dT%H:%M:%SZ)] Iniciando sincronización diaria AFP Monitor ==="

# Ejecutar script de ingesta en el entorno virtual
"$PROJECT_ROOT/.venv/bin/python3" -c "
from src.database import init_db
from src.scraper import extraer_todos_los_fondos_dia
from src.repository import upsert_cuotas

init_db()
print('Consultando últimos valores cuota a la Superintendencia de Pensiones...')
registros = extraer_todos_los_fondos_dia()
total = len(registros)
if total > 0:
    actualizados = upsert_cuotas(registros)
    print(f'Sincronización exitosa: {total} registros procesados ({actualizados} upserts).')
else:
    print('Advertencia: No se obtuvieron registros.')
"

echo "=== Sincronización completada ==="
