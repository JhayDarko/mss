export default {
  id: "achievements",
  tabId: "tab-achievements",
  panelId: "panel-achievements",
  label: "Logros",
  icon: "trophy",
  scope: "all",
  panels: [
    { id: "achievements-overview", data: "achievements" },
    { id: "achievements-upcoming", data: "achievements" },
    { id: "achievements-leaders", data: "achievements" },
    { id: "achievements-recent", data: "achievements" }
  ],
  load: ({ loadTabData, params, pageSize }) =>
    loadTabData("panel-achievements", params, pageSize),
  render: ({ renderTabData, data, summary }) =>
    renderTabData("panel-achievements", data, summary)
};
