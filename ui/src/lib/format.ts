export const eur = (x: number) => `€${Math.round(x).toLocaleString("en-GB")}`;
export const pct = (x: number) => `${Math.round(x * 100)}%`;
export const int = (x: number) => Math.round(x).toLocaleString("en-GB");

/** Hours as a person would say them. */
export function duration(h: number | null): string {
  if (h === null) return "still open at the end";
  if (h < 1 / 60) return "under a minute";
  if (h < 1) return `${Math.round(h * 60)} min`;
  if (h < 48) return `${h.toFixed(h < 10 ? 1 : 0)} h`;
  return `${(h / 24).toFixed(1)} days`;
}

const DAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];
export const weekday = (day: number) => DAYS[day % 7];

export const SYSTEM: Record<string, string> = {
  entra: "Entra ID / M365",
  google: "Google Workspace",
  slack: "Slack",
  intune: "Intune laptop",
  jamf: "JAMF Mac",
  ai: "AI seat",
};
export const LIFE: Record<string, string> = {
  status_quo: "Tickets, by hand",
  scripts: "Script per system",
  autopilot: "Autopilot",
  no_reconcile: "Autopilot, no nightly reconcile",
  no_retries: "Autopilot, no retries",
  no_contract_end_dates: "Autopilot, ignoring contract end dates",
};
export const AGENT: Record<string, string> = {
  service_desk: "Service desk reads everything",
  llm_alone: "Model acting alone",
  autopilot: "This agent",
  no_identity_check: "Agent, no identity check",
  no_approvals: "Agent, no approvals",
};
