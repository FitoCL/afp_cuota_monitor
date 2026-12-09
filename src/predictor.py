import math
import time
import logging
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timedelta, date
from typing import Dict, Any, List, Optional, Tuple
from zoneinfo import ZoneInfo
import requests

from src.database import get_db_connection

logger = logging.getLogger("afp_predictor")

CHILE_TZ = ZoneInfo("America/Santiago")
NY_TZ = ZoneInfo("America/New_York")


def estado_mercado_eeuu(ahora: Optional[datetime] = None) -> Dict[str, Any]:
    """
    Calcula automáticamente el régimen horario (Verano CL Δ+2h, Invierno CL Δ0h o Transición Δ+1h)
    y las sesiones de Wall Street (Pre-market, Regular, After-market) + Bolsa de Santiago en hora de Chile.
    """
    now_cl = (ahora or datetime.now(CHILE_TZ)).astimezone(CHILE_TZ)
    now_ny = now_cl.astimezone(NY_TZ)

    off_cl = now_cl.utcoffset().total_seconds() if now_cl.utcoffset() else 0
    off_ny = now_ny.utcoffset().total_seconds() if now_ny.utcoffset() else 0
    diff_h = int(round((off_cl - off_ny) / 3600))
    if diff_h >= 2:
        regimen = "Horario Verano CL (Δ +2h vs NY)"
    elif diff_h <= 0:
        regimen = "Horario Invierno CL (Δ 0h vs NY)"
    else:
        regimen = "Transición CL/EE.UU. (Δ +1h vs NY)"

    pre_ny = now_ny.replace(hour=4, minute=0, second=0, microsecond=0)
    ap_ny = now_ny.replace(hour=9, minute=30, second=0, microsecond=0)
    ci_ny = now_ny.replace(hour=16, minute=0, second=0, microsecond=0)
    aft_ny = now_ny.replace(hour=20, minute=0, second=0, microsecond=0)

    es_habil_ny = now_ny.weekday() < 5
    if not es_habil_ny:
        sesion_eeuu = "Cerrado"
    elif pre_ny <= now_ny < ap_ny:
        sesion_eeuu = "Pre-market"
    elif ap_ny <= now_ny <= ci_ny:
        sesion_eeuu = "Mercado Regular"
    elif ci_ny < now_ny <= aft_ny:
        sesion_eeuu = "After-market"
    else:
        sesion_eeuu = "Cerrado"

    # Bolsa de Santiago (09:05–15:50 sesión continua; 15:50–16:05 cierre/subasta)
    es_habil_cl = es_dia_habil_cl(now_cl.date())
    hm_cl = now_cl.hour * 60 + now_cl.minute
    if not es_habil_cl:
        bolsa_stgo = "Cerrada"
    elif 9 * 60 + 5 <= hm_cl <= 15 * 60 + 50:
        bolsa_stgo = "Abierta (09:05–15:50)"
    elif 15 * 60 + 50 < hm_cl <= 16 * 60 + 5:
        bolsa_stgo = "Cierre (15:50–16:05)"
    else:
        bolsa_stgo = "Cerrada"

    return {
        "regimen_horario": regimen,
        "diferencia_horas": diff_h,
        "sesion_eeuu": sesion_eeuu,
        "en_rueda_regular": sesion_eeuu == "Mercado Regular",
        "ventana_premarket_cl": f"{pre_ny.astimezone(CHILE_TZ).strftime('%H:%M')}–{ap_ny.astimezone(CHILE_TZ).strftime('%H:%M')} CL",
        "ventana_cl": f"{ap_ny.astimezone(CHILE_TZ).strftime('%H:%M')}–{ci_ny.astimezone(CHILE_TZ).strftime('%H:%M')} CL",
        "ventana_aftermarket_cl": f"{ci_ny.astimezone(CHILE_TZ).strftime('%H:%M')}–{aft_ny.astimezone(CHILE_TZ).strftime('%H:%M')} CL",
        "bolsa_santiago": bolsa_stgo,
        "estado_texto": f"EE.UU.: {sesion_eeuu}",
    }

# Feriados fijos principales de Chile (MM-DD) para cálculo más realista de T+4 días hábiles
FERIADOS_FIJOS_CL = {
    "01-01", "05-01", "05-21", "06-20", "07-16",
    "08-15", "09-18", "09-19", "10-31", "11-01", "12-08", "12-25"
}

# Ponderaciones oficiales/referenciales de cartera de Multifondos Chile (SP)
CARTERAS_MULTIFONDOS = {
    "A": {
        "nombre": "Fondo A (Más Riesgoso)",
        "rv_ext": 0.65,
        "rv_nac": 0.15,
        "rf_ext": 0.05,
        "rf_nac": 0.15,
        "fx_exp": 0.45,
        "duracion_rf": 4.5,
        "nivel_riesgo": 5
    },
    "B": {
        "nombre": "Fondo B (Riesgoso)",
        "rv_ext": 0.48,
        "rv_nac": 0.12,
        "rf_ext": 0.08,
        "rf_nac": 0.32,
        "fx_exp": 0.32,
        "duracion_rf": 5.0,
        "nivel_riesgo": 4
    },
    "C": {
        "nombre": "Fondo C (Intermedio)",
        "rv_ext": 0.30,
        "rv_nac": 0.10,
        "rf_ext": 0.10,
        "rf_nac": 0.50,
        "fx_exp": 0.20,
        "duracion_rf": 5.8,
        "nivel_riesgo": 3
    },
    "D": {
        "nombre": "Fondo D (Conservador)",
        "rv_ext": 0.14,
        "rv_nac": 0.06,
        "rf_ext": 0.10,
        "rf_nac": 0.70,
        "fx_exp": 0.10,
        "duracion_rf": 6.2,
        "nivel_riesgo": 2
    },
    "E": {
        "nombre": "Fondo E (Más Conservador)",
        "rv_ext": 0.03,
        "rv_nac": 0.02,
        "rf_ext": 0.05,
        "rf_nac": 0.90,
        "fx_exp": 0.03,
        "duracion_rf": 6.8,
        "nivel_riesgo": 1
    }
}

SIMBOLOS_MERCADO = {
    "ACWI": ("Renta Variable Global (ACWI)", "ACWI"),
    "SP500": ("S&P 500 (EE.UU.)", "%5EGSPC"),
    "DOWJONES": ("Dow Jones Industrial (^DJI)", "%5EDJI"),
    "ECH": ("Bolsa Chile (ECH ETF)", "ECH"),
    "USDCLP": ("Dólar Observado (USD/CLP)", "CLP%3DX"),
    "TLT": ("Renta Fija Global (Bonos 20Y)", "TLT"),
    "US10Y": ("Tasa Bono Tesoro 10Y (%)", "%5ETNX"),
    "VIX": ("Índice de Miedo / Volatilidad (^VIX)", "%5EVIX"),
    "ORO": ("Oro Refugio Geopolítico (GC=F)", "GC%3DF"),
    "BRENT": ("Petróleo Brent / Energía (BZ=F)", "BZ%3DF"),
    "COBRE": ("Cobre Referencia Chile (HG=F)", "HG%3DF"),
    "HYG": ("Crédito Corporativo High Yield (HYG)", "HYG"),
    "DXY": ("Índice Dólar Global (DXY)", "DX-Y.NYB"),
}

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"
}

_MARKET_CACHE: Dict[str, Any] = {"ts": 0, "data": None}
CACHE_TTL_SECONDS = 55

_NEWS_CACHE: Dict[str, Any] = {"ts": 0, "data": None}
NEWS_TTL_SECONDS = 300

_FX_CUTOFF_CACHE: Dict[str, Any] = {"ts": 0, "data": None}
FX_CUTOFF_TTL_SECONDS = 120


def _solve_ridge(X: List[List[float]], y: List[float], alpha: float = 2.0) -> Tuple[List[float], float, float]:
    """
    Resuelve Ridge Regression cerrada: w = (X^T X + alpha*I)^-1 X^T y en Python puro.
    La primera columna de X es intercepto (1.0) y no se penaliza con alpha.
    Retorna (coeficientes, R2, MAE).
    """
    n = len(y)
    p = len(X[0]) if n > 0 else 0
    if n < 10 or p == 0:
        return [0.0] * p, 0.0, 0.0

    # Construir A = X^T X + alpha*I y b = X^T y
    A = [[0.0] * p for _ in range(p)]
    b = [0.0] * p
    for i in range(n):
        row = X[i]
        yi = y[i]
        for j in range(p):
            b[j] += row[j] * yi
            for k in range(p):
                A[j][k] += row[j] * row[k]
    for j in range(1, p):
        A[j][j] += alpha

    # Eliminación Gaussiana con pivoteo parcial
    aug = [A[j][:] + [b[j]] for j in range(p)]
    for col in range(p):
        piv = max(range(col, p), key=lambda r: abs(aug[r][col]))
        aug[col], aug[piv] = aug[piv], aug[col]
        denom = aug[col][col]
        if abs(denom) < 1e-12:
            denom = 1e-12
        for k in range(col, p + 1):
            aug[col][k] /= denom
        for r in range(p):
            if r != col:
                factor = aug[r][col]
                for k in range(col, p + 1):
                    aug[r][k] -= factor * aug[col][k]

    w = [aug[j][p] for j in range(p)]
    y_mean = sum(y) / n
    ss_tot = sum((yi - y_mean) ** 2 for yi in y)
    preds = [sum(w[j] * X[i][j] for j in range(p)) for i in range(n)]
    ss_res = sum((y[i] - preds[i]) ** 2 for i in range(n))
    mae = sum(abs(y[i] - preds[i]) for i in range(n)) / n
    r2 = 1.0 - (ss_res / ss_tot) if ss_tot > 1e-12 else 0.0
    return w, round(max(0.0, min(0.99, r2)), 3), round(mae, 3)


def obtener_corte_dolar_1330(db_path=None) -> Dict[str, Any]:
    """
    Obtiene el Dólar Observado oficial del Banco Central (vía mindicador.cl) y la serie
    intradía horaria CLP=X para congelar el corte cambiario a las 13:30 hrs (Chile) en el Nowcast T
    y aislar la deriva cambiaria de la tarde como anticipo preliminar T+1.
    """
    now_ts = time.time()
    if _FX_CUTOFF_CACHE["data"] and (now_ts - _FX_CUTOFF_CACHE["ts"] < FX_CUTOFF_TTL_SECONDS):
        return _FX_CUTOFF_CACHE["data"]

    ahora_cl = datetime.now(CHILE_TZ)
    hoy_str = ahora_cl.strftime("%Y-%m-%d")
    hora_min = ahora_cl.hour * 60 + ahora_cl.minute
    corte_pasado = (ahora_cl.weekday() < 5) and (hora_min >= 13 * 60 + 30)

    corte_hoy = None
    cierre_prev = None
    fuente = "Yahoo Spot"
    drift_tarde_pct = 0.0
    valor_spot = None

    # 1. Consultar Dólar Observado oficial (Banco Central vía mindicador.cl)
    try:
        r_bc = requests.get("https://mindicador.cl/api/dolar", headers=HEADERS, timeout=4)
        if r_bc.status_code == 200:
            serie_bc = r_bc.json().get("serie", [])
            if len(serie_bc) >= 2:
                f0 = serie_bc[0]["fecha"][:10]
                v0 = float(serie_bc[0]["valor"])
                v1 = float(serie_bc[1]["valor"])
                if f0 >= hoy_str:
                    corte_hoy = v0
                    cierre_prev = v1
                    fuente = "Banco Central (Dólar Observado)"
                else:
                    cierre_prev = v0
    except Exception:
        pass

    # 2. Consultar intradía 1h de CLP=X para el corte 13:30 de hoy y spot actual
    try:
        r_fx = requests.get("https://query1.finance.yahoo.com/v8/finance/chart/CLP%3DX?range=5d&interval=1h", headers=HEADERS, timeout=5)
        if r_fx.status_code == 200:
            res = r_fx.json()["chart"]["result"][0]
            ts_list = res.get("timestamp", [])
            cls_list = res["indicators"]["quote"][0].get("close", [])
            pts = [
                (datetime.fromtimestamp(ts, CHILE_TZ), float(c))
                for ts, c in zip(ts_list, cls_list) if c is not None and math.isfinite(c)
            ]
            if pts:
                valor_spot = round(pts[-1][1], 2)
                # Buscar barra <= 13:35 hrs de hoy
                if corte_hoy is None:
                    pts_hoy_pre = [c for dt, c in pts if dt.strftime("%Y-%m-%d") == hoy_str and (dt.hour * 60 + dt.minute) <= 13 * 60 + 35]
                    if pts_hoy_pre:
                        corte_hoy = round(pts_hoy_pre[-1], 2)
                        fuente = "Corte Intradía 13:30 (CLP=X)"
                    elif not corte_pasado:
                        corte_hoy = valor_spot
                        fuente = "Spot Pre-Corte (CLP=X)"
                if cierre_prev is None:
                    pts_prev = [c for dt, c in pts if dt.strftime("%Y-%m-%d") < hoy_str]
                    if pts_prev:
                        cierre_prev = round(pts_prev[-1], 2)
    except Exception:
        pass

    var_corte_pct = None
    if corte_hoy and cierre_prev and cierre_prev > 0:
        var_corte_pct = round(((corte_hoy - cierre_prev) / cierre_prev) * 100.0, 3)

    if corte_hoy and valor_spot and corte_pasado and corte_hoy > 0:
        drift_tarde_pct = round(((valor_spot - corte_hoy) / corte_hoy) * 100.0, 3)

    if corte_hoy:
        try:
            kwargs = {"db_path": db_path} if db_path else {}
            with get_db_connection(**kwargs) as conn:
                conn.execute("""
                    INSERT INTO dolar_corte_diario (fecha, valor_corte_1330, valor_cierre_anterior, var_corte_pct, fuente, updated_at)
                    VALUES (?, ?, ?, ?, ?, datetime('now'))
                    ON CONFLICT(fecha) DO UPDATE SET
                        valor_corte_1330 = excluded.valor_corte_1330,
                        valor_cierre_anterior = COALESCE(excluded.valor_cierre_anterior, dolar_corte_diario.valor_cierre_anterior),
                        var_corte_pct = COALESCE(excluded.var_corte_pct, dolar_corte_diario.var_corte_pct),
                        fuente = excluded.fuente,
                        updated_at = datetime('now');
                """, (hoy_str, corte_hoy, cierre_prev, var_corte_pct, fuente))
                conn.commit()
        except Exception:
            pass

    res_fx = {
        "fecha": hoy_str,
        "corte_1330_activo": corte_pasado,
        "valor_corte_1330": corte_hoy,
        "valor_cierre_anterior": cierre_prev,
        "valor_spot": valor_spot,
        "var_corte_pct": var_corte_pct,
        "drift_tarde_pct": drift_tarde_pct,
        "fuente": fuente
    }
    _FX_CUTOFF_CACHE["ts"] = now_ts
    _FX_CUTOFF_CACHE["data"] = res_fx
    return res_fx


def calibrar_betas_ridge(
    fondo: str = "A",
    afp: Optional[str] = None,
    force: bool = False,
    db_path=None
) -> Dict[str, Any]:
    """
    Calibra los coeficientes beta reales de sensibilidad de cada Multifondo/AFP mediante
    Regresión Ridge contra el historial diario guardado en SQLite (últimos ~6 meses),
    probando alineación temporal óptima (Lag 0 vs Lag 1) para absorber cobertura cambiaria real.
    """
    fondo_up = (fondo or "A").upper()
    afp_key = afp.strip().upper() if (afp and afp.strip().upper() != "PROMEDIO") else "PROMEDIO"
    perfil = CARTERAS_MULTIFONDOS.get(fondo_up, CARTERAS_MULTIFONDOS["B"])

    # Verificar caché en SQLite (< 6 horas) salvo que force=True
    kwargs = {"db_path": db_path} if db_path else {}
    if not force:
        try:
            with get_db_connection(**kwargs) as conn:
                cached = conn.execute(
                    "SELECT * FROM calibracion_betas WHERE fondo = ? AND afp = ? AND updated_at >= datetime('now', '-6 hours');",
                    (fondo_up, afp_key)
                ).fetchone()
                if cached:
                    return {
                        "fondo": fondo_up,
                        "afp": afp_key,
                        "modelo": "Ridge SQLite",
                        "beta_rv_ext": round(cached["beta_rv_ext"], 3),
                        "beta_rv_nac": round(cached["beta_rv_nac"], 3),
                        "beta_rf_ext": round(cached["beta_rf_ext"], 3),
                        "beta_fx": round(cached["beta_fx"], 3),
                        "r2_score": round(cached["r2_score"], 3),
                        "mae_pct": round(cached["mae_pct"], 3),
                        "n_muestras": cached["n_muestras"],
                        "lag_optimo": cached["lag_optimo"]
                    }
        except Exception:
            pass

    fallback = {
        "fondo": fondo_up,
        "afp": afp_key,
        "modelo": "Estructural SP",
        "beta_rv_ext": perfil["rv_ext"],
        "beta_rv_nac": perfil["rv_nac"],
        "beta_rf_ext": round(perfil["rf_ext"] + 0.38 * perfil["rf_nac"], 3),
        "beta_fx": perfil["fx_exp"],
        "r2_score": 0.0,
        "mae_pct": 0.0,
        "n_muestras": 0,
        "lag_optimo": 0
    }

    # Cargar serie histórica de retornos desde SQLite (solo días hábiles)
    try:
        with get_db_connection(**kwargs) as conn:
            if afp_key == "PROMEDIO":
                rows = conn.execute("""
                    SELECT fecha, AVG(valor_cuota) as vc
                    FROM valores_cuota
                    WHERE fondo = ? AND strftime('%w', fecha) NOT IN ('0', '6')
                    GROUP BY fecha ORDER BY fecha DESC LIMIT 135;
                """, (fondo_up,)).fetchall()
            else:
                rows = conn.execute("""
                    SELECT fecha, valor_cuota as vc
                    FROM valores_cuota
                    WHERE fondo = ? AND afp = ? AND strftime('%w', fecha) NOT IN ('0', '6')
                    ORDER BY fecha DESC LIMIT 135;
                """, (fondo_up, afp_key)).fetchall()
        if len(rows) < 35:
            return fallback
        rows = list(reversed(rows))
        sp_ret = {
            rows[i]["fecha"]: ((rows[i]["vc"] - rows[i - 1]["vc"]) / rows[i - 1]["vc"]) * 100.0
            for i in range(1, len(rows)) if rows[i - 1]["vc"] > 0
        }
    except Exception:
        return fallback

    # Descargar 6m de ACWI, ECH, TLT, CLP=X en paralelo
    syms_reg = {"ACWI": "ACWI", "ECH": "ECH", "TLT": "TLT", "FX": "CLP%3DX"}
    mkt_ret: Dict[str, Dict[str, float]] = {}
    mkt_dates_map: Dict[str, List[str]] = {}
    with ThreadPoolExecutor(max_workers=4) as pool:
        futs = {pool.submit(_fetch_yahoo_series, sym, "6mo"): k for k, sym in syms_reg.items()}
        for fut in as_completed(futs):
            k = futs[fut]
            s = fut.result()
            if s:
                url = f"https://query1.finance.yahoo.com/v8/finance/chart/{syms_reg[k]}?range=6mo&interval=1d"
                try:
                    r = requests.get(url, headers=HEADERS, timeout=6).json()["chart"]["result"][0]
                    ts_l = r.get("timestamp", [])
                    cl_l = r["indicators"]["quote"][0].get("close", [])
                    val_p = [(ts, c) for ts, c in zip(ts_l, cl_l) if c is not None and math.isfinite(c)]
                    tz = CHILE_TZ if k == "FX" else ZoneInfo("America/New_York")
                    d_l = [datetime.fromtimestamp(x[0], tz).strftime("%Y-%m-%d") for x in val_p]
                    c_l = [x[1] for x in val_p]
                    mkt_ret[k] = {d_l[i]: ((c_l[i] - c_l[i - 1]) / c_l[i - 1]) * 100.0 for i in range(1, len(c_l)) if c_l[i - 1] > 0}
                    mkt_dates_map[k] = d_l[1:]
                except Exception:
                    pass

    if len(mkt_ret) < 4:
        return fallback

    # Evaluar Lag 0 (fecha_sp == fecha_mkt) vs Lag 1 (fecha_mkt inmediata anterior < fecha_sp)
    sp_dates = sorted(sp_ret.keys())
    acwi_dates = mkt_dates_map.get("ACWI", [])
    best_model = None

    for lag in (0, 1):
        X, y = [], []
        for idx_sp, d_sp in enumerate(sp_dates):
            if lag == 0:
                d_m = d_sp
            else:
                d_m = sp_dates[idx_sp - 1] if idx_sp > 0 else None
            if not d_m:
                continue
            r_acwi = mkt_ret["ACWI"].get(d_m)
            r_ech = mkt_ret["ECH"].get(d_m)
            r_tlt = mkt_ret["TLT"].get(d_m)
            r_fx = mkt_ret["FX"].get(d_m)
            if None in (r_acwi, r_ech, r_tlt, r_fx):
                continue
            # Renta variable local Proxy en CLP = r_ech + r_fx (pero como r_fx ya es predictor separado, usar r_ech en USD para evitar colinealidad pura)
            X.append([1.0, r_acwi, r_ech, r_tlt, r_fx])
            y.append(sp_ret[d_sp])

        if len(y) >= 25:
            w, r2, mae = _solve_ridge(X, y, alpha=2.5)
            # Mantener pesos físicamente coherentes (>= 0 en RV y FX), mezclando suavemente con prior estructural si es extremo
            b_rv_ext = max(0.0, min(0.90, w[1]))
            b_rv_nac = max(0.0, min(0.45, w[2]))
            b_rf_ext = max(-0.20, min(0.95, w[3]))
            b_fx = max(0.0, min(0.75, w[4]))
            cand = {
                "fondo": fondo_up,
                "afp": afp_key,
                "modelo": "Ridge SQLite",
                "beta_rv_ext": round(b_rv_ext, 3),
                "beta_rv_nac": round(b_rv_nac, 3),
                "beta_rf_ext": round(b_rf_ext, 3),
                "beta_fx": round(b_fx, 3),
                "intercepto": round(w[0], 4),
                "r2_score": r2,
                "mae_pct": mae,
                "n_muestras": len(y),
                "lag_optimo": lag
            }
            if best_model is None or cand["r2_score"] > best_model["r2_score"]:
                best_model = cand

    if not best_model or best_model["r2_score"] < 0.08:
        return fallback

    try:
        with get_db_connection(**kwargs) as conn:
            conn.execute("""
                INSERT INTO calibracion_betas (
                    fondo, afp, beta_rv_ext, beta_rv_nac, beta_rf_ext, beta_fx,
                    intercepto, r2_score, mae_pct, n_muestras, lag_optimo, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, datetime('now'))
                ON CONFLICT(fondo, afp) DO UPDATE SET
                    beta_rv_ext = excluded.beta_rv_ext,
                    beta_rv_nac = excluded.beta_rv_nac,
                    beta_rf_ext = excluded.beta_rf_ext,
                    beta_fx = excluded.beta_fx,
                    intercepto = excluded.intercepto,
                    r2_score = excluded.r2_score,
                    mae_pct = excluded.mae_pct,
                    n_muestras = excluded.n_muestras,
                    lag_optimo = excluded.lag_optimo,
                    updated_at = datetime('now');
            """, (
                fondo_up, afp_key,
                best_model["beta_rv_ext"], best_model["beta_rv_nac"],
                best_model["beta_rf_ext"], best_model["beta_fx"],
                best_model["intercepto"], best_model["r2_score"],
                best_model["mae_pct"], best_model["n_muestras"], best_model["lag_optimo"]
            ))
            conn.commit()
    except Exception:
        pass

    return best_model


def es_dia_habil_cl(d: date) -> bool:
    if d.weekday() >= 5:
        return False
    if d.strftime("%m-%d") in FERIADOS_FIJOS_CL:
        return False
    return True


_RADAR_DAILY_LOCK: Dict[tuple, Dict[str, Any]] = {}


def _get_radar_daily_lock(fecha_iso: str, fondo: str) -> Optional[Dict[str, Any]]:
    key = (fecha_iso, fondo)
    if key in _RADAR_DAILY_LOCK:
        return _RADAR_DAILY_LOCK[key]
    try:
        with get_db_connection() as conn:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS radar_daily_lock (
                    fecha TEXT NOT NULL,
                    fondo TEXT NOT NULL,
                    accion TEXT NOT NULL,
                    urgencia TEXT NOT NULL,
                    fondo_sugerido TEXT NOT NULL,
                    titulo_alerta TEXT NOT NULL,
                    explicacion_t4 TEXT NOT NULL,
                    PRIMARY KEY (fecha, fondo)
                );
            """)
            row = conn.execute(
                "SELECT accion, urgencia, fondo_sugerido, titulo_alerta, explicacion_t4 FROM radar_daily_lock WHERE fecha = ? AND fondo = ?;",
                (fecha_iso, fondo),
            ).fetchone()
            if row:
                data = dict(row)
                _RADAR_DAILY_LOCK[key] = data
                return data
    except Exception:
        pass
    return None


def _save_radar_daily_lock(fecha_iso: str, fondo: str, data: Dict[str, Any]) -> None:
    _RADAR_DAILY_LOCK[(fecha_iso, fondo)] = data
    try:
        with get_db_connection() as conn:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS radar_daily_lock (
                    fecha TEXT NOT NULL,
                    fondo TEXT NOT NULL,
                    accion TEXT NOT NULL,
                    urgencia TEXT NOT NULL,
                    fondo_sugerido TEXT NOT NULL,
                    titulo_alerta TEXT NOT NULL,
                    explicacion_t4 TEXT NOT NULL,
                    PRIMARY KEY (fecha, fondo)
                );
            """)
            conn.execute("""
                INSERT INTO radar_daily_lock (fecha, fondo, accion, urgencia, fondo_sugerido, titulo_alerta, explicacion_t4)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(fecha, fondo) DO NOTHING;
            """, (fecha_iso, fondo, data["accion"], data["urgencia"], data["fondo_sugerido"], data["titulo_alerta"], data["explicacion_t4"]))
            conn.commit()
    except Exception:
        pass


def calcular_fecha_habil_futura(dias_habiles: int = 4, desde: Optional[date] = None) -> str:
    """Calcula la fecha exacta en que se materializa un cambio de fondo (T+4 días hábiles en Chile)."""
    cur = desde or datetime.now(CHILE_TZ).date()
    contados = 0
    while contados < dias_habiles:
        cur += timedelta(days=1)
        if es_dia_habil_cl(cur):
            contados += 1
    return cur.strftime("%Y-%m-%d")


def _fetch_yahoo_series(symbol: str, range_str: str = "1mo") -> Optional[Dict[str, Any]]:
    """Consulta serie diaria en Yahoo Finance y devuelve último valor, variaciones y tendencia."""
    url = f"https://query1.finance.yahoo.com/v8/finance/chart/{symbol}?range={range_str}&interval=1d"
    try:
        r = requests.get(url, headers=HEADERS, timeout=6)
        r.raise_for_status()
        res = r.json()["chart"]["result"][0]
        timestamps = res.get("timestamp", [])
        closes = res["indicators"]["quote"][0].get("close", [])
        valid = [(ts, c) for ts, c in zip(timestamps, closes) if c is not None and math.isfinite(c)]
        if len(valid) < 2:
            return None

        prev_ts, prev_c = valid[-2]
        last_ts, last_c = valid[-1]
        var_1d = ((last_c - prev_c) / prev_c) * 100 if prev_c else 0.0

        ref_5d = valid[-6][1] if len(valid) >= 6 else valid[0][1]
        var_5d = ((last_c - ref_5d) / ref_5d) * 100 if ref_5d else 0.0

        vals_all = [x[1] for x in valid]
        sma_5 = sum(vals_all[-5:]) / min(len(vals_all), 5)
        sma_20 = sum(vals_all[-20:]) / min(len(vals_all), 20)

        meta = res.get("meta", {})
        tz_name = "America/Santiago" if "CLP" in symbol.upper() else meta.get("exchangeTimezoneName", "America/New_York")
        try:
            tz = ZoneInfo(tz_name)
        except Exception:
            tz = CHILE_TZ

        return {
            "symbol": symbol.replace("%5E", "^").replace("%3D", "="),
            "precio": round(last_c, 4),
            "prev_cierre": round(prev_c, 4),
            "var_1d_pct": round(var_1d, 3),
            "var_5d_pct": round(var_5d, 3),
            "sma_5": round(sma_5, 4),
            "sma_20": round(sma_20, 4),
            "tendencia_alcista": sma_5 >= sma_20,
            "fecha": datetime.fromtimestamp(last_ts, tz).strftime("%Y-%m-%d"),
            "closes": [round(x[1], 4) for x in valid[-30:]],
            "fechas": [datetime.fromtimestamp(x[0], tz).strftime("%Y-%m-%d") for x in valid[-30:]]
        }
    except Exception as e:
        logger.warning(f"No se pudo obtener {symbol}: {e}")
        return None


def get_factores_mercado_en_vivo(force_refresh: bool = False) -> Dict[str, Any]:
    """
    Obtiene en paralelo los proxies financieros, macroeconómicos y de riesgo geopolítico:
    ACWI, S&P 500, Dow Jones, ECH, USD/CLP, TLT, US10Y + VIX, Oro, Petróleo Brent, Cobre, HYG y DXY.
    """
    now = time.time()
    if not force_refresh and _MARKET_CACHE["data"] and (now - _MARKET_CACHE["ts"] < CACHE_TTL_SECONDS):
        return _MARKET_CACHE["data"]

    resultados: Dict[str, Any] = {}
    with ThreadPoolExecutor(max_workers=8) as pool:
        fut_map = {
            pool.submit(_fetch_yahoo_series, sym, "1mo"): (key, label)
            for key, (label, sym) in SIMBOLOS_MERCADO.items()
        }
        for fut in as_completed(fut_map):
            key, label = fut_map[fut]
            try:
                serie = fut.result()
                if serie:
                    serie["nombre"] = label
                    resultados[key] = serie
            except Exception as e:
                logger.warning(f"Error procesando {key}: {e}")

    # Calcular proxy de Bolsa Chile en CLP (ECH_USD * USDCLP)
    if "ECH" in resultados and "USDCLP" in resultados:
        ech_1d = resultados["ECH"]["var_1d_pct"] / 100.0
        fx_1d = resultados["USDCLP"]["var_1d_pct"] / 100.0
        ech_clp_1d = ((1 + ech_1d) * (1 + fx_1d) - 1) * 100.0
        fx_map = dict(zip(resultados["USDCLP"].get("fechas", []), resultados["USDCLP"].get("closes", [])))
        last_fx = resultados["USDCLP"]["precio"]
        chile_fechas = []
        chile_closes = []
        for f_d, c_ech in zip(resultados["ECH"].get("fechas", []), resultados["ECH"].get("closes", [])):
            fx_v = fx_map.get(f_d, last_fx)
            chile_fechas.append(f_d)
            chile_closes.append(round(c_ech * fx_v, 2))
        sma5_cl = sum(chile_closes[-5:]) / min(len(chile_closes), 5) if chile_closes else 0
        sma20_cl = sum(chile_closes[-20:]) / min(len(chile_closes), 20) if chile_closes else 0
        resultados["CHILE_CLP"] = {
            "nombre": "Bolsa Local Proxy (CLP)",
            "symbol": "ECH*CLP",
            "precio": round(resultados["ECH"]["precio"] * resultados["USDCLP"]["precio"], 2),
            "var_1d_pct": round(ech_clp_1d, 3),
            "var_5d_pct": round(resultados["ECH"]["var_5d_pct"] + resultados["USDCLP"]["var_5d_pct"], 3),
            "sma_5": round(sma5_cl, 2),
            "sma_20": round(sma20_cl, 2),
            "tendencia_alcista": sma5_cl >= sma20_cl,
            "fecha": resultados["ECH"]["fecha"],
            "fechas": chile_fechas,
            "closes": chile_closes
        }

    payload = {
        "fuente": "Yahoo Finance (Proxies Globales, Riesgo & Commodities)",
        "actualizado_en": datetime.now(CHILE_TZ).strftime("%Y-%m-%d %H:%M:%S"),
        "factores": resultados
    }
    if resultados:
        _MARKET_CACHE["ts"] = now
        _MARKET_CACHE["data"] = payload
    return payload


def obtener_pulso_noticias_riesgo(force_refresh: bool = False) -> Dict[str, Any]:
    """
    Analiza en vivo titulares financieros y geopolíticos globales/locales vía RSS público
    para detectar conflictos externos, alertas de bancos centrales, caídas bursátiles o rallies.
    """
    now = time.time()
    if not force_refresh and _NEWS_CACHE["data"] and (now - _NEWS_CACHE["ts"] < NEWS_TTL_SECONDS):
        return _NEWS_CACHE["data"]

    rss_url = (
        "https://news.google.com/rss/search?"
        "q=(Wall+Street+OR+bolsas+OR+Fed+OR+tasas+OR+guerra+OR+conflicto+OR+aranceles+OR+petroleo+OR+recesion+OR+dolar+Chile)+when:2d"
        "&hl=es-419&gl=CL&ceid=CL:es-419"
    )

    kw_riesgo_alto = [
        "guerra", "conflicto", "ataque", "misiles", "escalada", "crisis", "desplome",
        "pánico", "panico", "crash", "recesión", "recesion", "quiebra", "emergencia",
        "sanciones", "bloqueo"
    ]
    kw_riesgo_medio = [
        "caída", "caida", "baja", "retroceso", "inflación", "inflacion", "sube tasas",
        "subir tasas", "aranceles", "tensión", "tension", "advertencia", "alerta",
        "temor", "incertidumbre", "pierde", "déficit", "deuda"
    ]
    kw_positivo = [
        "rally", "repunte", "alza", "máximo", "maximo", "recorte de tasas", "baja tasas",
        "acuerdo", "tregua", "crecimiento", "optimismo", "recuperación", "recuperacion", "avanza"
    ]

    titulares_analizados: List[Dict[str, Any]] = []
    puntos_riesgo = 0
    puntos_alivio = 0

    try:
        resp = requests.get(rss_url, headers=HEADERS, timeout=6)
        resp.raise_for_status()
        root = ET.fromstring(resp.content)
        items = root.findall(".//item")[:14]

        for it in items:
            raw_title = (it.findtext("title") or "").strip()
            link = (it.findtext("link") or "").strip()
            pub_date = (it.findtext("pubDate") or "").strip()
            if not raw_title:
                continue

            # Separar fuente al final del título ("Titular - Fuente")
            partes = raw_title.rsplit(" - ", 1)
            titulo = partes[0].strip()
            fuente = partes[1].strip() if len(partes) > 1 else "Prensa Financiera"
            low = titulo.lower()

            impacto = "NEUTRO"
            peso = 0
            if any(k in low for k in kw_riesgo_alto):
                impacto = "RIESGO_GEOPOLITICO_ALTO"
                puntos_riesgo += 14
                peso = 3
            elif any(k in low for k in kw_riesgo_medio):
                impacto = "CAUTELA_MACRO"
                puntos_riesgo += 7
                peso = 2
            elif any(k in low for k in kw_positivo):
                impacto = "VIENTO_A_FAVOR"
                puntos_alivio += 6
                peso = 1

            titulares_analizados.append({
                "titulo": titulo,
                "fuente": fuente,
                "fecha_pub": pub_date[:22],
                "impacto": impacto,
                "peso": peso,
                "url": link
            })

        # Ordenar priorizando titulares con impacto detectado
        titulares_analizados.sort(key=lambda x: x["peso"], reverse=True)
    except Exception as e:
        logger.warning(f"No se pudo consultar RSS geopolítico/financiero: {e}")

    # Score de riesgo noticioso acotado entre 15 y 95 (base neutral = 40)
    raw_score = 40 + puntos_riesgo - int(puntos_alivio * 0.7)
    news_score = max(10, min(95, raw_score))

    if news_score >= 68:
        sesgo = "ALERTA GEOPOLÍTICA / MACRO ALTA"
    elif news_score >= 50:
        sesgo = "CAUTELA EN TITULARES GLOBALES"
    elif news_score <= 32:
        sesgo = "CLIMA NOTICIOSO FAVORABLE"
    else:
        sesgo = " FLUJO NOTICIOSO MODERADO".strip()

    resultado = {
        "actualizado_en": datetime.now(CHILE_TZ).strftime("%d-%m-%Y %H:%M"),
        "news_risk_score": news_score,
        "sesgo_noticias": sesgo,
        "titulares": titulares_analizados[:6]
    }
    _NEWS_CACHE["ts"] = now
    _NEWS_CACHE["data"] = resultado
    return resultado


def analizar_tendencia_cuota(fondo: str = "A", db_path=None) -> Dict[str, Any]:
    """
    Calcula indicadores técnicos cuantitativos sobre la serie histórica de cuotas promedio del fondo
    (solo días hábiles lun-vie para no distorsionar volatilidad ni RSI con fines de semana planos).
    """
    kwargs = {"db_path": db_path} if db_path else {}
    with get_db_connection(**kwargs) as conn:
        rows = conn.execute("""
            SELECT fecha, AVG(valor_cuota) as cuota_prom
            FROM valores_cuota
            WHERE fondo = ? AND strftime('%w', fecha) NOT IN ('0', '6')
            GROUP BY fecha
            ORDER BY fecha DESC
            LIMIT 65;
        """, (fondo,)).fetchall()

    if len(rows) < 15:
        return {"error": "Datos insuficientes para análisis técnico"}

    rows = list(reversed(rows))
    fechas = [r["fecha"] for r in rows]
    precios = [r["cuota_prom"] for r in rows]

    retornos = [((precios[i] - precios[i - 1]) / precios[i - 1]) * 100 for i in range(1, len(precios))]

    ultimo_precio = precios[-1]
    sma_5 = sum(precios[-5:]) / 5
    sma_20 = sum(precios[-20:]) / 20
    sma_60 = sum(precios) / len(precios)
    max_60 = max(precios)
    min_60 = min(precios)
    drawdown_pct = ((ultimo_precio - max_60) / max_60) * 100
    dist_sma20_pct = ((ultimo_precio - sma_20) / sma_20) * 100 if sma_20 else 0.0

    ret_20 = retornos[-20:]
    mean_r = sum(ret_20) / len(ret_20)
    var_r = sum((r - mean_r) ** 2 for r in ret_20) / max(len(ret_20) - 1, 1)
    vol_diaria = math.sqrt(var_r)
    vol_anual = vol_diaria * math.sqrt(252)
    var_95_diario = -1.645 * vol_diaria

    ret_14 = retornos[-14:]
    ganancias = [r for r in ret_14 if r > 0]
    perdidas = [abs(r) for r in ret_14 if r < 0]
    avg_gain = sum(ganancias) / 14
    avg_loss = sum(perdidas) / 14
    rsi = 100.0 if avg_loss == 0 else (100 - (100 / (1 + (avg_gain / avg_loss))))

    cruce_alcista = sma_5 > sma_20
    mom_5d = ((ultimo_precio - precios[-6]) / precios[-6]) * 100 if len(precios) >= 6 else 0.0
    mom_20d = ((ultimo_precio - precios[-21]) / precios[-21]) * 100 if len(precios) >= 21 else 0.0

    return {
        "ultima_fecha_sp": fechas[-1],
        "cuota_promedio": round(ultimo_precio, 2),
        "max_60d": round(max_60, 2),
        "min_60d": round(min_60, 2),
        "sma_5": round(sma_5, 2),
        "sma_20": round(sma_20, 2),
        "sma_60": round(sma_60, 2),
        "dist_sma20_pct": round(dist_sma20_pct, 2),
        "tendencia_tecnica": "Alcista (SMA5 > SMA20)" if cruce_alcista else "Bajista (SMA5 < SMA20)",
        "cruce_alcista": cruce_alcista,
        "rsi_14": round(rsi, 1),
        "momentum_5d_pct": round(mom_5d, 2),
        "momentum_20d_pct": round(mom_20d, 2),
        "volatilidad_diaria_pct": round(vol_diaria, 3),
        "volatilidad_anual_pct": round(vol_anual, 2),
        "var_95_diario_pct": round(var_95_diario, 3),
        "drawdown_desde_max_pct": round(drawdown_pct, 2),
        "retornos_recientes": [round(r, 3) for r in retornos[-10:]]
    }


def _retorno_ventana_desfase(factor_obj: Dict[str, Any], ultima_fecha_sp: Optional[str]) -> float:
    """
    Calcula la variación acumulada aún no reflejada en el valor cuota SP (hasta máx 2 sesiones hábiles
    posteriores a ultima_fecha_sp). Si no hay barras más nuevas, usa var_1d_pct.
    """
    if not factor_obj:
        return 0.0
    fechas = factor_obj.get("fechas") or []
    closes = factor_obj.get("closes") or []
    if not ultima_fecha_sp or len(fechas) < 2 or len(fechas) != len(closes):
        return float(factor_obj.get("var_1d_pct", 0.0))

    posteriores = [i for i, f in enumerate(fechas) if f > ultima_fecha_sp]
    if not posteriores:
        return float(factor_obj.get("var_1d_pct", 0.0))

    # Limitar a máximo 2 sesiones hábiles (desfase normativo SP T+1 / T+2)
    posteriores = posteriores[-2:]
    base_idx = max(0, posteriores[0] - 1)
    base_val = closes[base_idx]
    last_val = closes[posteriores[-1]]
    if base_val and base_val > 0:
        return ((last_val - base_val) / base_val) * 100.0
    return float(factor_obj.get("var_1d_pct", 0.0))


def estimar_nowcast_fondo(
    fondo: str,
    factores: Dict[str, Any],
    shock_rv_ext: Optional[float] = None,
    shock_rv_nac: Optional[float] = None,
    shock_usdclp: Optional[float] = None,
    shock_tasa_pb: Optional[float] = None,
    db_path=None
) -> Dict[str, Any]:
    """
    Estima la variación esperada para el próximo cierre SP utilizando:
    - Coeficientes Beta reales calibrados vía Ridge Regression sobre SQLite (o pesos estructurales fallback).
    - Corte de Dólar Observado a las 13:30 hrs (congelado para T, deriva post-13:30 aislada).
    """
    perfil = CARTERAS_MULTIFONDOS[fondo]
    tecnico = analizar_tendencia_cuota(fondo, db_path=db_path)
    ultima_sp = tecnico.get("ultima_fecha_sp")
    cal = calibrar_betas_ridge(fondo=fondo, afp="PROMEDIO", force=False, db_path=db_path)
    corte_fx = obtener_corte_dolar_1330(db_path=db_path)

    f_map = factores.get("factores", {})
    real_acwi = _retorno_ventana_desfase(f_map.get("ACWI", {}), ultima_sp)
    real_sp500 = _retorno_ventana_desfase(f_map.get("SP500", {}), ultima_sp)
    real_dji = _retorno_ventana_desfase(f_map.get("DOWJONES", {}), ultima_sp)
    real_ech_usd = _retorno_ventana_desfase(f_map.get("ECH", {}), ultima_sp)
    real_ech_clp = _retorno_ventana_desfase(f_map.get("CHILE_CLP", {}), ultima_sp)
    real_usdclp_spot = _retorno_ventana_desfase(f_map.get("USDCLP", {}), ultima_sp)

    # Si pasó el corte de 13:30 hrs y tenemos Dólar Observado oficial / corte 13:30 del día, usarlo para T
    real_usdclp = real_usdclp_spot
    if corte_fx.get("corte_1330_activo") and corte_fx.get("var_corte_pct") is not None:
        real_usdclp = float(corte_fx["var_corte_pct"])

    real_tlt = _retorno_ventana_desfase(f_map.get("TLT", {}), ultima_sp)
    vix_lvl = f_map.get("VIX", {}).get("precio", 18.0)

    rv_ext_basket = (0.55 * real_acwi) + (0.30 * real_sp500) + (0.15 * real_dji)

    var_rv_ext = shock_rv_ext if shock_rv_ext is not None else rv_ext_basket
    # Si usamos betas Ridge calibrados, ECH viene en USD (porque FX está separado en beta_fx); en modo estructural usa ECH*CLP
    usar_ridge = cal.get("modelo") == "Ridge SQLite" and cal.get("r2_score", 0) >= 0.12
    var_rv_nac = shock_rv_nac if shock_rv_nac is not None else (real_ech_usd if usar_ridge else real_ech_clp)
    var_fx = shock_usdclp if shock_usdclp is not None else real_usdclp

    peso_rv_ext = cal["beta_rv_ext"] if usar_ridge else perfil["rv_ext"]
    peso_rv_nac = cal["beta_rv_nac"] if usar_ridge else perfil["rv_nac"]
    peso_fx = cal["beta_fx"] if usar_ridge else perfil["fx_exp"]

    if shock_tasa_pb is not None:
        impacto_rf_nac = -perfil["duracion_rf"] * (shock_tasa_pb / 100.0)
        impacto_rf_ext = -perfil["duracion_rf"] * (shock_tasa_pb / 100.0) * 0.7
        contrib_rf_ext = perfil["rf_ext"] * impacto_rf_ext
        contrib_rf_nac = perfil["rf_nac"] * impacto_rf_nac
    elif usar_ridge:
        contrib_rf_ext = cal["beta_rf_ext"] * real_tlt
        contrib_rf_nac = 0.0
    else:
        contrib_rf_ext = perfil["rf_ext"] * real_tlt
        contrib_rf_nac = perfil["rf_nac"] * (real_tlt * 0.38)

    contrib_rv_ext = peso_rv_ext * var_rv_ext
    contrib_rv_nac = peso_rv_nac * var_rv_nac
    contrib_fx = peso_fx * var_fx

    bolsa_bonos_pct = contrib_rv_ext + contrib_rv_nac + contrib_rf_ext + contrib_rf_nac
    efecto_hedging_fx_neto = contrib_rv_ext + contrib_fx
    amortiguacion_fx_nota = ""
    if contrib_rv_ext < 0 and contrib_fx > 0:
        amortiguacion_fx_nota = f" (El alza del dólar amortigua +{contrib_fx:.2f}% parte de la caída externa)."
    elif contrib_rv_ext > 0 and contrib_fx < 0:
        amortiguacion_fx_nota = f" (La caída del dólar resta {contrib_fx:.2f}% al avance bursátil externo)."

    retorno_estimado_pct = bolsa_bonos_pct + contrib_fx

    if retorno_estimado_pct <= -0.35 or (retorno_estimado_pct <= -0.18 and vix_lvl >= 24):
        nivel_alerta = "CRITICO"
        senal = "RIESGO DE PÉRDIDA INMINENTE"
        recomendacion = "Factores globales y volatilidad anticipan caída relevante en la próxima cuota. Revisa el Radar Táctico T+4 para evaluar refugio defensivo."
    elif retorno_estimado_pct <= -0.08:
        nivel_alerta = "ADVERTENCIA"
        senal = "PRESIÓN BAJISTA MODERADA"
        recomendacion = "Mercados externos en terreno negativo anticipan retroceso acotado. Monitorear evolución de VIX y soporte técnico."
    elif retorno_estimado_pct >= 0.25:
        nivel_alerta = "POSITIVO"
        senal = "IMPULSO ALCISTA ESPERADO"
        recomendacion = "Viento de cola en bolsas globales y/o tipo de cambio anticipa ganancia en la próxima cuota publicada."
    elif retorno_estimado_pct >= 0.05:
        if not tecnico.get("cruce_alcista", True):
            nivel_alerta = "NEUTRO"
            senal = "REBOTE TÉCNICO / CAUTELA"
            recomendacion = "Nowcast positivo, pero la tendencia técnica (SMA5 < SMA20) sugiere confirmar soporte antes de aumentar riesgo."
        else:
            nivel_alerta = "POSITIVO"
            senal = "TENDENCIA FAVORABLE"
            recomendacion = "Mercado externo positivo alineado con tendencia alcista de corto plazo."
    else:
        if not tecnico.get("cruce_alcista", True) or tecnico.get("rsi_14", 50) > 74 or vix_lvl >= 22:
            nivel_alerta = "ADVERTENCIA"
            senal = "CAUTELA POR VOLATILIDAD / TÉCNICO"
            recomendacion = f"Variación acotada pero con VIX en {vix_lvl:.1f} o sesgo técnico frágil. Mantener vigilancia activa."
        else:
            nivel_alerta = "NEUTRO"
            senal = "ESTABILIDAD / LATERALIDAD"
            recomendacion = "Variaciones acotadas dentro del rango normal de volatilidad."

    cuota_base = tecnico.get("cuota_promedio", 0)
    cuota_proyectada = cuota_base * (1 + retorno_estimado_pct / 100.0) if cuota_base else 0

    return {
        "fondo": fondo,
        "nombre_fondo": perfil["nombre"],
        "es_simulacion": any(v is not None for v in [shock_rv_ext, shock_rv_nac, shock_usdclp, shock_tasa_pb]),
        "nowcast": {
            "retorno_estimado_pct": round(retorno_estimado_pct, 3),
            "cuota_actual_promedio": cuota_base,
            "cuota_proyectada": round(cuota_proyectada, 2),
            "nivel_alerta": nivel_alerta,
            "senal": senal,
            "recomendacion": recomendacion + amortiguacion_fx_nota,
            "efecto_neto_usd_clp_pct": round(efecto_hedging_fx_neto, 3)
        },
        "desglose_contribucion_pct": {
            "renta_variable_ext": round(contrib_rv_ext, 3),
            "renta_variable_nac": round(contrib_rv_nac, 3),
            "renta_fija_ext": round(contrib_rf_ext, 3),
            "renta_fija_nac": round(contrib_rf_nac, 3),
            "tipo_cambio_usd": round(contrib_fx, 3),
            "bolsa_bonos_pct": round(bolsa_bonos_pct, 3),
            "efecto_dolar_pct": round(contrib_fx, 3)
        },
        "pesos_estructurales": {
            "rv_ext_pct": int(round(peso_rv_ext * 100)),
            "rv_nac_pct": int(round(peso_rv_nac * 100)),
            "rf_total_pct": int(round((cal["beta_rf_ext"] if usar_ridge else (perfil["rf_ext"] + perfil["rf_nac"])) * 100)),
            "fx_exp_pct": int(round(peso_fx * 100))
        },
        "calibracion": cal,
        "dolar_corte": corte_fx,
        "indicadores_tecnicos": tecnico
    }


def evaluar_estrategia_tactica_t4(
    fondo_actual: str = "B",
    saldo_clp: Optional[float] = None,
    force_refresh: bool = False,
    db_path=None
) -> Dict[str, Any]:
    """
    Motor Cuantitativo Táctico que evalúa el mundo real (VIX, Oro, Petróleo Brent, Cobre,
    Crédito HYG, Tasas US10Y, Tendencia SMA/RSI y Noticias Geopolíticas en vivo) para:
      1) Anticipar caídas persistentes y sugerir REFUGIO DEFENSIVO (considerando T+4 días hábiles).
      2) Detectar ventanas de ATAQUE / CAMBIO A FONDO RIESGOSO para maximizar rentabilidad.
      3) Indicar cuándo es el MEJOR MOMENTO PARA COMPRAR CUOTAS (APV / Cuenta 2 en descuento).
    """
    fondo_up = (fondo_actual or "B").upper()
    if fondo_up not in CARTERAS_MULTIFONDOS:
        fondo_up = "B"

    factores_payload = get_factores_mercado_en_vivo(force_refresh=force_refresh)
    f_map = factores_payload.get("factores", {})
    noticias = obtener_pulso_noticias_riesgo(force_refresh=force_refresh)
    tec_actual = analizar_tendencia_cuota(fondo_up, db_path=db_path)
    tec_a = analizar_tendencia_cuota("A", db_path=db_path)
    tec_e = analizar_tendencia_cuota("E", db_path=db_path)

    # Extraer métricas clave del mundo real
    vix = f_map.get("VIX", {}).get("precio", 18.0)
    vix_5d = f_map.get("VIX", {}).get("var_5d_pct", 0.0)
    acwi_1d = f_map.get("ACWI", {}).get("var_1d_pct", 0.0)
    acwi_5d = f_map.get("ACWI", {}).get("var_5d_pct", 0.0)
    acwi_alcista = f_map.get("ACWI", {}).get("tendencia_alcista", True)
    sp500_5d = f_map.get("SP500", {}).get("var_5d_pct", 0.0)
    oro_1d = f_map.get("ORO", {}).get("var_1d_pct", 0.0)
    oro_5d = f_map.get("ORO", {}).get("var_5d_pct", 0.0)
    oro_precio = f_map.get("ORO", {}).get("precio", 0.0)
    brent_precio = f_map.get("BRENT", {}).get("precio", 75.0)
    brent_5d = f_map.get("BRENT", {}).get("var_5d_pct", 0.0)
    cobre_precio = f_map.get("COBRE", {}).get("precio", 4.2)
    cobre_5d = f_map.get("COBRE", {}).get("var_5d_pct", 0.0)
    hyg_5d = f_map.get("HYG", {}).get("var_5d_pct", 0.0)
    tlt_5d = f_map.get("TLT", {}).get("var_5d_pct", 0.0)
    us10y_precio = f_map.get("US10Y", {}).get("precio", 4.2)
    us10y_5d = f_map.get("US10Y", {}).get("var_5d_pct", 0.0)
    dxy_5d = f_map.get("DXY", {}).get("var_5d_pct", 0.0)
    usdclp_precio = f_map.get("USDCLP", {}).get("precio", 980.0)
    usdclp_sma20 = f_map.get("USDCLP", {}).get("sma_20", usdclp_precio)

    # -------------------------------------------------------------------------
    # 1. ÍNDICE COMPUESTO DE RIESGO SISTÉMICO & GEOPOLÍTICO (0 a 100)
    # -------------------------------------------------------------------------
    # A) Volatilidad Implícita VIX (0..30 pts)
    if vix >= 30:
        pts_vix = 28
    elif vix >= 24:
        pts_vix = 22
    elif vix >= 20:
        pts_vix = 15
    elif vix >= 16:
        pts_vix = 8
    else:
        pts_vix = 3
    if vix_5d >= 12:
        pts_vix = min(30, pts_vix + 5)

    # B) Tendencia Bursátil Global (0..22 pts)
    pts_bolsa = 4
    if not acwi_alcista:
        pts_bolsa += 9
    if acwi_5d <= -2.5 or sp500_5d <= -2.5:
        pts_bolsa += 9
    elif acwi_5d <= -1.0:
        pts_bolsa += 4
    pts_bolsa = min(22, pts_bolsa)

    # C) Tensión Geopolítica y Materias Primas (Oro + Petróleo Brent + Cobre) (0..18 pts)
    pts_geo = 3
    if oro_5d >= 1.8 or oro_1d >= 1.0:
        pts_geo += 5  # Demanda de refugio en Oro
    if brent_precio >= 88 or brent_5d >= 4.0:
        pts_geo += 6  # Presión energética / conflicto en zonas productoras
    if cobre_5d <= -3.0:
        pts_geo += 4  # Deterioro de demanda global / presión sobre Chile
    pts_geo = min(18, pts_geo)

    # D) Estrés Crediticio y Liquidez Dólar (HYG + DXY + Tasas US10Y) (0..18 pts)
    pts_credito = 3
    if hyg_5d <= -1.0:
        pts_credito += 7
    elif hyg_5d <= -0.4:
        pts_credito += 3
    if us10y_5d >= 3.0 or us10y_precio >= 4.85:
        pts_credito += 5
    if dxy_5d >= 1.2:
        pts_credito += 3
    pts_credito = min(18, pts_credito)

    # E) Pulso de Noticias en Línea (0..12 pts)
    news_score = noticias.get("news_risk_score", 40)
    pts_news = round((news_score / 100.0) * 12, 1)

    risk_score = round(min(100.0, max(5.0, pts_vix + pts_bolsa + pts_geo + pts_credito + pts_news)), 1)

    if risk_score >= 68:
        regimen = "RIESGO CRÍTICO / MODO DEFENSIVO"
        color_regimen = "CRITICO"
    elif risk_score >= 52:
        regimen = "ALERTA ELEVADA / CAUTELA TÁCTICA"
        color_regimen = "ADVERTENCIA"
    elif risk_score <= 35:
        regimen = "APETITO POR RIESGO (RISK-ON)"
        color_regimen = "POSITIVO"
    else:
        regimen = "TRANSICIÓN / SELECTIVO"
        color_regimen = "NEUTRO"

    # Gatillos explicativos reales detectados
    gatillos: List[str] = []
    if vix >= 20:
        gatillos.append(f"Índice de Miedo VIX elevado en {vix:.2f} ({vix_5d:+.1f}% en 5 días).")
    else:
        gatillos.append(f"Volatilidad VIX contenida en {vix:.2f}, favorable para activos de riesgo.")

    if brent_precio >= 88 or brent_5d >= 3.5:
        gatillos.append(f"Petróleo Brent alto (${brent_precio:.2f} USD, {brent_5d:+.1f}% 5D): riesgo inflacionario/geopolítico.")
    if oro_5d >= 1.5 or oro_1d >= 0.9:
        gatillos.append(f"Flujo hacia Oro refugio (${oro_precio:,.1f} USD, {oro_5d:+.1f}% 5D).")
    if us10y_precio >= 4.8 or us10y_5d >= 2.5:
        gatillos.append(f"Tasa Tesoro EE.UU. 10Y presionada en {us10y_precio:.2f}% ({us10y_5d:+.1f}% 5D): vigilar duración de renta fija.")
    if hyg_5d <= -0.5:
        gatillos.append(f"Bonos corporativos High Yield (HYG) cediendo {hyg_5d:.2f}% en 5D (alerta temprana de crédito).")
    if cobre_5d <= -2.5:
        gatillos.append(f"Cobre retrocediendo {cobre_5d:.2f}% (${cobre_precio:.2f}/lb), presionando al alza el USD/CLP.")
    elif cobre_5d >= 2.5:
        gatillos.append(f"Cobre firme (+{cobre_5d:.2f}% a ${cobre_precio:.2f}/lb), respaldo para activos chilenos.")

    # -------------------------------------------------------------------------
    # 2. DECISIÓN TÁCTICA DE CAMBIO DE FONDO AJUSTADA A T+4 DÍAS HÁBILES
    # -------------------------------------------------------------------------
    hoy_iso = datetime.now(CHILE_TZ).strftime("%Y-%m-%d")
    fecha_t4_iso = calcular_fecha_habil_futura(4)
    nivel_riesgo_actual = CARTERAS_MULTIFONDOS[fondo_up]["nivel_riesgo"]  # A=5 .. E=1
    rsi_a = tec_a.get("rsi_14", 50.0)
    dd_a = tec_a.get("drawdown_desde_max_pct", 0.0)

    # Elegir mejor refugio (D vs E): si hay fuerte alza de tasas/petróleo, D amortigua algo mejor que E puro de larga duración;
    # si hay pánico bursátil con refugio en bonos (TLT >= 0), E es el refugio ideal.
    shock_tasas_inflacion = (us10y_5d >= 3.5 and tlt_5d <= -1.2) or (brent_precio >= 92 and us10y_precio >= 4.95)
    fondo_refugio_optimo = "D" if shock_tasas_inflacion else "E"
    fondo_ataque_optimo = "A" if risk_score <= 30 else "B"

    accion = "MANTENER"
    urgencia = "BAJA"
    fondo_sugerido = fondo_up
    titulo_alerta = f"Mantener Fondo {fondo_up} · Vigilancia Activa"
    explicacion_t4 = ""

    # Caso 1: Alerta de Refugio Defensivo (estando en A, B o C) — doble confirmación para evitar falsos positivos
    confirmacion_bajista = (not acwi_alcista) and (vix >= 22.5)
    if (risk_score >= 68 or (risk_score >= 63 and confirmacion_bajista)) and nivel_riesgo_actual >= 3:
        # Filtro anti-trampa T+4: evitar vender en el piso si ya cayó demasiado y está sobrevendido extremo
        if rsi_a <= 28 and dd_a <= -5.5:
            accion = "EVITAR_TRAMPA_T4"
            urgencia = "MEDIA"
            fondo_sugerido = fondo_up
            titulo_alerta = f"⚠️ No Vender en Piso (Trampa T+4) · Mantener Fondo {fondo_up}"
            explicacion_t4 = (
                f"Aunque el riesgo global es alto ({risk_score}/100), el Fondo A ya acumula sobreventa extrema "
                f"(RSI {rsi_a:.0f}, caída {dd_a:.1f}%). Solicitar cambio hoy recién se materializaría el "
                f"{fecha_t4_iso} (4 días hábiles), con alto riesgo de cristalizar la pérdida justo en el rebote técnico."
            )
        else:
            accion = "REFUGIO_DEFENSIVO"
            urgencia = "ALTA" if risk_score >= 70 else "MEDIA"
            fondo_sugerido = fondo_refugio_optimo
            titulo_alerta = f"🛡️ Alerta de Refugio: Migrar de Fondo {fondo_up} → Fondo {fondo_sugerido}"
            nota_rf = (
                "Driver: Shock de tasas/petróleo → se sugiere Fondo D sobre E por menor exposición a duración."
                if shock_tasas_inflacion
                else "Driver: Riesgo bursátil/volatilidad → el Fondo E ofrece máxima protección de capital ante corrección accionaria."
            )
            explicacion_t4 = (
                f"Riesgo sistémico elevado ({risk_score}/100) con señales persistentes de múltiples días. "
                f"Si solicitas el cambio hoy ({hoy_iso}), se materializará el {fecha_t4_iso} (4 días hábiles), "
                f"resguardando tu saldo frente a una corrección mayor. {nota_rf}"
            )

    # Caso 2: Señal de Ataque / Cambio a Fondo más Riesgoso (estando en C, D o E)
    elif (
        (risk_score <= 38 and acwi_alcista and 42 <= rsi_a <= 70)
        or (dd_a <= -4.5 and rsi_a <= 34 and vix_5d < 0)  # Giro post-capitulación ideal para entrar en T+4
    ) and nivel_riesgo_actual <= 3:
        accion = "CAMBIO_AGRESIVO"
        urgencia = "ALTA" if risk_score <= 30 or dd_a <= -5.0 else "MEDIA"
        fondo_sugerido = fondo_ataque_optimo
        titulo_alerta = f"🚀 Oportunidad Alcista: Pasar de Fondo {fondo_up} → Fondo {fondo_sugerido}"
        if dd_a <= -4.5 and vix_5d < 0:
            explicacion_t4 = (
                f"El mercado muestra señales de piso tras corrección ({dd_a:.1f}%) con el VIX cediendo ({vix_5d:.1f}%). "
                f"Solicitar cambio hoy permitirá materializar la entrada al Fondo {fondo_sugerido} el {fecha_t4_iso} (T+4) "
                f"capturando el ciclo de recuperación desde precios bajos."
            )
        else:
            explicacion_t4 = (
                f"Régimen global constructivo (Riesgo {risk_score}/100, SMA5 > SMA20 en bolsas globales y volatilidad controlada). "
                f"Momento favorable para migrar hacia Fondo {fondo_sugerido} (materialización estimada: {fecha_t4_iso}, 4 días hábiles) "
                f"para capturar mayor rentabilidad."
            )

    # Caso 3: Ya está refugiado en D/E durante tormenta -> felicitar y mantener refugio
    elif risk_score >= 58 and nivel_riesgo_actual <= 2:
        accion = "MANTENER_REFUGIO"
        urgencia = "BAJA"
        fondo_sugerido = fondo_up
        titulo_alerta = f"🛡️ Refugio Activo Correcto en Fondo {fondo_up}"
        explicacion_t4 = (
            f"El entorno global presenta alerta elevada ({risk_score}/100). Tu posición actual en Fondo {fondo_up} "
            f"está protegiendo tu capital; espera a que el VIX baje de 19 y mejore la tendencia antes de volver a A/B."
        )

    # Caso 4: Sobrecompra en A/B -> advertencia preventiva
    elif nivel_riesgo_actual >= 4 and (rsi_a >= 74 or risk_score >= 54):
        accion = "VIGILANCIA_PREVENTIVA"
        urgencia = "MEDIA"
        fondo_sugerido = "C" if risk_score >= 56 else fondo_up
        titulo_alerta = f"⚡ Cautela en Fondo {fondo_up}: Riesgo en Aumento ({risk_score}/100)"
        explicacion_t4 = (
            f"Se observan señales de agotamiento o aumento de riesgo macro/geopolítico ({risk_score}/100, VIX {vix:.1f}). "
            f"Considerando los 4 días hábiles de desfase ({fecha_t4_iso}), evalúa asegurar ganancias parciales en Fondo C/D si el VIX supera 23."
        )

    # Estabilizar propuesta intradía: solo fijar en SQLite cuando Wall Street esté en Mercado Regular (liquidez real)
    mh_actual = estado_mercado_eeuu()
    locked = _get_radar_daily_lock(hoy_iso, fondo_up)
    if locked:
        accion = locked["accion"]
        urgencia = locked["urgencia"]
        fondo_sugerido = locked["fondo_sugerido"]
        titulo_alerta = locked["titulo_alerta"]
        explicacion_t4 = f"{locked['explicacion_t4']} (🔒 Propuesta fijada para la jornada)."
    elif accion in ("REFUGIO_DEFENSIVO", "CAMBIO_AGRESIVO") and fondo_sugerido != fondo_up:
        if mh_actual["en_rueda_regular"]:
            _save_radar_daily_lock(hoy_iso, fondo_up, {
                "accion": accion,
                "urgencia": urgencia,
                "fondo_sugerido": fondo_sugerido,
                "titulo_alerta": titulo_alerta,
                "explicacion_t4": explicacion_t4,
            })
        else:
            explicacion_t4 = f"{explicacion_t4} (⏳ Vigilancia previa: se confirmará al abrir Mercado Regular {mh_actual['ventana_cl']})."
    else:
        explicacion_t4 = (
            f"Sin señal de cambio brusco que justifique asumir el tránsito de 4 días hábiles ({fecha_t4_iso}). "
            f"Mantener Fondo {fondo_up} bajo monitoreo automático cada 60 segundos."
        )

    # Proyección a 4 días hábiles (T+4) para los 5 multifondos e impacto en pesos
    saldo_ref = saldo_clp if (saldo_clp and saldo_clp > 0) else 10_000_000.0
    proyeccion_5_fondos: Dict[str, Any] = {}
    # Drift esperado a 4 días hábiles combinando Nowcast + inercia de 5D amortiguada por régimen de riesgo
    sesgo_5d_rv = (acwi_5d * 0.35) - (max(0.0, risk_score - 50.0) * 0.045)
    sesgo_5d_rf = (tlt_5d * 0.25) - (0.25 if shock_tasas_inflacion else -0.15 if risk_score >= 65 else 0.0)

    for f_code, perf in CARTERAS_MULTIFONDOS.items():
        nc_f = estimar_nowcast_fondo(f_code, factores_payload, db_path=db_path)
        nc_1d = nc_f["nowcast"]["retorno_estimado_pct"]
        vol_d = (nc_f.get("indicadores_tecnicos") or {}).get("volatilidad_diaria_pct", 0.35)
        # No extrapolar 1 día x 4 linealmente: T+1 conocido por mercado + deriva acotada + cono de incertidumbre raíz(3)*sigma
        est_t4_pct = nc_1d + (perf["rv_ext"] + perf["rv_nac"]) * sesgo_5d_rv + (perf["rf_ext"] + perf["rf_nac"]) * sesgo_5d_rf
        incertidumbre_3d = 1.28 * vol_d * math.sqrt(3)
        proyeccion_5_fondos[f_code] = {
            "fondo": f_code,
            "nombre": perf["nombre"],
            "nowcast_1d_pct": round(nc_1d, 2),
            "proyeccion_t4_pct": round(est_t4_pct, 2),
            "banda_min_t4_pct": round(est_t4_pct - incertidumbre_3d, 2),
            "banda_max_t4_pct": round(est_t4_pct + incertidumbre_3d, 2),
            "impacto_t4_clp": round(saldo_ref * (est_t4_pct / 100.0), 0),
            "recomendado": f_code == fondo_sugerido
        }

    dif_sugerido_clp = round(
        proyeccion_5_fondos[fondo_sugerido]["impacto_t4_clp"] - proyeccion_5_fondos[fondo_up]["impacto_t4_clp"],
        0
    )

    # -------------------------------------------------------------------------
    # 3. MEJOR MOMENTO PARA COMPRAR CUOTAS (APV / CUENTA 2 — VALORIZACIÓN)
    # -------------------------------------------------------------------------
    rsi_f = tec_actual.get("rsi_14", 50.0)
    dd_f = tec_actual.get("drawdown_desde_max_pct", 0.0)  # negativo cuando está en descuento
    dist_sma20 = tec_actual.get("dist_sma20_pct", 0.0)
    cuota_hoy = tec_actual.get("cuota_promedio", 0.0)
    max_60d = tec_actual.get("max_60d", cuota_hoy)

    # Puntaje de oportunidad de compra (0..100): mayor cuando la cuota está barata (RSI bajo, drawdown atractivo)
    buy_score = 45.0
    if dd_f <= -4.0:
        buy_score += 24
    elif dd_f <= -2.0:
        buy_score += 14
    elif dd_f >= -0.3:
        buy_score -= 10

    if rsi_f <= 32:
        buy_score += 22
    elif rsi_f <= 42:
        buy_score += 12
    elif rsi_f >= 72:
        buy_score -= 20

    if dist_sma20 <= -1.2:
        buy_score += 8
    elif dist_sma20 >= 1.8:
        buy_score -= 8

    # Descuento cambiario adicional para fondos A/B si el dólar está bajo su SMA20
    if nivel_riesgo_actual >= 4 and usdclp_sma20 > 0 and usdclp_precio < usdclp_sma20 * 0.99:
        buy_score += 7

    buy_score = round(max(5.0, min(98.0, buy_score)), 1)

    cuotas_por_millon_hoy = round(1_000_000.0 / cuota_hoy, 2) if cuota_hoy > 0 else 0.0
    cuotas_por_millon_max = round(1_000_000.0 / max_60d, 2) if max_60d > 0 else cuotas_por_millon_hoy
    cuotas_extra = round(max(0.0, cuotas_por_millon_hoy - cuotas_por_millon_max), 2)

    if buy_score >= 68:
        estado_compra = "COMPRA FUERTE (CUOTA EN DESCUENTO)"
        nivel_compra = "POSITIVO"
        msg_compra = (
            f"Excelente punto de entrada en Fondo {fondo_up}: la cuota cotiza con {abs(dd_f):.2f}% de descuento "
            f"frente a su máximo de 60 días (RSI {rsi_f:.0f}). Por cada $1.000.000 CLP compras {cuotas_por_millon_hoy:.2f} cuotas "
            f"(+{cuotas_extra:.2f} cuotas extra respecto al techo reciente)."
        )
    elif buy_score >= 45:
        estado_compra = "ACUMULACIÓN GRADUAL (PRECIO JUSTO)"
        nivel_compra = "NEUTRO"
        msg_compra = (
            f"Valor cuota del Fondo {fondo_up} en zona media (descuento {abs(dd_f):.2f}% vs máx 60D, RSI {rsi_f:.0f}). "
            f"Adecuado para aportes periódicos programados en APV o Cuenta 2 ({cuotas_por_millon_hoy:.2f} cuotas por $1M)."
        )
    else:
        estado_compra = "ESPERAR CORRECCIÓN (CUOTA EN MÁXIMOS)"
        nivel_compra = "ADVERTENCIA"
        msg_compra = (
            f"La cuota del Fondo {fondo_up} está cerca de máximos recientes (RSI {rsi_f:.0f}, a {abs(dd_f):.2f}% del techo). "
            f"Si vas a realizar un aporte extraordinario grande en Cuenta 2 o APV, conviene esperar un retroceso para comprar más cuotas."
        )

    return {
        "actualizado_en": factores_payload.get("actualizado_en"),
        "fondo_evaluado": fondo_up,
        "saldo_referencia_clp": round(saldo_ref, 0),
        "radar_riesgo": {
            "risk_score": risk_score,
            "regimen": regimen,
            "nivel_alerta": color_regimen,
            "componentes": {
                "volatilidad_vix_pts": pts_vix,
                "tendencia_bolsas_pts": pts_bolsa,
                "geopolitica_commodities_pts": pts_geo,
                "credito_tasas_pts": pts_credito,
                "noticias_online_pts": pts_news
            },
            "indicadores_clave": {
                "vix": {"valor": vix, "var_5d_pct": vix_5d},
                "oro": {"valor": oro_precio, "var_1d_pct": oro_1d, "var_5d_pct": oro_5d},
                "brent": {"valor": brent_precio, "var_5d_pct": brent_5d},
                "cobre": {"valor": cobre_precio, "var_5d_pct": cobre_5d},
                "hyg": {"var_5d_pct": hyg_5d},
                "us10y": {"valor": us10y_precio, "var_5d_pct": us10y_5d},
                "dxy": {"var_5d_pct": dxy_5d}
            },
            "gatillos": gatillos
        },
        "estrategia_cambio_t4": {
            "accion": accion,
            "urgencia": urgencia,
            "fondo_actual": fondo_up,
            "fondo_sugerido": fondo_sugerido,
            "titulo": titulo_alerta,
            "explicacion_t4": explicacion_t4,
            "fecha_solicitud": hoy_iso,
            "fecha_materializacion_t4": fecha_t4_iso,
            "diferencial_estimado_t4_clp": dif_sugerido_clp
        },
        "compra_cuotas": {
            "buy_score": buy_score,
            "estado": estado_compra,
            "nivel": nivel_compra,
            "descuento_max60d_pct": round(abs(dd_f), 2),
            "rsi_14": rsi_f,
            "cuota_promedio_actual": cuota_hoy,
            "cuotas_por_millon_hoy": cuotas_por_millon_hoy,
            "cuotas_extra_vs_max60d": cuotas_extra,
            "mensaje": msg_compra
        },
        "proyeccion_multifondos_t4": proyeccion_5_fondos,
        "noticias_riesgo": noticias
    }


def get_factor_serie_periodo(factor_key: str, periodo: str = "1m") -> Optional[Dict[str, Any]]:
    """
    Obtiene la serie histórica de cualquier indicador externo (incluyendo VIX, ORO, BRENT, COBRE, HYG, DXY)
    para un período específico: 7d, 15d, 1m, 3m, 6m, 1a (1y).
    """
    key_norm = (factor_key or "").strip().upper()
    per_norm = (periodo or "1m").strip().lower()

    range_map = {
        "7d": ("1mo", 7),
        "15d": ("1mo", 15),
        "1m": ("1mo", 22),
        "3m": ("3mo", 65),
        "6m": ("6mo", 130),
        "1a": ("1y", 252),
        "1y": ("1y", 252),
    }
    yahoo_range, max_pts = range_map.get(per_norm, ("1mo", 22))

    def _fetch_full(sym: str) -> Optional[Dict[str, Any]]:
        url = f"https://query1.finance.yahoo.com/v8/finance/chart/{sym}?range={yahoo_range}&interval=1d"
        try:
            r = requests.get(url, headers=HEADERS, timeout=8)
            r.raise_for_status()
            res = r.json()["chart"]["result"][0]
            timestamps = res.get("timestamp", [])
            closes = res["indicators"]["quote"][0].get("close", [])
            valid = [(ts, c) for ts, c in zip(timestamps, closes) if c is not None and math.isfinite(c)]
            if not valid:
                return None
            valid = valid[-max_pts:]
            meta = res.get("meta", {})
            tz_name = "America/Santiago" if "CLP" in sym.upper() else meta.get("exchangeTimezoneName", "America/New_York")
            try:
                tz = ZoneInfo(tz_name)
            except Exception:
                tz = CHILE_TZ
            fechas = [datetime.fromtimestamp(x[0], tz).strftime("%Y-%m-%d") for x in valid]
            vals = [round(x[1], 4) for x in valid]
            return {"fechas": fechas, "closes": vals}
        except Exception:
            return None

    if key_norm == "CHILE_CLP":
        ech = _fetch_full("ECH")
        fx = _fetch_full("CLP%3DX")
        if not ech or not fx:
            return None
        fx_map = dict(zip(fx["fechas"], fx["closes"]))
        last_fx = fx["closes"][-1]
        fechas = []
        closes = []
        for f_d, c_e in zip(ech["fechas"], ech["closes"]):
            fechas.append(f_d)
            closes.append(round(c_e * fx_map.get(f_d, last_fx), 2))
        nombre, symbol = "Bolsa Local Proxy (CLP)", "ECH*CLP"
    elif key_norm in SIMBOLOS_MERCADO:
        nombre, sym = SIMBOLOS_MERCADO[key_norm]
        s = _fetch_full(sym)
        if not s:
            return None
        fechas, closes = s["fechas"], s["closes"]
        symbol = sym.replace("%5E", "^").replace("%3D", "=")
    else:
        return None

    if not closes:
        return None

    last_c = closes[-1]
    prev_c = closes[-2] if len(closes) >= 2 else last_c
    base_p = closes[0]
    var_1d = ((last_c - prev_c) / prev_c) * 100 if prev_c else 0.0
    var_per = ((last_c - base_p) / base_p) * 100 if base_p else 0.0

    return {
        "key": key_norm,
        "nombre": nombre,
        "symbol": symbol,
        "periodo": per_norm,
        "precio": last_c,
        "var_1d_pct": round(var_1d, 3),
        "var_periodo_pct": round(var_per, 3),
        "fecha": fechas[-1],
        "fechas": fechas,
        "closes": closes
    }
