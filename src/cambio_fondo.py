"""
Motor de análisis de Cambio de Fondo con patrimonio real del usuario.

Calcula para una AFP específica:
- Patrimonio y número de cuotas antes y después del cambio (materialización T+4 días hábiles).
- Escenarios base / pesimista / optimista durante el tránsito.
- Exposición real por clase de activo según cartera publicada por la SP (RV/RF nacional y extranjera, USD).
- Pruebas de estrés ante crisis externas (crash bursátil, conflicto geopolítico, shock de tasas, dólar, recesión).
- Métricas históricas propias de la AFP (volatilidad, drawdown 12M, peor caída 4 días, VaR 95%).
"""
import math
from typing import Dict, Any, Optional, List

from src.database import get_db_connection
from src.carteras import obtener_cartera_afp
from src.predictor import (
    CARTERAS_MULTIFONDOS,
    calcular_fecha_habil_futura,
    get_factores_mercado_en_vivo,
    estimar_nowcast_fondo,
)

FONDOS = ["A", "B", "C", "D", "E"]

# Shocks instantáneos en % por clase de activo: (rv_ext, rv_nac, usd_clp, tasas_pb)
ESCENARIOS_CRISIS = [
    {"id": "crash", "nombre": "Crash bursátil global", "icono": "📉",
     "rv_ext": -12.0, "rv_nac": -9.0, "usd": 5.0, "tasas_pb": -40},
    {"id": "geo", "nombre": "Escalada geopolítica / petróleo", "icono": "⚔️",
     "rv_ext": -7.0, "rv_nac": -6.0, "usd": 6.0, "tasas_pb": 35},
    {"id": "fed", "nombre": "Shock de tasas Fed/BCCh (+100 pb)", "icono": "🏦",
     "rv_ext": -4.0, "rv_nac": -3.0, "usd": 2.0, "tasas_pb": 100},
    {"id": "recesion_cl", "nombre": "Recesión local / caída del cobre", "icono": "⛏️",
     "rv_ext": -2.0, "rv_nac": -14.0, "usd": 9.0, "tasas_pb": -60},
    {"id": "dolar", "nombre": "Desplome del dólar (-7%)", "icono": "💵",
     "rv_ext": 1.5, "rv_nac": 2.0, "usd": -7.0, "tasas_pb": -20},
    {"id": "rally", "nombre": "Rally global risk-on", "icono": "🚀",
     "rv_ext": 9.0, "rv_nac": 7.0, "usd": -3.0, "tasas_pb": -25},
]

# Proporción estimada de inversión extranjera sin cobertura cambiaria (forwards)
RATIO_SIN_COBERTURA = 0.5


def _serie_afp_fondo(afp: str, fondo: str, n: int = 260, db_path=None) -> List[Dict[str, Any]]:
    kwargs = {"db_path": db_path} if db_path else {}
    with get_db_connection(**kwargs) as conn:
        rows = conn.execute("""
            SELECT fecha, valor_cuota, es_provisorio
            FROM valores_cuota
            WHERE afp = ? AND fondo = ? AND strftime('%w', fecha) NOT IN ('0', '6')
            ORDER BY fecha DESC LIMIT ?;
        """, (afp, fondo, n)).fetchall()
    return [dict(r) for r in reversed(rows)]


def _metricas_historicas(serie: List[Dict[str, Any]]) -> Dict[str, Any]:
    if len(serie) < 25:
        return {}
    precios = [s["valor_cuota"] for s in serie]
    rets = [(precios[i] - precios[i - 1]) / precios[i - 1] * 100 for i in range(1, len(precios))]
    mean_r = sum(rets) / len(rets)
    var_r = sum((r - mean_r) ** 2 for r in rets) / max(len(rets) - 1, 1)
    vol_d = math.sqrt(var_r)

    peak = precios[0]
    max_dd = 0.0
    for p in precios:
        peak = max(peak, p)
        max_dd = min(max_dd, (p - peak) / peak * 100)

    peor_4d = 0.0
    mejor_4d = 0.0
    for i in range(4, len(precios)):
        r4 = (precios[i] - precios[i - 4]) / precios[i - 4] * 100
        peor_4d = min(peor_4d, r4)
        mejor_4d = max(mejor_4d, r4)

    rent_12m = (precios[-1] - precios[0]) / precios[0] * 100
    return {
        "vol_diaria_pct": round(vol_d, 3),
        "vol_anual_pct": round(vol_d * math.sqrt(252), 2),
        "max_drawdown_12m_pct": round(max_dd, 2),
        "peor_4d_pct": round(peor_4d, 2),
        "mejor_4d_pct": round(mejor_4d, 2),
        "rent_periodo_pct": round(rent_12m, 2),
        "var95_4d_pct": round(-1.645 * vol_d * 2.0, 2),
        "dias": len(precios),
        "desde": serie[0]["fecha"],
    }


def _exposicion(cartera: Dict[str, Any], fondo: str) -> Dict[str, float]:
    """Exposición en % por clase de activo; usa cartera real SP o perfil estructural de respaldo."""
    if cartera and cartera.get("rv_total_pct") is not None:
        rv_ext = (cartera.get("ext_rv_pct") or 0.0)
        rv_nac = (cartera.get("nac_rv_pct") or 0.0)
        rf_ext = (cartera.get("ext_rf_pct") or 0.0)
        rf_nac = (cartera.get("nac_rf_pct") or 0.0)
        ext_total = (cartera.get("ext_total_pct") or 0.0)
        fuente = f"Cartera SP {cartera.get('fecpro', '')[:4]}-{cartera.get('fecpro', '')[4:]}"
    else:
        p = CARTERAS_MULTIFONDOS[fondo]
        rv_ext, rv_nac = p["rv_ext"] * 100, p["rv_nac"] * 100
        rf_ext, rf_nac = p["rf_ext"] * 100, p["rf_nac"] * 100
        ext_total = rv_ext + rf_ext
        fuente = "Perfil estructural SP"
    return {
        "rv_ext": round(rv_ext, 2),
        "rv_nac": round(rv_nac, 2),
        "rf_ext": round(rf_ext, 2),
        "rf_nac": round(rf_nac, 2),
        "rv_total": round(rv_ext + rv_nac, 2),
        "rf_total": round(rf_ext + rf_nac, 2),
        "ext_total": round(ext_total, 2),
        "usd_neto": round(ext_total * RATIO_SIN_COBERTURA, 2),
        "fuente": fuente,
    }


def _impacto_escenario(expo: Dict[str, float], fondo: str, esc: Dict[str, Any]) -> float:
    dur = CARTERAS_MULTIFONDOS[fondo]["duracion_rf"]
    shock_rf = -dur * (esc["tasas_pb"] / 100.0)
    return (
        expo["rv_ext"] / 100 * esc["rv_ext"]
        + expo["rv_nac"] / 100 * esc["rv_nac"]
        + expo["rf_nac"] / 100 * shock_rf
        + expo["rf_ext"] / 100 * shock_rf * 0.7
        + expo["usd_neto"] / 100 * esc["usd"]
    )


def analizar_cambio_fondo(
    afp: str,
    fondo_origen: str,
    fondo_destino: str,
    saldo_clp: Optional[float] = None,
    cuotas: Optional[float] = None,
    pct_cambio: float = 100.0,
    db_path=None,
) -> Dict[str, Any]:
    afp_u = (afp or "CAPITAL").upper()
    fo = (fondo_origen or "B").upper()
    fd = (fondo_destino or "E").upper()
    pct = max(0.0, min(100.0, float(pct_cambio or 100.0)))

    series = {f: _serie_afp_fondo(afp_u, f, db_path=db_path) for f in FONDOS}
    if not series.get(fo) or not series.get(fd):
        return {"error": f"Sin datos de valor cuota para {afp_u} fondo {fo}/{fd}"}

    vc = {f: series[f][-1]["valor_cuota"] for f in FONDOS if series[f]}
    fecha_vc = series[fo][-1]["fecha"]

    if cuotas and cuotas > 0:
        cuotas_origen = float(cuotas)
    elif saldo_clp and saldo_clp > 0:
        cuotas_origen = float(saldo_clp) / vc[fo]
    else:
        cuotas_origen = 10_000_000.0 / vc[fo]
    patrimonio_hoy = cuotas_origen * vc[fo]

    cuotas_mover = cuotas_origen * pct / 100.0
    cuotas_quedan = cuotas_origen - cuotas_mover

    factores = get_factores_mercado_en_vivo()
    metricas = {f: _metricas_historicas(series[f]) for f in FONDOS}
    nowcast = {}
    for f in FONDOS:
        try:
            nowcast[f] = estimar_nowcast_fondo(f, factores, db_path=db_path)["nowcast"]["retorno_estimado_pct"]
        except Exception:
            nowcast[f] = 0.0

    carteras = {f: obtener_cartera_afp(afp_u, f, None, db_path) for f in FONDOS}
    expos = {f: _exposicion(carteras[f], f) for f in FONDOS}

    fecha_t4 = calcular_fecha_habil_futura(4)

    def proyectar(f: str) -> Dict[str, float]:
        vol = metricas[f].get("vol_diaria_pct", 0.4)
        base = nowcast[f]
        banda = 1.28 * vol * math.sqrt(3)
        return {"base": base, "pes": base - banda, "opt": base + banda}

    proy = {f: proyectar(f) for f in FONDOS}

    def escenario_cambio(clave: str) -> Dict[str, Any]:
        vc_o_t4 = vc[fo] * (1 + proy[fo][clave] / 100)
        vc_d_t4 = vc[fd] * (1 + proy[fd][clave] / 100)
        saldo_movido = cuotas_mover * vc_o_t4
        cuotas_destino = saldo_movido / vc_d_t4 if vc_d_t4 > 0 else 0.0
        saldo_quedan = cuotas_quedan * vc_o_t4
        total = saldo_movido + saldo_quedan
        return {
            "vc_origen_t4": round(vc_o_t4, 2),
            "vc_destino_t4": round(vc_d_t4, 2),
            "saldo_traspasado_clp": round(saldo_movido, 0),
            "cuotas_destino": round(cuotas_destino, 4),
            "cuotas_quedan_origen": round(cuotas_quedan, 4),
            "patrimonio_total_t4_clp": round(total, 0),
            "variacion_vs_hoy_clp": round(total - patrimonio_hoy, 0),
        }

    escenarios_transito = {
        "base": escenario_cambio("base"),
        "pesimista": escenario_cambio("pes"),
        "optimista": escenario_cambio("opt"),
    }

    # Exposición combinada después del cambio (permite cartera dividida en 2 fondos)
    w_d = pct / 100.0
    w_o = 1 - w_d
    expo_post = {k: round(expos[fo][k] * w_o + expos[fd][k] * w_d, 2)
                 for k in ("rv_ext", "rv_nac", "rf_ext", "rf_nac", "rv_total", "rf_total", "ext_total", "usd_neto")}

    def clp(pct_val: float) -> float:
        return round(patrimonio_hoy * pct_val / 100.0, 0)

    exposicion_clp = {
        "antes": {k: clp(expos[fo][k]) for k in ("rv_ext", "rv_nac", "rf_ext", "rf_nac", "usd_neto")},
        "despues": {k: clp(expo_post[k]) for k in ("rv_ext", "rv_nac", "rf_ext", "rf_nac", "usd_neto")},
    }

    # Estrés ante crisis
    estres = []
    for esc in ESCENARIOS_CRISIS:
        imp_o = _impacto_escenario(expos[fo], fo, esc)
        imp_d = _impacto_escenario(expos[fd], fd, esc)
        imp_post = imp_o * w_o + imp_d * w_d
        estres.append({
            "id": esc["id"],
            "nombre": esc["nombre"],
            "icono": esc["icono"],
            "impacto_origen_pct": round(imp_o, 2),
            "impacto_post_pct": round(imp_post, 2),
            "impacto_origen_clp": clp(imp_o),
            "impacto_post_clp": clp(imp_post),
            "diferencia_clp": round(clp(imp_post) - clp(imp_o), 0),
        })

    peor_o = min(e["impacto_origen_clp"] for e in estres)
    peor_post = min(e["impacto_post_clp"] for e in estres)
    esc_peor_o = min(estres, key=lambda e: e["impacto_origen_clp"])
    esc_peor_post = min(estres, key=lambda e: e["impacto_post_clp"])

    # Comparativa con los 5 fondos destino posibles (100% traspaso, escenario base)
    alternativas = []
    for f in FONDOS:
        if f not in vc:
            continue
        vc_o_t4 = vc[fo] * (1 + proy[fo]["base"] / 100)
        vc_f_t4 = vc[f] * (1 + proy[f]["base"] / 100)
        saldo_t4 = cuotas_origen * vc_o_t4
        peor_f = min(_impacto_escenario(expos[f], f, e) for e in ESCENARIOS_CRISIS)
        alternativas.append({
            "fondo": f,
            "valor_cuota_hoy": round(vc[f], 2),
            "cuotas_resultantes": round(saldo_t4 / vc_f_t4, 4) if vc_f_t4 > 0 else 0.0,
            "patrimonio_t4_clp": round(saldo_t4, 0),
            "nowcast_pct": round(nowcast[f], 2),
            "rv_total_pct": expos[f]["rv_total"],
            "usd_neto_pct": expos[f]["usd_neto"],
            "peor_crisis_clp": clp(peor_f),
            "vol_anual_pct": metricas[f].get("vol_anual_pct"),
            "max_dd_12m_pct": metricas[f].get("max_drawdown_12m_pct"),
            "rent_periodo_pct": metricas[f].get("rent_periodo_pct"),
            "es_origen": f == fo,
            "es_destino": f == fd,
        })

    nivel_o = CARTERAS_MULTIFONDOS[fo]["nivel_riesgo"]
    nivel_d = CARTERAS_MULTIFONDOS[fd]["nivel_riesgo"]
    def _fmt(v: float) -> str:
        return f"${abs(v):,.0f}".replace(",", ".")

    if fo == fd:
        tipo = "SIN_CAMBIO"
        veredicto = f"Origen y destino son el mismo Fondo {fo}. Selecciona otro destino para comparar."
    elif nivel_d < nivel_o:
        tipo = "DEFENSIVO"
        protegido = esc_peor_o["impacto_post_clp"] - esc_peor_o["impacto_origen_clp"]
        veredicto = (
            f"Cambio defensivo {fo}→{fd} ({pct:.0f}%): la renta variable baja de {expos[fo]['rv_total']:.1f}% a "
            f"{expo_post['rv_total']:.1f}% y la exposición neta al dólar de {expos[fo]['usd_neto']:.1f}% a {expo_post['usd_neto']:.1f}%. "
            f"Ante un '{esc_peor_o['nombre']}' (tu peor escenario hoy) protegerías ~{_fmt(protegido)} CLP. "
            f"Ojo: tu nuevo punto débil sería '{esc_peor_post['nombre']}' ({_fmt(esc_peor_post['impacto_post_clp'])} CLP) "
            f"y renuncias a parte de las alzas si el mercado sube."
        )
    else:
        tipo = "AGRESIVO"
        extra = esc_peor_post["impacto_origen_clp"] - esc_peor_post["impacto_post_clp"]
        rally = next((e for e in estres if e["id"] == "rally"), None)
        ganancia_extra = (rally["impacto_post_clp"] - rally["impacto_origen_clp"]) if rally else 0
        veredicto = (
            f"Cambio agresivo {fo}→{fd} ({pct:.0f}%): la renta variable sube de {expos[fo]['rv_total']:.1f}% a "
            f"{expo_post['rv_total']:.1f}%. En un rally global ganarías ~{_fmt(ganancia_extra)} CLP extra, "
            f"pero ante un '{esc_peor_post['nombre']}' podrías perder ~{_fmt(extra)} CLP adicionales."
        )

    return {
        "afp": afp_u,
        "fondo_origen": fo,
        "fondo_destino": fd,
        "pct_cambio": pct,
        "fecha_valor_cuota": fecha_vc,
        "fecha_materializacion_t4": fecha_t4,
        "patrimonio_hoy_clp": round(patrimonio_hoy, 0),
        "cuotas_hoy": round(cuotas_origen, 4),
        "valor_cuota_origen": round(vc[fo], 2),
        "valor_cuota_destino": round(vc[fd], 2),
        "cuotas_destino_hoy": round(cuotas_mover * vc[fo] / vc[fd], 4),
        "escenarios_transito": escenarios_transito,
        "exposicion_pct": {"antes": expos[fo], "despues": expo_post, "destino": expos[fd]},
        "exposicion_clp": exposicion_clp,
        "estres_crisis": estres,
        "peor_crisis_origen_clp": peor_o,
        "peor_crisis_post_clp": peor_post,
        "alternativas": alternativas,
        "metricas_historicas": {"origen": metricas[fo], "destino": metricas[fd]},
        "tipo_cambio": tipo,
        "veredicto": veredicto,
        "nota_metodologia": (
            "Valor cuota real de la AFP en SQLite; nowcast calibrado Ridge; banda T+4 = ±1.28σ√3; "
            f"exposición por cartera oficial SP; dólar neto estimado al {int(RATIO_SIN_COBERTURA*100)}% de la inversión extranjera (resto con cobertura)."
        ),
    }


def _ensure_registro_cambios_table(conn) -> None:
    conn.execute("""
        CREATE TABLE IF NOT EXISTS registro_cambios_fondo (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            fecha_solicitud TEXT NOT NULL,
            fecha_materializacion_t4 TEXT NOT NULL,
            tipo TEXT NOT NULL,
            afp TEXT NOT NULL,
            fondo_origen TEXT NOT NULL,
            fondo_destino TEXT NOT NULL,
            pct_cambio REAL NOT NULL,
            patrimonio_hoy_clp REAL NOT NULL,
            cuotas_origen REAL NOT NULL,
            vc_origen REAL NOT NULL,
            cuotas_destino_hoy REAL NOT NULL,
            cuotas_destino_t4_base REAL NOT NULL,
            patrimonio_t4_base_clp REAL NOT NULL,
            patrimonio_t4_pes_clp REAL NOT NULL,
            patrimonio_t4_opt_clp REAL NOT NULL,
            veredicto TEXT
        );
    """)


def guardar_registro_cambio_fondo(payload: Dict[str, Any], db_path=None) -> Dict[str, Any]:
    from datetime import datetime
    from zoneinfo import ZoneInfo
    from src.database import get_db_connection
    from src.repository import sincronizar_historial_inversion

    ahora_dt = datetime.now(ZoneInfo("America/Santiago"))
    ahora_cl = ahora_dt.strftime("%Y-%m-%d %H:%M:%S")
    hoy_cl = ahora_dt.strftime("%Y-%m-%d")
    esc = payload.get("escenarios_transito") or {}
    base = esc.get("base") or {}
    pes = esc.get("pesimista") or {}
    opt = esc.get("optimista") or {}

    tipo_c = str(payload.get("tipo") or "obligatorio").lower()
    afp_c = str(payload.get("afp") or "CAPITAL").upper()
    fo_c = str(payload.get("fondo_origen") or "B").upper()
    fd_c = str(payload.get("fondo_destino") or "E").upper()
    pct_c = float(payload.get("pct_cambio") or 100.0)
    cuotas_t4_base = float(base.get("cuotas_destino") or payload.get("cuotas_destino_hoy") or 0.0)

    vals = (
        ahora_cl,
        str(payload.get("fecha_materializacion_t4") or ""),
        tipo_c,
        afp_c,
        fo_c,
        fd_c,
        pct_c,
        float(payload.get("patrimonio_hoy_clp") or 0.0),
        float(payload.get("cuotas_hoy") or 0.0),
        float(payload.get("valor_cuota_origen") or 0.0),
        float(payload.get("cuotas_destino_hoy") or 0.0),
        cuotas_t4_base,
        float(base.get("patrimonio_total_t4_clp") or payload.get("patrimonio_hoy_clp") or 0.0),
        float(pes.get("patrimonio_total_t4_clp") or 0.0),
        float(opt.get("patrimonio_total_t4_clp") or 0.0),
        str(payload.get("veredicto") or ""),
    )

    kwargs = {"db_path": db_path} if db_path else {}
    with get_db_connection(**kwargs) as conn:
        _ensure_registro_cambios_table(conn)
        existing = conn.execute(
            """
            SELECT id FROM registro_cambios_fondo
            WHERE substr(fecha_solicitud, 1, 10) = ? AND tipo = ? AND afp = ? AND fondo_origen = ? AND fondo_destino = ?
            ORDER BY id DESC LIMIT 1;
            """,
            (hoy_cl, tipo_c, afp_c, fo_c, fd_c),
        ).fetchone()

        if existing:
            reg_id = existing["id"]
            conn.execute(
                """
                UPDATE registro_cambios_fondo SET
                    fecha_solicitud = ?, fecha_materializacion_t4 = ?, tipo = ?, afp = ?,
                    fondo_origen = ?, fondo_destino = ?, pct_cambio = ?,
                    patrimonio_hoy_clp = ?, cuotas_origen = ?, vc_origen = ?,
                    cuotas_destino_hoy = ?, cuotas_destino_t4_base = ?,
                    patrimonio_t4_base_clp = ?, patrimonio_t4_pes_clp = ?, patrimonio_t4_opt_clp = ?,
                    veredicto = ?
                WHERE id = ?;
                """,
                vals + (reg_id,),
            )
        else:
            cur = conn.execute(
                """
                INSERT INTO registro_cambios_fondo (
                    fecha_solicitud, fecha_materializacion_t4, tipo, afp,
                    fondo_origen, fondo_destino, pct_cambio,
                    patrimonio_hoy_clp, cuotas_origen, vc_origen,
                    cuotas_destino_hoy, cuotas_destino_t4_base,
                    patrimonio_t4_base_clp, patrimonio_t4_pes_clp, patrimonio_t4_opt_clp,
                    veredicto
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?);
                """,
                vals,
            )
            reg_id = cur.lastrowid

        # Autoconfigurar Mi Inversión con el nuevo fondo y cuotas simuladas (para seguimiento diario T+4)
        if pct_c >= 99.9 and cuotas_t4_base > 0:
            conn.execute(
                """
                UPDATE mi_inversion
                SET afp = ?, fondo = ?, cuotas_fijas = ?, updated_at = datetime('now')
                WHERE tipo = ?;
                """,
                (afp_c, fd_c, round(cuotas_t4_base, 2), tipo_c),
            )
        conn.commit()

    if pct_c >= 99.9 and cuotas_t4_base > 0:
        sincronizar_historial_inversion(tipo=tipo_c, db_path=db_path)

    return {"ok": True, "id": reg_id, "fecha_solicitud": ahora_cl}


def listar_registro_cambios_fondo(limit: int = 100, db_path=None) -> List[Dict[str, Any]]:
    from src.database import get_db_connection

    kwargs = {"db_path": db_path} if db_path else {}
    with get_db_connection(**kwargs) as conn:
        _ensure_registro_cambios_table(conn)
        rows = conn.execute(
            "SELECT * FROM registro_cambios_fondo ORDER BY id DESC LIMIT ?;",
            (max(1, min(500, int(limit))),),
        ).fetchall()
        return [dict(r) for r in rows]
