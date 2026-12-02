import math
import time
import logging
from datetime import datetime
from typing import Dict, Any, List, Optional
from zoneinfo import ZoneInfo
import requests

from src.database import get_db_connection

logger = logging.getLogger("afp_predictor")

# Ponderaciones oficiales/referenciales de cartera de Multifondos Chile
# (Superintendencia de Pensiones - exposición aproximada por clase de activo)
CARTERAS_MULTIFONDOS = {
    "A": {
        "nombre": "Fondo A (Más Riesgoso)",
        "rv_ext": 0.65,   # Renta Variable Extranjera (ACWI / S&P 500)
        "rv_nac": 0.15,   # Renta Variable Nacional (ECH / IPSA)
        "rf_ext": 0.05,   # Renta Fija Extranjera (TLT)
        "rf_nac": 0.15,   # Renta Fija Nacional (sensible a tasas/TPM)
        "fx_exp": 0.45,   # Exposición neta no cubierta a USD/CLP
        "duracion_rf": 4.5
    },
    "B": {
        "nombre": "Fondo B (Riesgoso)",
        "rv_ext": 0.48,
        "rv_nac": 0.12,
        "rf_ext": 0.08,
        "rf_nac": 0.32,
        "fx_exp": 0.32,
        "duracion_rf": 5.0
    },
    "C": {
        "nombre": "Fondo C (Intermedio)",
        "rv_ext": 0.30,
        "rv_nac": 0.10,
        "rf_ext": 0.10,
        "rf_nac": 0.50,
        "fx_exp": 0.20,
        "duracion_rf": 5.8
    },
    "D": {
        "nombre": "Fondo D (Conservador)",
        "rv_ext": 0.14,
        "rv_nac": 0.06,
        "rf_ext": 0.10,
        "rf_nac": 0.70,
        "fx_exp": 0.10,
        "duracion_rf": 6.2
    },
    "E": {
        "nombre": "Fondo E (Más Conservador)",
        "rv_ext": 0.03,
        "rv_nac": 0.02,
        "rf_ext": 0.05,
        "rf_nac": 0.90,
        "fx_exp": 0.03,
        "duracion_rf": 6.8
    }
}

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"
}

# Caché en memoria simple para no saturar Yahoo Finance (TTL 55 segundos)
_MARKET_CACHE: Dict[str, Any] = {"ts": 0, "data": None}
CACHE_TTL_SECONDS = 55


def _fetch_yahoo_series(symbol: str, range_str: str = "1mo") -> Optional[Dict[str, Any]]:
    """Consulta serie diaria en Yahoo Finance y devuelve último valor y variación % diaria."""
    url = f"https://query1.finance.yahoo.com/v8/finance/chart/{symbol}?range={range_str}&interval=1d"
    try:
        r = requests.get(url, headers=HEADERS, timeout=6)
        r.raise_for_status()
        res = r.json()["chart"]["result"][0]
        timestamps = res.get("timestamp", [])
        closes = res["indicators"]["quote"][0].get("close", [])
        valid = [(ts, c) for ts, c in zip(timestamps, closes) if c is not None]
        if len(valid) < 2:
            return None

        prev_ts, prev_c = valid[-2]
        last_ts, last_c = valid[-1]
        var_1d = ((last_c - prev_c) / prev_c) * 100 if prev_c else 0.0

        # Variación acumulada 5 días hábiles si hay datos
        ref_5d = valid[-6][1] if len(valid) >= 6 else valid[0][1]
        var_5d = ((last_c - ref_5d) / ref_5d) * 100 if ref_5d else 0.0

        meta = res.get("meta", {})
        tz_name = "America/Santiago" if "CLP" in symbol.upper() else meta.get("exchangeTimezoneName", "America/New_York")
        try:
            tz = ZoneInfo(tz_name)
        except Exception:
            tz = ZoneInfo("America/Santiago")

        return {
            "symbol": symbol,
            "precio": round(last_c, 4),
            "prev_cierre": round(prev_c, 4),
            "var_1d_pct": round(var_1d, 3),
            "var_5d_pct": round(var_5d, 3),
            "fecha": datetime.fromtimestamp(last_ts, tz).strftime("%Y-%m-%d"),
            "closes": [round(x[1], 4) for x in valid[-30:]],
            "fechas": [datetime.fromtimestamp(x[0], tz).strftime("%Y-%m-%d") for x in valid[-30:]]
        }
    except Exception as e:
        logger.warning(f"No se pudo obtener {symbol}: {e}")
        return None


def get_factores_mercado_en_vivo(force_refresh: bool = False) -> Dict[str, Any]:
    """
    Obtiene en tiempo real los principales proxies externos que mueven los multifondos:
    - ACWI: Renta Variable Global (MSCI ACWI ETF)
    - ^GSPC: S&P 500 (USA)
    - ECH: Bolsa de Chile (MSCI Chile ETF, proxy IPSA en USD)
    - CLP=X: Tipo de cambio USD/CLP
    - TLT: Bonos del Tesoro EEUU 20+ años (proxy Renta Fija internacional)
    - ^TNX: Tasa Bono Tesoro 10 años EEUU (bps)
    """
    now = time.time()
    if not force_refresh and _MARKET_CACHE["data"] and (now - _MARKET_CACHE["ts"] < CACHE_TTL_SECONDS):
        return _MARKET_CACHE["data"]

    symbols = {
        "ACWI": ("Renta Variable Global (ACWI)", "ACWI"),
        "SP500": ("S&P 500 (EE.UU.)", "%5EGSPC"),
        "DOWJONES": ("Dow Jones Industrial (^DJI)", "%5EDJI"),
        "ECH": ("Bolsa Chile (ECH ETF)", "ECH"),
        "USDCLP": ("Dólar Observado (USD/CLP)", "CLP%3DX"),
        "TLT": ("Renta Fija Global (Bonos 20Y)", "TLT"),
        "US10Y": ("Tasa Bono Tesoro 10Y (%)", "%5ETNX"),
    }

    resultados = {}
    for key, (label, sym) in symbols.items():
        serie = _fetch_yahoo_series(sym, range_str="1mo")
        if serie:
            serie["nombre"] = label
            resultados[key] = serie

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
        resultados["CHILE_CLP"] = {
            "nombre": "Bolsa Local Proxy (CLP)",
            "symbol": "ECH*CLP",
            "precio": round(resultados["ECH"]["precio"] * resultados["USDCLP"]["precio"], 2),
            "var_1d_pct": round(ech_clp_1d, 3),
            "var_5d_pct": round(resultados["ECH"]["var_5d_pct"] + resultados["USDCLP"]["var_5d_pct"], 3),
            "fecha": resultados["ECH"]["fecha"],
            "fechas": chile_fechas,
            "closes": chile_closes
        }

    payload = {
        "fuente": "Yahoo Finance (Proxies de Mercado)",
        "actualizado_en": datetime.now(ZoneInfo("America/Santiago")).strftime("%Y-%m-%d %H:%M:%S"),
        "factores": resultados
    }
    if resultados:
        _MARKET_CACHE["ts"] = now
        _MARKET_CACHE["data"] = payload
    return payload


def analizar_tendencia_cuota(fondo: str = "A", db_path=None) -> Dict[str, Any]:
    """
    Calcula indicadores técnicos cuantitativos sobre la serie histórica de cuotas promedio del fondo:
    - Retorno 1D, 5D, 20D
    - Medias Móviles Simples (SMA 5 y SMA 20)
    - Volatilidad anualizada y Drawdown actual desde máximo reciente (60d)
    - RSI (14 días)
    - Value at Risk (VaR 95% diario)
    """
    kwargs = {"db_path": db_path} if db_path else {}
    with get_db_connection(**kwargs) as conn:
        rows = conn.execute("""
            SELECT fecha, AVG(valor_cuota) as cuota_prom
            FROM valores_cuota
            WHERE fondo = ?
            GROUP BY fecha
            ORDER BY fecha DESC
            LIMIT 65;
        """, (fondo,)).fetchall()

    if len(rows) < 15:
        return {"error": "Datos insuficientes para análisis técnico"}

    rows = list(reversed(rows))
    fechas = [r["fecha"] for r in rows]
    precios = [r["cuota_prom"] for r in rows]

    # Retornos diarios en %
    retornos = [((precios[i] - precios[i - 1]) / precios[i - 1]) * 100 for i in range(1, len(precios))]

    ultimo_precio = precios[-1]
    sma_5 = sum(precios[-5:]) / 5
    sma_20 = sum(precios[-20:]) / 20
    max_60 = max(precios)
    drawdown_pct = ((ultimo_precio - max_60) / max_60) * 100

    # Volatilidad (desv estándar de retornos últimos 20 días)
    ret_20 = retornos[-20:]
    mean_r = sum(ret_20) / len(ret_20)
    var_r = sum((r - mean_r) ** 2 for r in ret_20) / (len(ret_20) - 1)
    vol_diaria = math.sqrt(var_r)
    vol_anual = vol_diaria * math.sqrt(252)

    # VaR 95% paramétrico diario (1.645 * sigma)
    var_95_diario = -1.645 * vol_diaria

    # RSI 14
    ret_14 = retornos[-14:]
    ganancias = [r for r in ret_14 if r > 0]
    perdidas = [abs(r) for r in ret_14 if r < 0]
    avg_gain = sum(ganancias) / 14
    avg_loss = sum(perdidas) / 14
    if avg_loss == 0:
        rsi = 100.0
    else:
        rs = avg_gain / avg_loss
        rsi = 100 - (100 / (1 + rs))

    # Tendencia técnica
    cruce_alcista = sma_5 > sma_20
    mom_5d = ((ultimo_precio - precios[-6]) / precios[-6]) * 100
    mom_20d = ((ultimo_precio - precios[-21]) / precios[-21]) * 100 if len(precios) >= 21 else 0.0

    return {
        "ultima_fecha_sp": fechas[-1],
        "cuota_promedio": round(ultimo_precio, 2),
        "sma_5": round(sma_5, 2),
        "sma_20": round(sma_20, 2),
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
    Combina los factores externos de mercado en vivo (o shocks simulados por el usuario)
    con los pesos estructurales del Multifondo para estimar la variación esperada
    durante la ventana de desfase (Nowcasting).
    """
    perfil = CARTERAS_MULTIFONDOS[fondo]
    tecnico = analizar_tendencia_cuota(fondo, db_path=db_path)

    # Extraer variaciones reales 1D de mercado (si no vienen simuladas)
    f_map = factores.get("factores", {})
    real_acwi_1d = f_map.get("ACWI", {}).get("var_1d_pct", 0.0)
    real_sp500_1d = f_map.get("SP500", {}).get("var_1d_pct", 0.0)
    real_dji_1d = f_map.get("DOWJONES", {}).get("var_1d_pct", 0.0)
    real_ech_clp_1d = f_map.get("CHILE_CLP", {}).get("var_1d_pct", 0.0)
    real_usdclp_1d = f_map.get("USDCLP", {}).get("var_1d_pct", 0.0)
    real_tlt_1d = f_map.get("TLT", {}).get("var_1d_pct", 0.0)

    # Canasta ponderada de Renta Variable Extranjera:
    # 55% MSCI ACWI (acciones globales) + 30% S&P 500 (EE.UU. amplio) + 15% Dow Jones (blue chips)
    rv_ext_basket_1d = (0.55 * real_acwi_1d) + (0.30 * real_sp500_1d) + (0.15 * real_dji_1d)

    # Usar shocks del simulador si el usuario los envió; de lo contrario usar canasta de mercado en vivo
    var_rv_ext = shock_rv_ext if shock_rv_ext is not None else rv_ext_basket_1d
    var_rv_nac = shock_rv_nac if shock_rv_nac is not None else real_ech_clp_1d
    var_fx = shock_usdclp if shock_usdclp is not None else real_usdclp_1d

    # Renta fija: si usuario ingresa shock en puntos base (pb) de tasa, impacto = -Duración * (pb/100)
    if shock_tasa_pb is not None:
        impacto_rf_nac = -perfil["duracion_rf"] * (shock_tasa_pb / 100.0)
        impacto_rf_ext = -perfil["duracion_rf"] * (shock_tasa_pb / 100.0) * 0.7
    else:
        impacto_rf_ext = real_tlt_1d
        # Aproximación de tasa local correlacionada parcialmente con US10Y / TLT
        impacto_rf_nac = real_tlt_1d * 0.35

    # Contribución desglosada por componente (%)
    contrib_rv_ext = perfil["rv_ext"] * var_rv_ext
    contrib_rv_nac = perfil["rv_nac"] * var_rv_nac
    contrib_rf_ext = perfil["rf_ext"] * impacto_rf_ext
    contrib_rf_nac = perfil["rf_nac"] * impacto_rf_nac
    contrib_fx = perfil["fx_exp"] * var_fx

    # Efecto neto en pesos chilenos (RV Ext + Amortiguación/Amplificación Cambiaria USD/CLP)
    efecto_hedging_fx_neto = contrib_rv_ext + contrib_fx
    amortiguacion_fx_nota = ""
    if contrib_rv_ext < 0 and contrib_fx > 0:
        amortiguacion_fx_nota = f" (El alza del dólar amortigua +{contrib_fx:.2f}% parte de la caída externa)."
    elif contrib_rv_ext > 0 and contrib_fx < 0:
        amortiguacion_fx_nota = f" (La caída del dólar resta {contrib_fx:.2f}% al avance bursátil externo)."

    retorno_estimado_pct = contrib_rv_ext + contrib_rv_nac + contrib_rf_ext + contrib_rf_nac + contrib_fx

    # Clasificación de Señal / Semáforo de Riesgo
    # Prioridad principal: el retorno Nowcast estimado por factores de mercado en vivo
    # Modulador secundario: tendencia técnica (SMA5 vs SMA20) y sobrecompra RSI
    if retorno_estimado_pct <= -0.35:
        nivel_alerta = "CRITICO"
        senal = "RIESGO DE PÉRDIDA INMINENTE"
        recomendacion = "Factores externos fuertemente negativos anticipan caída en el próximo valor cuota. Evaluar resguardo en fondos conservadores (D/E) según perfil."
    elif retorno_estimado_pct <= -0.08:
        nivel_alerta = "ADVERTENCIA"
        senal = "PRESIÓN BAJISTA MODERADA"
        recomendacion = "Mercados externos en terreno negativo anticipan leve retroceso. Monitorear cierre de jornada antes de tomar decisiones."
    elif retorno_estimado_pct >= 0.25:
        nivel_alerta = "POSITIVO"
        senal = "IMPULSO ALCISTA ESPERADO"
        recomendacion = "Viento de cola en mercados globales y/o tipo de cambio anticipa ganancia en la próxima cuota publicada."
    elif retorno_estimado_pct >= 0.05:
        if not tecnico.get("cruce_alcista", True):
            nivel_alerta = "NEUTRO"
            senal = "REBOTE TÉCNICO / CAUTELA"
            recomendacion = "Nowcast levemente positivo, pero la tendencia técnica de corto plazo (SMA5 < SMA20) sugiere confirmar consolidación."
        else:
            nivel_alerta = "POSITIVO"
            senal = "TENDENCIA FAVORABLE"
            recomendacion = "Mercado externo positivo alineado con tendencia alcista de corto plazo."
    else:
        if not tecnico.get("cruce_alcista", True) or tecnico.get("rsi_14", 50) > 74:
            nivel_alerta = "ADVERTENCIA"
            senal = "DEBILIDAD TÉCNICA / CAUTELA"
            recomendacion = "Factores externos neutros con sesgo técnico bajista o sobrecompra. Mantener vigilancia ante posibles correcciones."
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
            "tipo_cambio_usd": round(contrib_fx, 3)
        },
        "pesos_estructurales": {
            "rv_ext_pct": int(perfil["rv_ext"] * 100),
            "rv_nac_pct": int(perfil["rv_nac"] * 100),
            "rf_total_pct": int((perfil["rf_ext"] + perfil["rf_nac"]) * 100),
            "fx_exp_pct": int(perfil["fx_exp"] * 100)
        },
        "indicadores_tecnicos": tecnico
    }


def get_factor_serie_periodo(factor_key: str, periodo: str = "1m") -> Optional[Dict[str, Any]]:
    """
    Obtiene la serie histórica de un indicador externo para un período específico:
    7d, 15d, 1m, 3m, 6m, 1a (1y).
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

    sym_map = {
        "ACWI": ("Renta Variable Global (ACWI)", "ACWI"),
        "SP500": ("S&P 500 (EE.UU.)", "%5EGSPC"),
        "DOWJONES": ("Dow Jones Industrial (^DJI)", "%5EDJI"),
        "ECH": ("Chile ETF (ECH USD)", "ECH"),
        "USDCLP": ("Dólar Observado (USD/CLP)", "CLP%3DX"),
        "TLT": ("Renta Fija Global (Bonos 20Y)", "TLT"),
        "US10Y": ("Tasa Bono Tesoro 10Y (%)", "%5ETNX"),
    }

    def _fetch_full(sym: str) -> Optional[Dict[str, Any]]:
        url = f"https://query1.finance.yahoo.com/v8/finance/chart/{sym}?range={yahoo_range}&interval=1d"
        try:
            r = requests.get(url, headers=HEADERS, timeout=8)
            r.raise_for_status()
            res = r.json()["chart"]["result"][0]
            timestamps = res.get("timestamp", [])
            closes = res["indicators"]["quote"][0].get("close", [])
            valid = [(ts, c) for ts, c in zip(timestamps, closes) if c is not None]
            if not valid:
                return None
            valid = valid[-max_pts:]
            meta = res.get("meta", {})
            tz_name = "America/Santiago" if "CLP" in sym.upper() else meta.get("exchangeTimezoneName", "America/New_York")
            try:
                tz = ZoneInfo(tz_name)
            except Exception:
                tz = ZoneInfo("America/Santiago")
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
    elif key_norm in sym_map:
        nombre, sym = sym_map[key_norm]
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
