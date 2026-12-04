import type { JobDetail } from "./api";

/**
 * schema.org JobPosting markup for a job page, as Google's job search reads it
 * (https://developers.google.com/search/docs/appearance/structured-data/job-posting).
 *
 * Returns null when the job can't be marked up honestly: it is no longer open
 * (Google wants expired postings unmarked), or we know neither where it is nor
 * when it was posted. Marking those up anyway would only produce errors in
 * Search Console.
 */
export function buildJobPosting(job: JobDetail, employer: string): Record<string, unknown> | null {
  if (job.status !== "open") return null;
  const datePosted = job.posted_at || job.first_seen_at;
  const location = parseLocation(job.location_text);
  if (!datePosted || !location) return null;

  const posting: Record<string, unknown> = {
    "@context": "https://schema.org",
    "@type": "JobPosting",
    title: job.title,
    datePosted,
    description: job.description_html || job.description_text,
    url: job.source_url,
    hiringOrganization: { "@type": "Organization", name: employer },
    ...location,
  };
  if (job.closing_at) posting.validThrough = job.closing_at;
  const employmentType = toEmploymentType(job.employment_type, job.title);
  if (employmentType) posting.employmentType = employmentType;
  if (job.salary_min != null || job.salary_max != null) {
    const value: Record<string, unknown> = {
      "@type": "QuantitativeValue",
      unitText: job.salary_period === "hourly" ? "HOUR" : "YEAR",
    };
    if (job.salary_min != null) value.minValue = job.salary_min;
    if (job.salary_max != null) value.maxValue = job.salary_max;
    posting.baseSalary = { "@type": "MonetaryAmount", currency: "USD", value };
  }
  return posting;
}

const STATES: Record<string, string> = {
  alabama: "AL", alaska: "AK", arizona: "AZ", arkansas: "AR", california: "CA", colorado: "CO",
  connecticut: "CT", delaware: "DE", florida: "FL", georgia: "GA", hawaii: "HI", idaho: "ID",
  illinois: "IL", indiana: "IN", iowa: "IA", kansas: "KS", kentucky: "KY", louisiana: "LA",
  maine: "ME", maryland: "MD", massachusetts: "MA", michigan: "MI", minnesota: "MN",
  mississippi: "MS", missouri: "MO", montana: "MT", nebraska: "NE", nevada: "NV",
  "new hampshire": "NH", "new jersey": "NJ", "new mexico": "NM", "new york": "NY",
  "north carolina": "NC", "north dakota": "ND", ohio: "OH", oklahoma: "OK", oregon: "OR",
  pennsylvania: "PA", "rhode island": "RI", "south carolina": "SC", "south dakota": "SD",
  tennessee: "TN", texas: "TX", utah: "UT", vermont: "VT", virginia: "VA", washington: "WA",
  "west virginia": "WV", wisconsin: "WI", wyoming: "WY", "district of columbia": "DC",
  "american samoa": "AS", guam: "GU", "northern mariana islands": "MP", "puerto rico": "PR",
  "u.s. virgin islands": "VI", "virgin islands": "VI",
};
const STATE_CODES = new Set(Object.values(STATES));

/** "Washington, DC" → DC; "Texas" → TX; "WASHINGTON" alone is the state. */
function stateCode(part: string): string | null {
  const p = part.trim().replace(/\.$/, "");
  if (/^d\.?\s?c$/i.test(p)) return "DC";
  if (STATE_CODES.has(p.toUpperCase()) && p.length === 2) return p.toUpperCase();
  return STATES[p.toLowerCase()] ?? null;
}

function place(locality: string | null, region: string | null, postalCode: string | null = null) {
  const address: Record<string, string> = { "@type": "PostalAddress", addressCountry: "US" };
  if (locality) address.addressLocality = locality;
  if (region) address.addressRegion = region;
  if (postalCode) address.postalCode = postalCode;
  return { "@type": "Place", address };
}

/**
 * The job's location as JobPosting fields: jobLocation (one place, or several
 * for "Austin, Dallas, or Houston, Texas"), or a remote job's
 * jobLocationType and applicantLocationRequirements. Null when unknown.
 */
export function parseLocation(text: string | null | undefined): Record<string, unknown> | null {
  const raw = (text || "").trim();
  if (!raw) return null;
  // Several locations: "Washington, DC; Fort Meade, MD"
  if (raw.includes(";")) {
    const places = raw
      .split(";")
      .map((part) => parseLocation(part)?.jobLocation)
      .flatMap((loc) => (loc ? ([] as unknown[]).concat(loc) : []));
    return places.length ? { jobLocation: places.length === 1 ? places[0] : places } : null;
  }
  if (/\bremote\b|\banywhere in the u\.?s/i.test(raw)) {
    // Fully remote only when no place is named; "Washington, DC (hybrid,
    // remote eligible)" is a job in Washington
    const rest = raw
      .replace(/\([^)]*\)/g, " ")
      .replace(/\b(?:fully\s+)?remote(?:\s+eligible)?\b|\banywhere in the u\.?s\.?|\bhybrid\b/gi, " ")
      .replace(/^[\s,/-]*(?:or|and)\b|\b(?:or|and)[\s,/-]*$/gi, " ")
      .replace(/^[\s,/-]+|[\s,/-]+$/g, "");
    if (!rest) {
      return {
        jobLocationType: "TELECOMMUTE",
        applicantLocationRequirements: { "@type": "Country", name: "US" },
      };
    }
    return parseLocation(rest);
  }
  let parts = raw
    .replace(/,?\s*(?:United States|USA|U\.S\.A?\.?)$/i, "")
    .split(",")
    .map((p) => p.trim())
    .filter(Boolean);
  if (parts.length === 0) return { jobLocation: place(null, null) }; // "United States"

  // A ZIP code after the state ("Washington, DC 20515") or on its own
  let zip: string | null = null;
  const last = parts[parts.length - 1].match(/^(.*?)\s*\b(\d{5})(?:-\d{4})?$/);
  if (last) {
    zip = last[2];
    parts = last[1] ? [...parts.slice(0, -1), last[1]] : parts.slice(0, -1);
    if (parts.length === 0) return { jobLocation: place(null, null, zip) };
  }

  // The state is the last part; a repeated one ("Texas, Texas") is dropped
  let region = stateCode(parts[parts.length - 1]);
  if (region) {
    parts = parts.slice(0, -1);
    while (parts.length > 1 && stateCode(parts[parts.length - 1]) === region && region !== "WA") {
      parts = parts.slice(0, -1);
    }
  }
  // "Washington D.C" and "District of Columbia" as a city are Washington, DC
  const cities = parts
    .map((p) => p.replace(/^(?:or|and)\s+/i, "").trim())
    .map((p) => (/^(?:washington\s*d\.?\s?c\.?|district of columbia)$/i.test(p) ? "Washington" : p))
    .filter(Boolean);
  if (region === "DC" && cities.length === 0) cities.push("Washington");
  if (cities.length === 0) {
    // A state alone ("Nevada"), or text we can't split
    return { jobLocation: region ? place(null, region, zip) : place(raw, null) };
  }
  if (!region && cities.length > 1) return { jobLocation: place(raw, null) };
  // "Austin, Dallas, El Paso, ... or San Antonio" splits on "or" and "and" too
  const all = cities.flatMap((c) => c.split(/\s+(?:or|and)\s+/i)).map((c) => c.trim()).filter(Boolean);
  // A ZIP code belongs to one place, not a list
  const places = all.map((c) => place(c, region, all.length === 1 ? zip : null));
  return { jobLocation: places.length === 1 ? places[0] : places };
}

/** Google's employmentType values, only where the listing says which. */
export function toEmploymentType(value: string | null | undefined, title: string): string | null {
  const v = value || "";
  if (/\bintern(?:s|ship)?\b/i.test(v)) return "INTERN";
  // "Press Intern", but not "Staff Assistant & Intern Coordinator"
  if (/\bintern(?:s|ship)?\b/i.test(title) && !/\b(?:coordinator|manager|director|supervisor)\b/i.test(title)) {
    return "INTERN";
  }
  if (/\bpart[\s-]?time\b|^PT$/i.test(v)) return "PART_TIME";
  if (/\btemporary\b|\bdetail\b|\bNTE\b/i.test(v)) return "TEMPORARY";
  if (/\bfull[\s-]?time\b|\bpermanent\b|^FT$/i.test(v)) return "FULL_TIME";
  return null; // federal pay plans (GS, WG, ...) don't say
}
