export default {
  id: "habits",
  tabId: "tab-rhythm",
  panelId: "panel-rhythm",
  label: "Hábitos",
  icon: "pulse",
  scope: "filtered",
  panels: [
    { id: "activity-calendar-grid", data: "activity" },
    { id: "listening-heatmap", data: "activity" },
    { id: "records-grid", data: "records" },
    { id: "streak-summary", data: "streaks" },
    { id: "habits-extra-grid", data: "sessions,marathons" }
  ],
  load: ({ loadTabData, params, pageSize }) =>
    loadTabData("panel-rhythm", params, pageSize),
  render: ({ renderTabData, data, summary }) =>
    renderTabData("panel-rhythm", data, summary)
};
