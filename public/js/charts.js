export function drawChart(id, config, { charts, renderDataDetails }) {
  const canvas = document.getElementById(id);
  canvas.setAttribute("role", "img");
  renderDataDetails(canvas, id, config.data);
  const existing = charts.get(id);
  if (existing) existing.destroy();
  if (typeof Chart === "undefined") {
    canvas.setAttribute("aria-label", "Gráfico no disponible; consulta la tabla de datos adyacente.");
    return;
  }
  charts.set(id, new Chart(canvas, config));
}
