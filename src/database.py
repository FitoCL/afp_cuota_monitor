import sqlite3
from pathlib import Path
from typing import Generator
from contextlib import contextmanager

DEFAULT_DB_PATH = Path(__file__).resolve().parent.parent / "data" / "afp_monitor.db"

def init_db(db_path: Path = DEFAULT_DB_PATH) -> None:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(db_path) as conn:
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA synchronous=NORMAL;")
        conn.execute("""
            CREATE TABLE IF NOT EXISTS valores_cuota (
                fecha TEXT NOT NULL,
                fondo TEXT NOT NULL,
                afp TEXT NOT NULL,
                valor_cuota REAL NOT NULL,
                patrimonio REAL NOT NULL,
                es_provisorio INTEGER NOT NULL DEFAULT 0,
                updated_at TEXT DEFAULT (datetime('now')),
                PRIMARY KEY (fecha, fondo, afp)
            );
        """)
        conn.execute("""
            CREATE INDEX IF NOT EXISTS idx_cuota_fondo_fecha 
            ON valores_cuota(fondo, fecha DESC);
        """)
        conn.execute("""
            CREATE INDEX IF NOT EXISTS idx_cuota_afp_fondo 
            ON valores_cuota(afp, fondo, fecha DESC);
        """)
        # Migración segura de mi_inversion (soporte para 'obligatorio' y 'apv')
        cols_inv = [r[1] for r in conn.execute("PRAGMA table_info(mi_inversion);").fetchall()]
        if not cols_inv:
            conn.execute("""
                CREATE TABLE mi_inversion (
                    tipo TEXT PRIMARY KEY,
                    afp TEXT NOT NULL,
                    fondo TEXT NOT NULL,
                    monto_clp REAL,
                    cuotas_fijas REAL,
                    updated_at TEXT DEFAULT (datetime('now'))
                );
            """)
        elif "id" in cols_inv and "tipo" not in cols_inv:
            conn.execute("""
                CREATE TABLE mi_inversion_new (
                    tipo TEXT PRIMARY KEY,
                    afp TEXT NOT NULL,
                    fondo TEXT NOT NULL,
                    monto_clp REAL,
                    cuotas_fijas REAL,
                    updated_at TEXT DEFAULT (datetime('now'))
                );
            """)
            conn.execute("""
                INSERT OR IGNORE INTO mi_inversion_new (tipo, afp, fondo, monto_clp, cuotas_fijas, updated_at)
                SELECT 'obligatorio', afp, fondo, monto_clp, cuotas_fijas, updated_at FROM mi_inversion;
            """)
            conn.execute("DROP TABLE mi_inversion;")
            conn.execute("ALTER TABLE mi_inversion_new RENAME TO mi_inversion;")

        # Migración segura de historial_inversion (soporte para 'obligatorio' y 'apv')
        cols_hist = [r[1] for r in conn.execute("PRAGMA table_info(historial_inversion);").fetchall()]
        if not cols_hist:
            conn.execute("""
                CREATE TABLE historial_inversion (
                    fecha TEXT NOT NULL,
                    tipo TEXT NOT NULL DEFAULT 'obligatorio',
                    afp TEXT NOT NULL,
                    fondo TEXT NOT NULL,
                    valor_cuota REAL NOT NULL,
                    cuotas_fijas REAL NOT NULL,
                    monto_base_clp REAL,
                    saldo_clp REAL NOT NULL,
                    variacion_dia_pct REAL,
                    rentabilidad_dia_clp REAL,
                    ganancia_acumulada_clp REAL,
                    es_provisorio INTEGER NOT NULL DEFAULT 0,
                    updated_at TEXT DEFAULT (datetime('now')),
                    PRIMARY KEY (fecha, tipo, afp, fondo)
                );
            """)
        elif "tipo" not in cols_hist:
            conn.execute("""
                CREATE TABLE historial_inversion_new (
                    fecha TEXT NOT NULL,
                    tipo TEXT NOT NULL DEFAULT 'obligatorio',
                    afp TEXT NOT NULL,
                    fondo TEXT NOT NULL,
                    valor_cuota REAL NOT NULL,
                    cuotas_fijas REAL NOT NULL,
                    monto_base_clp REAL,
                    saldo_clp REAL NOT NULL,
                    variacion_dia_pct REAL,
                    rentabilidad_dia_clp REAL,
                    ganancia_acumulada_clp REAL,
                    es_provisorio INTEGER NOT NULL DEFAULT 0,
                    updated_at TEXT DEFAULT (datetime('now')),
                    PRIMARY KEY (fecha, tipo, afp, fondo)
                );
            """)
            conn.execute("""
                INSERT OR IGNORE INTO historial_inversion_new (
                    fecha, tipo, afp, fondo, valor_cuota, cuotas_fijas, monto_base_clp,
                    saldo_clp, variacion_dia_pct, rentabilidad_dia_clp,
                    ganancia_acumulada_clp, es_provisorio, updated_at
                )
                SELECT fecha, 'obligatorio', afp, fondo, valor_cuota, cuotas_fijas, monto_base_clp,
                       saldo_clp, variacion_dia_pct, rentabilidad_dia_clp,
                       ganancia_acumulada_clp, es_provisorio, updated_at
                FROM historial_inversion;
            """)
            conn.execute("DROP TABLE historial_inversion;")
            conn.execute("ALTER TABLE historial_inversion_new RENAME TO historial_inversion;")

        conn.execute("""
            CREATE INDEX IF NOT EXISTS idx_hist_inv_fecha
            ON historial_inversion(fecha DESC);
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS predicciones_nowcast (
                fecha_prediccion TEXT NOT NULL,
                fondo TEXT NOT NULL,
                fecha_sp_base TEXT,
                cuota_actual_promedio REAL,
                cuota_proyectada REAL,
                retorno_estimado_pct REAL NOT NULL,
                nivel_alerta TEXT NOT NULL,
                senal TEXT NOT NULL,
                acwi_pct REAL,
                sp500_pct REAL,
                dowjones_pct REAL,
                usdclp_pct REAL,
                rsi_14 REAL,
                tendencia_tecnica TEXT,
                updated_at TEXT DEFAULT (datetime('now')),
                PRIMARY KEY (fecha_prediccion, fondo)
            );
        """)
        conn.execute("""
            CREATE INDEX IF NOT EXISTS idx_pred_nowcast_fecha
            ON predicciones_nowcast(fecha_prediccion DESC, fondo);
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS alertas_tacticas (
                fecha TEXT NOT NULL,
                fondo_actual TEXT NOT NULL,
                accion TEXT NOT NULL,
                urgencia TEXT NOT NULL,
                fondo_sugerido TEXT NOT NULL,
                fecha_materializacion_t4 TEXT,
                risk_score REAL NOT NULL,
                buy_score REAL NOT NULL,
                senal_compra TEXT NOT NULL,
                vix_nivel REAL,
                brent_precio REAL,
                oro_var_1d REAL,
                cobre_var_1d REAL,
                resumen_ejecutivo TEXT,
                updated_at TEXT DEFAULT (datetime('now')),
                PRIMARY KEY (fecha, fondo_actual)
            );
        """)
        conn.execute("""
            CREATE INDEX IF NOT EXISTS idx_alertas_tacticas_fecha
            ON alertas_tacticas(fecha DESC);
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS calibracion_betas (
                fondo TEXT NOT NULL,
                afp TEXT NOT NULL DEFAULT 'PROMEDIO',
                beta_rv_ext REAL NOT NULL,
                beta_rv_nac REAL NOT NULL,
                beta_rf_ext REAL NOT NULL,
                beta_fx REAL NOT NULL,
                intercepto REAL NOT NULL DEFAULT 0.0,
                r2_score REAL NOT NULL DEFAULT 0.0,
                mae_pct REAL NOT NULL DEFAULT 0.0,
                n_muestras INTEGER NOT NULL DEFAULT 0,
                lag_optimo INTEGER NOT NULL DEFAULT 0,
                updated_at TEXT DEFAULT (datetime('now')),
                PRIMARY KEY (fondo, afp)
            );
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS dolar_corte_diario (
                fecha TEXT PRIMARY KEY,
                valor_corte_1330 REAL NOT NULL,
                valor_cierre_anterior REAL,
                var_corte_pct REAL,
                fuente TEXT NOT NULL,
                updated_at TEXT DEFAULT (datetime('now'))
            );
        """)
        conn.commit()

@contextmanager
def get_db_connection(db_path: Path = DEFAULT_DB_PATH) -> Generator[sqlite3.Connection, None, None]:
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    try:
        yield conn
    finally:
        conn.close()
