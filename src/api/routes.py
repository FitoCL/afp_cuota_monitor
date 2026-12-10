import io
from fastapi import APIRouter, Query, HTTPException, BackgroundTasks
from fastapi.responses import StreamingResponse
from typing import Optional, Dict, Any, List
from datetime import datetime
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
from openpyxl.utils import get_column_letter

from src.repository import (
    get_resumen_actual,
    get_serie_historica,
    get_comparativa_multifondos,
    get_ultima_fecha_disponible,
    get_fechas_disponibles,
    upsert_cuotas,
    get_mi_inversion,
    save_mi_inversion,
    get_seguimiento_inversion,
    get_historial_diario,
    sincronizar_historial_inversion,
    get_registro_predicciones
)
from src.models import MiInversionConfig
from src.scraper import (
    extraer_dia_fondo,
    extraer_todos_los_fondos_dia,
    extraer_historico_csv,
    FONDOS
)
from src.scheduler import scheduler, CHILE_TZ
from src.predictor import (
    get_factores_mercado_en_vivo,
    estimar_nowcast_fondo,
    CARTERAS_MULTIFONDOS
)

router = APIRouter(prefix="/api", tags=["AFP Monitor API"])

@router.get("/status")
def status_info() -> Dict[str, Any]:
    ultima_fecha = get_ultima_fecha_disponible()
    ahora_cl = datetime.now(CHILE_TZ)
    return {
        "status": "online",
        "ultima_fecha_disponible": ultima_fecha,
        "fondos_disponibles": FONDOS,
        "hora_chile": ahora_cl.strftime("%Y-%m-%d %H:%M:%S %Z"),
        "scheduler": {
            "activo": scheduler._running,
            "en_ventana_sync": scheduler.esta_en_ventana(ahora_cl),
            "ventana_configurada": "Lunes a Viernes entre 15:30 y 18:30 (Chile)",
            "ultimo_sync": scheduler.last_sync.strftime("%Y-%m-%d %H:%M:%S") if scheduler.last_sync else None,
            "ultimo_estado": scheduler.last_status,
            "mercado_en_vivo": {
                "intervalo_segundos": 60,
                "ultimo_sync": scheduler.last_market_sync.strftime("%H:%M:%S") if scheduler.last_market_sync else None,
                "estado": scheduler.last_market_status
            }
        },
        "timestamp": datetime.now().isoformat()
    }

@router.get("/fechas")
def fechas_filtros() -> Dict[str, Any]:
    return get_fechas_disponibles()

@router.get("/resumen/{fondo}")
def resumen_fondo(
    fondo: str,
    fecha: Optional[str] = Query(default=None, description="Fecha YYYY-MM-DD específica")
) -> Dict[str, Any]:
    fondo_upper = fondo.upper()
    if fondo_upper not in FONDOS:
        raise HTTPException(status_code=400, detail=f"Fondo inválido: {fondo}. Debe ser A, B, C, D o E")
    return get_resumen_actual(fondo_upper, fecha=fecha)

@router.get("/historico/{fondo}")
def historico_fondo(
    fondo: str,
    dias: int = Query(default=60, ge=7, le=365, description="Número de días a consultar"),
    anio: Optional[int] = Query(default=None, description="Año específico"),
    mes: Optional[int] = Query(default=None, description="Mes específico (1-12)"),
    fecha_fin: Optional[str] = Query(default=None, description="Fecha límite superior YYYY-MM-DD")
) -> Dict[str, Any]:
    fondo_upper = fondo.upper()
    if fondo_upper not in FONDOS:
        raise HTTPException(status_code=400, detail=f"Fondo inválido: {fondo}. Debe ser A, B, C, D o E")
    return get_serie_historica(fondo_upper, dias=dias, anio=anio, mes=mes, fecha_fin=fecha_fin)

@router.get("/afp/{afp}")
def comparativa_afp(afp: str) -> Dict[str, Any]:
    afp_upper = afp.upper()
    data = get_comparativa_multifondos(afp_upper)
    if not data["fondos"]:
        raise HTTPException(status_code=404, detail=f"No se encontraron datos para AFP {afp}")
    return data

def task_sync_diario():
    registros = extraer_todos_los_fondos_dia()
    if registros:
        upsert_cuotas(registros)
        sincronizar_historial_inversion()

@router.post("/sync/hoy")
def sincronizar_hoy(background_tasks: BackgroundTasks) -> Dict[str, str]:
    """Dispara en background la actualización de todos los fondos del día."""
    background_tasks.add_task(task_sync_diario)
    return {"message": "Sincronización del día lanzada en segundo plano"}

@router.post("/sync/backfill/{anio}")
def backfill_anio(anio: int, background_tasks: BackgroundTasks) -> Dict[str, str]:
    """Carga masiva por CSV de todos los fondos para un año."""
    def task_backfill():
        for f in FONDOS:
            try:
                data = extraer_historico_csv(f, anio, anio)
                upsert_cuotas(data)
            except Exception as e:
                print(f"Error backfill fondo {f}: {e}")

    background_tasks.add_task(task_backfill)
    return {"message": f"Backfill para el año {anio} en proceso"}


@router.get("/mercado/factores")
def obtener_factores_mercado(refresh: bool = Query(default=False)) -> Dict[str, Any]:
    """Obtiene los valores e indicadores externos de mercado en vivo (ACWI, S&P500, ECH, USD/CLP, TLT)."""
    from src.predictor import estado_mercado_eeuu
    data = get_factores_mercado_en_vivo(force_refresh=refresh)
    if isinstance(data, dict):
        data["mercado_horario"] = estado_mercado_eeuu()
    return data


@router.get("/simulador/nowcast/{fondo}")
def simulador_nowcast(
    fondo: str,
    shock_rv_ext: Optional[float] = Query(default=None, description="Shock % en Renta Variable Extranjera"),
    shock_rv_nac: Optional[float] = Query(default=None, description="Shock % en Renta Variable Nacional"),
    shock_usdclp: Optional[float] = Query(default=None, description="Shock % en Dólar USD/CLP"),
    shock_tasa_pb: Optional[float] = Query(default=None, description="Shock en puntos base (pb) de tasa de interés")
) -> Dict[str, Any]:
    """Calcula el Nowcast / Simulación de pérdida o ganancia esperada para un multifondo."""
    fondo_upper = fondo.upper()
    if fondo_upper not in FONDOS:
        raise HTTPException(status_code=400, detail=f"Fondo inválido: {fondo}. Debe ser A, B, C, D o E")
    factores = get_factores_mercado_en_vivo()
    return estimar_nowcast_fondo(
        fondo=fondo_upper,
        factores=factores,
        shock_rv_ext=shock_rv_ext,
        shock_rv_nac=shock_rv_nac,
        shock_usdclp=shock_usdclp,
        shock_tasa_pb=shock_tasa_pb
    )


@router.get("/simulador/todos")
def simulador_todos_los_fondos(
    shock_rv_ext: Optional[float] = Query(default=None),
    shock_rv_nac: Optional[float] = Query(default=None),
    shock_usdclp: Optional[float] = Query(default=None),
    shock_tasa_pb: Optional[float] = Query(default=None)
) -> Dict[str, Any]:
    """Devuelve el semáforo de alerta temprana y estimación de retorno para los 5 multifondos (A-E)."""
    factores = get_factores_mercado_en_vivo()
    resultados = {}
    for f in FONDOS:
        resultados[f] = estimar_nowcast_fondo(
            fondo=f,
            factores=factores,
            shock_rv_ext=shock_rv_ext,
            shock_rv_nac=shock_rv_nac,
            shock_usdclp=shock_usdclp,
            shock_tasa_pb=shock_tasa_pb
        )
    return {
        "factores_mercado": factores,
        "multifondos": resultados
    }


@router.get("/simulador/registro")
def obtener_registro_predicciones(
    fondo: Optional[str] = Query(default=None, description="Filtrar por fondo (A-E)"),
    limite: int = Query(default=30, ge=1, le=365)
) -> Dict[str, Any]:
    """Devuelve el registro histórico de predicciones Nowcast guardadas en SQLite."""
    if fondo and fondo.upper() not in FONDOS:
        raise HTTPException(status_code=400, detail=f"Fondo inválido: {fondo}. Debe ser A, B, C, D o E")
    registros = get_registro_predicciones(fondo=fondo, limite=limite)
    return {"fondo": fondo.upper() if fondo else "TODOS", "total": len(registros), "registros": registros}


def _calcular_inversion_con_nowcast(tipo: str = "obligatorio") -> Dict[str, Any]:
    config = get_mi_inversion(tipo=tipo)
    nowcast_pct = None
    desglose_nowcast = None
    if config and config.get("fondo") in FONDOS:
        try:
            factores = get_factores_mercado_en_vivo()
            nc = estimar_nowcast_fondo(config["fondo"], factores)
            nowcast_pct = nc.get("nowcast", {}).get("retorno_estimado_pct")
            desglose_nowcast = nc.get("desglose_contribucion_pct")
        except Exception:
            nowcast_pct = None
    return get_seguimiento_inversion(nowcast_pct=nowcast_pct, tipo=tipo, desglose_nowcast=desglose_nowcast)


@router.get("/inversion")
def obtener_mi_inversion(
    tipo: str = Query(default="obligatorio", description="obligatorio o apv")
) -> Dict[str, Any]:
    """Obtiene la configuración permanente de inversión y el seguimiento diario en pesos."""
    return _calcular_inversion_con_nowcast(tipo=tipo)


@router.put("/inversion")
def guardar_mi_inversion(payload: MiInversionConfig) -> Dict[str, Any]:
    """Guarda permanentemente en SQLite la inversión en pesos y cuotas fijas del usuario."""
    fondo_upper = payload.fondo.upper()
    if fondo_upper not in FONDOS:
        raise HTTPException(status_code=400, detail=f"Fondo inválido: {payload.fondo}. Debe ser A, B, C, D o E")
    save_mi_inversion(
        afp=payload.afp.upper(),
        fondo=fondo_upper,
        monto_clp=payload.monto_clp,
        cuotas_fijas=payload.cuotas_fijas,
        tipo=payload.tipo
    )
    return _calcular_inversion_con_nowcast(tipo=payload.tipo)


@router.get("/historial")
def historial_diario(
    periodo: str = Query(default="1m", description="Segmentador: diario, 7d, 15d, 1m, 1y"),
    fecha: Optional[str] = Query(default=None, description="Fecha específica YYYY-MM-DD para modo diario"),
    afp: Optional[str] = Query(default=None, description="AFP opcional"),
    fondo: Optional[str] = Query(default=None, description="Fondo opcional (A-E)"),
    anio: Optional[int] = Query(default=None, description="Año específico"),
    mes: Optional[int] = Query(default=None, description="Mes específico (1-12)"),
    dia: Optional[int] = Query(default=None, description="Día específico (1-31)"),
    tipo: str = Query(default="obligatorio", description="obligatorio o apv")
) -> Dict[str, Any]:
    """Devuelve el registro histórico diario permanente con segmentadores."""
    if fondo and fondo.upper() not in FONDOS:
        raise HTTPException(status_code=400, detail=f"Fondo inválido: {fondo}. Debe ser A, B, C, D o E")
    return get_historial_diario(periodo=periodo, fecha=fecha, afp=afp, fondo=fondo, anio=anio, mes=mes, dia=dia, tipo=tipo)


@router.get("/historial/export")
def exportar_historial_xlsx(
    periodo: str = Query(default="1m", description="Segmentador: diario, 7d, 15d, 1m, 1y"),
    fecha: Optional[str] = Query(default=None, description="Fecha específica YYYY-MM-DD"),
    afp: Optional[str] = Query(default=None, description="AFP opcional"),
    fondo: Optional[str] = Query(default=None, description="Fondo opcional (A-E)"),
    anio: Optional[int] = Query(default=None, description="Año específico"),
    mes: Optional[int] = Query(default=None, description="Mes específico (1-12)"),
    dia: Optional[int] = Query(default=None, description="Día específico (1-31)"),
    tipo: str = Query(default="obligatorio", description="obligatorio o apv")
):
    """Exporta el registro histórico diario en formato Excel (.xlsx)."""
    if fondo and fondo.upper() not in FONDOS:
        raise HTTPException(status_code=400, detail=f"Fondo inválido: {fondo}. Debe ser A, B, C, D o E")

    data = get_historial_diario(periodo=periodo, fecha=fecha, afp=afp, fondo=fondo, anio=anio, mes=mes, dia=dia, tipo=tipo)
    registros = data["registros"]

    wb = Workbook()
    ws = wb.active
    ws.title = "Historial Diario"

    # Título y metadata
    tipo_labels = {"obligatorio": "Fondo Obligatorio", "apv": "APV", "cuenta2": "Cuenta 2"}
    tipo_label = tipo_labels.get(data.get("tipo"), "Fondo Obligatorio")
    ws.merge_cells("A1:J1")
    titulo_cell = ws["A1"]
    titulo_cell.value = f"AFP Monitor Chile - Historial Diario [{tipo_label}] ({data['afp']} · Fondo {data['fondo']} · Periodo: {data['periodo'].upper()})"
    titulo_cell.font = Font(name="Calibri", size=13, bold=True, color="FFFFFF")
    titulo_cell.fill = PatternFill(start_color="0F172A", end_color="0F172A", fill_type="solid")
    titulo_cell.alignment = Alignment(horizontal="left", vertical="center")
    ws.row_dimensions[1].height = 26

    def _fmt_fecha_cl(iso_str: Optional[str]) -> str:
        if not iso_str or "-" not in iso_str:
            return iso_str or "-"
        parts = iso_str.split("-")
        return f"{parts[2]}-{parts[1]}-{parts[0]}" if len(parts) == 3 else iso_str

    ws.merge_cells("A2:J2")
    sub_cell = ws["A2"]
    resumen = data["resumen_periodo"]
    sub_cell.value = (
        f"Generado: {datetime.now(CHILE_TZ).strftime('%d-%m-%Y %H:%M %Z')} | "
        f"Registros: {resumen['total_registros']} | "
        f"Rango: {_fmt_fecha_cl(resumen['fecha_inicio'])} a {_fmt_fecha_cl(resumen['fecha_fin'])}"
    )
    sub_cell.font = Font(name="Calibri", size=10, italic=True, color="334155")
    ws.row_dimensions[2].height = 18

    headers = [
        "Fecha",
        "AFP",
        "Fondo",
        "Valor Cuota (CLP)",
        "Var. Día (%)",
        "Cuotas Fijas",
        "Saldo (CLP)",
        "Rentab. Día (CLP)",
        "Ganancia Acum. (CLP)",
        "Estado"
    ]

    header_fill = PatternFill(start_color="1E293B", end_color="1E293B", fill_type="solid")
    header_font = Font(name="Calibri", size=10, bold=True, color="FFFFFF")
    thin_border = Border(
        left=Side(style="thin", color="CBD5E1"),
        right=Side(style="thin", color="CBD5E1"),
        top=Side(style="thin", color="CBD5E1"),
        bottom=Side(style="thin", color="CBD5E1"),
    )

    header_row = 4
    ws.row_dimensions[header_row].height = 22
    for col_idx, h in enumerate(headers, start=1):
        cell = ws.cell(row=header_row, column=col_idx, value=h)
        cell.font = header_font
        cell.fill = header_fill
        cell.alignment = Alignment(horizontal="center", vertical="center")
        cell.border = thin_border

    for idx, reg in enumerate(registros, start=header_row + 1):
        estado = "Provisorio" if reg["es_provisorio"] == 1 else "Confirmado"
        var_decimal = (reg["variacion_dia_pct"] / 100.0) if reg["variacion_dia_pct"] is not None else None
        row_vals = [
            _fmt_fecha_cl(reg["fecha"]),
            reg["afp"],
            reg["fondo"],
            reg["valor_cuota"],
            var_decimal,
            reg["cuotas_fijas"],
            reg["saldo_clp"],
            reg["rentabilidad_dia_clp"],
            reg["ganancia_acumulada_clp"],
            estado,
        ]
        for col_idx, val in enumerate(row_vals, start=1):
            c = ws.cell(row=idx, column=col_idx, value=val)
            c.border = thin_border
            c.font = Font(name="Calibri", size=10)
            if col_idx in (1, 2, 3, 10):
                c.alignment = Alignment(horizontal="center")
            elif col_idx == 4:
                c.number_format = "$#,##0.00"
            elif col_idx == 5:
                _style_delta_cell(c, val, is_pct=False)
                c.number_format = "+0.00%;-0.00%;0.00%"
            elif col_idx == 6:
                c.number_format = "#,##0.0000"
            elif col_idx in (7, 8, 9):
                if col_idx in (8, 9):
                    _style_delta_cell(c, val, is_pct=False)
                c.number_format = "$#,##0;-$#,##0;$0"

    col_widths = [13, 12, 8, 18, 13, 14, 18, 18, 21, 13]
    for col_idx, width in enumerate(col_widths, start=1):
        ws.column_dimensions[get_column_letter(col_idx)].width = width

    ws.freeze_panes = f"A{header_row + 1}"

    output = io.BytesIO()
    wb.save(output)
    output.seek(0)

    filename = f"historial_{data.get('tipo', 'obligatorio')}_{data['afp']}_fondo_{data['fondo']}_{data['periodo']}.xlsx"
    return StreamingResponse(
        output,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
            "Cache-Control": "no-store, no-cache, must-revalidate"
        }
    )


@router.get("/cuotas/historial")
def historial_cuotas_tabla(
    fondo: str = Query(default="A", pattern="^[A-E]$"),
    afp: Optional[str] = Query(default=None),
    anio: Optional[int] = Query(default=None, ge=2020, le=2030),
    mes: Optional[int] = Query(default=None, ge=1, le=12),
    dia: Optional[int] = Query(default=None, ge=1, le=31),
    limit: int = Query(default=300, ge=10, le=2000)
) -> Dict[str, Any]:
    """Devuelve la tabla histórica de valores cuota por AFP y Fondo desde la BD local."""
    from src.repository import get_historial_cuotas_tabla
    return get_historial_cuotas_tabla(fondo=fondo, afp=afp, anio=anio, mes=mes, dia=dia, limit=limit)


def _style_delta_cell(cell, val, is_pct: bool = False) -> None:
    """Aplica color verde a valores positivos y rojo a negativos en celdas Excel."""
    from openpyxl.styles import Font, PatternFill, Alignment
    if val is None:
        return
    try:
        num = float(val)
    except (TypeError, ValueError):
        return
    cell.alignment = Alignment(horizontal="right")
    if is_pct:
        cell.number_format = '+0.00;-0.00;0.00'
    if num > 0:
        cell.font = Font(name="Calibri", size=10, bold=True, color="059669")
        cell.fill = PatternFill(start_color="ECFDF5", end_color="ECFDF5", fill_type="solid")
    elif num < 0:
        cell.font = Font(name="Calibri", size=10, bold=True, color="DC2626")
        cell.fill = PatternFill(start_color="FEF2F2", end_color="FEF2F2", fill_type="solid")


@router.get("/cuotas/historial/export")
def exportar_historial_cuotas_xlsx(
    fondo: str = Query(default="A", pattern="^[A-E]$"),
    afp: Optional[str] = Query(default=None),
    anio: Optional[int] = Query(default=None, ge=2020, le=2030),
    mes: Optional[int] = Query(default=None, ge=1, le=12)
):
    """Exporta a Excel (.xlsx) el historial de valores cuota según los filtros activos."""
    from io import BytesIO
    from fastapi.responses import StreamingResponse
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill, Alignment
    from src.repository import get_historial_cuotas_tabla

    data = get_historial_cuotas_tabla(fondo=fondo, afp=afp, anio=anio, mes=mes, limit=50000)
    wb = Workbook()
    ws = wb.active
    ws.title = f"Cuotas Fondo {data['fondo']}"

    headers = ["Fecha", "Fondo", "AFP", "Valor Cuota (CLP)", "Var. Día (%)"]
    ws.append(headers)

    header_fill = PatternFill(start_color="1E293B", end_color="1E293B", fill_type="solid")
    header_font = Font(name="Calibri", size=10, bold=True, color="FFFFFF")
    for col_idx in range(1, len(headers) + 1):
        c = ws.cell(row=1, column=col_idx)
        c.fill = header_fill
        c.font = header_font
        c.alignment = Alignment(horizontal="center")

    for r in data["registros"]:
        parts = r["fecha"].split("-")
        fecha_cl = f"{parts[2]}-{parts[1]}-{parts[0]}" if len(parts) == 3 else r["fecha"]
        ws.append([
            fecha_cl,
            f"Fondo {r['fondo']}",
            r["afp"],
            r["valor_cuota"],
            r["var_dia_pct"]
        ])
        _style_delta_cell(ws.cell(row=ws.max_row, column=5), r["var_dia_pct"], is_pct=True)

    for col in ws.columns:
        max_len = max(len(str(cell.value or "")) for cell in col)
        ws.column_dimensions[col[0].column_letter].width = max(max_len + 3, 12)

    buf = BytesIO()
    wb.save(buf)
    buf.seek(0)

    afp_tag = (data["afp"] or "TODAS").lower()
    filename = f"afp_cuotas_fondo_{data['fondo']}_{afp_tag}.xlsx"
    return StreamingResponse(
        buf,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
            "Cache-Control": "no-store"
        }
    )


@router.get("/simulador/registro/export")
def exportar_registro_predicciones_xlsx(
    fondo: Optional[str] = Query(default=None, description="Filtrar por fondo (A-E)")
):
    """Exporta a Excel (.xlsx) el historial de predicciones Nowcast según filtro."""
    from io import BytesIO
    from fastapi.responses import StreamingResponse
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill, Alignment

    if fondo and fondo.upper() not in FONDOS:
        raise HTTPException(status_code=400, detail=f"Fondo inválido: {fondo}. Debe ser A, B, C, D o E")

    registros = get_registro_predicciones(fondo=fondo, limite=365)
    wb = Workbook()
    ws = wb.active
    ws.title = "Historial Nowcast"

    headers = ["Fecha", "Fondo", "Nowcast (%)", "Señal", "ACWI (%)", "S&P 500 (%)", "USD/CLP (%)"]
    ws.append(headers)

    header_fill = PatternFill(start_color="1E293B", end_color="1E293B", fill_type="solid")
    header_font = Font(name="Calibri", size=10, bold=True, color="FFFFFF")
    for col_idx in range(1, len(headers) + 1):
        c = ws.cell(row=1, column=col_idx)
        c.fill = header_fill
        c.font = header_font
        c.alignment = Alignment(horizontal="center")

    for r in registros:
        f_iso = r.get("fecha_prediccion") or ""
        parts = f_iso.split("-")
        fecha_cl = f"{parts[2]}-{parts[1]}-{parts[0]}" if len(parts) == 3 else f_iso
        vals = [
            r.get("retorno_estimado_pct"),
            r.get("acwi_pct"),
            r.get("sp500_pct"),
            r.get("usdclp_pct")
        ]
        ws.append([
            fecha_cl,
            f"Fondo {r.get('fondo')}",
            vals[0],
            r.get("senal") or "--",
            vals[1],
            vals[2],
            vals[3]
        ])
        row_idx = ws.max_row
        _style_delta_cell(ws.cell(row=row_idx, column=3), vals[0], is_pct=True)
        _style_delta_cell(ws.cell(row=row_idx, column=5), vals[1], is_pct=True)
        _style_delta_cell(ws.cell(row=row_idx, column=6), vals[2], is_pct=True)
        _style_delta_cell(ws.cell(row=row_idx, column=7), vals[3], is_pct=True)

    for col in ws.columns:
        max_len = max(len(str(cell.value or "")) for cell in col)
        ws.column_dimensions[col[0].column_letter].width = max(max_len + 3, 12)

    buf = BytesIO()
    wb.save(buf)
    buf.seek(0)

    tag = (fondo or "todos").lower()
    return StreamingResponse(
        buf,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={
            "Content-Disposition": f'attachment; filename="afp_nowcast_historial_{tag}.xlsx"',
            "Cache-Control": "no-store"
        }
    )


@router.get("/mercado/factor/{factor_key}/serie")
def obtener_serie_factor_mercado(
    factor_key: str,
    periodo: str = Query(default="1m", pattern="^(7d|15d|1m|3m|6m|1a|1y)$")
):
    """Devuelve la evolución de un indicador externo para el período indicado (7d, 15d, 1m, 3m, 6m, 1a)."""
    from src.predictor import get_factor_serie_periodo
    serie = get_factor_serie_periodo(factor_key=factor_key, periodo=periodo)
    if not serie:
        raise HTTPException(status_code=404, detail=f"Indicador '{factor_key}' no disponible")
    return serie


@router.get("/mercado/factor/{factor_key}/export")
def exportar_factor_mercado_xlsx(
    factor_key: str,
    periodo: str = Query(default="1m", pattern="^(7d|15d|1m|3m|6m|1a|1y)$")
):
    """Exporta a Excel (.xlsx) la serie histórica de un indicador externo según el período seleccionado."""
    from io import BytesIO
    from fastapi.responses import StreamingResponse
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill, Alignment
    from src.predictor import get_factor_serie_periodo

    key_norm = factor_key.strip().upper()
    factor = get_factor_serie_periodo(factor_key=key_norm, periodo=periodo)
    if not factor:
        raise HTTPException(status_code=404, detail=f"Indicador '{factor_key}' no encontrado")

    fechas = factor.get("fechas") or []
    closes = factor.get("closes") or []

    wb = Workbook()
    ws = wb.active
    ws.title = key_norm[:31]

    headers = ["Fecha", "Indicador", "Símbolo", "Valor", "Var. Día (%)"]
    ws.append(headers)
    header_fill = PatternFill(start_color="1E293B", end_color="1E293B", fill_type="solid")
    header_font = Font(name="Calibri", size=10, bold=True, color="FFFFFF")
    for col_idx in range(1, len(headers) + 1):
        c = ws.cell(row=1, column=col_idx)
        c.fill = header_fill
        c.font = header_font
        c.alignment = Alignment(horizontal="center")

    prev_val = None
    rows_out = []
    for f_iso, val in zip(fechas, closes):
        var_pct = round(((val - prev_val) / prev_val) * 100, 3) if (prev_val and prev_val > 0) else None
        parts = f_iso.split("-")
        fecha_cl = f"{parts[2]}-{parts[1]}-{parts[0]}" if len(parts) == 3 else f_iso
        rows_out.append([fecha_cl, factor.get("nombre", key_norm), factor.get("symbol", key_norm), val, var_pct])
        prev_val = val

    for row in reversed(rows_out):
        ws.append(row)
        _style_delta_cell(ws.cell(row=ws.max_row, column=5), row[4], is_pct=True)

    for col in ws.columns:
        max_len = max(len(str(cell.value or "")) for cell in col)
        ws.column_dimensions[col[0].column_letter].width = max(max_len + 3, 12)

    buf = BytesIO()
    wb.save(buf)
    buf.seek(0)
    return StreamingResponse(
        buf,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={
            "Content-Disposition": f'attachment; filename="indicador_{key_norm.lower()}.xlsx"',
            "Cache-Control": "no-store"
        }
    )


@router.get("/estrategia/radar")
def obtener_radar_estrategia_tactica(
    fondo: Optional[str] = Query(default=None, description="Fondo base a evaluar (A-E)"),
    saldo_clp: Optional[float] = Query(default=None, description="Saldo en pesos para simular impacto T+4"),
    refresh: bool = Query(default=False)
) -> Dict[str, Any]:
    """
    Evalúa en línea el riesgo geopolítico/macro global (VIX, Oro, Brent, Cobre, Crédito HYG,
    Tasas US10Y y Noticias RSS), recomienda refugio o ataque considerando los 4 días hábiles (T+4),
    e identifica el mejor momento de compra de cuotas.
    """
    from src.predictor import evaluar_estrategia_tactica_t4, CHILE_TZ
    from src.repository import guardar_alerta_tactica

    # Si no se especifica fondo/saldo, intentar heredar de Mi Inversión activa
    fondo_eval = fondo.upper() if (fondo and fondo.upper() in FONDOS) else None
    saldo_eval = saldo_clp

    if not fondo_eval or not saldo_eval:
        for t_inv in ("obligatorio", "apv", "cuenta2"):
            seg = _calcular_inversion_con_nowcast(tipo=t_inv)
            if seg.get("configurada") and seg.get("seguimiento"):
                if not fondo_eval:
                    fondo_eval = seg["seguimiento"]["fondo"]
                if not saldo_eval:
                    saldo_eval = seg["seguimiento"]["saldo_actual_clp"]
                break

    if not fondo_eval:
        fondo_eval = "B"

    evaluacion = evaluar_estrategia_tactica_t4(
        fondo_actual=fondo_eval,
        saldo_clp=saldo_eval,
        force_refresh=refresh
    )
    try:
        hoy_cl = datetime.now(CHILE_TZ).strftime("%Y-%m-%d")
        guardar_alerta_tactica(hoy_cl, evaluacion)
    except Exception:
        pass
    return evaluacion


@router.get("/estrategia/historial")
def obtener_historial_estrategia(
    fondo: Optional[str] = Query(default=None),
    limite: int = Query(default=90, ge=1, le=365)
) -> Dict[str, Any]:
    from src.repository import get_historial_alertas_tacticas
    regs = get_historial_alertas_tacticas(fondo=fondo, limite=limite)
    return {"total": len(regs), "registros": regs}


@router.get("/estrategia/historial/export")
def exportar_historial_estrategia_xlsx(
    fondo: Optional[str] = Query(default=None)
):
    """Exporta a Excel (.xlsx) el historial de señales tácticas T+4 y compra de cuotas."""
    from io import BytesIO
    from fastapi.responses import StreamingResponse
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill, Alignment
    from src.repository import get_historial_alertas_tacticas

    regs = get_historial_alertas_tacticas(fondo=fondo, limite=365)
    wb = Workbook()
    ws = wb.active
    ws.title = "Alertas Tacticas T+4"

    headers = [
        "Fecha", "Fondo Base", "Acción Táctica", "Fondo Sugerido",
        "Materialización (T+4)", "Riesgo Global (0-100)", "Score Compra (0-100)",
        "Estado Compra Cuotas", "VIX", "Petróleo Brent (USD)", "Resumen Táctico"
    ]
    ws.append(headers)
    header_fill = PatternFill(start_color="0F172A", end_color="0F172A", fill_type="solid")
    header_font = Font(name="Calibri", size=10, bold=True, color="FFFFFF")
    for col_idx in range(1, len(headers) + 1):
        c = ws.cell(row=1, column=col_idx)
        c.fill = header_fill
        c.font = header_font
        c.alignment = Alignment(horizontal="center")

    def _fmt_f(iso_s: Optional[str]) -> str:
        if not iso_s or "-" not in iso_s:
            return iso_s or "--"
        p = iso_s.split("-")
        return f"{p[2]}-{p[1]}-{p[0]}" if len(p) == 3 else iso_s

    for r in regs:
        ws.append([
            _fmt_f(r.get("fecha")),
            f"Fondo {r.get('fondo_actual')}",
            r.get("accion"),
            f"Fondo {r.get('fondo_sugerido')}",
            _fmt_f(r.get("fecha_materializacion_t4")),
            r.get("risk_score"),
            r.get("buy_score"),
            r.get("senal_compra"),
            r.get("vix_nivel"),
            r.get("brent_precio"),
            r.get("resumen_ejecutivo")
        ])
        r_idx = ws.max_row
        # Colorear Riesgo Global: alto (>=62) en rojo, bajo (<=38) en verde
        rk = r.get("risk_score") or 0
        if rk >= 62:
            _style_delta_cell(ws.cell(row=r_idx, column=6), -rk, is_pct=False)
            ws.cell(row=r_idx, column=6).value = rk
        elif rk <= 38:
            _style_delta_cell(ws.cell(row=r_idx, column=6), rk, is_pct=False)
        # Colorear Score Compra: alto (>=68) en verde
        bs = r.get("buy_score") or 0
        if bs >= 68:
            _style_delta_cell(ws.cell(row=r_idx, column=7), bs, is_pct=False)

    for col in ws.columns:
        max_len = min(55, max(len(str(cell.value or "")) for cell in col))
        ws.column_dimensions[col[0].column_letter].width = max(max_len + 3, 12)

    buf = BytesIO()
    wb.save(buf)
    buf.seek(0)
    tag = (fondo or "todos").lower()
    return StreamingResponse(
        buf,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={
            "Content-Disposition": f'attachment; filename="afp_alertas_tacticas_t4_{tag}.xlsx"',
            "Cache-Control": "no-store"
        }
    )


@router.post("/simulador/calibrar/{fondo}")
def calibrar_pesos_ridge_endpoint(
    fondo: str,
    afp: Optional[str] = Query(default="PROMEDIO", description="AFP específica o PROMEDIO")
) -> Dict[str, Any]:
    """Recalibra en vivo los coeficientes Beta y R^2 del Multifondo mediante Ridge Regression sobre SQLite."""
    from src.predictor import calibrar_betas_ridge
    f_up = fondo.upper()
    if f_up not in FONDOS:
        raise HTTPException(status_code=400, detail=f"Fondo inválido: {fondo}")
    return calibrar_betas_ridge(fondo=f_up, afp=afp, force=True)


@router.get("/carteras/{afp}")
def obtener_carteras_afp_endpoint(afp: str, fondo: Optional[str] = Query(default=None)) -> Dict[str, Any]:
    """Composición real de cartera (SP) por AFP y fondo: RV/RF nacional y extranjera, derivados y alternativos."""
    from src.carteras import obtener_cartera_afp, obtener_carteras_fondos_afp
    if fondo:
        f_up = fondo.upper()
        if f_up not in FONDOS:
            raise HTTPException(status_code=400, detail=f"Fondo inválido: {fondo}")
        return {"afp": afp.upper(), "carteras": {f_up: obtener_cartera_afp(afp, f_up)}}
    return {"afp": afp.upper(), "carteras": obtener_carteras_fondos_afp(afp)}


@router.get("/estrategia/cambio-fondo")
def analizar_cambio_fondo_endpoint(
    afp: Optional[str] = Query(default=None),
    origen: Optional[str] = Query(default=None, pattern="^[A-Ea-e]$"),
    destino: str = Query(default="E", pattern="^[A-Ea-e]$"),
    saldo_clp: Optional[float] = Query(default=None, ge=0),
    cuotas: Optional[float] = Query(default=None, ge=0),
    pct: float = Query(default=100.0, ge=0, le=100),
    tipo: str = Query(default="obligatorio")
) -> Dict[str, Any]:
    """
    Calcula patrimonio, número de cuotas, exposición y estrés ante crisis antes y después de un cambio de fondo
    (materialización T+4), usando la cartera real de la AFP y la inversión configurada si no se especifican datos.
    """
    from src.cambio_fondo import analizar_cambio_fondo
    afp_eval, fondo_eval, cuotas_eval, saldo_eval = afp, origen, cuotas, saldo_clp
    if not afp_eval or not fondo_eval or (not cuotas_eval and not saldo_eval):
        cfg = get_mi_inversion(tipo=tipo)
        seg = _calcular_inversion_con_nowcast(tipo=tipo)
        s = seg.get("seguimiento") or {}
        if cfg:
            afp_eval = afp_eval or cfg.get("afp")
            fondo_eval = fondo_eval or cfg.get("fondo")
        if not cuotas_eval and not saldo_eval and s.get("cuotas_efectivas"):
            if (not origen) or (origen.upper() == (s.get("fondo") or "").upper()):
                cuotas_eval = s.get("cuotas_efectivas")
            else:
                saldo_eval = s.get("saldo_actual_clp")
    return analizar_cambio_fondo(
        afp=afp_eval or "CAPITAL",
        fondo_origen=fondo_eval or "B",
        fondo_destino=destino,
        saldo_clp=saldo_eval,
        cuotas=cuotas_eval,
        pct_cambio=pct
    )


@router.post("/estrategia/cambio-fondo/guardar")
def guardar_cambio_fondo_endpoint(payload: Dict[str, Any]) -> Dict[str, Any]:
    """Guarda en SQLite la simulación T+4 del cambio de fondo actual."""
    from src.cambio_fondo import guardar_registro_cambio_fondo
    return guardar_registro_cambio_fondo(payload)


@router.get("/estrategia/cambio-fondo/historial")
def historial_cambios_fondo_endpoint(limit: int = Query(default=100, ge=1, le=500)) -> Dict[str, Any]:
    """Lista los registros históricos de cambios de fondo guardados."""
    from src.cambio_fondo import listar_registro_cambios_fondo
    return {"registros": listar_registro_cambios_fondo(limit=limit)}


@router.get("/estrategia/cambio-fondo/historial/export")
def exportar_historial_cambios_fondo_xlsx():
    """Exporta a Excel (.xlsx) el historial de cambios de fondo T+4 guardados."""
    import io
    import openpyxl
    from openpyxl.styles import Font, PatternFill, Alignment
    from fastapi.responses import StreamingResponse
    from src.cambio_fondo import listar_registro_cambios_fondo

    regs = listar_registro_cambios_fondo(limit=500)
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Cambios de Fondo T+4"

    headers = [
        "Fecha Solicitud", "Materialización T+4", "Cuenta", "AFP",
        "Origen", "Destino", "% Traspaso", "Patrimonio Hoy (CLP)",
        "Cuotas Origen", "VC Origen", "Cuotas Destino Hoy",
        "Cuotas Destino T+4", "Patrimonio T+4 Base (CLP)",
        "Patrimonio T+4 Pesimista", "Patrimonio T+4 Optimista", "Diagnóstico"
    ]
    ws.append(headers)

    header_fill = PatternFill("solid", fgColor="0F172A")
    header_font = Font(bold=True, color="F8FAFC")
    for col_idx in range(1, len(headers) + 1):
        cell = ws.cell(row=1, column=col_idx)
        cell.fill = header_fill
        cell.font = header_font
        cell.alignment = Alignment(horizontal="center")

    for r in regs:
        ws.append([
            r.get("fecha_solicitud"), r.get("fecha_materializacion_t4"),
            (r.get("tipo") or "").upper(), r.get("afp"),
            r.get("fondo_origen"), r.get("fondo_destino"), r.get("pct_cambio"),
            r.get("patrimonio_hoy_clp"), r.get("cuotas_origen"), r.get("vc_origen"),
            r.get("cuotas_destino_hoy"), r.get("cuotas_destino_t4_base"),
            r.get("patrimonio_t4_base_clp"), r.get("patrimonio_t4_pes_clp"),
            r.get("patrimonio_t4_opt_clp"), r.get("veredicto"),
        ])

    ws.freeze_panes = "A2"
    for col in ws.columns:
        max_len = max((len(str(c.value or "")) for c in col), default=10)
        ws.column_dimensions[col[0].column_letter].width = min(max_len + 4, 48)

    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    return StreamingResponse(
        buf,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": 'attachment; filename="historial_cambios_fondo_t4.xlsx"'},
    )
