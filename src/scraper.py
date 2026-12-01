import csv
import io
import re
from datetime import datetime, timedelta
from typing import List, Optional, Tuple
import requests
from bs4 import BeautifulSoup

from src.models import CuotaRegistro

BASE_URL = "https://www.spensiones.cl/apps/valoresCuotaFondo/vcfAFP.php"
CSV_URL = "https://www.spensiones.cl/apps/valoresCuotaFondo/vcfAFPxls.php"
FONDOS = ["A", "B", "C", "D", "E"]
DEFAULT_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36"
}

MESES_ES = {
    "enero": 1, "febrero": 2, "marzo": 3, "abril": 4,
    "mayo": 5, "junio": 6, "julio": 7, "agosto": 8,
    "septiembre": 9, "octubre": 10, "noviembre": 11, "diciembre": 12,
    "ene": 1, "feb": 2, "mar": 3, "abr": 4,
    "may": 5, "jun": 6, "jul": 7, "ago": 8,
    "sep": 9, "oct": 10, "nov": 11, "dic": 12
}

def parse_num_cl(val_str: str) -> float:
    """Parsea números en formato chileno (12.345,67 -> 12345.67)."""
    cleaned = val_str.strip().replace("\xa0", "").replace(" ", "").replace(".", "").replace(",", ".")
    return float(cleaned)

def parse_int_cl(val_str: str) -> float:
    """Parsea patrimonio en formato entero con o sin puntos de miles."""
    cleaned = val_str.strip().replace("\xa0", "").replace(" ", "").replace(".", "")
    return float(cleaned)

def get_fecha_confirmada_disponible(fondo: str = "A") -> Tuple[Optional[str], Optional[str]]:
    """
    Obtiene las fechas reportadas en el encabezado de vcfAFP.php:
    - confirmada: YYYYMMDD para usar en fecconf
    - ultima_fecha_disponible: YYYY-MM-DD
    """
    resp = requests.get(BASE_URL, params={"tf": fondo}, headers=DEFAULT_HEADERS, timeout=20)
    resp.raise_for_status()
    resp.encoding = "iso-8859-1"
    soup = BeautifulSoup(resp.text, "html.parser")

    fecconf = None
    fecha_reciente = None

    # Buscar "Confirmados hasta" y la fecha (ej. 31-OCT-2026) en el texto limpio
    texto_limpio = soup.get_text(" ", strip=True)
    match_conf = re.search(
        r"Confirmados\s+hasta\s+Disponibles\s+hasta\s+(\d{1,2})-([A-Za-z]+)-(\d{4})\s+(\d{1,2})-([A-Za-z]+)-(\d{4})",
        texto_limpio,
        re.IGNORECASE
    )
    if match_conf:
        d1, m1_txt, y1, d2, m2_txt, y2 = match_conf.groups()
        m1_num = MESES_ES.get(m1_txt.lower(), 1)
        m2_num = MESES_ES.get(m2_txt.lower(), 1)
        fecconf = f"{y1}{m1_num:02d}{int(d1):02d}"
        fecha_reciente = f"{y2}-{m2_num:02d}-{int(d2):02d}"
    else:
        # Fallback: buscar dentro de la tabla que contiene "Valor Cuota"
        for tabla in soup.find_all("table"):
            th_text = " ".join(th.get_text(" ", strip=True) for th in tabla.find_all("th"))
            if "Valor Cuota" in th_text and "Patrimonio" in th_text:
                m_tab = re.search(r"(\d{1,2})-([A-Za-z]+)-(\d{4})", th_text)
                if m_tab:
                    d, m_txt, y = m_tab.groups()
                    m_num = MESES_ES.get(m_txt.lower(), 1)
                    fecha_reciente = f"{y}-{m_num:02d}-{int(d):02d}"
                break

    return fecconf, fecha_reciente

def extraer_dia_fondo(fondo: str, fecha_especifica: Optional[datetime] = None) -> List[CuotaRegistro]:
    """
    Extrae los datos diarios para un fondo específico desde vcfAFP.php.
    Si fecha_especifica es None, extrae la última disponible vía GET.
    Si se pasa fecha_especifica, realiza POST parametrizado.
    """
    if fecha_especifica is None:
        resp = requests.get(BASE_URL, params={"tf": fondo}, headers=DEFAULT_HEADERS, timeout=20)
    else:
        payload = {
            "aaaa": str(fecha_especifica.year),
            "mm": f"{fecha_especifica.month:02d}",
            "dd": f"{fecha_especifica.day:02d}",
            "tf": fondo
        }
        resp = requests.post(BASE_URL, data=payload, headers=DEFAULT_HEADERS, timeout=20)

    resp.raise_for_status()
    resp.encoding = "iso-8859-1"
    soup = BeautifulSoup(resp.text, "html.parser")

    registros: List[CuotaRegistro] = []
    fecha_iso = None
    es_provisorio = 0

    # Buscar específicamente la tabla que contiene los datos de Valor Cuota y Patrimonio
    for tabla in soup.find_all("table"):
        th_text = " ".join(th.get_text(" ", strip=True) for th in tabla.find_all("th"))
        if "Valor Cuota" in th_text and "Patrimonio" in th_text:
            # Detectar fecha y bandera provisoria directamente en el encabezado de ESTA tabla
            # (evita capturar la fecha de "Confirmados hasta" del header general)
            es_provisorio = 1 if "Valores Provisorios" in th_text else 0
            match_fecha = re.search(r"(\d{1,2})-([A-Za-z]+)-(\d{4})", th_text)
            if not match_fecha:
                # Fallback: revisar texto completo de las primeras filas de la tabla
                tabla_top = " ".join(tr.get_text(" ", strip=True) for tr in tabla.find_all("tr")[:2])
                match_fecha = re.search(r"(\d{1,2})-([A-Za-z]+)-(\d{4})", tabla_top)
                if "Valores Provisorios" in tabla_top:
                    es_provisorio = 1

            if not match_fecha:
                raise ValueError(f"No se detectó fecha en la tabla de datos de vcfAFP.php para fondo {fondo}")

            dia, mes_txt, anio = match_fecha.groups()
            mes_num = MESES_ES.get(mes_txt.lower())
            if not mes_num:
                raise ValueError(f"Mes desconocido '{mes_txt}' en respuesta")
            fecha_iso = f"{anio}-{mes_num:02d}-{int(dia):02d}"

            for fila in tabla.find_all("tr"):
                cols = [td.get_text(strip=True).replace("\xa0", "") for td in fila.find_all("td")]
                if len(cols) >= 3:
                    afp_name = cols[0].upper()
                    if afp_name and afp_name not in ("A.F.P.", "TOTAL", "AFP"):
                        try:
                            vc = parse_num_cl(cols[1])
                            pat = parse_int_cl(cols[2])
                            registros.append(CuotaRegistro(
                                fecha=fecha_iso,
                                fondo=fondo,
                                afp=afp_name,
                                valor_cuota=vc,
                                patrimonio=pat,
                                es_provisorio=es_provisorio
                            ))
                        except Exception:
                            # Ignorar filas con (*) sin informar o no numéricas
                            continue
            break

    if not fecha_iso:
        raise ValueError(f"No se encontró la tabla de Valor Cuota en vcfAFP.php para fondo {fondo}")

    return registros

def extraer_historico_csv(fondo: str, anio_ini: int, anio_fin: int, fecconf: Optional[str] = None) -> List[CuotaRegistro]:
    """
    Descarga la serie histórica completa delimitada por ';' desde vcfAFPxls.php.
    """
    fecconf_confirmada, fecha_reciente = get_fecha_confirmada_disponible(fondo)
    fecconf_iso = (
        f"{fecconf_confirmada[:4]}-{fecconf_confirmada[4:6]}-{fecconf_confirmada[6:8]}"
        if fecconf_confirmada and len(fecconf_confirmada) == 8
        else None
    )

    # Solo el último cierre publicado (último día hábil <= fecha_reciente) se marca como provisorio;
    # todos los días previos ya publicados quedan confirmados.
    ultimo_cierre_prov = None
    if fecha_reciente and (not fecconf_iso or fecha_reciente > fecconf_iso):
        dt_rec = datetime.strptime(fecha_reciente, "%Y-%m-%d")
        while dt_rec.weekday() >= 5:
            dt_rec -= timedelta(days=1)
        ultimo_cierre_prov = dt_rec.strftime("%Y-%m-%d")

    if fecconf is None:
        if fecha_reciente:
            fecconf = fecha_reciente.replace("-", "")
        elif fecconf_confirmada:
            fecconf = fecconf_confirmada
        else:
            fecconf = f"{anio_fin}1231"

    params = {
        "aaaaini": str(anio_ini),
        "aaaafin": str(anio_fin),
        "tf": fondo,
        "fecconf": fecconf
    }

    resp = requests.get(CSV_URL, params=params, headers=DEFAULT_HEADERS, timeout=40)
    resp.raise_for_status()
    resp.encoding = "iso-8859-1"

    lines = resp.text.splitlines()
    if len(lines) < 4:
        return []

    # Localizar la línea de cabecera que contiene los nombres de las AFP
    header_idx = -1
    for idx, line in enumerate(lines[:10]):
        if "Fecha;" in line or "Fecha" in line:
            header_idx = idx
            break

    if header_idx == -1:
        return []

    # Parsear cabecera para mapear columnas a AFPs
    reader = csv.reader(lines[header_idx:], delimiter=";")
    afp_row = next(reader)
    sub_row = next(reader)

    # Identificar AFPs y sus columnas
    # Formato típico:
    # Fila 1: Fecha ; CAPITAL ; ; CUPRUM ; ; HABITAT ...
    # Fila 2: ; Valor Cuota ; Valor Patrimonio ; Valor Cuota ; Valor Patrimonio ...
    col_mapping = [] # Lista de (afp, col_vc, col_pat)
    current_afp = None

    for col_idx, item in enumerate(afp_row):
        val = item.strip().upper()
        if val and val not in ("FECHA", ""):
            current_afp = val
            col_mapping.append((current_afp, col_idx, col_idx + 1))

    registros: List[CuotaRegistro] = []
    for row in reader:
        if not row or len(row) < 2:
            continue
        fecha_raw = row[0].strip()
        # Validar formato YYYY-MM-DD
        if not re.match(r"^\d{4}-\d{2}-\d{2}$", fecha_raw):
            continue

        for afp, col_vc, col_pat in col_mapping:
            if col_vc < len(row) and col_pat < len(row):
                vc_str = row[col_vc].strip()
                pat_str = row[col_pat].strip()
                if vc_str and pat_str:
                    try:
                        vc = parse_num_cl(vc_str)
                        pat = parse_int_cl(pat_str)
                        es_prov = 1 if (ultimo_cierre_prov and fecha_raw >= ultimo_cierre_prov) else 0
                        registros.append(CuotaRegistro(
                            fecha=fecha_raw,
                            fondo=fondo,
                            afp=afp,
                            valor_cuota=vc,
                            patrimonio=pat,
                            es_provisorio=es_prov
                        ))
                    except ValueError:
                        continue

    return registros

def extraer_todos_los_fondos_dia() -> List[CuotaRegistro]:
    """Extrae el día actual para los 5 fondos A, B, C, D, E."""
    todos = []
    for f in FONDOS:
        todos.extend(extraer_dia_fondo(f))
    return todos
