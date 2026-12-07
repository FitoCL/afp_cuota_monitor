import asyncio
import logging
from datetime import datetime
from zoneinfo import ZoneInfo
from typing import Optional

from src.database import init_db
from src.scraper import extraer_todos_los_fondos_dia, FONDOS
from src.repository import upsert_cuotas, sincronizar_historial_inversion, guardar_prediccion_nowcast, guardar_alerta_tactica
from src.predictor import get_factores_mercado_en_vivo, estimar_nowcast_fondo, evaluar_estrategia_tactica_t4

logger = logging.getLogger("afp_scheduler")
CHILE_TZ = ZoneInfo("America/Santiago")

# Intervalo entre revisiones SP durante la ventana (5 min para captar apenas publiquen las AFPs faltantes)
CHECK_INTERVAL_SECONDS = 5 * 60
# Intervalo de actualización automática de Factores Externos de Mercado (cada 60 seg)
MARKET_SYNC_INTERVAL_SECONDS = 60

class AutoSyncScheduler:
    def __init__(self):
        self._task: Optional[asyncio.Task] = None
        self._market_task: Optional[asyncio.Task] = None
        self._running = False
        self.last_sync: Optional[datetime] = None
        self.last_status: str = "Inactivo"
        self.last_market_sync: Optional[datetime] = None
        self.last_market_status: str = "Iniciando"
        self._last_nowcast_saved_date: Optional[str] = None

    def esta_en_ventana(self, dt: datetime) -> bool:
        """
        Retorna True si es de Lunes a Viernes (weekday 0 a 4)
        y la hora está entre 15:30 y 18:30 (Chile Continental).
        """
        if dt.weekday() > 4:  # 5=Sábado, 6=Domingo
            return False
        
        hora_minuto = dt.hour * 60 + dt.minute
        # 15:30 = 930 minutos, 18:30 = 1110 minutos
        return 930 <= hora_minuto <= 1110

    async def ejecutar_sincronizacion(self):
        """Ejecuta la sincronización en hilo secundario para no bloquear el loop."""
        try:
            logger.info("Iniciando sincronización automática programada...")
            loop = asyncio.get_running_loop()
            registros = await loop.run_in_executor(None, extraer_todos_los_fondos_dia)
            if registros:
                actualizados = await loop.run_in_executor(None, upsert_cuotas, registros)
                await loop.run_in_executor(None, sincronizar_historial_inversion)
                self.last_status = f"Éxito: {len(registros)} registros ({actualizados} upserts)"
                logger.info(self.last_status)
            else:
                self.last_status = "Completado: no se encontraron nuevos registros"
                logger.info(self.last_status)
            self.last_sync = datetime.now(CHILE_TZ)
        except Exception as e:
            self.last_status = f"Error en sincronización: {e}"
            logger.error(self.last_status, exc_info=True)

    async def _loop(self):
        while self._running:
            ahora = datetime.now(CHILE_TZ)
            if self.esta_en_ventana(ahora):
                await self.ejecutar_sincronizacion()
                # Espera 15 minutos antes del próximo reintento/actualización
                await asyncio.sleep(CHECK_INTERVAL_SECONDS)
            else:
                # Si está fuera de la ventana, duerme 60 segundos antes de volver a chequear
                await asyncio.sleep(60)

    def esta_en_ventana_mercado(self, dt: datetime) -> bool:
        """
        Retorna True si es de Lunes a Viernes (weekday 0 a 4)
        y la hora está entre 08:00 y 18:30 (Chile Continental).
        """
        if dt.weekday() > 4:
            return False
        hora_minuto = dt.hour * 60 + dt.minute
        # 08:00 = 480 minutos, 18:30 = 1110 minutos
        return 480 <= hora_minuto <= 1110

    async def _market_loop(self):
        """Sincroniza automáticamente los factores externos de mercado cada 60 segundos entre 08:00 y 18:30 Lun-Vie."""
        while self._running:
            ahora = datetime.now(CHILE_TZ)
            if self.esta_en_ventana_mercado(ahora):
                try:
                    loop = asyncio.get_running_loop()
                    data = await loop.run_in_executor(None, get_factores_mercado_en_vivo, True)
                    self.last_market_sync = datetime.now(CHILE_TZ)
                    count = len(data.get("factores", {}))
                    self.last_market_status = f"Actualizado ({count} indicadores)"
                    # Guardar únicamente el último cierre del día (>= 18:00 hrs Chile) para no sobrecargar la BD cada 60s
                    fecha_hoy_cl = self.last_market_sync.strftime("%Y-%m-%d")
                    if self.last_market_sync.hour >= 18 and self._last_nowcast_saved_date != fecha_hoy_cl:
                        for f in FONDOS:
                            try:
                                nc = estimar_nowcast_fondo(f, data)
                                await loop.run_in_executor(None, guardar_prediccion_nowcast, fecha_hoy_cl, nc, data)
                                ev = await loop.run_in_executor(None, evaluar_estrategia_tactica_t4, f, None, False)
                                await loop.run_in_executor(None, guardar_alerta_tactica, fecha_hoy_cl, ev)
                            except Exception:
                                pass
                        self._last_nowcast_saved_date = fecha_hoy_cl
                    logger.debug(f"Factores externos sincronizados: {count}")
                except Exception as e:
                    self.last_market_status = f"Error: {e}"
                    logger.warning(f"Error en sincronización de mercado: {e}")
            else:
                self.last_market_status = "En espera (ventana 08:00 - 18:30 Lun-Vie)"
            await asyncio.sleep(MARKET_SYNC_INTERVAL_SECONDS)

    def start(self):
        if not self._running:
            self._running = True
            self.last_status = "Scheduler activo (esperando ventana 15:30 - 18:30 Lunes a Viernes)"
            self._task = asyncio.create_task(self._loop())
            self._market_task = asyncio.create_task(self._market_loop())
            logger.info("AutoSyncScheduler y MarketSync iniciados correctamente.")

    def stop(self):
        self._running = False
        if self._task:
            self._task.cancel()
            self._task = None
        if self._market_task:
            self._market_task.cancel()
            self._market_task = None
        logger.info("AutoSyncScheduler detenido.")

scheduler = AutoSyncScheduler()
