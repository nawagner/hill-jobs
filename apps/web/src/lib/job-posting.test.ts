import { buildJobPosting, parseLocation, toEmploymentType } from "./job-posting";
import type { JobDetail } from "./api";

const job: JobDetail = {
  slug: "scheduler",
  title: "Scheduler",
  source_system: "house-hvaps",
  source_organization: "Rep. Josh Harder",
  source_url: "https://example.com/hvaps",
  status: "open",
  role_kind: "operations",
  location_text: "Washington, DC",
  employment_type: null,
  salary_min: null,
  salary_max: null,
  salary_period: null,
  posted_at: null,
  first_seen_at: "2026-12-03T10:00:00Z",
  closing_at: null,
  member_committees: null,
  source_job_id: "MEM-1-26",
  description_html: "<p>Schedules.</p>",
  description_text: "Schedules.",
};

const addr = (locality: string | null, region: string | null) => {
  const a: Record<string, string> = { "@type": "PostalAddress", addressCountry: "US" };
  if (locality) a.addressLocality = locality;
  if (region) a.addressRegion = region;
  return { "@type": "Place", address: a };
};

describe("buildJobPosting", () => {
  it("falls back to the first-seen date when the source gives no posting date", () => {
    const p = buildJobPosting(job, "Rep. Josh Harder")!;
    expect(p.datePosted).toBe("2026-12-03T10:00:00Z");
    expect(p.description).toBe("<p>Schedules.</p>");
    expect(p).not.toHaveProperty("validThrough");
    expect(p).not.toHaveProperty("employmentType");
    expect(p).not.toHaveProperty("baseSalary");
  });

  it("returns null for closed jobs and jobs with no location or date", () => {
    expect(buildJobPosting({ ...job, status: "closed" }, "x")).toBeNull();
    expect(buildJobPosting({ ...job, location_text: null }, "x")).toBeNull();
    expect(buildJobPosting({ ...job, first_seen_at: null }, "x")).toBeNull();
  });

  it("leaves out a missing salary bound instead of writing null", () => {
    const p = buildJobPosting({ ...job, salary_min: 50000, salary_max: null, salary_period: "yearly" }, "x")!;
    expect(p.baseSalary).toEqual({
      "@type": "MonetaryAmount",
      currency: "USD",
      value: { "@type": "QuantitativeValue", unitText: "YEAR", minValue: 50000 },
    });
  });
});

describe("parseLocation", () => {
  // Location strings as they appear on the live site
  it.each([
    ["Washington, DC", addr("Washington", "DC")],
    ["Washington, District of Columbia", addr("Washington", "DC")],
    ["Washington D.C, DC", addr("Washington", "DC")],
    ["WASHINGTON, DC, United States", addr("WASHINGTON", "DC")],
    ["District of Columbia, District of Columbia", addr("Washington", "DC")],
    ["Baton Rouge, Louisiana", addr("Baton Rouge", "LA")],
    ["St. Paul, Minnesota", addr("St. Paul", "MN")],
    ["Nevada", addr(null, "NV")],
    ["United States", addr(null, null)],
    ["New York, New York", addr("New York", "NY")],
    ["Washington, DC 20515", { ...addr("Washington", "DC"), address: { ...addr("Washington", "DC").address, postalCode: "20515" } }],
    ["Washington, DC, 20510-0001", { ...addr("Washington", "DC"), address: { ...addr("Washington", "DC").address, postalCode: "20510" } }],
    ["Washington, DC (hybrid, remote eligible)", addr("Washington", "DC")],
    ["Remote or Washington, DC", addr("Washington", "DC")],
  ])("%s", (text, expected) => {
    expect(parseLocation(text)).toEqual({ jobLocation: expected });
  });

  it("splits a list of cities into several places", () => {
    const loc = parseLocation("Austin, Dallas, El Paso, Harlingen, Lubbock, Houston, or San Antonio, Texas, Texas")!;
    const places = loc.jobLocation as ReturnType<typeof addr>[];
    expect(places.map((p) => p.address.addressLocality)).toEqual([
      "Austin", "Dallas", "El Paso", "Harlingen", "Lubbock", "Houston", "San Antonio",
    ]);
    expect(places.every((p) => p.address.addressRegion === "TX")).toBe(true);
  });

  it("splits locations separated by semicolons", () => {
    expect(parseLocation("Washington, DC; Fort Meade, MD")).toEqual({
      jobLocation: [addr("Washington", "DC"), addr("Fort Meade", "MD")],
    });
  });

  it("marks remote jobs as telecommute within the US", () => {
    expect(parseLocation("Anywhere in the U.S. (remote job)")).toEqual({
      jobLocationType: "TELECOMMUTE",
      applicantLocationRequirements: { "@type": "Country", name: "US" },
    });
  });

  it("returns null for no location", () => {
    expect(parseLocation(null)).toBeNull();
    expect(parseLocation("  ")).toBeNull();
  });
});

describe("toEmploymentType", () => {
  it.each([
    ["Full Time", "Press Secretary", "FULL_TIME"],
    ["Permanent", "Clerk", "FULL_TIME"],
    ["Intern", "Press Intern", "INTERN"],
    ["Summer 10 - week internship", "Policy Intern", "INTERN"],
    [null, "Spring 2027 Legislative Internship", "INTERN"],
    ["PT", "Developer", "PART_TIME"],
    ["Detail, NTE 120 days", "Analyst", "TEMPORARY"],
    ["GS", "Police Officer", null],
    [null, "Staff Assistant & Intern Coordinator", null],
    [null, "Internship Program Manager", null],
    [null, "Legislative Assistant", null],
  ])("%s / %s", (value, title, expected) => {
    expect(toEmploymentType(value, title)).toBe(expected);
  });
});
