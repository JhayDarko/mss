export default {
  id: "summary",
  tabId: "tab-summary",
  panelId: "panel-summary",
  label: "Resumen",
  icon: "overview",
  scope: "filtered",
  panels: [
    { id: "overview", data: "summary" },
    { id: "timeline-chart", data: "timeline" },
    { id: "summary-rankings", data: "top" },
    { id: "recent-table", data: "recent" }
  ],
  load: ({ loadTabData, params, pageSize }) =>
    loadTabData("panel-summary", params, pageSize),
  render: ({ renderTabData, data, summary }) =>
    renderTabData("panel-summary", data, summary)
};
