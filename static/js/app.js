let currentFondo = 'A';
let currentDays = 60;
let currentAnio = '2026';
let currentMes = 'all';
let currentDia = 'latest';
let chartCuotas = null;
let chartShare = null;
let lastResumenData = null;
let todasLasFechas = [];

const AFP_COLORS = {
  'CAPITAL': '#0284c7',   // Celeste vibrante
  'CUPRUM': '#f59e0b',    // Ámbar
  'HABITAT': '#10b981',   // Verde esmeralda
  'MODELO': '#8b5cf6',    // Violeta
  'PLANVITAL': '#ec4899', // Rosa magenta
  'PROVIDA': '#3b82f6',   // Azul eléctrico
  'UNO': '#ef4444'        // Rojo coral
};

const FONDO_NOMBRES = {
  'A': 'Más Riesgoso (Renta Variable)',
  'B': 'Riesgo Intermedio',
  'C': 'Intermedio (Balanceado)',
  'D': 'Conservador',
  'E': 'Más Conservador (Renta Fija)'
};

// Formateadores
function formatCLP(val) {
  if (val === null || val === undefined) return '-';
  return '$' + new Intl.NumberFormat('es-CL', {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2
  }).format(val);
}

function formatPatrimonio(val) {
  if (!val) return '-';
  const billones = val / 1_000_000_000_000;
  if (billones >= 1) {
    return billones.toFixed(2) + ' B CLP';
  }
  const millones = val / 1_000_000;
  return millones.toFixed(0) + ' M CLP';
}

function formatRent(val) {
  if (val === null || val === undefined) return '<span class="neutral">-</span>';
  const sign = val > 0 ? '+' : '';
  const cssClass = val > 0 ? 'pos' : (val < 0 ? 'neg' : 'neutral');
  return `<span class="${cssClass}">${sign}${val.toFixed(2)}%</span>`;
}

function formatFechaCL(isoStr) {
  if (!isoStr || typeof isoStr !== 'string' || !isoStr.includes('-')) return isoStr || '--';
  const parts = isoStr.split('-');
  return parts.length === 3 ? `${parts[2]}-${parts[1]}-${parts[0]}` : isoStr;
}

// Reloj oficial de Chile Continental (America/Santiago)
function iniciarRelojChile() {
  const timeElem = document.getElementById('chile-clock-time');
  const dateElem = document.getElementById('chile-clock-date');

  function tick() {
    const ahora = new Date();
    try {
      const timeStr = new Intl.DateTimeFormat('es-CL', {
        timeZone: 'America/Santiago',
        hour: '2-digit',
        minute: '2-digit',
        second: '2-digit',
        hour12: false
      }).format(ahora);

      const dateStr = new Intl.DateTimeFormat('es-CL', {
        timeZone: 'America/Santiago',
        weekday: 'short',
        day: 'numeric',
        month: 'short',
        year: 'numeric'
      }).format(ahora);

      if (timeElem) timeElem.textContent = timeStr;
      if (dateElem) dateElem.textContent = dateStr;

      // Actualizar estado dinámico de la ventana diaria en tarjeta KPI
      const schedSub = document.getElementById('kpi-scheduler-sub');
      if (schedSub) {
        const parts = new Intl.DateTimeFormat('en-US', {
          timeZone: 'America/Santiago',
          weekday: 'short', hour: '2-digit', minute: '2-digit', hour12: false
        }).formatToParts(ahora);
        const pMap = Object.fromEntries(parts.map(p => [p.type, p.value]));
        const wd = pMap.weekday;
        const mins = parseInt(pMap.hour || '0', 10) * 60 + parseInt(pMap.minute || '0', 10);
        const isWeekday = !['Sat', 'Sun'].includes(wd);
        if (!isWeekday) {
          schedSub.textContent = 'Fin de semana · Cierre consolidado';
          schedSub.style.color = '#94a3b8';
        } else if (mins < 13 * 60 + 30) {
          schedSub.textContent = 'Pre-corte Dólar Obs. (13:30)';
          schedSub.style.color = '#38bdf8';
        } else if (mins < 15 * 60 + 30) {
          schedSub.textContent = 'En espera de publicación SP (15:30)';
          schedSub.style.color = '#fbbf24';
        } else if (mins <= 18 * 60 + 30) {
          schedSub.textContent = 'Ventana activa (Prov. → Conf.)';
          schedSub.style.color = '#34d399';
        } else {
          schedSub.textContent = 'Cierre del día consolidado';
          schedSub.style.color = '#94a3b8';
        }
      }
    } catch (e) {
      if (timeElem) timeElem.textContent = ahora.toLocaleTimeString();
    }
  }

  tick();
  setInterval(tick, 1000);
}

// Toast HUD
function showToast(msg, duracion = 3000) {
  const toast = document.getElementById('toast');
  if (!toast) return;
  toast.textContent = msg;
  toast.classList.remove('hidden');
  setTimeout(() => {
    toast.classList.add('hidden');
  }, duracion);
}

// Cargar catálogo de fechas disponibles para los segmentadores
async function inicializarFechasSegmentadores() {
  try {
    const res = await fetch('/api/fechas');
    const data = await res.json();
    todasLasFechas = data.fechas || [];

    // Poblar selector de Años
    const selectAnio = document.getElementById('select-anio');
    if (selectAnio && data.anios) {
      selectAnio.innerHTML = '<option value="all">Año: Todos</option>';
      data.anios.forEach(a => {
        const opt = document.createElement('option');
        opt.value = a;
        opt.textContent = a;
        if (a === '2026') opt.selected = true;
        selectAnio.appendChild(opt);
      });
    }

    // Poblar selector de Días
    actualizarSelectorDias();
  } catch (e) {
    console.error('Error inicializando fechas:', e);
  }
}

function actualizarSelectorDias() {
  const selectDia = document.getElementById('select-dia');
  if (!selectDia) return;

  const anioVal = document.getElementById('select-anio')?.value || 'all';
  const mesVal = document.getElementById('select-mes')?.value || 'all';

  let filtradas = todasLasFechas;
  if (anioVal !== 'all') {
    filtradas = filtradas.filter(f => f.startsWith(anioVal));
  }
  if (mesVal !== 'all') {
    const mesStr = mesVal.padStart(2, '0');
    filtradas = filtradas.filter(f => f.split('-')[1] === mesStr);
  }

  selectDia.innerHTML = '<option value="latest">Día: Último publicado</option>';
  filtradas.forEach(f => {
    const opt = document.createElement('option');
    opt.value = f;
    opt.textContent = formatFechaCL(f);
    if (currentDia === f) opt.selected = true;
    selectDia.appendChild(opt);
  });
}

// Carga de datos y sincronización
async function cargarDatos(fondo) {
  currentFondo = fondo;
  
  // Actualizar píldoras activas de fondos
  document.querySelectorAll('#fondos-pills .pill').forEach(b => {
    b.classList.toggle('active', b.dataset.fondo === fondo);
  });

  const kpiFondoNombre = document.getElementById('kpi-fondo-nombre');
  const kpiFondoTipo = document.getElementById('kpi-fondo-tipo');
  if (kpiFondoNombre) kpiFondoNombre.textContent = `Fondo ${fondo}`;
  if (kpiFondoTipo) kpiFondoTipo.textContent = FONDO_NOMBRES[fondo] || '';

  // Construir query para histórico y resumen según segmentadores
  const anioVal = document.getElementById('select-anio')?.value || 'all';
  const mesVal = document.getElementById('select-mes')?.value || 'all';
  const diaVal = document.getElementById('select-dia')?.value || 'latest';

  let resumenUrl = `/api/resumen/${fondo}`;
  if (diaVal !== 'latest') {
    resumenUrl += `?fecha=${diaVal}`;
  }

  let histUrl = `/api/historico/${fondo}?`;
  if (anioVal !== 'all' && mesVal !== 'all') {
    histUrl += `anio=${anioVal}&mes=${mesVal}`;
  } else if (anioVal !== 'all') {
    histUrl += `anio=${anioVal}`;
  } else {
    histUrl += `dias=${currentDays}`;
    if (diaVal !== 'latest') {
      histUrl += `&fecha_fin=${diaVal}`;
    }
  }

  try {
    const [resumenRes, histRes, statusRes] = await Promise.all([
      fetch(resumenUrl),
      fetch(histUrl),
      fetch(`/api/status`)
    ]);

    const resumen = await resumenRes.json();
    const historico = await histRes.json();
    const statusInfo = await statusRes.json();

    lastResumenData = resumen;

    actualizarKPIsYCabecera(resumen, statusInfo);
    renderizarPanelUltimoValorCuota(resumen);
    renderizarRankingSidebar(resumen);
    renderizarVariacionesSidebar(resumen);
    renderizarGraficoCuotas(historico);
    renderizarGraficoShare(resumen);
    cargarMonitorPredictivo(fondo);
  } catch (err) {
    console.error('Error cargando telemetría:', err);
    showToast('Error cargando datos de la SP');
  }
}

// RENDERIZAR EL PANEL DE ÚLTIMO VALOR CUOTA PUBLICADO (CON INFORMACIÓN DE DESFASE)
function renderizarPanelUltimoValorCuota(resumen) {
  const container = document.getElementById('latest-afp-items-list');
  const dateElem = document.getElementById('latest-panel-date');
  const desfaseText = document.getElementById('desfase-calc-text');
  if (!container) return;

  const fechaPublicada = resumen.fecha ? formatFechaCL(resumen.fecha) : '--';
  if (dateElem) dateElem.textContent = `Fecha de publicación SP: ${fechaPublicada}`;

  // Calcular desfase real en días hábiles (T-1 o T-2) respecto a la fecha actual en Chile
  if (resumen.fecha) {
    const ahora = new Date();
    const fechaObj = new Date(resumen.fecha + 'T12:00:00Z');
    // Contar días hábiles (Lunes a Viernes) entre fechaObj y hoy
    let diasHabiles = 0;
    const cursor = new Date(fechaObj);
    cursor.setDate(cursor.getDate() + 1);
    while (cursor <= ahora) {
      const dow = cursor.getDay();
      if (dow !== 0 && dow !== 6) {
        diasHabiles++;
      }
      cursor.setDate(cursor.getDate() + 1);
    }

    if (desfaseText) {
      const etiquetaDesfase = diasHabiles > 0
        ? `T-${diasHabiles}`
        : 'al día (T-0)';
      desfaseText.innerHTML = `Cierre <strong>${fechaPublicada}</strong> (${etiquetaDesfase}). Plazo legal SP: T+1 a T+2 días hábiles.`;
    }
  }

  container.innerHTML = '';
  const afps = resumen.afps || [];
  const fondoVista = (resumen.fondo || (typeof currentFondo !== 'undefined' ? currentFondo : 'A')).toUpperCase();
  const miAfpActiva = (
    typeof lastInversionConfig !== 'undefined' &&
    lastInversionConfig &&
    lastInversionConfig.afp &&
    lastInversionConfig.fondo &&
    lastInversionConfig.fondo.toUpperCase() === fondoVista
  )
    ? lastInversionConfig.afp.toUpperCase()
    : null;

  afps.forEach(item => {
    const color = AFP_COLORS[item.afp] || '#38bdf8';
    const isMyAfp = miAfpActiva && item.afp.toUpperCase() === miAfpActiva;
    const row = document.createElement('div');
    row.className = `latest-item-row${isMyAfp ? ' my-afp-highlight' : ''}`;
    row.dataset.afp = item.afp.toUpperCase();
    row.innerHTML = `
      <div class="latest-item-left">
        <div class="latest-color-bar" style="background-color: ${color};"></div>
        <div>
          <span class="latest-afp-name">AFP ${item.afp}${isMyAfp ? '<span class="my-afp-badge">MI FONDO</span>' : ''}</span>
          <span class="latest-afp-share">Share: ${item.market_share_pct ? item.market_share_pct.toFixed(1) + '%' : '-'}</span>
        </div>
      </div>
      <div class="latest-item-right">
        <div class="latest-vc-num">${formatCLP(item.valor_cuota)}</div>
        <div class="latest-vc-rent">${formatRent(item.rent_dia_pct)}</div>
      </div>
    `;
    row.addEventListener('click', () => abrirModalAFP(item.afp));
    container.appendChild(row);
  });
}

// Actualizar Tarjetas KPI HUD
function actualizarKPIsYCabecera(resumen, statusInfo) {
  // Estado Scheduler
  const syncStatus = document.getElementById('sync-status');
  if (syncStatus && statusInfo.scheduler) {
    if (statusInfo.scheduler.en_ventana_sync) {
      syncStatus.textContent = 'En ventana activa (15:30-18:30)';
    } else {
      syncStatus.textContent = 'SP En Línea (Lun-Vie 15:30-18:30)';
    }
  }

  // Estado de confirmación
  const estadoTexto = document.getElementById('kpi-estado-texto');
  const estadoIcon = document.getElementById('kpi-icon-estado');
  const fechaCuota = document.getElementById('kpi-fecha-cuota');
  const badgeFecha = document.getElementById('badge-fecha-ranking');

  if (resumen.fecha) {
    const fechaCL = formatFechaCL(resumen.fecha);
    if (fechaCuota) fechaCuota.textContent = `Fecha: ${fechaCL}`;
    if (badgeFecha) badgeFecha.textContent = fechaCL;

    if (resumen.es_provisorio === 1) {
      if (estadoTexto) estadoTexto.textContent = 'Provisorios';
      if (estadoIcon) {
        estadoIcon.className = 'kpi-icon yellow';
        estadoIcon.innerHTML = '<i class="fa-solid fa-clock"></i>';
      }
    } else {
      if (estadoTexto) estadoTexto.textContent = 'Confirmados';
      if (estadoIcon) {
        estadoIcon.className = 'kpi-icon green';
        estadoIcon.innerHTML = '<i class="fa-solid fa-shield-check"></i>';
      }
    }
  }

  // Líder Valor Cuota
  const topAfp = resumen.afps && resumen.afps.length > 0 ? resumen.afps[0] : null;
  const kpiTopCuota = document.getElementById('kpi-top-cuota');
  const kpiTopCuotaSub = document.getElementById('kpi-top-cuota-sub');
  if (kpiTopCuota && topAfp) {
    kpiTopCuota.textContent = topAfp.afp;
    if (kpiTopCuotaSub) kpiTopCuotaSub.textContent = formatCLP(topAfp.valor_cuota);
  }

  // Mayor rendimiento día
  const bestDia = [...(resumen.afps || [])].sort((a,b) => (b.rent_dia_pct || -999) - (a.rent_dia_pct || -999))[0];
  const kpiTopDia = document.getElementById('kpi-top-dia');
  const kpiTopDiaSub = document.getElementById('kpi-top-dia-sub');
  if (kpiTopDia && bestDia && bestDia.rent_dia_pct !== null) {
    kpiTopDia.innerHTML = `${bestDia.afp} ${formatRent(bestDia.rent_dia_pct)}`;
    if (kpiTopDiaSub) kpiTopDiaSub.textContent = `Cuota: ${formatCLP(bestDia.valor_cuota)}`;
  }

  // Mejor Mes (MTD)
  const bestMes = [...(resumen.afps || [])].sort((a,b) => (b.rent_mes_pct || -999) - (a.rent_mes_pct || -999))[0];
  const kpiTopMes = document.getElementById('kpi-top-mes');
  const kpiTopMesSub = document.getElementById('kpi-top-mes-sub');
  if (kpiTopMes && bestMes && bestMes.rent_mes_pct !== null) {
    kpiTopMes.innerHTML = `${bestMes.afp} ${formatRent(bestMes.rent_mes_pct)}`;
    if (kpiTopMesSub) kpiTopMesSub.textContent = `Acumulado ${resumen.fecha ? resumen.fecha.substring(0,7) : 'mes'}`;
  }

  // Patrimonio total (con aviso si es parcial entre 15:30 y 18:30)
  const kpiPatrimonio = document.getElementById('kpi-patrimonio-total');
  const kpiPatSub = document.getElementById('kpi-patrimonio-sub');
  if (kpiPatrimonio) {
    kpiPatrimonio.textContent = formatPatrimonio(resumen.patrimonio_total);
  }
  if (kpiPatSub) {
    if (resumen.patrimonio_parcial) {
      kpiPatSub.textContent = `Parcial ${resumen.afps_publicadas}/${resumen.total_afps_sistema} AFPs · Est.`;
    } else {
      kpiPatSub.textContent = `Total ${resumen.total_afps_sistema || (resumen.afps || []).length} AFPs activas`;
    }
  }
}

// Renderizar lista ranking en sidebar estilo Obsidian HUD
function renderizarRankingSidebar(resumen) {
  const container = document.getElementById('afp-list-container');
  if (!container) return;
  container.innerHTML = '';

  const afps = resumen.afps || [];
  const searchFilter = (document.getElementById('search-afp')?.value || '').toUpperCase().trim();

  const filtrados = afps.filter(a => !searchFilter || a.afp.includes(searchFilter));

  filtrados.forEach((item, idx) => {
    const card = document.createElement('div');
    card.className = 'afp-card-hud';
    card.style.setProperty('--card-color', AFP_COLORS[item.afp] || '#38bdf8');

    card.innerHTML = `
      <div class="afp-card-top">
        <div class="afp-name-pill">
          <span class="afp-rank-num">#${idx + 1}</span>
          <span>AFP ${item.afp}</span>
        </div>
        <div class="afp-cuota-val">${formatCLP(item.valor_cuota)}</div>
      </div>
      <div class="afp-metrics-row">
        <div class="metric-col">
          <span class="m-label">Día</span>
          <span class="m-val">${formatRent(item.rent_dia_pct)}</span>
        </div>
        <div class="metric-col">
          <span class="m-label">Mes (MTD)</span>
          <span class="m-val">${formatRent(item.rent_mes_pct)}</span>
        </div>
        <div class="metric-col">
          <span class="m-label">Share</span>
          <span class="m-val">${item.market_share_pct ? item.market_share_pct.toFixed(1) + '%' : '-'}</span>
        </div>
      </div>
    `;

    card.addEventListener('click', () => abrirModalAFP(item.afp));
    container.appendChild(card);
  });
}

// Renderizar pestaña de variaciones destacadas
function renderizarVariacionesSidebar(resumen) {
  const container = document.getElementById('variaciones-list-container');
  if (!container) return;
  container.innerHTML = '';

  const afps = [...(resumen.afps || [])];
  afps.sort((a,b) => Math.abs(b.rent_dia_pct || 0) - Math.abs(a.rent_dia_pct || 0));

  afps.forEach(item => {
    const esPos = (item.rent_dia_pct || 0) >= 0;
    const card = document.createElement('div');
    card.className = 'var-card';
    card.innerHTML = `
      <div class="var-info">
        <div class="var-icon ${esPos ? 'up' : 'down'}">
          <i class="fa-solid fa-arrow-trend-${esPos ? 'up' : 'down'}"></i>
        </div>
        <div>
          <strong style="font-size: 0.82rem;">AFP ${item.afp}</strong>
          <div style="font-size: 0.68rem; color: var(--text-secondary);">Cuota: ${formatCLP(item.valor_cuota)}</div>
        </div>
      </div>
      <div style="text-align: right;">
        <div>${formatRent(item.rent_dia_pct)}</div>
        <small style="font-size: 0.64rem; color: var(--text-muted);">variación día</small>
      </div>
    `;
    card.addEventListener('click', () => abrirModalAFP(item.afp));
    container.appendChild(card);
  });
}

// Gráfico Principal de Evolución (Chart.js)
function renderizarGraficoCuotas(historico) {
  const ctx = document.getElementById('chartCuotas');
  if (!ctx) return;

  const labels = (historico.fechas || []).map(formatFechaCL);
  const series = historico.series || {};

  const datasets = Object.keys(series).map(afp => {
    const color = AFP_COLORS[afp] || '#38bdf8';
    return {
      label: `AFP ${afp}`,
      data: series[afp],
      borderColor: color,
      backgroundColor: color,
      borderWidth: 2,
      pointRadius: labels.length > 90 ? 0 : 2,
      pointHoverRadius: 5,
      tension: 0.15,
      fill: false
    };
  });

  // Generar Chips interactivos
  const chipsContainer = document.getElementById('chart-legend-chips');
  if (chipsContainer) {
    chipsContainer.innerHTML = '';
    datasets.forEach((ds, idx) => {
      const chip = document.createElement('div');
      chip.className = 'legend-chip';
      chip.innerHTML = `<span class="chip-dot" style="background-color: ${ds.borderColor};"></span><span>${ds.label}</span>`;
      chip.addEventListener('click', () => {
        const ci = chartCuotas;
        const meta = ci.getDatasetMeta(idx);
        meta.hidden = meta.hidden === null ? !ci.data.datasets[idx].hidden : null;
        chip.classList.toggle('hidden-dataset', meta.hidden);
        ci.update();
      });
      chipsContainer.appendChild(chip);
    });
  }

  if (chartCuotas) {
    chartCuotas.destroy();
  }

  chartCuotas = new Chart(ctx, {
    type: 'line',
    data: { labels, datasets },
    options: {
      responsive: true,
      maintainAspectRatio: false,
      interaction: {
        mode: 'index',
        intersect: false
      },
      plugins: {
        legend: { display: false },
        tooltip: {
          backgroundColor: '#131c31',
          titleColor: '#f8fafc',
          bodyColor: '#94a3b8',
          borderColor: 'rgba(255, 255, 255, 0.15)',
          borderWidth: 1,
          padding: 10,
          callbacks: {
            label: function(context) {
              return ` ${context.dataset.label}: ${formatCLP(context.raw)}`;
            }
          }
        }
      },
      scales: {
        x: {
          grid: { color: 'rgba(255, 255, 255, 0.04)' },
          ticks: {
            color: '#64748b',
            maxTicksLimit: 8,
            font: { family: 'JetBrains Mono', size: 10 }
          }
        },
        y: {
          grid: { color: 'rgba(255, 255, 255, 0.05)' },
          ticks: {
            color: '#64748b',
            font: { family: 'JetBrains Mono', size: 10 },
            callback: function(value) {
              return '$' + (value / 1000).toFixed(0) + 'k';
            }
          }
        }
      }
    }
  });
}

// Gráfico de Cuota de Mercado (Dona)
function renderizarGraficoShare(resumen) {
  const ctx = document.getElementById('chartShare');
  if (!ctx) return;

  const afps = resumen.afps || [];
  const labels = afps.map(a => a.afp);
  const data = afps.map(a => a.patrimonio);
  const colors = afps.map(a => AFP_COLORS[a.afp] || '#38bdf8');

  if (chartShare) {
    chartShare.destroy();
  }

  chartShare = new Chart(ctx, {
    type: 'doughnut',
    data: {
      labels,
      datasets: [{
        data,
        backgroundColor: colors,
        borderWidth: 1,
        borderColor: '#131c31'
      }]
    },
    options: {
      responsive: true,
      maintainAspectRatio: false,
      plugins: {
        legend: {
          position: 'right',
          labels: {
            boxWidth: 10,
            color: '#94a3b8',
            font: { size: 11, family: 'Inter' }
          }
        },
        tooltip: {
          backgroundColor: '#131c31',
          callbacks: {
            label: function(context) {
              const val = context.raw;
              const total = context.dataset.data.reduce((a,b) => a+b, 0);
              const pct = total > 0 ? ((val / total) * 100).toFixed(1) : 0;
              return ` ${context.label}: ${pct}% (${formatPatrimonio(val)})`;
            }
          }
        }
      },
      cutout: '68%'
    }
  });
}

// Modal de Detalle Completo de AFP
async function abrirModalAFP(afp) {
  const modal = document.getElementById('modal-afp');
  if (!modal) return;

  const color = AFP_COLORS[afp] || '#38bdf8';
  document.getElementById('modal-afp-color').style.backgroundColor = color;
  document.getElementById('modal-afp-nombre').textContent = `AFP ${afp}`;
  document.getElementById('modal-afp-fondo').textContent = `Fondo ${currentFondo} · ${FONDO_NOMBRES[currentFondo]}`;

  // Datos del fondo actual
  const currentData = (lastResumenData?.afps || []).find(a => a.afp === afp);
  if (currentData) {
    document.getElementById('modal-valor-cuota').textContent = formatCLP(currentData.valor_cuota);
    document.getElementById('modal-rent-dia').innerHTML = formatRent(currentData.rent_dia_pct);
    document.getElementById('modal-rent-mes').innerHTML = formatRent(currentData.rent_mes_pct);
    document.getElementById('modal-rent-anio').innerHTML = formatRent(currentData.rent_anio_pct);
    document.getElementById('modal-patrimonio').textContent = formatPatrimonio(currentData.patrimonio);
    document.getElementById('modal-market-share').textContent = currentData.market_share_pct ? currentData.market_share_pct.toFixed(2) + '%' : '-';
  }

  // Cargar comparativa de todos los fondos para esta AFP
  try {
    const res = await fetch(`/api/afp/${afp}`);
    const data = await res.json();
    const tbody = document.getElementById('modal-multifondos-body');
    tbody.innerHTML = '';

    (data.fondos || []).forEach(f => {
      const tr = document.createElement('tr');
      tr.innerHTML = `
        <td><strong style="color: var(--accent-blue);">Fondo ${f.fondo}</strong></td>
        <td>${formatCLP(f.valor_cuota)}</td>
        <td>${formatRent(f.rent_dia_pct)}</td>
        <td>${formatRent(f.rent_mes_pct)}</td>
        <td>${formatPatrimonio(f.patrimonio)}</td>
      `;
      tbody.appendChild(tr);
    });
  } catch (e) {
    console.error('Error cargando multifondos de AFP:', e);
  }

  modal.classList.remove('hidden');
}

// Event Listeners e Inicialización
document.addEventListener('DOMContentLoaded', async () => {
  iniciarRelojChile();
  await inicializarFechasSegmentadores();

  // Selector de Fondos
  document.querySelectorAll('#fondos-pills .pill').forEach(btn => {
    btn.addEventListener('click', () => {
      cargarDatos(btn.dataset.fondo);
    });
  });

  // Segmentadores Temporales: Año, Mes, Día
  const selectAnio = document.getElementById('select-anio');
  const selectMes = document.getElementById('select-mes');
  const selectDia = document.getElementById('select-dia');

  if (selectAnio) {
    selectAnio.addEventListener('change', () => {
      actualizarSelectorDias();
      cargarDatos(currentFondo);
    });
  }

  if (selectMes) {
    selectMes.addEventListener('change', () => {
      actualizarSelectorDias();
      cargarDatos(currentFondo);
    });
  }

  if (selectDia) {
    selectDia.addEventListener('change', (e) => {
      currentDia = e.target.value;
      cargarDatos(currentFondo);
    });
  }

  // Selector de Rango Rápido (30D, 60D, etc.)
  document.querySelectorAll('#rango-pills .pill').forEach(btn => {
    btn.addEventListener('click', () => {
      document.querySelectorAll('#rango-pills .pill').forEach(b => b.classList.remove('active'));
      btn.classList.add('active');
      currentDays = parseInt(btn.dataset.days);
      // Al usar rango rápido, reseteamos mes a 'all'
      if (selectMes) selectMes.value = 'all';
      if (selectDia) selectDia.value = 'latest';
      currentDia = 'latest';
      cargarDatos(currentFondo);
    });
  });

  // Buscador de AFP
  const searchInput = document.getElementById('search-afp');
  if (searchInput) {
    searchInput.addEventListener('input', () => {
      if (lastResumenData) renderizarRankingSidebar(lastResumenData);
    });
  }

  // Botón Sincronizar
  const btnSync = document.getElementById('btn-sync');
  if (btnSync) {
    btnSync.addEventListener('click', async () => {
      const spinner = document.getElementById('sync-spinner');
      if (spinner) spinner.classList.add('fa-spin');
      btnSync.disabled = true;
      showToast('Iniciando sincronización con la SP...');

      try {
        const res = await fetch('/api/sync/hoy', { method: 'POST' });
        const resData = await res.json();
        showToast(resData.message || 'Sincronización lanzada');
        setTimeout(async () => {
          await inicializarFechasSegmentadores();
          await cargarDatos(currentFondo);
          if (spinner) spinner.classList.remove('fa-spin');
          btnSync.disabled = false;
        }, 3500);
      } catch (e) {
        showToast('Error al invocar sincronización');
        if (spinner) spinner.classList.remove('fa-spin');
        btnSync.disabled = false;
      }
    });
  }

  // Tabs del Sidebar
  document.querySelectorAll('.tab-btn').forEach(tab => {
    tab.addEventListener('click', () => {
      document.querySelectorAll('.tab-btn').forEach(t => t.classList.remove('active'));
      document.querySelectorAll('.tab-content').forEach(c => c.classList.remove('active'));

      tab.classList.add('active');
      const target = document.getElementById(tab.dataset.tab);
      if (target) target.classList.add('active');
    });
  });

  // Cerrar Modal
  const btnCloseModal = document.getElementById('btn-close-modal');
  const modal = document.getElementById('modal-afp');
  if (btnCloseModal && modal) {
    btnCloseModal.addEventListener('click', () => modal.classList.add('hidden'));
    modal.addEventListener('click', (e) => {
      if (e.target === modal) modal.classList.add('hidden');
    });
  }

  // Carga inicial: heredar fondo configurado en Mi Inversión si existe
  await cargarMiInversion();
  if (lastInversionConfig && lastInversionConfig.fondo) {
    currentFondo = lastInversionConfig.fondo;
  }
  await cargarDatos(currentFondo);
  await autoRefreshEnVivo();

  // Monitoreo continuo en segundo plano mediante Web Worker (no se congela en pestañas inactivas)
  iniciarMonitorSegundoPlano();
});

// =========================================================================
// MOTOR PREDICTIVO & SIMULADOR DE ESCENARIOS DE RIESGO (NOWCASTING)
// =========================================================================

let lastLiveFactors = null;
let isLiveMode = true;
let isCambioFondosMode = false;
let lastAfpCuotasCache = null;

let lastKnownSpFecha = null;
let lastKnownSpSync = null;

// Polling automático en vivo (sin recargar la página manualmente):
// - Cada 60 segundos refresca Factores Externos, Nowcast y consulta /api/status
// - Si /api/status reporta una nueva fecha SP o una nueva sincronización (ej. llegó AFP UNO),
//   actualiza automáticamente los segmentadores, el gráfico, los KPIs y el ranking.
async function autoRefreshEnVivo() {
  try {
    const statusRes = await fetch('/api/status');
    const statusInfo = await statusRes.json();

    const nuevaFecha = statusInfo.ultima_fecha_disponible;
    const nuevoSync = statusInfo.scheduler?.ultimo_sync;

    const cambioDatosSP = (
      (nuevaFecha && nuevaFecha !== lastKnownSpFecha) ||
      (nuevoSync && nuevoSync !== lastKnownSpSync)
    );

    if (cambioDatosSP) {
      const esPrimeraVez = lastKnownSpFecha === null;
      lastKnownSpFecha = nuevaFecha;
      lastKnownSpSync = nuevoSync;

      if (!esPrimeraVez) {
        await inicializarFechasSegmentadores();
        await cargarDatos(currentFondo);
        showToast(`Datos SP actualizados automáticamente (${formatFechaCL(nuevaFecha)})`);
        return;
      }
    }

    // Siempre refrescar el estado de la píldora superior y los mercados externos
    const syncStatus = document.getElementById('sync-status');
    if (syncStatus && statusInfo.scheduler) {
      const fechaPill = formatFechaCL(statusInfo.ultima_fecha_disponible);
      if (statusInfo.scheduler.en_ventana_sync) {
        syncStatus.textContent = `Ventana SP activa (${fechaPill})`;
      } else {
        syncStatus.textContent = `SP En Línea · Último: ${fechaPill}`;
      }
    }

    await cargarMonitorPredictivo(currentFondo, false);
    await cargarMiInversion();
  } catch (err) {
    console.error('Error en auto-refresh en vivo:', err);
  }
}

async function cargarMonitorPredictivo(fondo, forceRefresh = false) {
  try {
    const [simRes, facRes] = await Promise.all([
      fetch(`/api/simulador/nowcast/${fondo}`),
      fetch(`/api/mercado/factores${forceRefresh ? '?refresh=true' : ''}`)
    ]);
    const simData = await simRes.json();
    const facData = await facRes.json();
    lastLiveFactors = facData;

    renderizarTabPredictivo(simData, facData);
    actualizarBotonAlertaNavbar(simData);
    if (typeof window.actualizarRadarTacticoEnVivo === 'function') {
      window.actualizarRadarTacticoEnVivo(fondo, forceRefresh);
    }
  } catch (err) {
    console.error('Error cargando monitor predictivo:', err);
  }
}

function actualizarBotonAlertaNavbar(simData) {
  const btn = document.getElementById('btn-open-simulador');
  const badge = document.getElementById('nav-alert-badge');
  if (!btn || !badge || !simData.nowcast) return;

  const nivel = simData.nowcast.nivel_alerta;
  const pct = simData.nowcast.retorno_estimado_pct;
  const sign = pct > 0 ? '+' : '';

  btn.classList.remove('safe', 'warn');
  if (nivel === 'CRITICO') {
    badge.textContent = `RIESGO ${sign}${pct.toFixed(2)}%`;
  } else if (nivel === 'ADVERTENCIA') {
    btn.classList.add('warn');
    badge.textContent = `CAUTELA ${sign}${pct.toFixed(2)}%`;
  } else if (nivel === 'POSITIVO') {
    btn.classList.add('safe');
    badge.textContent = `ALCISTA ${sign}${pct.toFixed(2)}%`;
  } else {
    btn.classList.add('safe');
    badge.textContent = `ESTABLE ${sign}${pct.toFixed(2)}%`;
  }
  window.__riesgoSimCritico = nivel === 'CRITICO';
  btn.classList.toggle('risk-imminent', window.__riesgoSimCritico);
  if (typeof window.actualizarIndicadoresRiesgoInminente === 'function') {
    window.actualizarIndicadoresRiesgoInminente();
  }
}

// Activa/desactiva animación de riesgo inminente en Centro Táctico y modales
window.actualizarIndicadoresRiesgoInminente = function() {
  const critSim = !!window.__riesgoSimCritico;
  const critT4 = !!window.__riesgoT4Critico;
  const warnT4 = !critT4 && !!window.__riesgoT4Warn;
  const activoCrit = critSim || critT4;
  const activoWarn = !activoCrit && warnT4;
  const btnT4 = document.getElementById('btn-open-radar-tactico');
  if (btnT4) {
    btnT4.classList.toggle('risk-imminent', critT4);
    btnT4.classList.toggle('risk-warn', warnT4);
    const card = btnT4.closest('.hud-card');
    if (card) {
      card.classList.toggle('risk-imminent-card', activoCrit);
      card.classList.toggle('risk-warn-card', activoWarn);
    }
  }
  const mini = document.getElementById('sidebar-tactical-card');
  if (mini) {
    mini.classList.toggle('risk-imminent', critT4);
    mini.classList.toggle('risk-warn', warnT4);
  }
  document.querySelectorAll('[data-risk-banner]').forEach(b => {
    b.classList.toggle('active', activoCrit || activoWarn);
    b.classList.toggle('risk-warn-banner', activoWarn);
    const sp = b.querySelector('span');
    if (sp) {
      if (activoCrit) {
        sp.textContent = critT4 && window.__riesgoT4Texto
          ? `RIESGO INMINENTE: ${window.__riesgoT4Texto}`
          : (critSim ? 'RIESGO INMINENTE: el Nowcast anticipa pérdida relevante en el próximo cierre' : 'RIESGO INMINENTE DETECTADO');
      } else if (activoWarn) {
        sp.textContent = window.__riesgoT4Texto
          ? `CAUTELA TÁCTICA: ${window.__riesgoT4Texto}`
          : 'CAUTELA TÁCTICA: Riesgo en aumento';
      }
    }
  });
};

function renderizarTabPredictivo(simData, facData) {
  const badgeFondo = document.getElementById('predictor-badge-fondo');
  if (badgeFondo) badgeFondo.textContent = `Fondo ${simData.fondo}`;

  // Banner de Señal
  const box = document.getElementById('sidebar-signal-box');
  const lbl = document.getElementById('sidebar-signal-label');
  const pctElem = document.getElementById('sidebar-signal-pct');
  const desc = document.getElementById('sidebar-signal-desc');

  if (box && simData.nowcast) {
    const n = simData.nowcast;
    box.className = `signal-banner-box ${n.nivel_alerta}`;
    if (lbl) lbl.textContent = n.senal;
    if (pctElem) {
      const sign = n.retorno_estimado_pct > 0 ? '+' : '';
      pctElem.innerHTML = `<span class="${n.retorno_estimado_pct >= 0 ? 'pos' : 'neg'}">${sign}${n.retorno_estimado_pct.toFixed(2)}%</span>`;
    }
    if (desc) desc.textContent = n.recomendacion;

    const calMeta = document.getElementById('predictivo-cal-meta');
    if (calMeta) {
      const cal = simData.calibracion || {};
      const fx = simData.dolar_corte || {};
      const r2Txt = cal.modelo === 'Ridge SQLite'
        ? `Ridge SQLite (R² ${Number(cal.r2_score || 0).toFixed(2)} · MAE ${Number(cal.mae_pct || 0).toFixed(2)}% · Lag ${cal.lag_optimo ?? 1})`
        : 'Pesos Estructurales SP';
      const fxTxt = fx.valor_corte_1330
        ? ` · Dólar Corte${fx.corte_1330_activo ? ' 13:30' : ''}: $${fx.valor_corte_1330}`
        : '';
      const mh = facData?.mercado_horario;
      const mhTxt = mh
        ? ` · ${mh.regimen_horario} · EE.UU.: ${mh.sesion_eeuu} (${mh.ventana_cl}) · Stgo: ${mh.bolsa_santiago}`
        : '';
      if (mh) {
        calMeta.title = `Pre-market: ${mh.ventana_premarket_cl} | Regular: ${mh.ventana_cl} | After-market: ${mh.ventana_aftermarket_cl}`;
      }
      calMeta.textContent = `${r2Txt}${fxTxt}${mhTxt}`;
    }
  }

  // Factores Externos en Vivo
  const lastUpdateElem = document.getElementById('market-last-update');
  if (lastUpdateElem && facData.actualizado_en) {
    const [fPart, hPart] = facData.actualizado_en.split(' ');
    lastUpdateElem.textContent = `Última actualización automática: ${formatFechaCL(fPart)}${hPart ? ' ' + hPart : ''}`;
  }

  const listContainer = document.getElementById('market-factors-mini-list');
  if (listContainer && facData.factores) {
    if (!document.hidden) {
      const sigBox = document.getElementById('sidebar-signal-box');
      if (sigBox) {
        sigBox.classList.remove('hud-updated-flash');
        void sigBox.offsetWidth;
        sigBox.classList.add('hud-updated-flash');
      }
    }
    listContainer.innerHTML = '';
    const calInfo = simData.calibracion || {};
    const pesosEst = simData.pesos_estructurales || {};
    const bRvExt = calInfo.modelo === 'Ridge SQLite' ? calInfo.beta_rv_ext : ((pesosEst.rv_ext_pct || 0) / 100);
    const bRvNac = calInfo.modelo === 'Ridge SQLite' ? calInfo.beta_rv_nac : ((pesosEst.rv_nac_pct || 0) / 100);
    const bRf = calInfo.modelo === 'Ridge SQLite' ? calInfo.beta_rf_ext : ((pesosEst.rf_total_pct || 0) / 100);
    const bFx = calInfo.modelo === 'Ridge SQLite' ? calInfo.beta_fx : ((pesosEst.fx_exp_pct || 0) / 100);

    const betaByKey = {
      ACWI: `β ${(bRvExt * 0.55).toFixed(2)}x`,
      SP500: `β ${(bRvExt * 0.30).toFixed(2)}x`,
      DOWJONES: `β ${(bRvExt * 0.15).toFixed(2)}x`,
      CHILE_CLP: `β ${Number(bRvNac).toFixed(2)}x`,
      USDCLP: `β ${Number(bFx).toFixed(2)}x`,
      TLT: `β ${Number(bRf).toFixed(2)}x`,
    };

    const keysOrder = ['ACWI', 'SP500', 'DOWJONES', 'CHILE_CLP', 'USDCLP', 'VIX', 'ORO', 'BRENT', 'COBRE', 'HYG', 'TLT', 'US10Y'];
    keysOrder.forEach(k => {
      const f = facData.factores[k];
      if (!f) return;
      const sign = f.var_1d_pct > 0 ? '+' : '';
      const cls = f.var_1d_pct > 0 ? 'pos' : (f.var_1d_pct < 0 ? 'neg' : 'neutral');
      const valCls = k === 'USDCLP' ? 'mf-val-fx' : 'mf-val-highlight';
      const valDisplay = k === 'USDCLP' ? `$${Number(f.precio).toLocaleString('es-CL', { minimumFractionDigits: 1, maximumFractionDigits: 2 })} CLP` : f.precio;
      const betaHtml = betaByKey[k] ? `<span class="mf-beta-pill" title="Sensibilidad calibrada para este Multifondo">${betaByKey[k]}</span>` : '';
      const row = document.createElement('div');
      row.className = 'market-factor-row clickable';
      row.title = 'Clic para ver gráfico de evolución y exportar';
      row.innerHTML = `
        <div>
          <span class="mf-name">${f.nombre}${betaHtml}</span>
          <span class="mf-price"><span class="${valCls}">${valDisplay}</span> <span class="mf-date-sub">· ${formatFechaCL(f.fecha)}</span></span>
        </div>
        <div class="mf-var ${cls}">${sign}${f.var_1d_pct.toFixed(2)}%</div>
      `;
      row.addEventListener('click', () => {
        if (typeof window.abrirGraficoFactor === 'function') {
          window.abrirGraficoFactor(k, f);
        }
      });
      listContainer.appendChild(row);
    });
  }

  // Indicadores Técnicos
  const techGrid = document.getElementById('tech-metrics-grid');
  if (techGrid && simData.indicadores_tecnicos) {
    const t = simData.indicadores_tecnicos;
    techGrid.innerHTML = `
      <div class="tech-box">
        <small>Tendencia (SMA5/20)</small>
        <strong class="${t.cruce_alcista ? 'pos' : 'neg'}">${t.cruce_alcista ? 'Alcista' : 'Bajista'}</strong>
      </div>
      <div class="tech-box">
        <small>RSI (14 días)</small>
        <strong>${t.rsi_14}</strong>
      </div>
      <div class="tech-box">
        <small>VaR 95% Diario</small>
        <strong class="neg">${t.var_95_diario_pct}%</strong>
      </div>
      <div class="tech-box">
        <small>Drawdown 60D</small>
        <strong class="${t.drawdown_desde_max_pct < -1 ? 'neg' : 'neutral'}">${t.drawdown_desde_max_pct}%</strong>
      </div>
    `;
  }
}

// Lógica del Modal Simulador de Escenarios
let lastInversionSaldoClp = null;
let lastInversionConfig = null;

function actualizarResaltadoMiAfp() {
  const fondoVista = (typeof currentFondo !== 'undefined' ? currentFondo : 'A').toUpperCase();
  const miAfp = (
    lastInversionConfig &&
    lastInversionConfig.afp &&
    lastInversionConfig.fondo &&
    lastInversionConfig.fondo.toUpperCase() === fondoVista
  ) ? lastInversionConfig.afp.toUpperCase() : null;
  document.querySelectorAll('#latest-values-list .latest-item-row').forEach(row => {
    const afpName = (row.dataset.afp || '').toUpperCase();
    const isMatch = Boolean(miAfp && afpName === miAfp);
    row.classList.toggle('my-afp-highlight', isMatch);
    const nameEl = row.querySelector('.latest-afp-name');
    if (nameEl) {
      const existingBadge = nameEl.querySelector('.my-afp-badge');
      if (isMatch && !existingBadge) {
        const b = document.createElement('span');
        b.className = 'my-afp-badge';
        b.textContent = 'MI FONDO';
        nameEl.appendChild(b);
      } else if (!isMatch && existingBadge) {
        existingBadge.remove();
      }
    }
  });
}

async function abrirModalSimulador() {
  const modal = document.getElementById('modal-simulador');
  if (!modal) return;
  modal.classList.remove('hidden');

  if (lastInversionSaldoClp === null) {
    try {
      const invRes = await fetch('/api/inversion');
      const invData = await invRes.json();
      if (invData.configurada && invData.seguimiento && invData.seguimiento.saldo_actual_clp > 0) {
        lastInversionSaldoClp = Math.round(invData.seguimiento.saldo_actual_clp);
      }
    } catch (e) {
      console.warn('No se pudo obtener saldo de inversión para el simulador:', e);
    }
  }

  const capInput = document.getElementById('sim-capital-input');
  if (capInput && lastInversionSaldoClp !== null && lastInversionSaldoClp > 0) {
    capInput.value = lastInversionSaldoClp;
  }

  if (!lastLiveFactors) {
    await cargarMonitorPredictivo(currentFondo);
  }
  aplicarPresetSimulador('live');
  if (typeof window.montarAnalisisCambio === 'function') {
    window.montarAnalisisCambio('cf-panel-sim');
  }
}

function aplicarPresetSimulador(preset) {
  document.querySelectorAll('.sim-preset-btn').forEach(b => {
    b.classList.toggle('active', b.dataset.preset === preset);
  });

  const sRvExt = document.getElementById('sim-rv-ext');
  const sRvNac = document.getElementById('sim-rv-nac');
  const sUsd = document.getElementById('sim-usdclp');
  const sTasa = document.getElementById('sim-tasa');

  if (preset === 'live' && lastLiveFactors?.factores) {
    isLiveMode = true;
    const f = lastLiveFactors.factores;
    const acwi = f.ACWI?.var_1d_pct || 0;
    const sp500 = f.SP500?.var_1d_pct || 0;
    const dji = f.DOWJONES?.var_1d_pct || 0;
    const basketRvExt = (0.55 * acwi) + (0.30 * sp500) + (0.15 * dji);
    sRvExt.value = basketRvExt.toFixed(1);
    sRvNac.value = (f.CHILE_CLP?.var_1d_pct || 0).toFixed(1);
    sUsd.value = (f.USDCLP?.var_1d_pct || 0).toFixed(1);
    sTasa.value = 0;
  } else {
    isLiveMode = false;
    if (preset === 'crash') {
      sRvExt.value = -3.2; sRvNac.value = -2.4; sUsd.value = 1.8; sTasa.value = -15;
    } else if (preset === 'rates') {
      sRvExt.value = -0.8; sRvNac.value = -0.6; sUsd.value = 0.5; sTasa.value = 50;
    } else if (preset === 'dollar_drop') {
      sRvExt.value = 0.3; sRvNac.value = 0.2; sUsd.value = -2.5; sTasa.value = 0;
    } else if (preset === 'rally') {
      sRvExt.value = 2.6; sRvNac.value = 1.9; sUsd.value = -0.6; sTasa.value = -20;
    }
  }

  actualizarValoresSlidersYCalcular();
}

let simDebounceTimer = null;
function actualizarValoresSlidersYCalcular() {
  const rvExt = parseFloat(document.getElementById('sim-rv-ext').value);
  const rvNac = parseFloat(document.getElementById('sim-rv-nac').value);
  const usd = parseFloat(document.getElementById('sim-usdclp').value);
  const tasa = parseFloat(document.getElementById('sim-tasa').value);

  document.getElementById('val-rv-ext').textContent = `${rvExt > 0 ? '+' : ''}${rvExt.toFixed(1)}%`;
  document.getElementById('val-rv-nac').textContent = `${rvNac > 0 ? '+' : ''}${rvNac.toFixed(1)}%`;
  document.getElementById('val-usdclp').textContent = `${usd > 0 ? '+' : ''}${usd.toFixed(1)}%`;
  document.getElementById('val-tasa').textContent = `${tasa > 0 ? '+' : ''}${tasa} pb`;

  const modeBadge = document.getElementById('sim-mode-badge');
  if (modeBadge) modeBadge.textContent = isLiveMode ? 'Mercado en Vivo' : 'Escenario Simulado';

  clearTimeout(simDebounceTimer);
  simDebounceTimer = setTimeout(() => {
    ejecutarSimulacionTodos(isLiveMode ? null : rvExt, isLiveMode ? null : rvNac, isLiveMode ? null : usd, isLiveMode ? null : tasa);
  }, 120);
}

async function ejecutarSimulacionTodos(rvExt, rvNac, usd, tasa) {
  let url = '/api/simulador/todos';
  if (rvExt !== null) {
    url += `?shock_rv_ext=${rvExt}&shock_rv_nac=${rvNac}&shock_usdclp=${usd}&shock_tasa_pb=${tasa}`;
  }

  try {
    const res = await fetch(url);
    const data = await res.json();
    if (isCambioFondosMode && !lastAfpCuotasCache) {
      const afp = document.getElementById('inv-select-afp')?.value || 'CAPITAL';
      const afpRes = await fetch(`/api/afp/${afp}`);
      lastAfpCuotasCache = await afpRes.json();
    }
    renderizarMatrizSimulador(data.multifondos);
  } catch (err) {
    console.error('Error ejecutando simulación:', err);
  }
}

function renderizarMatrizSimulador(multifondos) {
  const container = document.getElementById('sim-fondos-matrix');
  const recBox = document.getElementById('sim-recommendation-box');
  const capital = parseFloat(document.getElementById('sim-capital-input')?.value || 0);
  if (!container || !multifondos) return;

  container.innerHTML = '';
  const fondosOrden = ['A', 'B', 'C', 'D', 'E'];
  const afpCuotasMap = {};
  if (lastAfpCuotasCache && lastAfpCuotasCache.fondos) {
    lastAfpCuotasCache.fondos.forEach(item => { afpCuotasMap[item.fondo] = item.valor_cuota; });
  }

  fondosOrden.forEach(f => {
    const info = multifondos[f];
    if (!info) return;
    const n = info.nowcast;
    const p = info.pesos_estructurales;
    const pct = n.retorno_estimado_pct;
    const sign = pct > 0 ? '+' : '';
    const cls = pct > 0 ? 'pos' : (pct < 0 ? 'neg' : 'neutral');
    const clpImpacto = capital * (pct / 100.0);
    const clpSign = clpImpacto > 0 ? '+' : '';

    const vcBase = afpCuotasMap[f] || n.cuota_actual_promedio || 0;
    const factor4d = Math.pow(1 + pct / 100.0, 4);
    const vcT4 = vcBase > 0 ? vcBase * factor4d : n.cuota_proyectada;
    const saldoT4 = Math.round(capital * factor4d);
    const cuotasT4 = vcT4 > 0 ? (saldoT4 / vcT4) : 0;
    const pct4d = (factor4d - 1) * 100.0;
    const sign4d = pct4d > 0 ? '+' : '';
    const cls4d = pct4d > 0 ? 'pos' : (pct4d < 0 ? 'neg' : 'neutral');

    const card = document.createElement('div');
    card.className = `sim-fondo-card ${n.nivel_alerta}`;
    if (isCambioFondosMode) {
      const afpNombre = lastAfpCuotasCache?.afp || 'AFP';
      const saldoT4Str = '$' + new Intl.NumberFormat('es-CL', { maximumFractionDigits: 0 }).format(saldoT4);
      card.innerHTML = `
        <div class="sim-f-name">
          <strong>Fondo ${f}</strong>
          <small>${afpNombre} · Actual: ${formatCLP(vcBase)}</small>
        </div>
        <div class="sim-f-bar-wrap">
          <span class="sim-f-senal" style="color: #7dd3fc;">Cuota T+4 (4d háb.): ${formatCLP(vcT4)}</span>
          <span class="sim-f-weights">Quedarías con <strong>${cuotasT4.toFixed(4)} cuotas</strong></span>
        </div>
        <div class="sim-f-pct ${cls4d}">${sign4d}${pct4d.toFixed(2)}% <small style="display:block;font-size:0.6rem;color:var(--text-muted);">proy. 4d háb.</small></div>
        <div class="sim-f-clp" style="color: #7dd3fc;">${saldoT4Str} <small style="display:block;font-size:0.6rem;color:var(--text-muted);">Saldo Est. T+4</small></div>
      `;
    } else {
      card.innerHTML = `
        <div class="sim-f-name">
          <strong>Fondo ${f}</strong>
          <small>RV: ${p.rv_ext_pct + p.rv_nac_pct}% · RF: ${p.rf_total_pct}%</small>
        </div>
        <div class="sim-f-bar-wrap">
          <span class="sim-f-senal ${cls}">${n.senal}</span>
          <span class="sim-f-weights">Exp. Dólar: ${p.fx_exp_pct}% · Cuota Est.: ${formatCLP(n.cuota_proyectada)}</span>
        </div>
        <div class="sim-f-pct ${cls}">${sign}${pct.toFixed(2)}%</div>
        <div class="sim-f-clp ${cls}">${clpSign}$${new Intl.NumberFormat('es-CL', {maximumFractionDigits: 0}).format(clpImpacto)}</div>
      `;
    }
    container.appendChild(card);
  });

  // Diagnóstico para el fondo actualmente seleccionado
  const activeInfo = multifondos[currentFondo];
  if (recBox && activeInfo) {
    const n = activeInfo.nowcast;
    const d = activeInfo.desglose_contribucion_pct;
    recBox.innerHTML = `
      <strong style="color: var(--text-primary); display: block; margin-bottom: 4px;">
        <i class="fa-solid fa-shield-halved" style="color: var(--accent-blue);"></i>
        Diagnóstico para tu Fondo Activo (Fondo ${currentFondo}): ${n.senal}
      </strong>
      <p>${n.recomendacion}</p>
      <div style="margin-top: 6px; font-family: var(--font-mono); font-size: 0.68rem; color: var(--text-muted);">
        Desglose de impacto: RV Global (${d.renta_variable_ext > 0 ? '+' : ''}${d.renta_variable_ext}%) · 
        Bolsa Local (${d.renta_variable_nac > 0 ? '+' : ''}${d.renta_variable_nac}%) · 
        Dólar (${d.tipo_cambio_usd > 0 ? '+' : ''}${d.tipo_cambio_usd}%) · 
        Renta Fija (${(d.renta_fija_ext + d.renta_fija_nac) > 0 ? '+' : ''}${(d.renta_fija_ext + d.renta_fija_nac).toFixed(3)}%)
      </div>
    `;
  }
}

// Listeners del Simulador y Monitor Predictivo
document.addEventListener('DOMContentLoaded', () => {
  const btnOpenSim = document.getElementById('btn-open-simulador');
  const btnLaunchFromTab = document.getElementById('btn-launch-sim-from-tab');
  const btnCloseSim = document.getElementById('btn-close-sim');
  const modalSim = document.getElementById('modal-simulador');
  const btnRefreshMarket = document.getElementById('btn-refresh-market');

  if (btnOpenSim) btnOpenSim.addEventListener('click', abrirModalSimulador);
  if (btnLaunchFromTab) btnLaunchFromTab.addEventListener('click', abrirModalSimulador);
  if (btnCloseSim && modalSim) {
    btnCloseSim.addEventListener('click', () => modalSim.classList.add('hidden'));
    modalSim.addEventListener('click', (e) => {
      if (e.target === modalSim) modalSim.classList.add('hidden');
    });
  }

  if (btnRefreshMarket) {
    btnRefreshMarket.addEventListener('click', async () => {
      showToast('Actualizando indicadores externos de mercado...');
      await cargarMonitorPredictivo(currentFondo, true);
    });
  }

  document.querySelectorAll('.sim-preset-btn').forEach(btn => {
    btn.addEventListener('click', () => aplicarPresetSimulador(btn.dataset.preset));
  });

  const btnCambioFondos = document.getElementById('btn-sim-cambio-fondos');
  if (btnCambioFondos) {
    btnCambioFondos.addEventListener('click', async () => {
      isCambioFondosMode = !isCambioFondosMode;
      btnCambioFondos.classList.toggle('active', isCambioFondosMode);
      lastAfpCuotasCache = null;
      actualizarValoresSlidersYCalcular();
    });
  }

  ['sim-rv-ext', 'sim-rv-nac', 'sim-usdclp', 'sim-tasa'].forEach(id => {
    const el = document.getElementById(id);
    if (el) {
      el.addEventListener('input', () => {
        isLiveMode = false;
        document.querySelectorAll('.sim-preset-btn').forEach(b => b.classList.remove('active'));
        actualizarValoresSlidersYCalcular();
      });
    }
  });

  const capInput = document.getElementById('sim-capital-input');
  if (capInput) {
    capInput.addEventListener('input', actualizarValoresSlidersYCalcular);
  }

  // Formulario de configuración permanente de Mi Inversión Diaria (Obligatorio / APV)
  document.querySelectorAll('#inv-tipo-pills .pill').forEach(btn => {
    btn.addEventListener('click', () => {
      document.querySelectorAll('#inv-tipo-pills .pill').forEach(b => b.classList.remove('active'));
      btn.classList.add('active');
      currentInvTipo = btn.dataset.tipo || 'obligatorio';
      cargarMiInversion();
    });
  });

  const formInv = document.getElementById('form-mi-inversion');
  if (formInv) {
    formInv.addEventListener('submit', async (e) => {
      e.preventDefault();
      await guardarMiInversion();
    });
  }
});

// =========================================================================
// MI INVERSIÓN DIARIA (FONDO OBLIGATORIO Y APV EN SQLITE)
// =========================================================================

let currentInvTipo = 'obligatorio';

function formatCLPInt(val) {
  if (val === null || val === undefined || isNaN(val)) return '-';
  const sign = val > 0 ? '+' : (val < 0 ? '-' : '');
  const absFormatted = new Intl.NumberFormat('es-CL', {
    minimumFractionDigits: 0,
    maximumFractionDigits: 0
  }).format(Math.abs(val));
  return `${sign}$${absFormatted}`;
}

async function cargarMiInversion() {
  try {
    const res = await fetch(`/api/inversion?tipo=${currentInvTipo}`);
    const data = await res.json();
    renderizarMiInversion(data, true);
    actualizarContadorHistorial(data);
  } catch (err) {
    console.error('Error cargando mi inversión:', err);
  }
}

async function actualizarContadorHistorial(invData = null) {
  const pill = document.getElementById('historial-count-pill');
  if (!pill) return;
  try {
    const res = await fetch('/api/historial?periodo=1y');
    const hist = await res.json();
    pill.textContent = hist.resumen_periodo?.total_registros ?? '--';
  } catch (e) {
    if (invData?.configurada) pill.textContent = 'BD';
  }
}

async function guardarMiInversion() {
  const afp = document.getElementById('inv-select-afp')?.value || 'HABITAT';
  const fondo = document.getElementById('inv-select-fondo')?.value || 'B';
  const montoRaw = document.getElementById('input-inv-monto')?.value;
  const cuotasRaw = document.getElementById('input-inv-cuotas')?.value;
  const feedback = document.getElementById('inv-save-feedback');
  const btn = document.getElementById('btn-save-inv');

  const monto_clp = montoRaw !== '' && montoRaw !== undefined ? parseFloat(montoRaw) : null;
  const cuotas_fijas = cuotasRaw !== '' && cuotasRaw !== undefined ? parseFloat(cuotasRaw) : null;

  if (btn) btn.disabled = true;
  try {
    const res = await fetch('/api/inversion', {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ tipo: currentInvTipo, afp, fondo, monto_clp, cuotas_fijas })
    });
    const data = await res.json();
    renderizarMiInversion(data, true);

    if (feedback) {
      feedback.textContent = data.configurada ? 'Guardado en BD' : 'Regla limpiada';
      setTimeout(() => { feedback.textContent = ''; }, 3500);
    }
    actualizarContadorHistorial(data);
    showToast(data.configurada
      ? `Inversión guardada (${afp} · Fondo ${fondo})`
      : 'Configuración de inversión eliminada'
    );
  } catch (err) {
    console.error('Error guardando inversión:', err);
    showToast('Error al guardar la inversión');
  } finally {
    if (btn) btn.disabled = false;
  }
}

function renderizarMiInversion(data, syncInputs = false) {
  const badge = document.getElementById('inv-status-badge');
  const lblCuotas = document.getElementById('inv-lbl-cuotas');
  const elSaldo = document.getElementById('inv-saldo-sp');
  const elDia = document.getElementById('inv-dia-clp');
  const elNowcast = document.getElementById('inv-nowcast-clp');
  const elTotal = document.getElementById('inv-total-clp');

  if (syncInputs && data.config) {
    const selAfp = document.getElementById('inv-select-afp');
    const selFondo = document.getElementById('inv-select-fondo');
    const inpMonto = document.getElementById('input-inv-monto');
    const inpCuotas = document.getElementById('input-inv-cuotas');

    if (selAfp && data.config.afp) selAfp.value = data.config.afp;
    if (selFondo && data.config.fondo) selFondo.value = data.config.fondo;
    if (inpMonto) inpMonto.value = data.config.monto_clp !== null && data.config.monto_clp !== undefined ? data.config.monto_clp : '';
    if (inpCuotas) inpCuotas.value = data.config.cuotas_fijas !== null && data.config.cuotas_fijas !== undefined ? data.config.cuotas_fijas : '';
  }

  if (!data.configurada || !data.seguimiento) {
    lastInversionSaldoClp = null;
    lastInversionConfig = null;
    actualizarResaltadoMiAfp();
    if (badge) {
      badge.textContent = 'Sin configurar';
      badge.className = 'badge badge-accent';
    }
    if (lblCuotas) lblCuotas.textContent = '--';
    if (elSaldo) elSaldo.textContent = '--';
    if (elDia) elDia.textContent = '--';
    if (elNowcast) elNowcast.textContent = '--';
    if (elTotal) elTotal.textContent = '--';
    return;
  }

  const s = data.seguimiento;
  lastInversionConfig = { afp: s.afp, fondo: s.fondo };
  actualizarResaltadoMiAfp();
  if (s.saldo_actual_clp > 0) {
    lastInversionSaldoClp = Math.round(s.saldo_actual_clp);
    const capInput = document.getElementById('sim-capital-input');
    if (capInput) capInput.value = lastInversionSaldoClp;
  }
  if (badge) {
    badge.textContent = `${s.afp} · Fondo ${s.fondo} (${formatFechaCL(s.fecha_sp)})`;
    badge.className = 'badge badge-highlight';
  }
  if (lblCuotas) lblCuotas.textContent = s.cuotas_efectivas.toFixed(2);
  if (elSaldo) {
    elSaldo.textContent = '$' + new Intl.NumberFormat('es-CL', { maximumFractionDigits: 0 }).format(s.saldo_actual_clp);
  }
  if (elDia) {
    const cls = s.ganancia_dia_sp_clp >= 0 ? 'pos' : 'neg';
    const pctSign = s.variacion_dia_pct >= 0 ? '+' : '';
    elDia.innerHTML = `<span class="${cls}">${formatCLPInt(s.ganancia_dia_sp_clp)} (${pctSign}${s.variacion_dia_pct.toFixed(2)}%)</span>`;
  }
  const elNowcastBreakdown = document.getElementById('inv-nowcast-breakdown');
  if (elNowcast) {
    if (s.proyeccion_hoy_clp !== null && s.nowcast_pct !== null) {
      const cls = s.proyeccion_hoy_clp >= 0 ? 'pos' : 'neg';
      const pctSign = s.nowcast_pct >= 0 ? '+' : '';
      elNowcast.innerHTML = `<span class="${cls}">${formatCLPInt(s.proyeccion_hoy_clp)} (${pctSign}${s.nowcast_pct.toFixed(2)}%)</span>`;
      if (elNowcastBreakdown) {
        if (s.proyeccion_bolsa_clp !== null && s.proyeccion_dolar_clp !== null) {
          elNowcastBreakdown.textContent = `Bolsa/Bonos: ${formatCLPInt(s.proyeccion_bolsa_clp)} | Dólar: ${formatCLPInt(s.proyeccion_dolar_clp)}`;
        } else {
          elNowcastBreakdown.textContent = '';
        }
      }
    } else {
      elNowcast.textContent = '--';
      if (elNowcastBreakdown) elNowcastBreakdown.textContent = '';
    }
  }
  if (elTotal) {
    if (s.ganancia_total_clp !== null) {
      const cls = s.ganancia_total_clp >= 0 ? 'pos' : 'neg';
      const pctSign = s.ganancia_total_pct >= 0 ? '+' : '';
      elTotal.innerHTML = `<span class="${cls}">${formatCLPInt(s.ganancia_total_clp)} (${pctSign}${s.ganancia_total_pct.toFixed(2)}%)</span>`;
    } else {
      elTotal.innerHTML = '<span class="neutral">Sin base CLP</span>';
    }
  }
}

// =========================================================================
// HISTORIAL DIARIO PERMANENTE (SEGMENTADORES Y EXPORTACIÓN .XLSX)
// =========================================================================

let currentHistPeriodo = '1m';

function getHistorialParams() {
  const tipo = document.getElementById('hist-select-tipo')?.value || currentInvTipo || 'obligatorio';
  const afp = document.getElementById('hist-select-afp')?.value || 'HABITAT';
  const fondo = document.getElementById('hist-select-fondo')?.value || 'A';
  const anio = document.getElementById('hist-select-anio')?.value || 'all';
  const mes = document.getElementById('hist-select-mes')?.value || 'all';
  const dia = document.getElementById('hist-select-dia')?.value || 'all';
  const fechaSel = document.getElementById('hist-select-fecha');
  const fecha = (currentHistPeriodo === 'diario' && fechaSel && fechaSel.value) ? fechaSel.value : '';

  const params = new URLSearchParams({ tipo, periodo: currentHistPeriodo, afp, fondo });
  if (fecha) params.set('fecha', fecha);
  if (anio !== 'all') params.set('anio', anio);
  if (mes !== 'all') params.set('mes', mes);
  if (dia !== 'all') params.set('dia', dia);
  return params;
}

function inicializarSelectoresFechaHistorial() {
  const selDia = document.getElementById('hist-select-dia');
  if (selDia && selDia.options.length <= 1) {
    for (let d = 1; d <= 31; d++) {
      const opt = document.createElement('option');
      opt.value = String(d);
      opt.textContent = String(d).padStart(2, '0');
      selDia.appendChild(opt);
    }
  }
}

async function abrirModalHistorial() {
  const modal = document.getElementById('modal-historial');
  if (!modal) return;

  // Sincronizar AFP y Fondo por defecto con la configuración de Mi Inversión (si existe)
  const invAfp = document.getElementById('inv-select-afp')?.value;
  const invFondo = document.getElementById('inv-select-fondo')?.value;
  const histAfp = document.getElementById('hist-select-afp');
  const histFondo = document.getElementById('hist-select-fondo');

  const histTipo = document.getElementById('hist-select-tipo');
  if (histTipo) histTipo.value = currentInvTipo;

  try {
    const invRes = await fetch(`/api/inversion?tipo=${currentInvTipo}`);
    const invData = await invRes.json();
    if (invData.configurada && invData.config) {
      if (histAfp) histAfp.value = invData.config.afp;
      if (histFondo) histFondo.value = invData.config.fondo;
    } else {
      if (histAfp && invAfp) histAfp.value = invAfp;
      if (histFondo) histFondo.value = currentFondo || invFondo || 'A';
    }
  } catch (e) {
    if (histFondo) histFondo.value = currentFondo || 'A';
  }

  inicializarSelectoresFechaHistorial();
  modal.classList.remove('hidden');
  await cargarHistorialDiario();
}

async function cargarHistorialDiario() {
  const params = getHistorialParams();
  const selFecha = document.getElementById('hist-select-fecha');
  if (selFecha) {
    selFecha.classList.toggle('hidden', currentHistPeriodo !== 'diario');
  }

  try {
    const res = await fetch(`/api/historial?${params.toString()}`);
    const data = await res.json();
    renderizarModalHistorial(data);
  } catch (err) {
    console.error('Error cargando historial diario:', err);
    showToast('Error al cargar historial diario');
  }
}

function renderizarModalHistorial(data) {
  const subtitle = document.getElementById('modal-hist-subtitle');
  const selFecha = document.getElementById('hist-select-fecha');
  const tbody = document.getElementById('hist-table-body');
  const pill = document.getElementById('historial-count-pill');

  if (subtitle) {
    const tipoLabels = { obligatorio: 'Fondo Obligatorio', apv: 'APV', cuenta2: 'Cuenta 2' };
    const tipoNombre = tipoLabels[data.tipo] || 'Fondo Obligatorio';
    const desc = data.con_inversion_personal
      ? 'Seguimiento permanente de tu inversión en BD SQLite'
      : 'Registro histórico oficial de cuotas (configura tu inversión para ver montos en CLP)';
    subtitle.textContent = `[${tipoNombre}] ${data.afp} · Fondo ${data.fondo} — ${desc}`;
  }

  // Poblar selector de fechas disponibles para modo Diario
  if (selFecha && data.fechas_disponibles) {
    const prevVal = selFecha.value;
    selFecha.innerHTML = '';
    data.fechas_disponibles.forEach(f => {
      const opt = document.createElement('option');
      opt.value = f;
      opt.textContent = formatFechaCL(f);
      if (prevVal === f) opt.selected = true;
      selFecha.appendChild(opt);
    });
  }

  const r = data.resumen_periodo || {};
  if (pill && data.periodo === '1y') {
    pill.textContent = r.total_registros ?? '--';
  }

  const kpiDias = document.getElementById('hist-kpi-dias');
  const kpiVar = document.getElementById('hist-kpi-var');
  const kpiRentClp = document.getElementById('hist-kpi-rent-clp');
  const kpiSaldo = document.getElementById('hist-kpi-saldo');

  if (kpiDias) kpiDias.textContent = `${r.total_registros || 0} día${r.total_registros === 1 ? '' : 's'}`;
  if (kpiVar) kpiVar.innerHTML = formatRent(r.variacion_periodo_pct);
  if (kpiRentClp) {
    if (r.rentabilidad_periodo_clp !== null && r.rentabilidad_periodo_clp !== undefined) {
      const cls = r.rentabilidad_periodo_clp >= 0 ? 'pos' : 'neg';
      kpiRentClp.innerHTML = `<span class="${cls}">${formatCLPInt(r.rentabilidad_periodo_clp)}</span>`;
    } else {
      kpiRentClp.innerHTML = '<span class="neutral">Sin inversión</span>';
    }
  }
  if (kpiSaldo) {
    kpiSaldo.textContent = r.saldo_cierre_clp !== null && r.saldo_cierre_clp !== undefined
      ? '$' + new Intl.NumberFormat('es-CL', { maximumFractionDigits: 0 }).format(r.saldo_cierre_clp)
      : '--';
  }

  if (!tbody) return;
  tbody.innerHTML = '';

  const registros = data.registros || [];
  if (registros.length === 0) {
    tbody.innerHTML = '<tr><td colspan="8" style="text-align:center; padding: 18px; color: var(--text-muted);">No hay registros para el periodo seleccionado.</td></tr>';
    return;
  }

  registros.forEach(item => {
    const tr = document.createElement('tr');
    const cuotasTxt = item.cuotas_fijas !== null && item.cuotas_fijas !== undefined
      ? Number(item.cuotas_fijas).toFixed(2)
      : '-';
    const saldoTxt = item.saldo_clp !== null && item.saldo_clp !== undefined
      ? '$' + new Intl.NumberFormat('es-CL', { maximumFractionDigits: 0 }).format(item.saldo_clp)
      : '-';
    const rentDiaTxt = item.rentabilidad_dia_clp !== null && item.rentabilidad_dia_clp !== undefined
      ? `<span class="${item.rentabilidad_dia_clp >= 0 ? 'pos' : 'neg'}">${formatCLPInt(item.rentabilidad_dia_clp)}</span>`
      : '<span class="neutral">-</span>';
    const ganAcumTxt = item.ganancia_acumulada_clp !== null && item.ganancia_acumulada_clp !== undefined
      ? `<span class="${item.ganancia_acumulada_clp >= 0 ? 'pos' : 'neg'}">${formatCLPInt(item.ganancia_acumulada_clp)}</span>`
      : '<span class="neutral">-</span>';
    const estadoBadge = item.es_provisorio === 1
      ? '<span class="badge badge-prov">Provisorio</span>'
      : '<span class="badge badge-conf">Confirmado</span>';

    tr.innerHTML = `
      <td>${formatFechaCL(item.fecha)}</td>
      <td class="text-right">${formatCLP(item.valor_cuota)}</td>
      <td class="text-right">${formatRent(item.variacion_dia_pct)}</td>
      <td class="text-right">${cuotasTxt}</td>
      <td class="text-right hist-saldo-cell"><strong>${saldoTxt}</strong></td>
      <td class="text-right">${rentDiaTxt}</td>
      <td class="text-right">${ganAcumTxt}</td>
      <td class="text-center">${estadoBadge}</td>
    `;
    tbody.appendChild(tr);
  });
}

async function exportarHistorialXlsx() {
  const params = getHistorialParams();
  params.set('_t', String(Date.now()));
  showToast('Generando archivo Excel (.xlsx)...');

  try {
    const res = await fetch(`/api/historial/export?${params.toString()}`, { cache: 'no-store' });
    if (!res.ok) throw new Error(`HTTP ${res.status}`);

    const blob = await res.blob();
    const disp = res.headers.get('Content-Disposition') || '';
    const match = disp.match(/filename="([^"]+)"/);
    const filename = match ? match[1] : `historial_afp_${Date.now()}.xlsx`;

    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = filename;
    document.body.appendChild(a);
    a.click();
    a.remove();
    URL.revokeObjectURL(url);
  } catch (err) {
    console.error('Error exportando .xlsx:', err);
    showToast('Error al exportar el archivo Excel.');
  }
}

document.addEventListener('DOMContentLoaded', () => {
  const btnOpenHist = document.getElementById('btn-open-historial');
  const btnInvHist = document.getElementById('btn-inv-historial');
  const btnCloseHist = document.getElementById('btn-close-historial');
  const modalHist = document.getElementById('modal-historial');
  const btnExportXlsx = document.getElementById('btn-export-xlsx');

  if (btnOpenHist) btnOpenHist.addEventListener('click', abrirModalHistorial);
  if (btnInvHist) btnInvHist.addEventListener('click', abrirModalHistorial);
  if (btnCloseHist && modalHist) {
    btnCloseHist.addEventListener('click', () => modalHist.classList.add('hidden'));
    modalHist.addEventListener('click', (e) => {
      if (e.target === modalHist) modalHist.classList.add('hidden');
    });
  }
  if (btnExportXlsx) {
    btnExportXlsx.addEventListener('click', exportarHistorialXlsx);
  }

  document.querySelectorAll('#hist-period-pills .pill').forEach(btn => {
    btn.addEventListener('click', () => {
      document.querySelectorAll('#hist-period-pills .pill').forEach(b => b.classList.remove('active'));
      btn.classList.add('active');
      currentHistPeriodo = btn.dataset.period;
      // Al elegir un periodo rápido, limpiar filtros manuales de año/mes/día
      const sAnio = document.getElementById('hist-select-anio');
      const sMes = document.getElementById('hist-select-mes');
      const sDia = document.getElementById('hist-select-dia');
      if (sAnio) sAnio.value = 'all';
      if (sMes) sMes.value = 'all';
      if (sDia) sDia.value = 'all';
      cargarHistorialDiario();
    });
  });

  ['hist-select-tipo', 'hist-select-fecha', 'hist-select-afp', 'hist-select-fondo', 'hist-select-anio', 'hist-select-mes', 'hist-select-dia'].forEach(id => {
    const el = document.getElementById(id);
    if (el) {
      el.addEventListener('change', () => {
        if (id === 'hist-select-anio' && el.value === 'all') {
          currentHistPeriodo = 'all';
          document.querySelectorAll('#hist-period-pills .pill').forEach(b => {
            b.classList.toggle('active', b.dataset.period === 'all');
          });
        }
        cargarHistorialDiario();
      });
    }
  });

  // Inicializar notificaciones del navegador (resumen diario 18:30 hrs Chile) y popover de personalización
  cargarPreferenciasNotif();
  actualizarEstadoBotonNotif();
  const btnNotify = document.getElementById('btn-notify');
  if (btnNotify) {
    btnNotify.addEventListener('click', toggleNotificacionesNavegador);
  }

  const btnNotifyCfg = document.getElementById('btn-notify-config');
  const notifyPopover = document.getElementById('notify-popover');
  if (btnNotifyCfg && notifyPopover) {
    btnNotifyCfg.addEventListener('click', (e) => {
      e.stopPropagation();
      const abierto = !notifyPopover.classList.contains('hidden');
      notifyPopover.classList.toggle('hidden', abierto);
      btnNotifyCfg.setAttribute('aria-expanded', abierto ? 'false' : 'true');
    });
    document.addEventListener('click', (e) => {
      if (!notifyPopover.contains(e.target) && e.target !== btnNotifyCfg) {
        notifyPopover.classList.add('hidden');
        btnNotifyCfg.setAttribute('aria-expanded', 'false');
      }
    });
  }

  ['input-notify-trato', 'chk-notify-voice', 'chk-notify-1830'].forEach(id => {
    const el = document.getElementById(id);
    if (el) el.addEventListener('change', guardarPreferenciasNotif);
  });

  const btnTestNotify = document.getElementById('btn-test-notify');
  if (btnTestNotify) {
    btnTestNotify.addEventListener('click', async () => {
      if (!notificacionesActivas()) {
        await toggleNotificacionesNavegador();
      } else {
        await enviarNotificacionCierre(true);
      }
    });
  }

  verificarNotificacion1830();
});

// =========================================================================
// MONITOREO EN SEGUNDO PLANO (WEB WORKER SIN THROTTLING EN PESTAÑAS INACTIVAS)
// =========================================================================

let bgWorker = null;

function iniciarMonitorSegundoPlano() {
  if ('Worker' in window) {
    try {
      bgWorker = new Worker('/static/js/bg_monitor_worker.js');
      bgWorker.onmessage = (e) => {
        if (!e.data) return;
        if (e.data.type === 'TICK_1830') {
          verificarNotificacion1830();
        } else if (e.data.type === 'TICK_REFRESH') {
          autoRefreshEnVivo();
        }
      };
    } catch (err) {
      console.warn('No se pudo iniciar Web Worker, usando fallback setInterval:', err);
      setInterval(autoRefreshEnVivo, 60000);
      setInterval(verificarNotificacion1830, 30000);
    }
  } else {
    setInterval(autoRefreshEnVivo, 60000);
    setInterval(verificarNotificacion1830, 30000);
  }

  // Al volver a enfocar la pestaña, sincronizar de inmediato
  document.addEventListener('visibilitychange', () => {
    if (document.visibilityState === 'visible') {
      autoRefreshEnVivo();
      verificarNotificacion1830();
    }
  });
}

// =========================================================================
// NOTIFICACIONES DE ESCRITORIO DEL NAVEGADOR (CIERRE DIARIO 18:30 HRS CHILE)
// =========================================================================

function getPreferenciasNotif() {
  return {
    trato: (localStorage.getItem('afp_notify_trato') || 'señor').trim() || 'señor',
    vozJarvis: localStorage.getItem('afp_notify_voice') !== 'false',
    auto1830: localStorage.getItem('afp_notify_1830') !== 'false'
  };
}

function cargarPreferenciasNotif() {
  const p = getPreferenciasNotif();
  const inpTrato = document.getElementById('input-notify-trato');
  const chkVoz = document.getElementById('chk-notify-voice');
  const chk1830 = document.getElementById('chk-notify-1830');
  if (inpTrato) inpTrato.value = p.trato;
  if (chkVoz) chkVoz.checked = p.vozJarvis;
  if (chk1830) chk1830.checked = p.auto1830;
}

function guardarPreferenciasNotif() {
  const inpTrato = document.getElementById('input-notify-trato');
  const chkVoz = document.getElementById('chk-notify-voice');
  const chk1830 = document.getElementById('chk-notify-1830');
  if (inpTrato) localStorage.setItem('afp_notify_trato', inpTrato.value.trim() || 'señor');
  if (chkVoz) localStorage.setItem('afp_notify_voice', chkVoz.checked ? 'true' : 'false');
  if (chk1830) localStorage.setItem('afp_notify_1830', chk1830.checked ? 'true' : 'false');
  showToast('Preferencias de notificación guardadas.');
}

function notificacionesActivas() {
  return (
    'Notification' in window &&
    Notification.permission === 'granted' &&
    localStorage.getItem('afp_notify_enabled') === 'true'
  );
}

function actualizarEstadoBotonNotif() {
  const btn = document.getElementById('btn-notify');
  const icon = document.getElementById('notify-icon');
  if (!btn || !icon) return;

  const activas = notificacionesActivas();
  btn.classList.toggle('active', activas);
  btn.setAttribute('aria-pressed', activas ? 'true' : 'false');
  icon.className = activas ? 'fa-solid fa-bell' : 'fa-solid fa-bell-slash';
  btn.title = activas
    ? 'Notificaciones activas (cierre diario 18:30 hrs Chile) - Clic para desactivar'
    : 'Activar notificaciones del navegador (resumen diario 18:30 hrs Chile)';
}

async function toggleNotificacionesNavegador() {
  if (!('Notification' in window)) {
    showToast('Este navegador no soporta notificaciones de escritorio.');
    return;
  }

  if (notificacionesActivas()) {
    localStorage.setItem('afp_notify_enabled', 'false');
    actualizarEstadoBotonNotif();
    showToast('Notificaciones del navegador desactivadas.');
    return;
  }

  let perm = Notification.permission;
  if (perm === 'default') {
    perm = await Notification.requestPermission();
  }

  if (perm !== 'granted') {
    showToast('Permiso de notificaciones denegado en el navegador.');
    actualizarEstadoBotonNotif();
    return;
  }

  localStorage.setItem('afp_notify_enabled', 'true');
  actualizarEstadoBotonNotif();
  showToast('Notificaciones activadas: recibirás tu resumen a las 18:30 hrs (Chile).');
  await enviarNotificacionCierre(true);
}

function formatMontoHablado(valor) {
  const num = Math.round(Math.abs(valor || 0));
  return new Intl.NumberFormat('es-CL', { maximumFractionDigits: 0 }).format(num);
}

function numeroALetras(n) {
  n = Math.round(Math.abs(n || 0));
  if (n === 0) return 'cero';

  const unidades = ['', 'uno', 'dos', 'tres', 'cuatro', 'cinco', 'seis', 'siete', 'ocho', 'nueve'];
  const especiales = ['diez', 'once', 'doce', 'trece', 'catorce', 'quince', 'dieciséis', 'diecisiete', 'dieciocho', 'diecinueve'];
  const veintis = ['veinte', 'veintiuno', 'veintidós', 'veintitrés', 'veinticuatro', 'veinticinco', 'veintiséis', 'veintisiete', 'veintiocho', 'veintinueve'];
  const decenas = ['', '', '', 'treinta', 'cuarenta', 'cincuenta', 'sesenta', 'setenta', 'ochenta', 'noventa'];
  const centenas = ['', 'ciento', 'doscientos', 'trescientos', 'cuatrocientos', 'quinientos', 'seiscientos', 'setecientos', 'ochocientos', 'novecientos'];

  function convertirMenorMil(num, apocoparUno = false) {
    if (num === 0) return '';
    if (num === 100) return 'cien';
    let texto = '';
    const c = Math.floor(num / 100);
    const resto = num % 100;
    if (c > 0) texto += centenas[c] + (resto > 0 ? ' ' : '');

    if (resto > 0) {
      if (resto < 10) {
        texto += (apocoparUno && resto === 1) ? 'un' : unidades[resto];
      } else if (resto < 20) {
        texto += especiales[resto - 10];
      } else if (resto < 30) {
        if (apocoparUno && resto === 21) texto += 'veintiún';
        else texto += veintis[resto - 20];
      } else {
        const d = Math.floor(resto / 10);
        const u = resto % 10;
        texto += decenas[d];
        if (u > 0) {
          texto += ' y ' + ((apocoparUno && u === 1) ? 'un' : unidades[u]);
        }
      }
    }
    return texto;
  }

  function convertirHastaMillon(num, apocoparUno = false) {
    if (num < 1000) return convertirMenorMil(num, apocoparUno);
    const miles = Math.floor(num / 1000);
    const resto = num % 1000;
    let texto = miles === 1 ? 'mil' : convertirMenorMil(miles, true) + ' mil';
    if (resto > 0) texto += ' ' + convertirMenorMil(resto, apocoparUno);
    return texto;
  }

  const millones = Math.floor(n / 1000000);
  const restoMillon = n % 1000000;
  let resultado = '';
  if (millones > 0) {
    resultado += millones === 1 ? 'un millón' : convertirHastaMillon(millones, true) + ' millones';
    if (restoMillon > 0) resultado += ' ';
  }
  if (restoMillon > 0) {
    resultado += convertirHastaMillon(restoMillon, false);
  }
  return resultado.trim();
}

function hablarJarvis(texto) {
  if (!('speechSynthesis' in window) || !texto) return;
  try {
    window.speechSynthesis.cancel();
    const utter = new SpeechSynthesisUtterance(texto);
    utter.lang = 'es-CL';
    utter.rate = 0.94;
    utter.pitch = 0.88;

    const voces = window.speechSynthesis.getVoices() || [];
    const vocesEs = voces.filter(v => (v.lang || '').toLowerCase().startsWith('es'));
    const masculina = vocesEs.find(v => /pablo|jorge|raul|alonso|diego|carlos|mateo|male|google español/i.test(v.name));
    const elegida = masculina || vocesEs.find(v => /es-cl|es-es|es-mx|es-us/i.test(v.lang)) || vocesEs[0];
    if (elegida) utter.voice = elegida;

    window.speechSynthesis.speak(utter);
  } catch (e) {
    console.warn('Error en síntesis de voz Jarvis:', e);
  }
}

async function enviarNotificacionCierre(esPrueba = false) {
  if (!notificacionesActivas()) return;

  try {
    const tipos = [
      { key: 'obligatorio', label: 'Fondo Obligatorio' },
      { key: 'apv', label: 'APV' },
      { key: 'cuenta2', label: 'Cuenta 2' }
    ];
    const respuestas = await Promise.all(
      tipos.map(t => fetch(`/api/inversion?tipo=${t.key}`).then(r => r.json()).then(d => ({ ...d, label: t.label })))
    );
    const activas = respuestas.filter(r => r.configurada && r.seguimiento);

    let titulo = '';
    let cuerpo = '';
    let mensajeVoz = '';
    let iconoUrl = '/static/img/afp-hud-icon.svg';
    const prefs = getPreferenciasNotif();
    const trato = prefs.trato;

    if (activas.length > 0) {
      let totalSaldo = 0;
      let totalGanDia = 0;
      const lineasCuerpo = [];
      const partesVoz = [];

      activas.forEach(item => {
        const s = item.seguimiento;
        const saldo = Math.round(s.saldo_actual_clp || 0);
        const ganDia = Math.round(s.ganancia_dia_sp_clp || 0);
        totalSaldo += saldo;
        totalGanDia += ganDia;

        const saldoStr = '$' + formatMontoHablado(saldo);
        const varSign = s.variacion_dia_pct >= 0 ? '+' : '';
        lineasCuerpo.push(`${item.label} (${s.afp} ${s.fondo}): ${saldoStr} | Día: ${formatCLPInt(ganDia)} (${varSign}${s.variacion_dia_pct.toFixed(2)}%)`);

        const saldoHablado = numeroALetras(saldo);
        const ganHablado = numeroALetras(ganDia);
        const verbGan = ganDia >= 0 ? `con una ganancia de ${ganHablado} pesos` : `con una baja de ${ganHablado} pesos`;
        partesVoz.push(`En ${item.label}, su saldo es de ${saldoHablado} pesos, ${verbGan}`);
      });

      const esPosTotal = totalGanDia >= 0;
      iconoUrl = esPosTotal ? '/static/img/afp-hud-icon.svg' : '/static/img/afp-hud-alert.svg';
      const prefix = esPrueba ? '🔔 [Prueba] ' : '📊 ';
      titulo = `${prefix}AFP Monitor · Resumen ${activas.length > 1 ? 'Consolidado' : activas[0].label} (${esPosTotal ? '📈 Alza' : '📉 Baja'})`;

      if (activas.length > 1) {
        const totalSaldoStr = '$' + formatMontoHablado(totalSaldo);
        cuerpo = `💰 Total Consolidado: ${totalSaldoStr} | Día: ${formatCLPInt(totalGanDia)}\n` + lineasCuerpo.join('\n');
        const totalSaldoHablado = numeroALetras(totalSaldo);
        const totalGanHablado = numeroALetras(totalGanDia);
        const saludo = esPosTotal ? `Felicidades ${trato}, cerramos bien el día.` : `Ánimos ${trato}, mañana será otro día.`;
        const resumenTotalVoz = esPosTotal
          ? `Su saldo total consolidado es de ${totalSaldoHablado} pesos, con una rentabilidad diaria de ${totalGanHablado} pesos.`
          : `Su saldo total consolidado es de ${totalSaldoHablado} pesos, con una pérdida diaria de ${totalGanHablado} pesos.`;
        mensajeVoz = `${saludo} ${resumenTotalVoz} ${partesVoz.join('. ')}.`;
      } else {
        const s = activas[0].seguimiento;
        const saldoStr = '$' + formatMontoHablado(totalSaldo);
        const varSign = s.variacion_dia_pct >= 0 ? '+' : '';
        cuerpo = `💰 Saldo cierre (${formatFechaCL(s.fecha_sp)}): ${saldoStr}\n${esPosTotal ? '📈' : '📉'} Rentabilidad día: ${formatCLPInt(totalGanDia)} (${varSign}${s.variacion_dia_pct.toFixed(2)}%)`;
        if (s.proyeccion_hoy_clp !== null && s.nowcast_pct !== null) {
          const ncSign = s.nowcast_pct >= 0 ? '+' : '';
          cuerpo += `\n⏱️ Anticipo hoy (Nowcast): ${formatCLPInt(s.proyeccion_hoy_clp)} (${ncSign}${s.nowcast_pct.toFixed(2)}%)`;
        }
        const saludo = esPosTotal ? `Felicidades ${trato}, cerramos bien el día.` : `Ánimos ${trato}, mañana será otro día.`;
        mensajeVoz = `${saludo} ${partesVoz[0]}.`;
      }
    } else {
      const res = await fetch(`/api/resumen/${currentFondo}`);
      const resumen = await res.json();
      const top = resumen.afps && resumen.afps.length > 0 ? resumen.afps[0] : null;
      const prefix = esPrueba ? '🔔 [Prueba] ' : '📊 ';
      titulo = `${prefix}AFP Monitor · Cierre Fondo ${currentFondo}`;

      if (top) {
        const rentDia = top.rent_dia_pct || 0;
        const rSign = rentDia >= 0 ? '+' : '';
        iconoUrl = rentDia >= 0 ? '/static/img/afp-hud-icon.svg' : '/static/img/afp-hud-alert.svg';
        cuerpo = `📅 Cierre SP (${formatFechaCL(resumen.fecha)}): Líder ${top.afp} ${formatCLP(top.valor_cuota)} (${rSign}${rentDia.toFixed(2)}%).\nConfigura Mi Inversión para ver tu saldo en pesos.`;
        mensajeVoz = rentDia >= 0
          ? `Felicidades ${trato}, cerramos bien el día. El resumen del fondo ${currentFondo} ya está disponible.`
          : `Ánimos ${trato}, mañana será otro día. El resumen del fondo ${currentFondo} ya está disponible.`;
      } else {
        cuerpo = 'Resumen diario disponible en AFP Monitor Chile.';
        mensajeVoz = `Felicidades ${trato}, cerramos bien el día. El resumen del fondo ${currentFondo} ya está disponible.`;
      }
    }

    const notif = new Notification(titulo, {
      body: cuerpo,
      icon: iconoUrl,
      badge: '/static/img/afp-hud-icon.svg',
      requireInteraction: !esPrueba,
      silent: false,
      tag: esPrueba ? 'afp-cierre-prueba' : 'afp-cierre-1830'
    });
    notif.onclick = () => {
      window.focus();
      notif.close();
    };
    if (prefs.vozJarvis) {
      hablarJarvis(mensajeVoz);
    }
  } catch (err) {
    console.error('Error enviando notificación de cierre:', err);
  }
}

async function verificarNotificacion1830() {
  if (!notificacionesActivas() || !getPreferenciasNotif().auto1830) return;

  try {
    const ahora = new Date();
    const parts = new Intl.DateTimeFormat('en-CA', {
      timeZone: 'America/Santiago',
      year: 'numeric',
      month: '2-digit',
      day: '2-digit',
      hour: '2-digit',
      minute: '2-digit',
      weekday: 'short',
      hour12: false
    }).formatToParts(ahora);

    const map = {};
    parts.forEach(p => { map[p.type] = p.value; });

    const dow = map.weekday;
    if (dow === 'Sat' || dow === 'Sun') return;

    const hora = parseInt(map.hour, 10);
    const minuto = parseInt(map.minute, 10);
    const fechaHoyCL = `${map.year}-${map.month}-${map.day}`;

    // Verificar si la AFP/Fondo configurada en Mi Inversión ya publicó un nuevo valor cuota
    const tipos = ['obligatorio', 'apv', 'cuenta2'];
    const resps = await Promise.all(
      tipos.map(t => fetch(`/api/inversion?tipo=${t}`).then(r => r.json()).catch(() => null))
    );
    const activas = resps.filter(r => r && r.configurada && r.seguimiento && r.seguimiento.fecha_sp);

    if (activas.length > 0) {
      // Tomar la fecha SP más reciente entre las inversiones activas (todas deben tener su cierre publicado)
      const fechasSp = activas.map(a => a.seguimiento.fecha_sp);
      const fechaSpMin = fechasSp.slice().sort()[0];
      const ultimaNotifSp = localStorage.getItem('afp_last_notified_sp_date') || '';

      // Si nunca se había registrado una fecha previa, inicializarla sin disparar alerta por un cierre antiguo
      if (!ultimaNotifSp) {
        localStorage.setItem('afp_last_notified_sp_date', fechaSpMin);
        return;
      }

      // Solo disparar desde las 18:30 hrs cuando la AFP y fondo del usuario tengan una fecha SP nueva y CONFIRMADA
      const esHoraCierre = hora > 18 || (hora === 18 && minuto >= 30);
      const todasConfirmadas = activas.every(a => !a.seguimiento.es_provisorio);
      if (esHoraCierre && todasConfirmadas && fechaSpMin > ultimaNotifSp) {
        const diffDias = (new Date(fechaHoyCL + 'T12:00:00Z') - new Date(fechaSpMin + 'T12:00:00Z')) / 86400000;
        if (diffDias <= 3) {
          localStorage.setItem('afp_last_notified_sp_date', fechaSpMin);
          localStorage.setItem('afp_last_1830_notif_date', fechaHoyCL);
          await enviarNotificacionCierre(false);
        }
      }
      return;
    }

    // Fallback si no hay inversión configurada: horario 18:30 hrs
    if (hora === 18 && minuto >= 30 && minuto <= 59) {
      if (localStorage.getItem('afp_last_1830_notif_date') !== fechaHoyCL) {
        localStorage.setItem('afp_last_1830_notif_date', fechaHoyCL);
        await enviarNotificacionCierre(false);
      }
    }
  } catch (e) {
    console.error('Error verificando publicación AFP para notificación:', e);
  }
}



// ================================================================
// MODAL HISTORIAL DE VALORES CUOTA POR AFP Y FONDO
// ================================================================
(function initHistorialCuotasModal() {
  const btnOpen = document.getElementById('btn-hist-cuotas');
  const modal = document.getElementById('modal-hist-cuotas');
  const btnClose = document.getElementById('btn-close-hist-cuotas');
  const selFondo = document.getElementById('hc-fondo');
  const selAfp = document.getElementById('hc-afp');
  const selAnio = document.getElementById('hc-anio');
  const selMes = document.getElementById('hc-mes');
  const tbody = document.getElementById('hc-tbody');
  const totalBadge = document.getElementById('hc-total-badge');

  if (!btnOpen || !modal) return;

  async function cargarTabla() {
    if (!tbody) return;
    tbody.innerHTML = '<tr><td colspan="7" style="text-align:center;opacity:0.7;">Cargando registros...</td></tr>';
    const params = new URLSearchParams();
    params.set('fondo', selFondo.value || 'A');
    if (selAfp.value && selAfp.value !== 'TODAS') params.set('afp', selAfp.value);
    if (selAnio.value) params.set('anio', selAnio.value);
    if (selMes.value) params.set('mes', selMes.value);

    try {
      const res = await fetch(`/api/cuotas/historial?${params.toString()}`);
      const data = await res.json();

      if (selAnio && selAnio.options.length <= 1 && Array.isArray(data.anios_disponibles)) {
        data.anios_disponibles.forEach(y => {
          const opt = document.createElement('option');
          opt.value = y;
          opt.textContent = y;
          selAnio.appendChild(opt);
        });
      }

      if (totalBadge) {
        totalBadge.textContent = `${data.total || 0} registros (mostrando ${(data.registros || []).length})`;
      }

      if (!data.registros || data.registros.length === 0) {
        tbody.innerHTML = '<tr><td colspan="5" style="text-align:center;opacity:0.7;">Sin registros para los filtros seleccionados.</td></tr>';
        return;
      }

      tbody.innerHTML = data.registros.map(r => {
        const varPct = r.var_dia_pct;
        const varTxt = varPct !== null && varPct !== undefined
          ? `${varPct > 0 ? '+' : ''}${varPct.toFixed(2)}%`
          : '--';
        const varCls = varPct > 0 ? 'pos' : (varPct < 0 ? 'neg' : '');
        return `
          <tr>
            <td>${formatFechaCL(r.fecha)}</td>
            <td>Fondo ${r.fondo}</td>
            <td><strong>${r.afp}</strong></td>
            <td class="text-right">${formatCLP(r.valor_cuota)}</td>
            <td class="text-right ${varCls}">${varTxt}</td>
          </tr>
        `;
      }).join('');
    } catch (e) {
      tbody.innerHTML = '<tr><td colspan="5" style="text-align:center;color:#ef4444;">Error cargando historial de cuotas.</td></tr>';
    }
  }

  btnOpen.addEventListener('click', () => {
    if (typeof currentFondo !== 'undefined' && selFondo) selFondo.value = currentFondo;
    modal.classList.remove('hidden');
    cargarTabla();
  });

  if (btnClose) {
    btnClose.addEventListener('click', () => {
      modal.classList.add('hidden');
    });
  }

  modal.addEventListener('click', (e) => {
    if (e.target === modal) {
      modal.classList.add('hidden');
    }
  });

  [selFondo, selAfp, selAnio, selMes].forEach(el => {
    if (el) el.addEventListener('change', cargarTabla);
  });

  const btnExport = document.getElementById('btn-export-hc-xlsx');
  if (btnExport) {
    btnExport.addEventListener('click', () => {
      const params = new URLSearchParams();
      params.set('fondo', selFondo.value || 'A');
      if (selAfp.value && selAfp.value !== 'TODAS') params.set('afp', selAfp.value);
      if (selAnio.value) params.set('anio', selAnio.value);
      if (selMes.value) params.set('mes', selMes.value);
      window.location.href = `/api/cuotas/historial/export?${params.toString()}`;
    });
  }
})();


// ================================================================
// MODAL HISTORIAL DE PREDICCIONES NOWCAST
// ================================================================
(function initHistorialNowcastModal() {
  const btnOpen = document.getElementById('btn-hist-nowcast');
  const modal = document.getElementById('modal-hist-nowcast');
  const btnClose = document.getElementById('btn-close-hist-nowcast');
  const selFondo = document.getElementById('hn-fondo');
  const selFecha = document.getElementById('hn-fecha');
  const pillsWrap = document.getElementById('hn-period-pills');
  const tbody = document.getElementById('hn-tbody');
  const totalBadge = document.getElementById('hn-total-badge');

  if (!btnOpen || !modal) return;
  let activeDays = 'all';

  async function cargarTabla() {
    if (!tbody) return;
    tbody.innerHTML = '<tr><td colspan="7" style="text-align:center;opacity:0.7;">Cargando predicciones...</td></tr>';
    const params = new URLSearchParams();
    if (selFondo && selFondo.value) params.set('fondo', selFondo.value);

    try {
      const res = await fetch(`/api/simulador/registro?${params.toString()}`);
      const data = await res.json();
      let regs = data.registros || [];

      if (selFecha) {
        const prevVal = selFecha.value;
        const fechasUnicas = [...new Set(regs.map(r => r.fecha_prediccion).filter(Boolean))];
        selFecha.innerHTML = '<option value="">Día: Todos</option>';
        fechasUnicas.forEach(f => {
          const opt = document.createElement('option');
          opt.value = f;
          opt.textContent = formatFechaCL(f);
          selFecha.appendChild(opt);
        });
        if (prevVal && fechasUnicas.includes(prevVal)) selFecha.value = prevVal;
      }

      if (selFecha && selFecha.value) {
        regs = regs.filter(r => r.fecha_prediccion === selFecha.value);
      } else if (activeDays !== 'all') {
        const nDias = parseInt(activeDays, 10);
        const cutoff = new Date();
        cutoff.setDate(cutoff.getDate() - nDias);
        const cutoffIso = cutoff.toISOString().slice(0, 10);
        regs = regs.filter(r => (r.fecha_prediccion || '') >= cutoffIso);
      }

      if (totalBadge) totalBadge.textContent = `${regs.length} registros`;

      if (regs.length === 0) {
        tbody.innerHTML = '<tr><td colspan="8" style="text-align:center;opacity:0.7;">Sin predicciones guardadas aún (se registran al cierre diario >= 18:00 hrs).</td></tr>';
        return;
      }

      tbody.innerHTML = regs.map(r => {
        const nc = Number(r.retorno_estimado_pct || 0);
        const ncTxt = `${nc > 0 ? '+' : ''}${nc.toFixed(2)}%`;
        const ncCls = nc > 0 ? 'pos' : (nc < 0 ? 'neg' : '');
        const realVal = r.real_sp_pct;
        const realTxt = realVal !== null && realVal !== undefined ? `${realVal > 0 ? '+' : ''}${Number(realVal).toFixed(2)}%` : 'Pendiente';
        const realCls = realVal !== null && realVal !== undefined ? (realVal > 0 ? 'pos' : (realVal < 0 ? 'neg' : '')) : '';
        const acwi = r.acwi_pct !== null && r.acwi_pct !== undefined ? `${r.acwi_pct > 0 ? '+' : ''}${Number(r.acwi_pct).toFixed(2)}%` : '--';
        const sp5 = r.sp500_pct !== null && r.sp500_pct !== undefined ? `${r.sp500_pct > 0 ? '+' : ''}${Number(r.sp500_pct).toFixed(2)}%` : '--';
        const usd = r.usdclp_pct !== null && r.usdclp_pct !== undefined ? `${r.usdclp_pct > 0 ? '+' : ''}${Number(r.usdclp_pct).toFixed(2)}%` : '--';
        return `
          <tr>
            <td>${formatFechaCL(r.fecha_prediccion)}</td>
            <td>Fondo ${r.fondo}</td>
            <td class="text-right ${ncCls}"><strong>${ncTxt}</strong></td>
            <td class="text-right ${realCls}"><strong>${realTxt}</strong></td>
            <td>${r.senal || '--'}</td>
            <td class="text-right">${acwi}</td>
            <td class="text-right">${sp5}</td>
            <td class="text-right">${usd}</td>
          </tr>
        `;
      }).join('');
    } catch (e) {
      tbody.innerHTML = '<tr><td colspan="7" style="text-align:center;color:#ef4444;">Error cargando historial de predicciones.</td></tr>';
    }
  }

  btnOpen.addEventListener('click', () => {
    modal.classList.remove('hidden');
    cargarTabla();
  });

  if (btnClose) {
    btnClose.addEventListener('click', () => modal.classList.add('hidden'));
  }

  modal.addEventListener('click', (e) => {
    if (e.target === modal) modal.classList.add('hidden');
  });

  if (selFondo) selFondo.addEventListener('change', cargarTabla);
  if (selFecha) selFecha.addEventListener('change', cargarTabla);
  if (pillsWrap) {
    pillsWrap.querySelectorAll('.pill').forEach(btn => {
      btn.addEventListener('click', () => {
        pillsWrap.querySelectorAll('.pill').forEach(b => b.classList.remove('active'));
        btn.classList.add('active');
        activeDays = btn.dataset.days || 'all';
        if (selFecha) selFecha.value = '';
        cargarTabla();
      });
    });
  }

  const btnExportHn = document.getElementById('btn-export-hn-xlsx');
  if (btnExportHn) {
    btnExportHn.addEventListener('click', () => {
      const params = new URLSearchParams();
      if (selFondo && selFondo.value) params.set('fondo', selFondo.value);
      window.location.href = `/api/simulador/registro/export?${params.toString()}`;
    });
  }
})();


// ================================================================
// MODAL GRÁFICO DE EVOLUCIÓN DE INDICADORES DE MERCADO
// ================================================================
(function initFactorChartModal() {
  const modal = document.getElementById('modal-factor-chart');
  const btnClose = document.getElementById('btn-close-factor-chart');
  const btnExport = document.getElementById('btn-export-factor-xlsx');
  const titleEl = document.getElementById('modal-fc-title');
  const subEl = document.getElementById('modal-fc-subtitle');
  const valEl = document.getElementById('fc-val-actual');
  const v1El = document.getElementById('fc-var-1d');
  const v5El = document.getElementById('fc-var-5d');
  const vPerLabelEl = document.getElementById('fc-var-per-label');
  const fechaEl = document.getElementById('fc-fecha');
  const pillsWrap = document.getElementById('fc-period-pills');
  const canvas = document.getElementById('chartFactorEvolucion');

  if (!modal || !canvas) return;
  let factorChartInst = null;
  let activeFactorKey = null;
  let activeFactorPeriodo = '1m';

  function renderSerie(key, factorObj, periodoLabel) {
    if (titleEl) titleEl.textContent = factorObj.nombre || key;
    if (subEl) subEl.textContent = `Símbolo: ${factorObj.symbol || key} · Evolución ${periodoLabel.toUpperCase()} (${(factorObj.fechas || []).length} cierres)`;
    if (valEl) {
      valEl.textContent = key === 'USDCLP'
        ? `$${Number(factorObj.precio).toLocaleString('es-CL', { minimumFractionDigits: 1, maximumFractionDigits: 2 })} CLP`
        : factorObj.precio;
    }
    const fmtVar = (v) => {
      if (v === null || v === undefined) return '--';
      return `${v > 0 ? '+' : ''}${Number(v).toFixed(2)}%`;
    };
    if (v1El) {
      v1El.textContent = fmtVar(factorObj.var_1d_pct);
      v1El.className = `hist-sum-val ${factorObj.var_1d_pct >= 0 ? 'pos' : 'neg'}`;
    }
    const varPerVal = factorObj.var_periodo_pct !== undefined ? factorObj.var_periodo_pct : factorObj.var_5d_pct;
    if (vPerLabelEl) vPerLabelEl.textContent = `Var. ${periodoLabel.toUpperCase()}`;
    if (v5El) {
      v5El.textContent = fmtVar(varPerVal);
      v5El.className = `hist-sum-val ${varPerVal >= 0 ? 'pos' : 'neg'}`;
    }
    if (fechaEl) fechaEl.textContent = formatFechaCL(factorObj.fecha);

    const labels = (factorObj.fechas || []).map(formatFechaCL);
    const values = factorObj.closes || [];
    const colorLine = key === 'USDCLP' ? '#fbbf24' : '#38bdf8';

    if (factorChartInst) {
      factorChartInst.destroy();
      factorChartInst = null;
    }

    factorChartInst = new Chart(canvas.getContext('2d'), {
      type: 'line',
      data: {
        labels,
        datasets: [{
          label: factorObj.nombre || key,
          data: values,
          borderColor: colorLine,
          backgroundColor: key === 'USDCLP' ? 'rgba(251, 191, 36, 0.14)' : 'rgba(56, 189, 248, 0.14)',
          borderWidth: 2,
          pointRadius: values.length > 70 ? 1 : 2.5,
          pointHoverRadius: 5,
          fill: true,
          tension: 0.25
        }]
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        plugins: {
          legend: { display: false },
          tooltip: {
            backgroundColor: '#0f172a',
            borderColor: 'rgba(148, 163, 184, 0.25)',
            borderWidth: 1
          }
        },
        scales: {
          x: {
            ticks: { color: '#94a3b8', font: { size: 10 }, maxTicksLimit: 8 },
            grid: { color: 'rgba(148, 163, 184, 0.08)' }
          },
          y: {
            ticks: { color: '#94a3b8', font: { size: 10 } },
            grid: { color: 'rgba(148, 163, 184, 0.08)' }
          }
        }
      }
    });
  }

  async function cargarSeriePeriodo(key, periodo) {
    activeFactorPeriodo = periodo;
    if (subEl) subEl.textContent = `Cargando evolución ${periodo.toUpperCase()}...`;
    try {
      const res = await fetch(`/api/mercado/factor/${encodeURIComponent(key)}/serie?periodo=${encodeURIComponent(periodo)}`);
      if (!res.ok) throw new Error('Error consultando serie');
      const serie = await res.json();
      renderSerie(key, serie, periodo);
    } catch (e) {
      if (subEl) subEl.textContent = 'Error cargando evolución del período.';
    }
  }

  window.abrirGraficoFactor = function(key, factorObj) {
    activeFactorKey = key;
    activeFactorPeriodo = '1m';
    if (pillsWrap) {
      pillsWrap.querySelectorAll('.pill').forEach(b => b.classList.toggle('active', b.dataset.period === '1m'));
    }
    renderSerie(key, factorObj, '1m');
    modal.classList.remove('hidden');
  };

  if (pillsWrap) {
    pillsWrap.querySelectorAll('.pill').forEach(btn => {
      btn.addEventListener('click', () => {
        if (!activeFactorKey) return;
        pillsWrap.querySelectorAll('.pill').forEach(b => b.classList.remove('active'));
        btn.classList.add('active');
        cargarSeriePeriodo(activeFactorKey, btn.dataset.period || '1m');
      });
    });
  }

  if (btnClose) {
    btnClose.addEventListener('click', () => modal.classList.add('hidden'));
  }
  modal.addEventListener('click', (e) => {
    if (e.target === modal) modal.classList.add('hidden');
  });
  if (btnExport) {
    btnExport.addEventListener('click', () => {
      if (!activeFactorKey) return;
      window.location.href = `/api/mercado/factor/${encodeURIComponent(activeFactorKey)}/export?periodo=${encodeURIComponent(activeFactorPeriodo)}`;
    });
  }
})();


// ================================================================
// ASESOR TÁCTICO T+4, RADAR GEOPOLÍTICO, COMPRA DE CUOTAS Y VOZ
// ================================================================
(function initRadarTacticoT4() {
  const btnNav = document.getElementById('btn-open-radar-tactico');
  const badgeNav = document.getElementById('nav-tactical-badge');
  const miniCard = document.getElementById('sidebar-tactical-card');
  const miniTitle = document.getElementById('tactical-mini-title');
  const miniRisk = document.getElementById('tactical-mini-risk');
  const miniSub = document.getElementById('tactical-mini-sub');
  const miniBuy = document.getElementById('tactical-mini-buy');

  const modal = document.getElementById('modal-radar-tactico');
  const btnClose = document.getElementById('btn-close-radar-tactico');
  const selFondo = document.getElementById('rt-select-fondo');
  const btnVoice = document.getElementById('btn-rt-voice');
  const btnExport = document.getElementById('btn-export-rt-xlsx');

  let lastRadarData = null;

  function construirTextoVozTactico(data) {
    if (!data) return '';
    const prefs = typeof getPreferenciasNotif === 'function' ? getPreferenciasNotif() : { trato: 'inversionista' };
    const trato = prefs.trato || 'inversionista';
    const est = data.estrategia_cambio_t4 || {};
    const rad = data.radar_riesgo || {};
    const comp = data.compra_cuotas || {};
    const riskEntero = Math.round(rad.risk_score || 0);

    let intro = `Atención ${trato}. Reporte del asesor táctico. El índice de riesgo global se ubica en ${riskEntero} puntos sobre cien.`;
    let decision = '';
    if (est.accion === 'REFUGIO_DEFENSIVO') {
      decision = `Alerta de protección de capital: se sugiere migrar del Fondo ${est.fondo_actual} hacia el Fondo ${est.fondo_sugerido}, considerando que el cambio tomará cuatro días hábiles en materializarse.`;
    } else if (est.accion === 'CAMBIO_AGRESIVO') {
      decision = `Señal de oportunidad alcista: condiciones favorables para pasar del Fondo ${est.fondo_actual} hacia el Fondo ${est.fondo_sugerido} para capturar mayor rentabilidad tras los cuatro días hábiles.`;
    } else if (est.accion === 'EVITAR_TRAMPA_T4') {
      decision = `Precaución: evite cambiarse en piso hoy, ya que con el desfase de cuatro días hábiles podría cristalizar pérdidas justo en un rebote técnico.`;
    } else {
      decision = `Se recomienda mantener posición en el Fondo ${est.fondo_actual} bajo monitoreo activo.`;
    }

    let compra = '';
    if ((comp.buy_score || 0) >= 68) {
      compra = `Además, hoy es un excelente momento para comprar cuotas en APV o Cuenta 2, con un descuento de ${comp.descuento_max60d_pct} por ciento frente al máximo reciente.`;
    }
    return `${intro} ${decision} ${compra}`.trim();
  }

  function evaluarAlertaProactiva(data) {
    if (!data || !data.estrategia_cambio_t4 || !data.radar_riesgo) return;
    const est = data.estrategia_cambio_t4;
    const comp = data.compra_cuotas || {};
    const esRefugio = est.accion === 'REFUGIO_DEFENSIVO';
    const esAtaque = est.accion === 'CAMBIO_AGRESIVO';
    const esCompraFuerte = (comp.buy_score || 0) >= 70;

    if (!esRefugio && !esAtaque && !esCompraFuerte) return;

    const hoyKey = est.fecha_solicitud || new Date().toISOString().slice(0, 10);
    const sigKey = `${hoyKey}_${est.fondo_actual}_${est.accion}_${esCompraFuerte ? 'BUY' : 'STD'}`;
    try {
      if (localStorage.getItem('afp_last_tactical_alert_key') === sigKey) return;
      localStorage.setItem('afp_last_tactical_alert_key', sigKey);
    } catch (e) {}

    const titulo = esRefugio
      ? `🛡️ Alerta de Refugio AFP: Fondo ${est.fondo_actual} → ${est.fondo_sugerido}`
      : esAtaque
        ? `🚀 Oportunidad Alcista AFP: Fondo ${est.fondo_actual} → ${est.fondo_sugerido}`
        : `🎯 Oportunidad de Compra de Cuotas (Fondo ${est.fondo_actual})`;

    const cuerpo = `${est.explicacion_t4}\n🎯 Compra cuotas: ${comp.estado || '--'}`;
    if (typeof showToast === 'function') {
      showToast(titulo);
    }

    if ('Notification' in window && Notification.permission === 'granted') {
      try {
        new Notification(titulo, {
          body: cuerpo,
          icon: esRefugio ? '/static/img/afp-hud-alert.svg' : '/static/img/afp-hud-icon.svg',
          requireInteraction: true
        });
      } catch (e) {}
    }

    if (typeof notificacionesActivas === 'function' && notificacionesActivas() && typeof hablarJarvis === 'function') {
      hablarJarvis(construirTextoVozTactico(data));
    }
  }

  function renderResumenBarraYMini(data) {
    if (!data) return;
    const est = data.estrategia_cambio_t4 || {};
    const rad = data.radar_riesgo || {};
    const comp = data.compra_cuotas || {};
    const rk = Math.round(rad.risk_score || 0);

    window.__riesgoT4Critico = est.accion === 'REFUGIO_DEFENSIVO';
    window.__riesgoT4Warn = !window.__riesgoT4Critico && (est.accion === 'VIGILANCIA_PREVENTIVA' || rk >= 55);
    window.__riesgoT4Texto = est.accion === 'REFUGIO_DEFENSIVO'
      ? `${est.titulo} (materializa ${formatFechaCL(est.fecha_materializacion_t4)})`
      : `Riesgo global ${rk}/100 · ${rad.regimen || ''}`;
    window.__radarFondoSugerido = est.fondo_sugerido;
    if (typeof window.actualizarIndicadoresRiesgoInminente === 'function') {
      window.actualizarIndicadoresRiesgoInminente();
    }

    if (btnNav && badgeNav) {
      btnNav.classList.remove('danger', 'opportunity', 'warn');
      if (est.accion === 'REFUGIO_DEFENSIVO') {
        btnNav.classList.add('danger');
        badgeNav.textContent = `REFUGIO → ${est.fondo_sugerido}`;
      } else if (est.accion === 'CAMBIO_AGRESIVO') {
        btnNav.classList.add('opportunity');
        badgeNav.textContent = `ATAQUE → ${est.fondo_sugerido}`;
      } else if ((comp.buy_score || 0) >= 68) {
        btnNav.classList.add('opportunity');
        badgeNav.textContent = `COMPRAR CUOTAS`;
      } else if (rk >= 54) {
        btnNav.classList.add('warn');
        badgeNav.textContent = `RIESGO ${rk}/100`;
      } else {
        badgeNav.textContent = `MANTENER ${est.fondo_actual}`;
      }
    }

    if (miniCard) {
      miniCard.classList.remove('danger', 'opportunity');
      if (est.accion === 'REFUGIO_DEFENSIVO') miniCard.classList.add('danger');
      else if (est.accion === 'CAMBIO_AGRESIVO' || (comp.buy_score || 0) >= 68) miniCard.classList.add('opportunity');

      if (miniTitle) miniTitle.textContent = est.titulo || `Estrategia Fondo ${est.fondo_actual}`;
      if (miniRisk) miniRisk.textContent = `Riesgo ${rk}/100`;
      if (miniSub) {
        miniSub.textContent = `Materialización T+4: ${formatFechaCL(est.fecha_materializacion_t4)} · VIX ${(rad.indicadores_clave?.vix?.valor || 0).toFixed(1)}`;
      }
      if (miniBuy) {
        miniBuy.textContent = `🎯 ${comp.estado || '--'} (Score ${Math.round(comp.buy_score || 0)}/100)`;
      }
    }
  }

  function renderModalCompleto(data) {
    if (!data || !modal) return;
    const rad = data.radar_riesgo || {};
    const est = data.estrategia_cambio_t4 || {};
    const comp = data.compra_cuotas || {};
    const ind = rad.indicadores_clave || {};

    if (selFondo && data.fondo_evaluado) selFondo.value = data.fondo_evaluado;

    const elRiskScore = document.getElementById('rt-risk-score');
    const elRiskBar = document.getElementById('rt-risk-bar');
    const elRegime = document.getElementById('rt-regime-label');
    const elChips = document.getElementById('rt-macro-chips');

    if (elRiskScore) elRiskScore.textContent = `${rad.risk_score || 0} / 100`;
    if (elRiskBar) elRiskBar.style.width = `${Math.min(100, Math.max(4, rad.risk_score || 0))}%`;
    if (elRegime) elRegime.textContent = rad.regimen || '--';

    if (elChips) {
      const vixV = ind.vix?.valor !== undefined ? ind.vix.valor.toFixed(1) : '--';
      const oroV = ind.oro?.var_5d_pct !== undefined ? `${ind.oro.var_5d_pct >= 0 ? '+' : ''}${ind.oro.var_5d_pct.toFixed(1)}%` : '--';
      const brentV = ind.brent?.valor !== undefined ? `$${ind.brent.valor.toFixed(1)}` : '--';
      const cobreV = ind.cobre?.valor !== undefined ? `$${ind.cobre.valor.toFixed(2)}` : '--';
      const hygV = ind.hyg?.var_5d_pct !== undefined ? `${ind.hyg.var_5d_pct >= 0 ? '+' : ''}${ind.hyg.var_5d_pct.toFixed(1)}%` : '--';
      elChips.innerHTML = '';
      [
        `VIX: ${vixV}`,
        `Oro 5D: ${oroV}`,
        `Brent: ${brentV}`,
        `Cobre: ${cobreV}/lb`,
        `Crédito HYG 5D: ${hygV}`
      ].forEach(txt => {
        const sp = document.createElement('span');
        sp.className = 'rt-chip';
        sp.textContent = txt;
        elChips.appendChild(sp);
      });
    }

    const elUrg = document.getElementById('rt-switch-urgency');
    const elHead = document.getElementById('rt-action-headline');
    const elMeta = document.getElementById('rt-t4-meta');
    const elDesc = document.getElementById('rt-action-desc');

    if (elUrg) elUrg.textContent = `Urgencia ${est.urgencia || 'BAJA'}`;
    if (elHead) elHead.textContent = est.titulo || '--';
    if (elMeta) {
      const dif = est.diferencial_estimado_t4_clp || 0;
      const difTxt = dif !== 0 ? ` · Ventaja est.: ${dif > 0 ? '+' : ''}$${Math.round(dif).toLocaleString('es-CL')} CLP` : '';
      elMeta.textContent = `Liquidación T+4 (4 días hábiles): ${formatFechaCL(est.fecha_materializacion_t4)}${difTxt}`;
    }
    if (elDesc) elDesc.textContent = est.explicacion_t4 || '--';

    const elBuyScore = document.getElementById('rt-buy-score');
    const elBuyBar = document.getElementById('rt-buy-bar');
    const elBuyState = document.getElementById('rt-buy-state');
    const elBuyDesc = document.getElementById('rt-buy-desc');

    if (elBuyScore) elBuyScore.textContent = `${comp.buy_score || 0} / 100`;
    if (elBuyBar) elBuyBar.style.width = `${Math.min(100, Math.max(4, comp.buy_score || 0))}%`;
    if (elBuyState) elBuyState.textContent = comp.estado || '--';
    if (elBuyDesc) elBuyDesc.textContent = comp.mensaje || '--';

    // Tabla de 5 multifondos T+4
    const tbody = document.getElementById('rt-multifondos-tbody');
    if (tbody && data.proyeccion_multifondos_t4) {
      tbody.innerHTML = '';
      ['A', 'B', 'C', 'D', 'E'].forEach(fKey => {
        const item = data.proyeccion_multifondos_t4[fKey];
        if (!item) return;
        const tr = document.createElement('tr');
        if (item.recomendado) tr.style.background = 'rgba(16, 185, 129, 0.1)';
        const ncCls = item.nowcast_1d_pct >= 0 ? 'pos' : 'neg';
        const t4Cls = item.proyeccion_t4_pct >= 0 ? 'pos' : 'neg';
        const impSign = item.impacto_t4_clp >= 0 ? '+' : '';
        const badgeEst = item.recomendado
          ? '<span class="hist-badge-conf">SUGERIDO</span>'
          : (fKey === data.fondo_evaluado ? '<span class="hist-badge-prov">ACTUAL</span>' : '--');
        const bandaTxt = (item.banda_min_t4_pct !== undefined && item.banda_max_t4_pct !== undefined)
          ? `<span class="t4-band-sub">[${item.banda_min_t4_pct >= 0 ? '+' : ''}${item.banda_min_t4_pct.toFixed(2)}% a ${item.banda_max_t4_pct >= 0 ? '+' : ''}${item.banda_max_t4_pct.toFixed(2)}%]</span>`
          : '';
        tr.innerHTML = `
          <td><strong>Fondo ${fKey}</strong></td>
          <td class="text-right ${ncCls}">${item.nowcast_1d_pct >= 0 ? '+' : ''}${item.nowcast_1d_pct.toFixed(2)}%</td>
          <td class="text-right ${t4Cls}"><strong>${item.proyeccion_t4_pct >= 0 ? '+' : ''}${item.proyeccion_t4_pct.toFixed(2)}%</strong>${bandaTxt}</td>
          <td class="text-right ${t4Cls}">${impSign}$${Math.round(item.impacto_t4_clp).toLocaleString('es-CL')}</td>
          <td class="text-center">${badgeEst}</td>
        `;
        tbody.appendChild(tr);
      });
    }

    // Gatillos cuantitativos
    const trigList = document.getElementById('rt-triggers-list');
    if (trigList) {
      trigList.innerHTML = '';
      (rad.gatillos || []).forEach(g => {
        const li = document.createElement('li');
        li.textContent = g;
        trigList.appendChild(li);
      });
    }

    // Noticias RSS en línea
    const newsBadge = document.getElementById('rt-news-badge');
    const newsList = document.getElementById('rt-news-list');
    const noticias = data.noticias_riesgo || {};
    if (newsBadge) newsBadge.textContent = noticias.sesgo_noticias || 'En línea';
    if (newsList) {
      newsList.innerHTML = '';
      const tits = noticias.titulares || [];
      if (tits.length === 0) {
        newsList.innerHTML = '<div style="opacity:0.7;font-size:0.74rem;">Sin titulares recientes disponibles.</div>';
      } else {
        tits.forEach(n => {
          const a = document.createElement('a');
          a.className = 'rt-news-item';
          a.href = n.url || '#';
          a.target = '_blank';
          a.rel = 'noopener noreferrer';

          const titleSpan = document.createElement('span');
          titleSpan.className = 'rt-news-title';
          titleSpan.textContent = n.titulo;

          const metaDiv = document.createElement('div');
          metaDiv.className = 'rt-news-meta';
          const srcSpan = document.createElement('span');
          srcSpan.textContent = `${n.fuente} · ${n.fecha_pub || ''}`;
          const impSpan = document.createElement('span');
          impSpan.textContent = n.impacto.replace(/_/g, ' ');
          impSpan.style.color = n.impacto === 'RIESGO_GEOPOLITICO_ALTO' ? '#f87171'
            : (n.impacto === 'CAUTELA_MACRO' ? '#fbbf24' : (n.impacto === 'VIENTO_A_FAVOR' ? '#34d399' : '#94a3b8'));

          metaDiv.appendChild(srcSpan);
          metaDiv.appendChild(impSpan);
          a.appendChild(titleSpan);
          a.appendChild(metaDiv);
          newsList.appendChild(a);
        });
      }
    }
  }

  window.actualizarRadarTacticoEnVivo = async function(fondoOverride, forceRefresh = false) {
    try {
      const fTarget = (lastInversionConfig && lastInversionConfig.fondo)
        ? lastInversionConfig.fondo
        : (fondoOverride || (typeof currentFondo !== 'undefined' ? currentFondo : 'B'));
      const params = new URLSearchParams();
      if (fTarget) params.set('fondo', fTarget);
      if (lastInversionSaldoClp && lastInversionSaldoClp > 0) params.set('saldo_clp', lastInversionSaldoClp);
      if (forceRefresh) params.set('refresh', 'true');

      const res = await fetch(`/api/estrategia/radar?${params.toString()}`);
      if (!res.ok) return;
      const data = await res.json();
      lastRadarData = data;
      renderResumenBarraYMini(data);
      if (modal && !modal.classList.contains('hidden')) {
        renderModalCompleto(data);
      }
      evaluarAlertaProactiva(data);
    } catch (e) {
      console.warn('Error actualizando radar táctico:', e);
    }
  };

  async function abrirModalRadar() {
    if (!modal) return;
    modal.classList.remove('hidden');
    const invFondo = document.getElementById('inv-select-fondo')?.value || (typeof currentFondo !== 'undefined' ? currentFondo : 'B');
    if (lastRadarData && lastRadarData.fondo === invFondo) {
      renderModalCompleto(lastRadarData);
    } else {
      await window.actualizarRadarTacticoEnVivo(invFondo, false);
    }
    if (typeof window.montarAnalisisCambio === 'function') window.montarAnalisisCambio('cf-panel-rt');
  }

  if (btnNav) btnNav.addEventListener('click', abrirModalRadar);
  if (miniCard) miniCard.addEventListener('click', abrirModalRadar);
  if (btnClose && modal) {
    btnClose.addEventListener('click', () => modal.classList.add('hidden'));
    modal.addEventListener('click', (e) => {
      if (e.target === modal) modal.classList.add('hidden');
    });
  }
  if (selFondo) {
    selFondo.addEventListener('change', async () => {
      const params = new URLSearchParams({ fondo: selFondo.value });
      if (lastInversionSaldoClp && lastInversionSaldoClp > 0) params.set('saldo_clp', lastInversionSaldoClp);
      const res = await fetch(`/api/estrategia/radar?${params.toString()}`);
      if (res.ok) {
        lastRadarData = await res.json();
        renderModalCompleto(lastRadarData);
      }
    });
  }
  if (btnVoice) {
    btnVoice.addEventListener('click', () => {
      if (lastRadarData && typeof hablarJarvis === 'function') {
        hablarJarvis(construirTextoVozTactico(lastRadarData));
      }
    });
  }
  if (btnExport) {
    btnExport.addEventListener('click', () => {
      const f = selFondo ? selFondo.value : '';
      window.location.href = `/api/estrategia/historial/export${f ? '?fondo=' + encodeURIComponent(f) : ''}`;
    });
  }
})();

// ============================================================
// Análisis de Cambio de Fondo con Patrimonio Real y Cartera SP
// ============================================================
(function () {
  const AFPS_LIST = ['CAPITAL', 'CUPRUM', 'HABITAT', 'MODELO', 'PLANVITAL', 'PROVIDA', 'UNO'];
  const FONDOS_LIST = ['A', 'B', 'C', 'D', 'E'];

  const stateByContainer = new Map();

  function esc(v) {
    return String(v ?? '').replace(/[&<>"']/g, (c) => ({
      '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'
    }[c]));
  }

  function fmtClp(n, signed = false) {
    const val = Math.round(Number(n) || 0);
    const abs = Math.abs(val).toLocaleString('es-CL');
    if (signed) {
      return (val > 0 ? '+$' : val < 0 ? '-$' : '$') + abs;
    }
    return (val < 0 ? '-$' : '$') + abs;
  }

  function fmtNum(n, dec = 2) {
    const val = Number(n);
    if (!Number.isFinite(val)) return '0';
    return val.toLocaleString('es-CL', { minimumFractionDigits: dec, maximumFractionDigits: dec });
  }

  function fmtFechaCl(iso) {
    if (!iso || typeof iso !== 'string') return '—';
    const m = iso.match(/^(\d{4})-(\d{2})-(\d{2})/);
    return m ? `${m[3]}-${m[2]}-${m[1]}` : iso;
  }

  function clsSign(n) {
    const v = Number(n) || 0;
    return v > 0 ? 'text-green' : v < 0 ? 'text-red' : '';
  }

  function getDefaultState(containerId) {
    if (stateByContainer.has(containerId)) return stateByContainer.get(containerId);
    const invAfp = document.getElementById('inv-select-afp')?.value || 'CAPITAL';
    const invFondo = document.getElementById('inv-select-fondo')?.value || (typeof currentFondo !== 'undefined' ? currentFondo : 'B');
    const sug = (typeof window.__radarFondoSugerido === 'string' && FONDOS_LIST.includes(window.__radarFondoSugerido))
      ? window.__radarFondoSugerido
      : (invFondo === 'E' ? 'B' : 'E');
    const tipoActivo = document.querySelector('.pill.active[data-tipo]')?.dataset?.tipo || 'obligatorio';
    const st = {
      afp: AFPS_LIST.includes(invAfp) ? invAfp : 'CAPITAL',
      origen: FONDOS_LIST.includes(invFondo) ? invFondo : 'B',
      destino: sug === invFondo ? (invFondo === 'E' ? 'A' : 'E') : sug,
      pct: 100,
      tipo: tipoActivo,
      manualDestino: false,
      seq: 0
    };
    stateByContainer.set(containerId, st);
    return st;
  }

  function buildControlsHtml(containerId, st) {
    const afpOpts = AFPS_LIST.map((a) => `<option value="${a}"${a === st.afp ? ' selected' : ''}>${a}</option>`).join('');
    const oriOpts = FONDOS_LIST.map((f) => `<option value="${f}"${f === st.origen ? ' selected' : ''}>Fondo ${f}</option>`).join('');
    const desOpts = FONDOS_LIST.map((f) => `<option value="${f}"${f === st.destino ? ' selected' : ''}>Fondo ${f}</option>`).join('');
    const tipos = [
      { id: 'obligatorio', lbl: 'Obligatorio' },
      { id: 'apv', lbl: 'APV' },
      { id: 'cuenta2', lbl: 'Cuenta 2' }
    ].map((t) => `<option value="${t.id}"${t.id === st.tipo ? ' selected' : ''}>${t.lbl}</option>`).join('');

    return `
      <div class="cf-head">
        <div class="cf-title">
          Análisis Pre-Cambio de Fondo con Patrimonio Real (T+4)
          <small>Calculado con cuotas reales, cartera oficial SP (${esc(st.afp)}) y pruebas de estrés ante crisis externas</small>
        </div>
        <div class="cf-controls">
          <label>AFP <select class="hud-select cf-ctrl-afp">${afpOpts}</select></label>
          <label>Cuenta <select class="hud-select cf-ctrl-tipo">${tipos}</select></label>
          <label>Origen <select class="hud-select cf-ctrl-ori">${oriOpts}</select></label>
          <span class="cf-arrow">→</span>
          <label>Destino <select class="hud-select cf-ctrl-des">${desOpts}</select></label>
          <label>% <input type="number" class="hud-input cf-pct-input cf-ctrl-pct" min="10" max="100" step="5" value="${esc(st.pct)}" /></label>
          <div class="cf-actions">
            <button type="button" class="cf-btn primary cf-btn-save"><i class="fa-solid fa-floppy-disk"></i> Guardar cambio</button>
            <button type="button" class="cf-btn cf-btn-hist"><i class="fa-solid fa-clock-rotate-left"></i> Historial</button>
            <button type="button" class="cf-btn cf-btn-export"><i class="fa-solid fa-file-excel"></i> Exportar .xlsx</button>
          </div>
        </div>
      </div>
    `;
  }

  function renderPanelData(el, containerId, st, d) {
    const escBase = d.escenarios_transito?.base || {};
    const escPes = d.escenarios_transito?.pesimista || {};
    const escOpt = d.escenarios_transito?.optimista || {};
    const expAntes = d.exposicion_pct?.antes || {};
    const expDesp = d.exposicion_pct?.despues || {};
    const clpAntes = d.exposicion_clp?.antes || {};
    const clpDesp = d.exposicion_clp?.despues || {};
    const histOri = d.metricas_historicas?.origen || {};
    const histDes = d.metricas_historicas?.destino || {};
    const isDefensivo = (expDesp.rv_total || 0) <= (expAntes.rv_total || 0);

    const estresRows = (d.estres_crisis || []).map((c) => `
      <tr>
        <td>${esc(c.icono)} ${esc(c.nombre)}</td>
        <td class="mono ${clsSign(c.impacto_origen_clp)}">${fmtClp(c.impacto_origen_clp, true)} <small>(${fmtNum(c.impacto_origen_pct, 2)}%)</small></td>
        <td class="mono ${clsSign(c.impacto_post_clp)}">${fmtClp(c.impacto_post_clp, true)} <small>(${fmtNum(c.impacto_post_pct, 2)}%)</small></td>
        <td class="mono ${clsSign(c.diferencia_clp)}"><strong>${fmtClp(c.diferencia_clp, true)}</strong></td>
      </tr>
    `).join('');

    const altRows = (d.alternativas || []).map((a) => {
      const cls = a.es_origen ? 'cf-row-origen' : a.es_destino ? 'cf-row-destino' : '';
      const tag = a.es_origen ? ' (Origen)' : a.es_destino ? ' (Destino)' : '';
      return `
        <tr class="${cls}">
          <td><strong>Fondo ${esc(a.fondo)}</strong>${tag}</td>
          <td class="mono">${fmtClp(a.valor_cuota_hoy)}</td>
          <td class="mono"><strong>${fmtNum(a.cuotas_resultantes, 4)}</strong></td>
          <td class="mono">${fmtNum(a.rv_total_pct, 1)}%</td>
          <td class="mono">${fmtNum(a.usd_neto_pct, 1)}%</td>
          <td class="mono ${clsSign(a.peor_crisis_clp)}">${fmtClp(a.peor_crisis_clp, true)}</td>
          <td class="mono">${fmtNum(a.vol_anual_pct, 2)}%</td>
          <td class="mono text-red">${fmtNum(a.max_dd_12m_pct, 2)}%</td>
        </tr>
      `;
    }).join('');

    el.innerHTML = `
      ${buildControlsHtml(containerId, st)}
      <div class="cf-summary-grid">
        <div class="cf-card">
          <span class="lbl">Patrimonio Hoy (${esc(d.afp)} · Fondo ${esc(d.fondo_origen)})</span>
          <span class="big">${fmtClp(d.patrimonio_hoy_clp)}</span>
          <span class="sub">${fmtNum(d.cuotas_hoy, 4)} cuotas · VC ${fmtClp(d.valor_cuota_origen)}</span>
        </div>
        <div class="cf-card hl">
          <span class="lbl">Cuotas en Fondo ${esc(d.fondo_destino)} (${esc(d.pct_cambio)}% traspaso)</span>
          <span class="big">${fmtNum(escBase.cuotas_destino ?? d.cuotas_destino_hoy, 4)} cuotas</span>
          <span class="sub">Hoy: ${fmtNum(d.cuotas_destino_hoy, 4)} · Quedan en ${esc(d.fondo_origen)}: ${fmtNum(escBase.cuotas_quedan_origen || 0, 4)}</span>
        </div>
        <div class="cf-card">
          <span class="lbl">Patrimonio Estimado T+4 (${fmtFechaCl(d.fecha_materializacion_t4)})</span>
          <span class="big ${clsSign(escBase.variacion_vs_hoy_clp)}">${fmtClp(escBase.patrimonio_total_t4_clp)}</span>
          <span class="sub">Pes: ${fmtClp(escPes.patrimonio_total_t4_clp)} · Opt: ${fmtClp(escOpt.patrimonio_total_t4_clp)}</span>
        </div>
        <div class="cf-card">
          <span class="lbl">Peor Crisis Externa (Antes → Post)</span>
          <span class="big ${clsSign((d.peor_crisis_post_clp || 0) - (d.peor_crisis_origen_clp || 0))}">${fmtClp(d.peor_crisis_origen_clp, true)} → ${fmtClp(d.peor_crisis_post_clp, true)}</span>
          <span class="sub">Vol anual: ${fmtNum(histOri.vol_anual_pct, 2)}% → ${fmtNum(histDes.vol_anual_pct, 2)}% · MaxDD: ${fmtNum(histOri.max_drawdown_12m_pct, 1)}% → ${fmtNum(histDes.max_drawdown_12m_pct, 1)}%</span>
        </div>
      </div>

      <div class="cf-veredicto ${isDefensivo ? 'def' : 'agr'}">
        <strong>Diagnóstico Pre-Cambio:</strong> ${esc(d.veredicto)}
      </div>

      <div class="cf-grid-2">
        <div class="cf-box">
          <h5>Exposición Real por Activo (${esc(expAntes.fuente || 'Cartera SP')})</h5>
          <div class="cf-expo-row">
            <span class="mono">Antes (${esc(d.fondo_origen)})</span>
            <div class="cf-stack" title="RV Ext ${fmtNum(expAntes.rv_ext,1)}% · RV Nac ${fmtNum(expAntes.rv_nac,1)}% · RF Ext ${fmtNum(expAntes.rf_ext,1)}% · RF Nac ${fmtNum(expAntes.rf_nac,1)}%">
              <span class="cf-seg-rvext" style="width:${Math.max(0, expAntes.rv_ext || 0)}%"></span>
              <span class="cf-seg-rvnac" style="width:${Math.max(0, expAntes.rv_nac || 0)}%"></span>
              <span class="cf-seg-rfext" style="width:${Math.max(0, expAntes.rf_ext || 0)}%"></span>
              <span class="cf-seg-rfnac" style="width:${Math.max(0, expAntes.rf_nac || 0)}%"></span>
            </div>
          </div>
          <div class="cf-expo-row">
            <span class="mono">Post (${esc(d.fondo_destino)})</span>
            <div class="cf-stack" title="RV Ext ${fmtNum(expDesp.rv_ext,1)}% · RV Nac ${fmtNum(expDesp.rv_nac,1)}% · RF Ext ${fmtNum(expDesp.rf_ext,1)}% · RF Nac ${fmtNum(expDesp.rf_nac,1)}%">
              <span class="cf-seg-rvext" style="width:${Math.max(0, expDesp.rv_ext || 0)}%"></span>
              <span class="cf-seg-rvnac" style="width:${Math.max(0, expDesp.rv_nac || 0)}%"></span>
              <span class="cf-seg-rfext" style="width:${Math.max(0, expDesp.rf_ext || 0)}%"></span>
              <span class="cf-seg-rfnac" style="width:${Math.max(0, expDesp.rf_nac || 0)}%"></span>
            </div>
          </div>
          <div class="cf-legend">
            <span><i class="cf-seg-rvext"></i>RV Ext: ${fmtClp(clpAntes.rv_ext)} → ${fmtClp(clpDesp.rv_ext)}</span>
            <span><i class="cf-seg-rvnac"></i>RV Nac: ${fmtClp(clpAntes.rv_nac)} → ${fmtClp(clpDesp.rv_nac)}</span>
            <span><i class="cf-seg-rfext"></i>RF Ext: ${fmtClp(clpAntes.rf_ext)} → ${fmtClp(clpDesp.rf_ext)}</span>
            <span><i class="cf-seg-rfnac"></i>RF Nac: ${fmtClp(clpAntes.rf_nac)} → ${fmtClp(clpDesp.rf_nac)}</span>
          </div>
          <div class="cf-note">Dólar neto sin cobertura (est. 50%): <strong>${fmtNum(expAntes.usd_neto, 1)}%</strong> (${fmtClp(clpAntes.usd_neto)}) → <strong>${fmtNum(expDesp.usd_neto, 1)}%</strong> (${fmtClp(clpDesp.usd_neto)})</div>
        </div>

        <div class="cf-box">
          <h5>Pruebas de Estrés ante Crisis Externas (${esc(d.afp)})</h5>
          <div class="table-responsive">
            <table class="hud-table cf-table">
              <thead>
                <tr>
                  <th>Escenario</th>
                  <th>En ${esc(d.fondo_origen)}</th>
                  <th>Post Cambio</th>
                  <th>Diferencia</th>
                </tr>
              </thead>
              <tbody>${estresRows}</tbody>
            </table>
          </div>
        </div>
      </div>

      <div class="cf-box">
        <h5>Comparativa de 5 Multifondos para tu Patrimonio (${esc(d.afp)} · Cierre ${fmtFechaCl(d.fecha_valor_cuota)})</h5>
        <div class="table-responsive">
          <table class="hud-table cf-table">
            <thead>
              <tr>
                <th>Fondo</th>
                <th>Valor Cuota</th>
                <th>Cuotas Result.</th>
                <th>RV Total</th>
                <th>USD Neto</th>
                <th>Peor Crisis</th>
                <th>Vol. Anual</th>
                <th>MaxDD 12m</th>
              </tr>
            </thead>
            <tbody>${altRows}</tbody>
          </table>
        </div>
      </div>
      <div class="cf-note">${esc(d.nota_metodologia)}</div>
      <div class="cf-box cf-hist-box">
        <h5>Historial de Cambios de Fondo Guardados (T+4)</h5>
        <div class="table-responsive">
          <table class="hud-table cf-table">
            <thead>
              <tr>
                <th>Solicitud</th>
                <th>T+4</th>
                <th>Cuenta</th>
                <th>AFP</th>
                <th>Cambio</th>
                <th>Patrimonio Hoy</th>
                <th>Cuotas Dest. T+4</th>
                <th>Patrimonio T+4 Base</th>
              </tr>
            </thead>
            <tbody class="cf-hist-tbody"></tbody>
          </table>
        </div>
      </div>
    `;

    st.lastData = d;
    bindControlEvents(el, containerId, st);
  }

  function bindControlEvents(el, containerId, st) {
    const q = (sel) => el.querySelector(sel);
    const reload = () => cargarYRenderizar(containerId);

    q('.cf-ctrl-afp')?.addEventListener('change', (e) => { st.afp = e.target.value; reload(); });
    q('.cf-ctrl-tipo')?.addEventListener('change', async (e) => {
      st.tipo = e.target.value;
      try {
        const res = await fetch(`/api/inversion?tipo=${encodeURIComponent(st.tipo)}`);
        if (res.ok) {
          const inv = await res.json();
          if (inv?.configurada) {
            if (inv.afp && AFPS_LIST.includes(inv.afp)) st.afp = inv.afp;
            if (inv.fondo && FONDOS_LIST.includes(inv.fondo)) st.origen = inv.fondo;
          }
        }
      } catch (_) {}
      reload();
    });
    q('.cf-ctrl-ori')?.addEventListener('change', (e) => { st.origen = e.target.value; reload(); });
    q('.cf-ctrl-des')?.addEventListener('change', (e) => { st.destino = e.target.value; st.manualDestino = true; reload(); });
    q('.cf-ctrl-pct')?.addEventListener('change', (e) => {
      const v = Math.min(100, Math.max(10, Number(e.target.value) || 100));
      st.pct = v;
      reload();
    });

    q('.cf-btn-save')?.addEventListener('click', async () => {
      if (!st.lastData) return;
      const btn = q('.cf-btn-save');
      if (btn) btn.disabled = true;
      try {
        const csrf = document.querySelector('meta[name="csrf-token"]')?.content || '';
        const res = await fetch('/api/estrategia/cambio-fondo/guardar', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json', ...(csrf ? { 'X-CSRF-Token': csrf } : {}) },
          body: JSON.stringify({ ...st.lastData, tipo: st.tipo })
        });
        if (!res.ok) throw new Error(`HTTP ${res.status}`);
        if (typeof showToast === 'function') showToast('Cambio de fondo T+4 guardado y aplicado a Mi Inversión.');
        if (typeof cargarMiInversion === 'function') await cargarMiInversion();
        const modalHist = document.getElementById('modal-cf-historial');
        if (modalHist && !modalHist.classList.contains('hidden')) {
          await cargarHistorialCambios();
        }
      } catch (err) {
        if (typeof showToast === 'function') showToast(`Error al guardar cambio: ${err.message}`, true);
      } finally {
        if (btn) btn.disabled = false;
      }
    });

    q('.cf-btn-hist')?.addEventListener('click', async () => {
      abrirModalHistorialCambios();
      await cargarHistorialCambios();
    });

    q('.cf-btn-export')?.addEventListener('click', () => {
      window.location.href = '/api/estrategia/cambio-fondo/historial/export';
    });
  }

  function abrirModalHistorialCambios() {
    let modal = document.getElementById('modal-cf-historial');
    if (!modal) {
      modal = document.createElement('div');
      modal.id = 'modal-cf-historial';
      modal.className = 'hud-modal hidden';
      modal.style.zIndex = '1200';
      modal.innerHTML = `
        <div class="hud-modal-content" style="max-width: 980px;">
          <div class="hud-modal-header">
            <div>
              <h3><i class="fa-solid fa-clock-rotate-left"></i> Historial de Cambios de Fondo (T+4)</h3>
              <p class="modal-subtitle">Registros guardados en SQLite con simulación previa y cuotas resultantes</p>
            </div>
            <div style="display:flex;gap:8px;align-items:center;">
              <button type="button" class="cf-btn" id="cf-modal-export-btn"><i class="fa-solid fa-file-excel"></i> Exportar .xlsx</button>
              <button type="button" class="btn-close-modal" id="cf-modal-close-btn">&times;</button>
            </div>
          </div>
          <div class="table-responsive">
            <table class="hud-table cf-table">
              <thead>
                <tr>
                  <th>Solicitud</th>
                  <th>T+4</th>
                  <th>Cuenta</th>
                  <th>AFP</th>
                  <th>Cambio</th>
                  <th>Patrimonio Hoy</th>
                  <th>Cuotas Dest. T+4</th>
                  <th>Patrimonio T+4 Base</th>
                </tr>
              </thead>
              <tbody id="cf-modal-hist-tbody"></tbody>
            </table>
          </div>
        </div>
      `;
      document.body.appendChild(modal);
      modal.querySelector('#cf-modal-close-btn')?.addEventListener('click', () => modal.classList.add('hidden'));
      modal.querySelector('#cf-modal-export-btn')?.addEventListener('click', () => {
        window.location.href = '/api/estrategia/cambio-fondo/historial/export';
      });
      modal.addEventListener('click', (e) => { if (e.target === modal) modal.classList.add('hidden'); });
    }
    modal.classList.remove('hidden');
  }

  async function cargarHistorialCambios() {
    const tbody = document.getElementById('cf-modal-hist-tbody');
    if (!tbody) return;
    tbody.innerHTML = '<tr><td colspan="8">Cargando historial...</td></tr>';
    try {
      const res = await fetch('/api/estrategia/cambio-fondo/historial');
      const data = await res.json();
      const regs = data.registros || [];
      if (!regs.length) {
        tbody.innerHTML = '<tr><td colspan="8">Aún no hay cambios de fondo guardados.</td></tr>';
        return;
      }
      tbody.innerHTML = regs.map((r) => `
        <tr>
          <td class="mono">${esc(fmtFechaCl(r.fecha_solicitud))} ${esc((r.fecha_solicitud || '').slice(11, 16))}</td>
          <td class="mono">${esc(fmtFechaCl(r.fecha_materializacion_t4))}</td>
          <td>${esc((r.tipo || '').toUpperCase())}</td>
          <td>${esc(r.afp)}</td>
          <td class="mono"><strong>${esc(r.fondo_origen)} → ${esc(r.fondo_destino)}</strong> (${esc(r.pct_cambio)}%)</td>
          <td class="mono">${fmtClp(r.patrimonio_hoy_clp)}</td>
          <td class="mono">${fmtNum(r.cuotas_destino_t4_base, 4)}</td>
          <td class="mono"><strong>${fmtClp(r.patrimonio_t4_base_clp)}</strong></td>
        </tr>
      `).join('');
    } catch (err) {
      tbody.innerHTML = `<tr><td colspan="8" class="text-red">Error: ${esc(err.message)}</td></tr>`;
    }
  }

  async function cargarYRenderizar(containerId) {
    const el = document.getElementById(containerId);
    if (!el) return;
    const st = getDefaultState(containerId);
    const reqId = ++st.seq;

    if (!el.querySelector('.cf-summary-grid')) {
      el.innerHTML = `${buildControlsHtml(containerId, st)}<div class="cf-loading">Calculando patrimonio T+4, carteras SP y escenarios de crisis...</div>`;
      bindControlEvents(el, containerId, st);
    }

    try {
      const params = new URLSearchParams({
        afp: st.afp,
        origen: st.origen,
        destino: st.destino,
        pct: String(st.pct),
        tipo: st.tipo
      });
      const res = await fetch(`/api/estrategia/cambio-fondo?${params.toString()}`);
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      const data = await res.json();
      if (reqId !== st.seq) return;
      renderPanelData(el, containerId, st, data);
    } catch (err) {
      if (reqId !== st.seq) return;
      el.innerHTML = `${buildControlsHtml(containerId, st)}<div class="cf-loading text-red">Error al calcular análisis de cambio de fondo: ${esc(err.message)}</div>`;
      bindControlEvents(el, containerId, st);
    }
  }

  window.montarAnalisisCambio = function (containerId) {
    const st = getDefaultState(containerId);
    const invAfp = document.getElementById('inv-select-afp')?.value;
    const invFondo = document.getElementById('inv-select-fondo')?.value;
    const tipoActivo = document.querySelector('.pill.active[data-tipo]')?.dataset?.tipo;
    if (invAfp && AFPS_LIST.includes(invAfp)) st.afp = invAfp;
    if (invFondo && FONDOS_LIST.includes(invFondo)) st.origen = invFondo;
    if (tipoActivo) st.tipo = tipoActivo;
    if (!st.manualDestino && typeof window.__radarFondoSugerido === 'string' && FONDOS_LIST.includes(window.__radarFondoSugerido) && window.__radarFondoSugerido !== st.origen) {
      st.destino = window.__radarFondoSugerido;
    }
    cargarYRenderizar(containerId);
  };
})();
