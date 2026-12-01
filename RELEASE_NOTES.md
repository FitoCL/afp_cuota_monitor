# Release Notes — AFP Monitor Chile

## 🚀 Versión `v2.0.0` (01-12-2026)

**Stack:** FastAPI + Uvicorn + SQLite (`WAL`) + Vanilla JS (Obsidian HUD) + Chart.js + OpenPyXL

### ✨ Novedades y Mejoras (`v2.0.0`)
- **Responsive Design Completo para Laptops y Escalado Windows (`<= 1680px` / `max-height: 920px`):**
  - Soporte nativo para resoluciones `1920x1080` con escalado al **125% (`1536x864`)**, `1366x768` y `1280x720` sin recortes ni desbordes horizontales.
  - **KPIs superiores:** Se reorganizan en `4 + 3` columnas evitando truncamientos en AFP líder, ganancia del día y mejor mes (`MTD`).
  - **Paneles inferiores (`Cuota de Mercado`, `Pipeline SP` y `Mi Inversión`):** Rejilla adaptable en `2 columnas + ancho completo` para mostrar la leyenda completa del gráfico circular y todos los controles/métricas de **Mi Inversión** (`Historial`, `Inversión (pesos)`, `Cuotas fijas`, `Guardar`).
  - **Sidebar derecho (`Ranking`):** Pestaña `Ranking ( 7 )` en una sola línea y tarjetas con `flex-shrink: 0` para evitar el recorte vertical de `Día`, `Mes (MTD)` y `Share`.
- **Cache-busting CSS (`style.css?v=1.0.2`):** Garantiza recarga inmediata de estilos al actualizar.
- **Documentación e Instalación:** `README.md` actualizado con instrucciones para **Windows (PowerShell)**, **Linux/macOS**, captura de pantalla actualizada y `.gitignore` configurado.

---

## 📦 Versión `v1.0.0` (30-11-2026)

---

## ✨ Novedades Principales (`v1.0.0`)

### 1. Interfaz Obsidian HUD & Telemetría en Tiempo Real
- **Barra superior HUD:** Reloj oficial de Chile Continental (`America/Santiago`), indicador de estado SP en vivo y botón **Actualizar SP**.
- **Banner de 7 tarjetas KPI:** Multifondo activo, AFP líder en valor cuota, mayor ganancia del día, mejor mes (`MTD`), patrimonio total del fondo, estado de confirmación (`Confirmados` / `Provisorios`) y ventana de sincronización diaria.
- **Gráfico de evolución dividido:** Serie histórica comparativa de las 7 AFPs (`Capital`, `Cuprum`, `Habitat`, `Modelo`, `Planvital`, `Provida`, `Uno`) con chips interactivos, acompañada del panel **Último Valor Publicado** (sin scroll) y cálculo de desfase normativo en días hábiles ($T-1$ / $T-2$).
- **Segmentadores temporales completos:** Filtros por **Año (`2020`–`2026`)**, **Mes** y **Día**, con formato de fechas unificado en **`DD-MM-YYYY`**.
- **Scrollbar Obsidian HUD:** Scrollbar delgado, oscuro y redondeado en toda la interfaz.

### 2. Ingesta Oficial SP & Base de Datos Permanente (`SQLite WAL`)
- **Histórico completo 2020–2026 (`valores_cuota`):** Más de `88.200` registros oficiales de los 5 multifondos (`A`, `B`, `C`, `D`, `E`) extraídos desde `spensiones.cl` (`vcfAFP.php` y `vcfAFPxls.php`).
- **Scheduler automático (`src/scheduler.py`):**
  - **Sincronización SP:** Lunes a Viernes entre `15:30` y `18:30` hrs (Chile) cada 5 minutos, consolidando valores provisorios y confirmados vía `UPSERT`.
  - **Mercados externos:** Actualización automática cada 60 segundos.
- **Auto-refresh en segundo plano (`Web Worker`):** `bg_monitor_worker.js` mantiene el polling activo aunque la pestaña esté minimizada o en segundo plano.

### 3. Seguimiento Personal: Obligatorio, APV y Cuenta 2
- **Panel "Mi Inversión" (`mi_inversion`):** Configuración permanente en SQLite para **Fondo Obligatorio**, **APV** y **Cuenta 2** (AFP, Fondo, inversión base en `CLP` y cuotas fijas).
- **Métricas resaltadas en vivo:** Saldo SP actual, rentabilidad del día (`CLP` y `%`), anticipo estimado de hoy (**Nowcast**) antes de que notifique la administradora y ganancia acumulada total.
- **Registro Histórico Diario Permanente (`historial_inversion`):** Modal **Historial** con segmentadores rápidos (`Diario`, `7d`, `15d`, `1m`, `1 año`, `Todos`), filtros independientes de **Tipo**, **Año (`2020`–`2026`)**, **Mes**, **Día**, **AFP**, **Fondo** y exportación directa a **Excel (`.xlsx`)** sin caché.

### 4. Monitor Predictivo (Nowcasting) & Simulador de Escenarios
- **Factores externos en vivo (`src/predictor.py`):** Canasta ponderada de Renta Variable Global (`55% ACWI`, `30% S&P 500`, `15% Dow Jones`), Bolsa Local (`ECH*CLP`), Tipo de Cambio (`USD/CLP`) y Renta Fija (`TLT`, `US10Y`), considerando el efecto amortiguador/amplificador cambiario.
- **Indicadores técnicos & Registro en BD (`predicciones_nowcast`):** `SMA5/SMA20`, `RSI (14)`, `VaR 95%` y `Drawdown 60D`, con guardado automático diario en SQLite (`/api/simulador/registro`).
- **Simulador de Escenarios & Cambio de Fondos ($T+4$):** Sliders de estrés de mercado, escenarios rápidos y modo **Cambio de Fondos** que proyecta valor cuota, cuotas equivalentes y saldo estimado a **4 días hábiles ($T+4$)** para los 5 multifondos.

### 5. Notificaciones de Escritorio & Voz J.A.R.V.I.S.
- **Resumen diario automático (`18:30` hrs Chile):** Notificaciones personalizadas con iconos SVG propios (`afp-hud-icon.svg` / `afp-hud-alert.svg`) leyendo todas las cuentas activas y configuradas.
- **Síntesis de voz en español (`numeroALetras`):** Anuncia en palabras el saldo de cierre y la rentabilidad diaria (*"Felicidades..."* en positivo / *"Ánimos..."* en negativo), con trato personalizable desde el panel de ajustes.
