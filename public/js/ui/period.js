export function getRangeParams({ selectedPanel, fromDate, toDate, rangeSelect }) {
  if (selectedPanel?.dataset.scope === "all") {
    return new URLSearchParams({ range: "all" });
  }
  const from = fromDate.value;
  const to = toDate.value;
  const params = new URLSearchParams();
  if (from || to) {
    if (!from || !to) throw new Error("Selecciona las dos fechas del periodo personalizado.");
    params.set("from", from);
    params.set("to", to);
  } else {
    params.set("range", rangeSelect.value);
  }
  return params;
}
