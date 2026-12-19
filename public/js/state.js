const ACTIVE_TAB_KEY = "mss-active-tab";
const HISTORY_TAB_KEY = "mss-history-tab";

export const dashboardState = {
  get activeTabId() {
    return localStorage.getItem(ACTIVE_TAB_KEY) || "";
  },
  set activeTabId(value) {
    localStorage.setItem(ACTIVE_TAB_KEY, value);
  },
  get historyTabId() {
    return localStorage.getItem(HISTORY_TAB_KEY) || "";
  },
  set historyTabId(value) {
    localStorage.setItem(HISTORY_TAB_KEY, value);
  }
};
