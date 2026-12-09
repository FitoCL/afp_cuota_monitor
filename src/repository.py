import sqlite3
from typing import List, Dict, Any, Optional
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
from src.database import get_db_connection
from src.models import CuotaRegistro


_FERIADOS_CL = {
    "2025-01-01", "2025-04-18", "2025-04-19", "2025-05-01", "2025-05-21",
    "2025-06-20", "2025-06-29", "2025-07-16", "2025-08-15", "2025-09-18",
    "2025-09-19", "2025-10-12", "2025-10-31", "2025-11-01", "2025-12-08",
    "2025-12-25",
    "2026-01-01", "2026-04-03", "2026-04-04", "2026-05-01", "2026-05-21",
    "2026-06-21", "2026-06-29", "2026-07-16", "2026-08-15", "2026-09-18",
    "2026-09-19", "2026-10-12", "2026-10-31", "2026-11-01", "2026-12-08",
    "2026-12-25",
    "2027-01-01", "2027-03-26", "2027-03-27", "2027-05-01", "2027-05-21",
    "2027-06-21", "2027-06-29", "2027-07-16", "2027-08-15", "2027-09-18",
    "2027-09-19", "2027-10-12", "2027-10-31", "2027-11-01", "2027-12-08",
    "2027-12-25",
}


def _confirmar_fechas_anteriores(conn: sqlite3.Connection) -> None:
    """
    Marca como CONFIRMADO (es_provisorio = 0) todas las fechas anteriores a la última publicada.
    Si ya pasaron las 00:00 de un día hábil posterior a la última fecha publicada,
    también confirma la última fecha.
    """
    row = conn.execute("SELECT MAX(fecha) as max_f FROM valores_cuota;").fetchone()
    if not row or not row["max_f"]:
        return
    max_f = row["max_f"]
    conn.execute("UPDATE valores_cuota SET es_provisorio = 0 WHERE fecha < ? AND es_provisorio = 1;", (max_f,))
    conn.execute("UPDATE historial_inversion SET es_provisorio = 0 WHERE fecha < ? AND es_provisorio = 1;", (max_f,))

    ahora_cl = datetime.now(ZoneInfo("America/Santiago"))
    dt_max = datetime.strptime(max_f, "%Y-%m-%d").date()
    hoy_cl = ahora_cl.date()
    dias_habiles = 0
    cur = dt_max + timedelta(days=1)
    while cur <= hoy_cl:
        if cur.weekday() < 5 and cur.isoformat() not in _FERIADOS_CL:
            dias_habiles += 1
        cur += timedelta(days=1)

    if dias_habiles >= 2:
        conn.execute("UPDATE valores_cuota SET es_provisorio = 0 WHERE fecha = ? AND es_provisorio = 1;", (max_f,))
        conn.execute("UPDATE historial_inversion SET es_provisorio = 0 WHERE fecha = ? AND es_provisorio = 1;", (max_f,))

def upsert_cuotas(registros: List[CuotaRegistro], db_path=None) -> int:
    """
    Inserta o actualiza los registros diarios.
    Si ya existía un registro provisorio y ahora viene confirmado, se actualiza automáticamente.
    """
    if not registros:
        return 0

    sql = """
        INSERT INTO valores_cuota (fecha, fondo, afp, valor_cuota, patrimonio, es_provisorio, updated_at)
        VALUES (?, ?, ?, ?, ?, ?, datetime('now'))
        ON CONFLICT(fecha, fondo, afp) DO UPDATE SET
            valor_cuota = excluded.valor_cuota,
            patrimonio = excluded.patrimonio,
            es_provisorio = excluded.es_provisorio,
            updated_at = datetime('now');
    """

    data = [
        (r.fecha, r.fondo, r.afp, r.valor_cuota, r.patrimonio, r.es_provisorio)
        for r in registros
    ]

    kwargs = {"db_path": db_path} if db_path else {}
    with get_db_connection(**kwargs) as conn:
        cursor = conn.executemany(sql, data)
        _confirmar_fechas_anteriores(conn)
        conn.commit()
        return cursor.rowcount

def get_ultima_fecha_disponible(db_path=None) -> Optional[str]:
    kwargs = {"db_path": db_path} if db_path else {}
    with get_db_connection(**kwargs) as conn:
        row = conn.execute("SELECT MAX(fecha) as max_fecha FROM valores_cuota;").fetchone()
        return row["max_fecha"] if row and row["max_fecha"] else None

def get_fechas_disponibles(db_path=None) -> Dict[str, Any]:
    """Obtiene años y meses disponibles en la base de datos."""
    kwargs = {"db_path": db_path} if db_path else {}
    with get_db_connection(**kwargs) as conn:
        anios = [r["anio"] for r in conn.execute(
            "SELECT DISTINCT substr(fecha, 1, 4) as anio FROM valores_cuota ORDER BY anio DESC;"
        ).fetchall()]
        fechas = [r["fecha"] for r in conn.execute(
            "SELECT DISTINCT fecha FROM valores_cuota ORDER BY fecha DESC;"
        ).fetchall()]
        return {"anios": anios, "fechas": fechas}

def get_resumen_actual(fondo: str = "A", fecha: Optional[str] = None, db_path=None) -> Dict[str, Any]:
    """
    Obtiene el estado de cada AFP para el fondo indicado en una fecha dada (o la más reciente si es None),
    calculando la rentabilidad diaria, mensual y acumulada respecto a días previos.
    """
    kwargs = {"db_path": db_path} if db_path else {}
    with get_db_connection(**kwargs) as conn:
        if fecha:
            row_fecha = conn.execute(
                "SELECT fecha as max_fecha FROM valores_cuota WHERE fondo = ? AND fecha <= ? ORDER BY fecha DESC LIMIT 1;",
                (fondo, fecha)
            ).fetchone()
        else:
            row_fecha = conn.execute(
                "SELECT MAX(fecha) as max_fecha FROM valores_cuota WHERE fondo = ?;", (fondo,)
            ).fetchone()
        
        if not row_fecha or not row_fecha["max_fecha"]:
            return {"fondo": fondo, "fecha": None, "afps": [], "totales": {}}

        fecha_max = row_fecha["max_fecha"]

        # Obtener valores del día actual
        cuotas_hoy = conn.execute("""
            SELECT afp, valor_cuota, patrimonio, es_provisorio
            FROM valores_cuota
            WHERE fondo = ? AND fecha = ?
            ORDER BY valor_cuota DESC;
        """, (fondo, fecha_max)).fetchall()

        # Obtener la fecha del día hábil anterior con variación real (saltando fines de semana / valores repetidos)
        row_prev = conn.execute("""
            SELECT v2.fecha as prev_fecha
            FROM valores_cuota v2
            JOIN valores_cuota v1 ON v1.fondo = v2.fondo AND v1.afp = v2.afp AND v1.fecha = ?
            WHERE v2.fondo = ? AND v2.fecha < ? AND ABS(v2.valor_cuota - v1.valor_cuota) > 0.0001
            ORDER BY v2.fecha DESC
            LIMIT 1;
        """, (fecha_max, fondo, fecha_max)).fetchone()
        if not row_prev:
            row_prev = conn.execute("""
                SELECT MAX(fecha) as prev_fecha
                FROM valores_cuota
                WHERE fondo = ? AND fecha < ?;
            """, (fondo, fecha_max)).fetchone()
        fecha_prev = row_prev["prev_fecha"] if row_prev else None

        # Obtener fecha de inicio de mes (último día del mes anterior)
        # ej: si fecha_max es 2026-11-25, buscar el último día de 2026-10
        anio, mes, _ = fecha_max.split("-")
        inicio_mes_pref = f"{anio}-{mes}-01"
        row_inicio_mes = conn.execute("""
            SELECT MAX(fecha) as mes_prev_fecha
            FROM valores_cuota
            WHERE fondo = ? AND fecha < ?;
        """, (fondo, inicio_mes_pref)).fetchone()
        fecha_inicio_mes = row_inicio_mes["mes_prev_fecha"] if row_inicio_mes else None

        # Obtener fecha fin de año anterior (para YTD)
        row_inicio_anio = conn.execute("""
            SELECT MAX(fecha) as anio_prev_fecha
            FROM valores_cuota
            WHERE fondo = ? AND fecha < ?;
        """, (fondo, f"{anio}-01-01")).fetchone()
        fecha_inicio_anio = row_inicio_anio["anio_prev_fecha"] if row_inicio_anio else None

        # Mapas auxiliares
        prev_map = {}
        prev_pat_map = {}
        if fecha_prev:
            for r in conn.execute("SELECT afp, valor_cuota, patrimonio FROM valores_cuota WHERE fondo = ? AND fecha = ?;", (fondo, fecha_prev)):
                prev_map[r["afp"]] = r["valor_cuota"]
                prev_pat_map[r["afp"]] = r["patrimonio"] or 0.0

        mes_map = {}
        if fecha_inicio_mes:
            for r in conn.execute("SELECT afp, valor_cuota FROM valores_cuota WHERE fondo = ? AND fecha = ?;", (fondo, fecha_inicio_mes)):
                mes_map[r["afp"]] = r["valor_cuota"]

        anio_map = {}
        if fecha_inicio_anio:
            for r in conn.execute("SELECT afp, valor_cuota FROM valores_cuota WHERE fondo = ? AND fecha = ?;", (fondo, fecha_inicio_anio)):
                anio_map[r["afp"]] = r["valor_cuota"]

        afps_data = []
        patrimonio_total = 0.0

        for r in cuotas_hoy:
            afp = r["afp"]
            vc = r["valor_cuota"]
            pat = r["patrimonio"]
            patrimonio_total += pat

            # Variación día
            rent_dia = None
            if afp in prev_map and prev_map[afp] > 0:
                rent_dia = round(((vc - prev_map[afp]) / prev_map[afp]) * 100, 3)

            # Variación mes (MTD)
            rent_mes = None
            if afp in mes_map and mes_map[afp] > 0:
                rent_mes = round(((vc - mes_map[afp]) / mes_map[afp]) * 100, 2)

            # Variación año (YTD)
            rent_anio = None
            if afp in anio_map and anio_map[afp] > 0:
                rent_anio = round(((vc - anio_map[afp]) / anio_map[afp]) * 100, 2)

            afps_data.append({
                "afp": afp,
                "valor_cuota": vc,
                "patrimonio": pat,
                "es_provisorio": r["es_provisorio"],
                "rent_dia_pct": rent_dia,
                "rent_mes_pct": rent_mes,
                "rent_anio_pct": rent_anio
            })

        # En horas provisorias (cuando faltan AFPs por publicar), arrastrar último patrimonio para no distorsionar Share/Total
        afps_hoy_set = {item["afp"] for item in afps_data}
        total_afps_sistema = max(len(afps_data), len(prev_pat_map))
        patrimonio_parcial = len(afps_data) < len(prev_pat_map)
        patrimonio_sistema_est = patrimonio_total + sum(
            v for a, v in prev_pat_map.items() if a not in afps_hoy_set
        )
        denom_share = patrimonio_sistema_est if (patrimonio_parcial and patrimonio_sistema_est > 0) else patrimonio_total

        # Calcular cuota de mercado %
        for item in afps_data:
            item["market_share_pct"] = round((item["patrimonio"] / denom_share) * 100, 2) if denom_share > 0 else 0

        return {
            "fondo": fondo,
            "fecha": fecha_max,
            "es_provisorio": afps_data[0]["es_provisorio"] if afps_data else 0,
            "afps": afps_data,
            "patrimonio_total": denom_share,
            "patrimonio_parcial": patrimonio_parcial,
            "afps_publicadas": len(afps_data),
            "total_afps_sistema": total_afps_sistema,
            "fecha_anterior": fecha_prev,
            "fecha_base_mes": fecha_inicio_mes,
            "fecha_base_anio": fecha_inicio_anio
        }

def get_serie_historica(
    fondo: str = "A",
    dias: int = 60,
    anio: Optional[int] = None,
    mes: Optional[int] = None,
    fecha_fin: Optional[str] = None,
    db_path=None
) -> Dict[str, Any]:
    """
    Obtiene la serie temporal de valor cuota para graficar.
    Permite filtrar por últimos N días, o por un año y mes específico.
    """
    kwargs = {"db_path": db_path} if db_path else {}
    with get_db_connection(**kwargs) as conn:
        conditions = ["fondo = ?"]
        params = [fondo]

        if anio and mes:
            prefix = f"{anio:04d}-{mes:02d}%"
            conditions.append("fecha LIKE ?")
            params.append(prefix)
            sql_fechas = f"SELECT DISTINCT fecha FROM valores_cuota WHERE {' AND '.join(conditions)} ORDER BY fecha ASC;"
            fechas_rows = conn.execute(sql_fechas, params).fetchall()
            fechas = [r["fecha"] for r in fechas_rows]
        elif anio:
            prefix = f"{anio:04d}%"
            conditions.append("fecha LIKE ?")
            params.append(prefix)
            sql_fechas = f"SELECT DISTINCT fecha FROM valores_cuota WHERE {' AND '.join(conditions)} ORDER BY fecha ASC;"
            fechas_rows = conn.execute(sql_fechas, params).fetchall()
            fechas = [r["fecha"] for r in fechas_rows]
        else:
            if fecha_fin:
                conditions.append("fecha <= ?")
                params.append(fecha_fin)
            params.append(dias)
            sql_fechas = f"SELECT DISTINCT fecha FROM valores_cuota WHERE {' AND '.join(conditions)} ORDER BY fecha DESC LIMIT ?;"
            fechas_rows = conn.execute(sql_fechas, params).fetchall()
            fechas = [r["fecha"] for r in reversed(fechas_rows)]

        if not fechas:
            return {"fondo": fondo, "fechas": [], "series": {}}

        min_fecha = fechas[0]
        max_fecha = fechas[-1]

        rows = conn.execute("""
            SELECT fecha, afp, valor_cuota
            FROM valores_cuota
            WHERE fondo = ? AND fecha >= ? AND fecha <= ?
            ORDER BY fecha ASC;
        """, (fondo, min_fecha, max_fecha)).fetchall()

        series = {}
        for r in rows:
            afp = r["afp"]
            if afp not in series:
                series[afp] = {}
            series[afp][r["fecha"]] = r["valor_cuota"]

        series_alineadas = {}
        for afp, val_map in series.items():
            series_alineadas[afp] = [val_map.get(f) for f in fechas]

        return {
            "fondo": fondo,
            "fechas": fechas,
            "series": series_alineadas
        }

def get_comparativa_multifondos(afp: str = "HABITAT", db_path=None) -> Dict[str, Any]:
    """
    Compara los 5 fondos (A, B, C, D, E) para una AFP dada en la fecha más reciente.
    """
    kwargs = {"db_path": db_path} if db_path else {}
    with get_db_connection(**kwargs) as conn:
        rows = conn.execute("""
            SELECT v.fondo, v.fecha, v.valor_cuota, v.patrimonio, v.es_provisorio
            FROM valores_cuota v
            INNER JOIN (
                SELECT fondo, MAX(fecha) as max_f
                FROM valores_cuota
                WHERE afp = ?
                GROUP BY fondo
            ) m ON v.fondo = m.fondo AND v.fecha = m.max_f
            WHERE v.afp = ?
            ORDER BY v.fondo ASC;
        """, (afp, afp)).fetchall()

        return {
            "afp": afp,
            "fondos": [dict(r) for r in rows]
        }


def _norm_tipo_inv(tipo: Optional[str]) -> str:
    t = (tipo or "obligatorio").strip().lower()
    return t if t in ("obligatorio", "apv", "cuenta2") else "obligatorio"


def get_mi_inversion(tipo: str = "obligatorio", db_path=None) -> Optional[Dict[str, Any]]:
    """Obtiene la configuración persistente de inversión personal desde SQLite."""
    tipo_norm = _norm_tipo_inv(tipo)
    kwargs = {"db_path": db_path} if db_path else {}
    with get_db_connection(**kwargs) as conn:
        row = conn.execute(
            "SELECT tipo, afp, fondo, monto_clp, cuotas_fijas, updated_at FROM mi_inversion WHERE tipo = ?;",
            (tipo_norm,)
        ).fetchone()
        return dict(row) if row else None


def save_mi_inversion(
    afp: str,
    fondo: str,
    monto_clp: Optional[float],
    cuotas_fijas: Optional[float],
    tipo: str = "obligatorio",
    db_path=None
) -> Optional[Dict[str, Any]]:
    """Guarda o elimina (si ambos valores están vacíos) la inversión personal en SQLite."""
    tipo_norm = _norm_tipo_inv(tipo)
    kwargs = {"db_path": db_path} if db_path else {}
    with get_db_connection(**kwargs) as conn:
        if (monto_clp is None or monto_clp <= 0) and (cuotas_fijas is None or cuotas_fijas <= 0):
            conn.execute("DELETE FROM mi_inversion WHERE tipo = ?;", (tipo_norm,))
            conn.execute("DELETE FROM historial_inversion WHERE tipo = ?;", (tipo_norm,))
            conn.commit()
            return None

        conn.execute("""
            INSERT INTO mi_inversion (tipo, afp, fondo, monto_clp, cuotas_fijas, updated_at)
            VALUES (?, ?, ?, ?, ?, datetime('now'))
            ON CONFLICT(tipo) DO UPDATE SET
                afp = excluded.afp,
                fondo = excluded.fondo,
                monto_clp = excluded.monto_clp,
                cuotas_fijas = excluded.cuotas_fijas,
                updated_at = datetime('now');
        """, (tipo_norm, afp.upper(), fondo.upper(), monto_clp, cuotas_fijas))
        conn.commit()

    sincronizar_historial_inversion(tipo=tipo_norm, db_path=db_path)
    return get_mi_inversion(tipo=tipo_norm, db_path=db_path)


def get_seguimiento_inversion(
    nowcast_pct: Optional[float] = None,
    tipo: str = "obligatorio",
    db_path=None,
    desglose_nowcast: Optional[Dict[str, Any]] = None
) -> Dict[str, Any]:
    """
    Calcula la rentabilidad diaria en pesos y la proyección anticipada (Nowcast)
    para la configuración guardada de inversión y cuotas fijas.
    """
    tipo_norm = _norm_tipo_inv(tipo)
    config = get_mi_inversion(tipo=tipo_norm, db_path=db_path)
    if not config:
        return {"tipo": tipo_norm, "configurada": False, "config": None, "seguimiento": None}

    afp = config["afp"]
    fondo = config["fondo"]
    monto_base = config["monto_clp"]
    cuotas = config["cuotas_fijas"]

    kwargs = {"db_path": db_path} if db_path else {}
    with get_db_connection(**kwargs) as conn:
        rows = conn.execute("""
            SELECT fecha, valor_cuota, es_provisorio
            FROM valores_cuota
            WHERE afp = ? AND fondo = ?
            ORDER BY fecha DESC
            LIMIT 10;
        """, (afp, fondo)).fetchall()

    if not rows:
        return {"configurada": True, "config": config, "seguimiento": None}

    actual = rows[0]
    vc_actual = actual["valor_cuota"]
    fecha_actual = actual["fecha"]
    es_provisorio = actual["es_provisorio"]

    prev_row = next((r for r in rows[1:] if abs(r["valor_cuota"] - vc_actual) > 0.0001), rows[1] if len(rows) > 1 else None)
    vc_anterior = prev_row["valor_cuota"] if prev_row else None
    fecha_anterior = prev_row["fecha"] if prev_row else None

    # Si no ingresó cuotas fijas pero sí monto en pesos, derivamos cuotas equivalentes al último cierre
    cuotas_efectivas = cuotas if (cuotas and cuotas > 0) else (
        (monto_base / vc_actual) if (monto_base and monto_base > 0 and vc_actual > 0) else 0.0
    )

    saldo_sp_actual = round(cuotas_efectivas * vc_actual, 0)
    variacion_dia_pct = round(((vc_actual - vc_anterior) / vc_anterior) * 100, 3) if (vc_anterior and vc_anterior > 0) else 0.0
    ganancia_dia_sp_clp = round(cuotas_efectivas * (vc_actual - vc_anterior), 0) if vc_anterior else 0.0

    # Ganancia acumulada respecto al monto invertido en pesos (si fue ingresado)
    ganancia_total_clp = None
    ganancia_total_pct = None
    if monto_base and monto_base > 0:
        ganancia_total_clp = round(saldo_sp_actual - monto_base, 0)
        ganancia_total_pct = round(((saldo_sp_actual - monto_base) / monto_base) * 100, 2)

    # Proyección anticipada de hoy (Nowcast) antes de que la AFP notifique
    proyeccion_hoy_clp = None
    saldo_proyectado_hoy = None
    proyeccion_bolsa_clp = None
    proyeccion_dolar_clp = None
    if nowcast_pct is not None:
        proyeccion_hoy_clp = round(saldo_sp_actual * (nowcast_pct / 100.0), 0)
        saldo_proyectado_hoy = round(saldo_sp_actual + proyeccion_hoy_clp, 0)
        if desglose_nowcast:
            b_pct = desglose_nowcast.get("bolsa_bonos_pct")
            fx_pct = desglose_nowcast.get("efecto_dolar_pct")
            if b_pct is not None:
                proyeccion_bolsa_clp = round(saldo_sp_actual * (float(b_pct) / 100.0), 0)
            if fx_pct is not None:
                proyeccion_dolar_clp = round(saldo_sp_actual * (float(fx_pct) / 100.0), 0)

    return {
        "tipo": tipo_norm,
        "configurada": True,
        "config": config,
        "seguimiento": {
            "afp": afp,
            "fondo": fondo,
            "fecha_sp": fecha_actual,
            "fecha_anterior": fecha_anterior,
            "es_provisorio": es_provisorio,
            "valor_cuota_actual": vc_actual,
            "valor_cuota_anterior": vc_anterior,
            "cuotas_efectivas": round(cuotas_efectivas, 4),
            "saldo_actual_clp": saldo_sp_actual,
            "variacion_dia_pct": variacion_dia_pct,
            "ganancia_dia_sp_clp": ganancia_dia_sp_clp,
            "ganancia_total_clp": ganancia_total_clp,
            "ganancia_total_pct": ganancia_total_pct,
            "nowcast_pct": round(nowcast_pct, 3) if nowcast_pct is not None else None,
            "proyeccion_hoy_clp": proyeccion_hoy_clp,
            "proyeccion_bolsa_clp": proyeccion_bolsa_clp,
            "proyeccion_dolar_clp": proyeccion_dolar_clp,
            "saldo_proyectado_hoy_clp": saldo_proyectado_hoy
        }
    }


def sincronizar_historial_inversion(tipo: Optional[str] = None, db_path=None) -> int:
    """
    Calcula y persiste permanentemente en historial_inversion la serie diaria completa
    de valor cuota, saldo y rentabilidad diaria en CLP para la(s) inversión(es) configurada(s).
    """
    tipos_a_sync = [_norm_tipo_inv(tipo)] if tipo else ["obligatorio", "apv", "cuenta2"]
    total_upserts = 0

    for t in tipos_a_sync:
        config = get_mi_inversion(tipo=t, db_path=db_path)
        if not config:
            continue

        afp = config["afp"]
        fondo = config["fondo"]
        monto_base = config["monto_clp"]
        cuotas = config["cuotas_fijas"]

        kwargs = {"db_path": db_path} if db_path else {}
        with get_db_connection(**kwargs) as conn:
            _confirmar_fechas_anteriores(conn)
            conn.execute("DELETE FROM historial_inversion WHERE tipo = ? AND strftime('%w', fecha) IN ('0', '6') AND COALESCE(es_provisorio, 0) = 0;", (t,))
            rows = conn.execute("""
                SELECT fecha, valor_cuota, es_provisorio
                FROM valores_cuota
                WHERE afp = ? AND fondo = ? AND (strftime('%w', fecha) NOT IN ('0', '6') OR es_provisorio = 1)
                ORDER BY fecha ASC;
            """, (afp, fondo)).fetchall()

            if not rows:
                continue

            ultimo_vc = rows[-1]["valor_cuota"]
            cuotas_efectivas = cuotas if (cuotas and cuotas > 0) else (
                (monto_base / ultimo_vc) if (monto_base and monto_base > 0 and ultimo_vc > 0) else 0.0
            )
            if cuotas_efectivas <= 0:
                continue

            payload = []
            vc_prev = None
            for r in rows:
                vc = r["valor_cuota"]
                saldo_clp = round(cuotas_efectivas * vc, 0)
                var_pct = round(((vc - vc_prev) / vc_prev) * 100, 3) if (vc_prev and vc_prev > 0) else None
                rent_dia_clp = round(cuotas_efectivas * (vc - vc_prev), 0) if vc_prev is not None else None
                ganancia_acum = round(saldo_clp - monto_base, 0) if (monto_base and monto_base > 0) else None

                payload.append((
                    r["fecha"],
                    t,
                    afp,
                    fondo,
                    vc,
                    round(cuotas_efectivas, 4),
                    monto_base,
                    saldo_clp,
                    var_pct,
                    rent_dia_clp,
                    ganancia_acum,
                    r["es_provisorio"]
                ))
                vc_prev = vc

            sql = """
                INSERT INTO historial_inversion (
                    fecha, tipo, afp, fondo, valor_cuota, cuotas_fijas, monto_base_clp,
                    saldo_clp, variacion_dia_pct, rentabilidad_dia_clp,
                    ganancia_acumulada_clp, es_provisorio, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, datetime('now'))
                ON CONFLICT(fecha, tipo, afp, fondo) DO UPDATE SET
                    valor_cuota = excluded.valor_cuota,
                    cuotas_fijas = excluded.cuotas_fijas,
                    monto_base_clp = excluded.monto_base_clp,
                    saldo_clp = excluded.saldo_clp,
                    variacion_dia_pct = excluded.variacion_dia_pct,
                    rentabilidad_dia_clp = excluded.rentabilidad_dia_clp,
                    ganancia_acumulada_clp = excluded.ganancia_acumulada_clp,
                    es_provisorio = excluded.es_provisorio,
                    updated_at = datetime('now');
            """
            cursor = conn.executemany(sql, payload)
            conn.commit()
            total_upserts += cursor.rowcount

    return total_upserts


def get_historial_diario(
    periodo: str = "1m",
    fecha: Optional[str] = None,
    afp: Optional[str] = None,
    fondo: Optional[str] = None,
    anio: Optional[int] = None,
    mes: Optional[int] = None,
    dia: Optional[int] = None,
    tipo: str = "obligatorio",
    db_path=None
) -> Dict[str, Any]:
    """
    Devuelve el registro histórico diario con segmentadores:
    'diario', '7d', '15d', '1m' (30), '1y' (365), y filtros opcionales por año, mes, día y tipo ('obligatorio' | 'apv').
    """
    tipo_norm = _norm_tipo_inv(tipo)
    config = get_mi_inversion(tipo=tipo_norm, db_path=db_path)
    target_afp = (afp.upper() if afp else (config["afp"] if config else "HABITAT"))
    target_fondo = (fondo.upper() if fondo else (config["fondo"] if config else "A"))

    usar_inversion = bool(
        config and config["afp"] == target_afp and config["fondo"] == target_fondo
    )
    if usar_inversion:
        sincronizar_historial_inversion(tipo=tipo_norm, db_path=db_path)

    limites = {"diario": 1, "7d": 7, "15d": 15, "1m": 30, "1y": 365, "all": None}
    periodo_norm = periodo.lower() if periodo else "1m"
    if periodo_norm not in limites:
        periodo_norm = "1m"

    kwargs = {"db_path": db_path} if db_path else {}
    with get_db_connection(**kwargs) as conn:
        if usar_inversion:
            fechas_rows = conn.execute("""
                SELECT fecha FROM historial_inversion
                WHERE tipo = ? AND afp = ? AND fondo = ?
                ORDER BY fecha DESC;
            """, (tipo_norm, target_afp, target_fondo)).fetchall()
            fechas_disponibles = [r["fecha"] for r in fechas_rows]

            conditions = ["tipo = ?", "afp = ?", "fondo = ?"]
            params: List[Any] = [tipo_norm, target_afp, target_fondo]
            if periodo_norm == "diario" and fecha:
                conditions.append("fecha = ?")
                params.append(fecha)
            else:
                if anio:
                    conditions.append("substr(fecha, 1, 4) = ?")
                    params.append(f"{anio:04d}")
                if mes:
                    conditions.append("substr(fecha, 6, 2) = ?")
                    params.append(f"{mes:02d}")
                if dia:
                    conditions.append("substr(fecha, 9, 2) = ?")
                    params.append(f"{dia:02d}")

            where_clause = " AND ".join(conditions)
            has_date_filter = any([anio, mes, dia]) or (periodo_norm == "diario" and fecha)
            limite = limites[periodo_norm]
            if has_date_filter or limite is None:
                rows = conn.execute(f"""
                    SELECT fecha, afp, fondo, valor_cuota, cuotas_fijas, monto_base_clp,
                           saldo_clp, variacion_dia_pct, rentabilidad_dia_clp,
                           ganancia_acumulada_clp, es_provisorio
                    FROM historial_inversion
                    WHERE {where_clause}
                    ORDER BY fecha DESC;
                """, params).fetchall()
            else:
                params.append(limite)
                rows = conn.execute(f"""
                    SELECT fecha, afp, fondo, valor_cuota, cuotas_fijas, monto_base_clp,
                           saldo_clp, variacion_dia_pct, rentabilidad_dia_clp,
                           ganancia_acumulada_clp, es_provisorio
                    FROM historial_inversion
                    WHERE {where_clause}
                    ORDER BY fecha DESC
                    LIMIT ?;
                """, params).fetchall()
            registros = [dict(r) for r in rows]
        else:
            all_rows = conn.execute("""
                SELECT fecha, afp, fondo, valor_cuota, es_provisorio
                FROM valores_cuota
                WHERE afp = ? AND fondo = ? AND (strftime('%w', fecha) NOT IN ('0', '6') OR es_provisorio = 1)
                ORDER BY fecha ASC;
            """, (target_afp, target_fondo)).fetchall()

            fechas_disponibles = [r["fecha"] for r in reversed(all_rows)]
            enriched = []
            vc_prev = None
            for r in all_rows:
                vc = r["valor_cuota"]
                var_pct = round(((vc - vc_prev) / vc_prev) * 100, 3) if (vc_prev and vc_prev > 0) else None
                enriched.append({
                    "fecha": r["fecha"],
                    "afp": r["afp"],
                    "fondo": r["fondo"],
                    "valor_cuota": vc,
                    "cuotas_fijas": None,
                    "monto_base_clp": None,
                    "saldo_clp": None,
                    "variacion_dia_pct": var_pct,
                    "rentabilidad_dia_clp": None,
                    "ganancia_acumulada_clp": None,
                    "es_provisorio": r["es_provisorio"]
                })
                vc_prev = vc

            enriched.reverse()  # Más reciente primero
            if periodo_norm == "diario" and fecha:
                registros = [x for x in enriched if x["fecha"] == fecha]
            elif any([anio, mes, dia]):
                registros = [
                    x for x in enriched
                    if (not anio or x["fecha"].startswith(f"{anio:04d}-"))
                    and (not mes or x["fecha"][5:7] == f"{mes:02d}")
                    and (not dia or x["fecha"][8:10] == f"{dia:02d}")
                ]
            else:
                limite = limites[periodo_norm]
                registros = enriched if limite is None else enriched[:limite]

    # Calcular resumen del periodo
    total_reg = len(registros)
    resumen = {
        "total_registros": total_reg,
        "fecha_inicio": registros[-1]["fecha"] if total_reg > 0 else None,
        "fecha_fin": registros[0]["fecha"] if total_reg > 0 else None,
        "variacion_periodo_pct": None,
        "rentabilidad_periodo_clp": None,
        "saldo_cierre_clp": registros[0]["saldo_clp"] if (total_reg > 0 and registros[0]["saldo_clp"] is not None) else None,
        "mejor_dia": None,
        "peor_dia": None
    }

    if total_reg >= 2:
        vc_fin = registros[0]["valor_cuota"]
        vc_ini = registros[-1]["valor_cuota"]
        if vc_ini and vc_ini > 0:
            resumen["variacion_periodo_pct"] = round(((vc_fin - vc_ini) / vc_ini) * 100, 2)
        if registros[0]["saldo_clp"] is not None and registros[-1]["saldo_clp"] is not None:
            resumen["rentabilidad_periodo_clp"] = round(registros[0]["saldo_clp"] - registros[-1]["saldo_clp"], 0)
    elif total_reg == 1:
        resumen["variacion_periodo_pct"] = registros[0]["variacion_dia_pct"]
        resumen["rentabilidad_periodo_clp"] = registros[0]["rentabilidad_dia_clp"]

    con_var = [r for r in registros if r["variacion_dia_pct"] is not None]
    if con_var:
        mejor = max(con_var, key=lambda x: x["variacion_dia_pct"])
        peor = min(con_var, key=lambda x: x["variacion_dia_pct"])
        resumen["mejor_dia"] = {"fecha": mejor["fecha"], "var_pct": mejor["variacion_dia_pct"]}
        resumen["peor_dia"] = {"fecha": peor["fecha"], "var_pct": peor["variacion_dia_pct"]}

    return {
        "tipo": tipo_norm,
        "afp": target_afp,
        "fondo": target_fondo,
        "periodo": periodo_norm,
        "con_inversion_personal": usar_inversion,
        "fechas_disponibles": fechas_disponibles,
        "resumen_periodo": resumen,
        "registros": registros
    }


def guardar_prediccion_nowcast(
    fecha_prediccion: str,
    nowcast_res: Dict[str, Any],
    factores: Dict[str, Any],
    db_path=None
) -> None:
    """Persiste en SQLite el registro diario del modelo predictivo Nowcast."""
    n = nowcast_res.get("nowcast", {})
    t = nowcast_res.get("indicadores_tecnicos", {})
    f_map = factores.get("factores", {})

    kwargs = {"db_path": db_path} if db_path else {}
    with get_db_connection(**kwargs) as conn:
        conn.execute("""
            INSERT INTO predicciones_nowcast (
                fecha_prediccion, fondo, fecha_sp_base, cuota_actual_promedio,
                cuota_proyectada, retorno_estimado_pct, nivel_alerta, senal,
                acwi_pct, sp500_pct, dowjones_pct, usdclp_pct,
                rsi_14, tendencia_tecnica, updated_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, datetime('now'))
            ON CONFLICT(fecha_prediccion, fondo) DO UPDATE SET
                fecha_sp_base = excluded.fecha_sp_base,
                cuota_actual_promedio = excluded.cuota_actual_promedio,
                cuota_proyectada = excluded.cuota_proyectada,
                retorno_estimado_pct = excluded.retorno_estimado_pct,
                nivel_alerta = excluded.nivel_alerta,
                senal = excluded.senal,
                acwi_pct = excluded.acwi_pct,
                sp500_pct = excluded.sp500_pct,
                dowjones_pct = excluded.dowjones_pct,
                usdclp_pct = excluded.usdclp_pct,
                rsi_14 = excluded.rsi_14,
                tendencia_tecnica = excluded.tendencia_tecnica,
                updated_at = datetime('now');
        """, (
            fecha_prediccion,
            nowcast_res.get("fondo"),
            t.get("ultima_fecha_sp"),
            n.get("cuota_actual_promedio"),
            n.get("cuota_proyectada"),
            n.get("retorno_estimado_pct", 0.0),
            n.get("nivel_alerta", "NEUTRO"),
            n.get("senal", ""),
            f_map.get("ACWI", {}).get("var_1d_pct"),
            f_map.get("SP500", {}).get("var_1d_pct"),
            f_map.get("DOWJONES", {}).get("var_1d_pct"),
            f_map.get("USDCLP", {}).get("var_1d_pct"),
            t.get("rsi_14"),
            t.get("tendencia_tecnica"),
        ))
        conn.commit()


def get_registro_predicciones(
    fondo: Optional[str] = None,
    limite: int = 30,
    db_path=None
) -> List[Dict[str, Any]]:
    """Consulta el historial de predicciones Nowcast guardadas en SQLite e incluye backtesting real SP."""
    kwargs = {"db_path": db_path} if db_path else {}
    with get_db_connection(**kwargs) as conn:
        if fondo:
            rows = conn.execute("""
                SELECT * FROM predicciones_nowcast
                WHERE fondo = ?
                ORDER BY fecha_prediccion DESC
                LIMIT ?;
            """, (fondo.upper(), limite)).fetchall()
        else:
            rows = conn.execute("""
                SELECT * FROM predicciones_nowcast
                ORDER BY fecha_prediccion DESC, fondo ASC
                LIMIT ?;
            """, (limite,)).fetchall()

        salida = []
        for r in rows:
            d = dict(r)
            f_sp_base = d.get("fecha_sp_base")
            f_code = d.get("fondo")
            real_pct = None
            error_pp = None
            if f_sp_base and f_code:
                # Buscar el siguiente día hábil oficial publicado después de fecha_sp_base
                pair = conn.execute("""
                    SELECT fecha, AVG(valor_cuota) as vc
                    FROM valores_cuota
                    WHERE fondo = ? AND fecha >= ? AND (strftime('%w', fecha) NOT IN ('0', '6') OR es_provisorio = 1)
                    GROUP BY fecha
                    ORDER BY fecha ASC
                    LIMIT 2;
                """, (f_code, f_sp_base)).fetchall()
                if len(pair) == 2 and pair[0]["vc"] > 0:
                    real_pct = round(((pair[1]["vc"] - pair[0]["vc"]) / pair[0]["vc"]) * 100.0, 3)
                    error_pp = round(abs(d.get("retorno_estimado_pct", 0.0) - real_pct), 3)
            d["real_sp_pct"] = real_pct
            d["error_pp"] = error_pp
            salida.append(d)
        return salida


def get_historial_cuotas_tabla(
    fondo: str = "A",
    afp: Optional[str] = None,
    anio: Optional[int] = None,
    mes: Optional[int] = None,
    dia: Optional[int] = None,
    limit: int = 300,
    db_path=None
) -> Dict[str, Any]:
    """
    Retorna el registro histórico de valores cuota desde la BD local SQLite
    para cualquier fondo (A-E) y AFP (o todas), excluyendo fines de semana.
    """
    fondo_norm = (fondo or "A").strip().upper()
    afp_norm = afp.strip().upper() if (afp and afp.strip().upper() != "TODAS") else None

    kwargs = {"db_path": db_path} if db_path else {}
    with get_db_connection(**kwargs) as conn:
        anios_disp = [r["anio"] for r in conn.execute(
            "SELECT DISTINCT substr(fecha, 1, 4) as anio FROM valores_cuota ORDER BY anio DESC;"
        ).fetchall()]
        afps_disp = [r["afp"] for r in conn.execute(
            "SELECT DISTINCT afp FROM valores_cuota WHERE fondo = ? ORDER BY afp ASC;", (fondo_norm,)
        ).fetchall()]

        query = """
            SELECT fecha, fondo, afp, valor_cuota, patrimonio, es_provisorio
            FROM valores_cuota
            WHERE fondo = ? AND (strftime('%w', fecha) NOT IN ('0', '6') OR es_provisorio = 1)
        """
        params: List[Any] = [fondo_norm]
        if afp_norm:
            query += " AND afp = ?"
            params.append(afp_norm)
        query += " ORDER BY fecha ASC, afp ASC;"

        all_rows = conn.execute(query, params).fetchall()

        prev_by_afp: Dict[str, float] = {}
        enriched: List[Dict[str, Any]] = []
        for r in all_rows:
            a = r["afp"]
            vc = r["valor_cuota"]
            vc_prev = prev_by_afp.get(a)
            var_pct = round(((vc - vc_prev) / vc_prev) * 100, 3) if (vc_prev and vc_prev > 0) else None
            enriched.append({
                "fecha": r["fecha"],
                "fondo": r["fondo"],
                "afp": a,
                "valor_cuota": vc,
                "var_dia_pct": var_pct,
                "patrimonio": r["patrimonio"],
                "es_provisorio": r["es_provisorio"]
            })
            prev_by_afp[a] = vc

        # Filtrar por año/mes/día si corresponde
        if any([anio, mes, dia]):
            enriched = [
                x for x in enriched
                if (not anio or x["fecha"].startswith(f"{anio:04d}-"))
                and (not mes or x["fecha"][5:7] == f"{mes:02d}")
                and (not dia or x["fecha"][8:10] == f"{dia:02d}")
            ]

        enriched.sort(key=lambda x: (x["fecha"], x["valor_cuota"]), reverse=True)
        total = len(enriched)
        return {
            "fondo": fondo_norm,
            "afp": afp_norm or "TODAS",
            "total": total,
            "anios_disponibles": anios_disp,
            "afps_disponibles": afps_disp,
            "registros": enriched[:limit]
        }


def guardar_alerta_tactica(fecha: str, evaluacion: Dict[str, Any], db_path=None) -> None:
    """Guarda o actualiza en SQLite la señal táctica T+4 y de compra de cuotas del día."""
    est = evaluacion.get("estrategia_cambio_t4", {})
    rad = evaluacion.get("radar_riesgo", {})
    comp = evaluacion.get("compra_cuotas", {})
    ind = rad.get("indicadores_clave", {})
    fondo_act = est.get("fondo_actual") or evaluacion.get("fondo_evaluado") or "B"

    sql = """
        INSERT INTO alertas_tacticas (
            fecha, fondo_actual, accion, urgencia, fondo_sugerido,
            fecha_materializacion_t4, risk_score, buy_score, senal_compra,
            vix_nivel, brent_precio, oro_var_1d, cobre_var_1d, resumen_ejecutivo, updated_at
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, datetime('now'))
        ON CONFLICT(fecha, fondo_actual) DO UPDATE SET
            accion = excluded.accion,
            urgencia = excluded.urgencia,
            fondo_sugerido = excluded.fondo_sugerido,
            fecha_materializacion_t4 = excluded.fecha_materializacion_t4,
            risk_score = excluded.risk_score,
            buy_score = excluded.buy_score,
            senal_compra = excluded.senal_compra,
            vix_nivel = excluded.vix_nivel,
            brent_precio = excluded.brent_precio,
            oro_var_1d = excluded.oro_var_1d,
            cobre_var_1d = excluded.cobre_var_1d,
            resumen_ejecutivo = excluded.resumen_ejecutivo,
            updated_at = datetime('now');
    """
    kwargs = {"db_path": db_path} if db_path else {}
    with get_db_connection(**kwargs) as conn:
        conn.execute(sql, (
            fecha,
            fondo_act,
            est.get("accion", "MANTENER"),
            est.get("urgencia", "BAJA"),
            est.get("fondo_sugerido", fondo_act),
            est.get("fecha_materializacion_t4"),
            rad.get("risk_score", 0.0),
            comp.get("buy_score", 0.0),
            comp.get("estado", "--"),
            (ind.get("vix") or {}).get("valor"),
            (ind.get("brent") or {}).get("valor"),
            (ind.get("oro") or {}).get("var_1d_pct"),
            (ind.get("cobre") or {}).get("var_5d_pct"),
            est.get("explicacion_t4", "")
        ))
        conn.commit()


def get_historial_alertas_tacticas(fondo: Optional[str] = None, limite: int = 90, db_path=None) -> List[Dict[str, Any]]:
    """Obtiene el historial de señales tácticas T+4 y de compra de cuotas guardadas en SQLite."""
    kwargs = {"db_path": db_path} if db_path else {}
    with get_db_connection(**kwargs) as conn:
        if fondo and fondo.upper() in ("A", "B", "C", "D", "E"):
            rows = conn.execute(
                "SELECT * FROM alertas_tacticas WHERE fondo_actual = ? ORDER BY fecha DESC, updated_at DESC LIMIT ?;",
                (fondo.upper(), limite)
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM alertas_tacticas ORDER BY fecha DESC, fondo_actual ASC LIMIT ?;",
                (limite,)
            ).fetchall()
        return [dict(r) for r in rows]
