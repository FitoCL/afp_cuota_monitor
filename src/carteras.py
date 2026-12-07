"""
Carteras reales de inversión por AFP y Multifondo (Superintendencia de Pensiones).
Fuente: https://www.spensiones.cl/apps/carteras/genera_xsl.php?fecpro=YYYYMM&listado=2&tipofondo=X&nomafp=AFP

Se cachea permanentemente en SQLite por (fecpro, afp, fondo) ya que la cartera mensual no cambia.
"""
import logging
import math
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, date, timedelta
from typing import Dict, Any, Optional, List, Tuple
from zoneinfo import ZoneInfo

import requests
from bs4 import BeautifulSoup

from src.database import get_db_connection

logger = logging.getLogger("afp_carteras")
CHILE_TZ = ZoneInfo("America/Santiago")
CARTERA_URL = "https://www.spensiones.cl/apps/carteras/genera_xsl.php"
HEADERS = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"}
AFPS = ["CAPITAL", "CUPRUM", "HABITAT", "MODELO", "PLANVITAL", "PROVIDA", "UNO"]
FONDOS = ["A", "B", "C", "D", "E"]


def init_tabla_carteras(db_path=None) -> None:
    kwargs = {"db_path": db_path} if db_path else {}
    with get_db_connection(**kwargs) as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS carteras_afp (
                fecpro TEXT NOT NULL,
                afp TEXT NOT NULL,
                fondo TEXT NOT NULL,
                total_mmusd REAL,
                nac_total_pct REAL,
                nac_rv_pct REAL,
                nac_rf_pct REAL,
                nac_alt_pct REAL,
                nac_deriv_pct REAL,
                ext_total_pct REAL,
                ext_rv_pct REAL,
                ext_fm_pct REAL,
                ext_alt_pct REAL,
                ext_rf_pct REAL,
                ext_deriv_pct REAL,
                rv_total_pct REAL,
                rf_total_pct REAL,
                deriv_total_pct REAL,
                tesoreria_pct REAL,
                bancarios_pct REAL,
                corporativos_pct REAL,
                updated_at TEXT DEFAULT (datetime('now')),
                PRIMARY KEY (fecpro, afp, fondo)
            );
        """)
        conn.commit()


def _num(txt: str) -> float:
    t = (txt or "").strip().replace(".", "").replace(",", ".")
    if t in ("", "-"):
        return 0.0
    try:
        v = float(t)
        return v if math.isfinite(v) else 0.0
    except ValueError:
        return 0.0


def _parse_cartera_html(html: str) -> Optional[Dict[str, float]]:
    soup = BeautifulSoup(html, "html.parser")
    filas: List[Tuple[str, float, float]] = []
    for tr in soup.find_all("tr"):
        tds = [td.get_text(" ", strip=True) for td in tr.find_all("td")]
        if len(tds) >= 3 and not tds[0].startswith("("):
            filas.append((tds[0].replace("\xa0", " ").strip().upper(), _num(tds[1]), _num(tds[2])))
    if not filas:
        return None

    out: Dict[str, float] = {}
    seccion = None  # NAC / EXT
    sub = None      # RV / RF
    for nombre, mmusd, pct in filas:
        if nombre.startswith("INVERSIÓN NACIONAL TOTAL") or nombre.startswith("INVERSION NACIONAL TOTAL"):
            seccion, sub = "nac", None
            out["nac_total_pct"] = pct
        elif nombre.startswith("INVERSIÓN EXTRANJERA TOTAL") or nombre.startswith("INVERSION EXTRANJERA TOTAL"):
            seccion, sub = "ext", None
            out["ext_total_pct"] = pct
        elif nombre == "RENTA VARIABLE" and seccion:
            sub = "rv"
            out[f"{seccion}_rv_pct"] = pct
        elif nombre.startswith("RENTA FIJA") and seccion:
            sub = "rf"
            out[f"{seccion}_rf_pct"] = pct
        elif nombre == "DERIVADOS" and seccion:
            out[f"{seccion}_deriv_pct"] = pct
        elif nombre.startswith("ACTIVOS ALTERNATIVOS") and seccion:
            out[f"{seccion}_alt_pct"] = out.get(f"{seccion}_alt_pct", 0.0) + pct
        elif nombre == "FONDOS MUTUOS" and seccion == "ext":
            out["ext_fm_pct"] = pct
        elif nombre.startswith("INSTRUMENTOS TESORER"):
            out["tesoreria_pct"] = pct
        elif nombre.startswith("BONOS BANCARIOS"):
            out["bancarios_pct"] = pct
        elif nombre.startswith("BONOS DE EMPRESAS"):
            out["corporativos_pct"] = pct
        elif nombre.startswith("TOTAL ACTIVOS"):
            out["total_mmusd"] = mmusd
        elif nombre.startswith("SUBTOTAL RENTA VARIABLE"):
            out["rv_total_pct"] = pct
        elif nombre.startswith("SUBTOTAL RENTA FIJA"):
            out["rf_total_pct"] = pct
        elif nombre.startswith("SUBTOTAL DERIVADOS"):
            out["deriv_total_pct"] = pct

    if "total_mmusd" not in out or out.get("rv_total_pct") is None:
        return None
    return out


def _fecpros_candidatos(n: int = 4) -> List[str]:
    hoy = datetime.now(CHILE_TZ).date().replace(day=1)
    res = []
    cur = hoy
    for _ in range(n):
        cur = (cur - timedelta(days=1)).replace(day=1)
        res.append(cur.strftime("%Y%m"))
    return res


def obtener_cartera_afp(afp: str, fondo: str, fecpro: Optional[str] = None, db_path=None) -> Dict[str, Any]:
    """Obtiene la composición real de cartera para una AFP y fondo (último mes disponible publicado por la SP)."""
    afp_u = (afp or "").upper().strip()
    fondo_u = (fondo or "").upper().strip()
    init_tabla_carteras(db_path)
    kwargs = {"db_path": db_path} if db_path else {}
    candidatos = [fecpro] if fecpro else _fecpros_candidatos(4)

    # 1. Caché local
    with get_db_connection(**kwargs) as conn:
        for fp in candidatos:
            row = conn.execute(
                "SELECT * FROM carteras_afp WHERE fecpro = ? AND afp = ? AND fondo = ?;",
                (fp, afp_u, fondo_u)
            ).fetchone()
            if row:
                d = dict(row)
                d["fuente"] = "SQLite (cache SP)"
                return d

    # 2. Descargar desde la SP
    for fp in candidatos:
        try:
            r = requests.get(
                CARTERA_URL,
                params={"fecpro": fp, "listado": 2, "tipofondo": fondo_u, "nomafp": afp_u},
                headers=HEADERS, timeout=25
            )
            r.encoding = "utf-8"
            if r.status_code != 200:
                continue
            parsed = _parse_cartera_html(r.text)
            if not parsed:
                continue
            cols = [
                "total_mmusd", "nac_total_pct", "nac_rv_pct", "nac_rf_pct", "nac_alt_pct", "nac_deriv_pct",
                "ext_total_pct", "ext_rv_pct", "ext_fm_pct", "ext_alt_pct", "ext_rf_pct", "ext_deriv_pct",
                "rv_total_pct", "rf_total_pct", "deriv_total_pct", "tesoreria_pct", "bancarios_pct", "corporativos_pct"
            ]
            vals = [parsed.get(c, 0.0) for c in cols]
            with get_db_connection(**kwargs) as conn:
                conn.execute(
                    f"INSERT OR REPLACE INTO carteras_afp (fecpro, afp, fondo, {', '.join(cols)}, updated_at) "
                    f"VALUES (?, ?, ?, {', '.join(['?'] * len(cols))}, datetime('now'));",
                    [fp, afp_u, fondo_u] + vals
                )
                conn.commit()
            d = {"fecpro": fp, "afp": afp_u, "fondo": fondo_u, **{c: parsed.get(c, 0.0) for c in cols}}
            d["fuente"] = "Superintendencia de Pensiones (en vivo)"
            return d
        except Exception as e:
            logger.warning(f"Cartera {afp_u}-{fondo_u} {fp} no disponible: {e}")
            continue

    return {}


def obtener_carteras_fondos_afp(afp: str, db_path=None) -> Dict[str, Dict[str, Any]]:
    """Obtiene en paralelo las carteras de los 5 fondos de una AFP."""
    res: Dict[str, Dict[str, Any]] = {}
    with ThreadPoolExecutor(max_workers=5) as pool:
        futs = {f: pool.submit(obtener_cartera_afp, afp, f, None, db_path) for f in FONDOS}
        for f, fut in futs.items():
            try:
                res[f] = fut.result()
            except Exception:
                res[f] = {}
    return res
