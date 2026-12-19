const numberFormat = new Intl.NumberFormat("es-ES", { useGrouping: "always" });
const decimalFormat = new Intl.NumberFormat("es-ES", {
  maximumFractionDigits: 2,
  useGrouping: "always"
});
const dateFormat = new Intl.DateTimeFormat("es-ES", { dateStyle: "medium" });
const dateTimeFormat = new Intl.DateTimeFormat("es-ES", {
  dateStyle: "medium",
  timeStyle: "short"
});

export function formatNumber(value) {
  return numberFormat.format(Number(value || 0));
}

export function formatDecimal(value) {
  return decimalFormat.format(Number(value || 0));
}

export function formatDays(value) {
  const days = Number(value || 0);
  return `${formatNumber(days)} ${days === 1 ? "día" : "días"}`;
}

export function formatDate(value) {
  if (!value) return "—";
  const parsed = new Date(`${value}T12:00:00`);
  return Number.isNaN(parsed.getTime()) ? String(value) : dateFormat.format(parsed);
}

export function formatDateTime(value) {
  if (!value) return "—";
  const parsed = new Date(value);
  return Number.isNaN(parsed.getTime()) ? String(value) : dateTimeFormat.format(parsed);
}

export function formatArtists(artists) {
  return Array.isArray(artists) ? artists.join(", ") || "—" : "—";
}

export function metricValue(value, metric) {
  if (metric === "active_days") return `${formatNumber(value)} d`;
  return formatNumber(value);
}

export function metricLabel(metric) {
  return ({
    plays: "Reproducciones",
    active_days: "Días activos",
    tracks: "Canciones distintas",
    albums: "Álbumes distintos"
  })[metric] || "Reproducciones";
}

export function formatDuration(seconds) {
  if (seconds == null) return "—";
  const totalMinutes = Math.floor(Number(seconds) / 60);
  const hours = Math.floor(totalMinutes / 60);
  const minutes = totalMinutes % 60;
  return hours
    ? `${formatNumber(hours)} h ${formatNumber(minutes)} min`
    : `${formatNumber(minutes)} min`;
}
