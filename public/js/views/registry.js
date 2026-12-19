import summary from "./summary.js?v=6.1";
import habits from "./habits.js?v=6.1";
import rankings from "./rankings.js?v=6.1";
import history from "./history.js?v=6.1";
import discover from "./discover.js?v=6.1";
import settings from "./settings.js?v=6.1";

export const views = [summary, habits, rankings, history, discover, settings];
const viewsByPanelId = new Map(views.map(view => [view.panelId, view]));

export function getViewByPanelId(panelId) {
  return viewsByPanelId.get(panelId) || null;
}

export function getViewByTabId(tabId) {
  return views.find(view => view.tabId === tabId) || null;
}
