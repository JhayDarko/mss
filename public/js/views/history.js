export default {
  id: "history",
  tabId: "tab-reports",
  panelId: "panel-reports",
  label: "Historial",
  icon: "calendar",
  scope: "all",
  panels: [
    { id: "year-recap", data: "recap" },
    { id: "report-history", data: "report-history" },
    { id: "history-pane-milestones", data: "comparisons,milestones" },
    { id: "history-pane-artists", data: "period-leaders,lifecycle" }
  ],
  load: ({ loadTabData, params, pageSize }) =>
    loadTabData("panel-reports", params, pageSize),
  render: ({ renderTabData, data, summary }) =>
    renderTabData("panel-reports", data, summary)
};
