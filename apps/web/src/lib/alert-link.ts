import type { SubscribeFilters } from "./api";

/** The home page's search, as its URL parameters name them. */
export interface AlertSearch extends Omit<SubscribeFilters, "salary_min"> {
  subcommittee?: string;
  salary?: string;
}

/** "Date posted" choices alerts accept; "Older than 30 days" makes no sense for new jobs. */
const ALERT_FRESHNESS = ["7", "30"];

/** Link to the subscribe page with this search already filled in. */
export function alertLink(search: AlertSearch = {}): string {
  const params = new URLSearchParams();
  for (const [key, value] of Object.entries(search)) {
    if (!value) continue;
    if (key === "freshness" && !ALERT_FRESHNESS.includes(value)) continue;
    params.set(key, value);
  }
  const query = params.toString();
  return query ? `/subscribe?${query}` : "/subscribe";
}
