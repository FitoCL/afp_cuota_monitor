// Web Worker dedicado para monitoreo continuo en segundo plano
// Evita el throttling de setInterval cuando la pestaña está inactiva o minimizada.

let tickCount = 0;

setInterval(() => {
  tickCount += 1;
  // Cada 30 segundos: verificar ventana de notificación 18:30 hrs Chile
  self.postMessage({ type: 'TICK_1830' });

  // Cada 60 segundos (cada 2 ticks): refrescar datos SP y factores externos
  if (tickCount % 2 === 0) {
    self.postMessage({ type: 'TICK_REFRESH' });
  }
}, 30000);
