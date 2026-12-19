export default {
  id: "rankings",
  tabId: "tab-rankings",
  panelId: "panel-rankings",
  label: "Rankings",
  icon: "ranking",
  scope: "filtered",
  panels: [
    { id: "top-artists-table", data: "top" },
    { id: "top-tracks-table", data: "top" },
    { id: "top-albums-table", data: "top" },
    { id: "obsessions-table", data: "obsessions" }
  ],
  load: ({ loadTabData, params, pageSize }) =>
    loadTabData("panel-rankings", params, pageSize),
  render: ({ renderTabData, data, summary }) =>
    renderTabData("panel-rankings", data, summary)
};
