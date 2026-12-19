export default {
  id: "settings",
  panelId: "panel-settings",
  label: "Ajustes",
  icon: "settings",
  scope: "all",
  panels: [
    { id: "settings-review-list", data: "settings" },
    { id: "settings-enrichment-review-list", data: "settings" },
    { id: "settings-track-overrides", data: "rules" },
    { id: "settings-alias-list", data: "rules" },
    { id: "settings-view-quality", data: "quality" }
  ],
  load: ({ loadSettingsPanel }) => loadSettingsPanel(),
  render: ({ renderSettings }) => renderSettings()
};
