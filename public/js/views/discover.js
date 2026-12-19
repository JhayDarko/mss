export default {
  id: "discover",
  tabId: "tab-explore",
  panelId: "panel-explore",
  label: "Descubrir",
  icon: "sparkles",
  scope: "filtered",
  panels: [
    { id: "new-artists-table", data: "new-artists" },
    { id: "featured-table", data: "collaborations" },
    { id: "pairs-table", data: "collaborations" },
    { id: "catalog-layout", data: "enrichment" }
  ],
  load: ({ loadTabData, params, pageSize }) =>
    loadTabData("panel-explore", params, pageSize),
  render: ({ renderTabData, data, summary }) =>
    renderTabData("panel-explore", data, summary)
};
