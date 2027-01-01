import { render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter, Routes, Route } from "react-router";
import { JobDetail } from "./job-detail";

const mockJob = {
  slug: "legislative-analyst-senate",
  title: "Legislative Analyst",
  source_organization: "Senate Committee on Finance",
  source_url: "https://careers.senate.gov/jobs/123",
  status: "open" as const,
  role_kind: "policy",
  location_text: "Washington, DC",
  employment_type: "Full-time",
  posted_at: "2026-03-01T00:00:00",
  closing_at: "2026-04-01T00:00:00",
  source_system: "senate-webscribble",
  source_job_id: "123",
  description_html: "<p>We are seeking a qualified legislative analyst.</p>",
  description_text: "We are seeking a qualified legislative analyst.",
};

afterEach(() => {
  vi.restoreAllMocks();
});

function renderWithRoute(job: Omit<typeof mockJob, "status"> & { status: string }) {
  vi.spyOn(globalThis, "fetch").mockResolvedValue(
    new Response(JSON.stringify(job)),
  );
  return render(
    <MemoryRouter initialEntries={[`/jobs/${job.slug}`]}>
      <Routes>
        <Route path="/jobs/:slug" element={<JobDetail />} />
      </Routes>
    </MemoryRouter>,
  );
}

describe("JobDetail", () => {
  it("renders job content and source link", async () => {
    renderWithRoute(mockJob);
    await waitFor(() => {
      expect(screen.getByText("Legislative Analyst")).toBeInTheDocument();
      expect(screen.getByText("U.S. Senate")).toBeInTheDocument();
      expect(screen.getByText("Senate Committee on Finance")).toBeInTheDocument();
      expect(screen.getByText(/seeking a qualified legislative analyst/)).toBeInTheDocument();
    });
    const link = screen.getByRole("link", { name: /View Original Posting/i });
    expect(link).toHaveAttribute("href", "https://careers.senate.gov/jobs/123");
    expect(link).toHaveAttribute("target", "_blank");
  });

  it("renders JSON-LD structured data for the job", async () => {
    renderWithRoute(mockJob);
    await waitFor(() => {
      expect(screen.getByText("Legislative Analyst")).toBeInTheDocument();
    });
    const script = document.querySelector('script[type="application/ld+json"]');
    expect(script).not.toBeNull();
    const data = JSON.parse(script!.textContent!);
    expect(data["@context"]).toBe("https://schema.org");
    expect(data["@type"]).toBe("JobPosting");
    expect(data.title).toBe("Legislative Analyst");
    expect(data.datePosted).toBe("2026-03-01T00:00:00");
    expect(data.hiringOrganization.name).toBe("U.S. Senate");
    expect(data.jobLocation.address).toEqual({
      "@type": "PostalAddress",
      addressLocality: "Washington",
      addressRegion: "DC",
      addressCountry: "US",
    });
    expect(data.validThrough).toBe("2026-04-01T00:00:00");
    expect(data.employmentType).toBe("FULL_TIME");
    expect(data.url).toBe("https://careers.senate.gov/jobs/123");
  });

  it("leaves the markup off when the location is unknown", async () => {
    renderWithRoute({ ...mockJob, location_text: null as unknown as string });
    await waitFor(() => {
      expect(screen.getByText("Legislative Analyst")).toBeInTheDocument();
    });
    expect(document.querySelector('script[type="application/ld+json"]')).toBeNull();
  });

  it("sets page title to include job title and employer", async () => {
    renderWithRoute(mockJob);
    await waitFor(() => {
      expect(document.title).toBe("Legislative Analyst at U.S. Senate — Hill Jobs");
    });
  });

  it("marks decorative SVGs as aria-hidden", async () => {
    renderWithRoute(mockJob);
    await waitFor(() => {
      expect(screen.getByText("Legislative Analyst")).toBeInTheDocument();
    });
    const main = screen.getByRole("main");
    const svgs = main.querySelectorAll("svg");
    expect(svgs.length).toBeGreaterThan(0);
    svgs.forEach((svg) => {
      expect(svg).toHaveAttribute("aria-hidden", "true");
    });
  });

  it("shows closed status badge for closed jobs", async () => {
    renderWithRoute({ ...mockJob, status: "closed" });
    await waitFor(() => {
      expect(screen.getByText("Closed")).toBeInTheDocument();
    });
  });

  const similarJob = {
    ...mockJob,
    slug: "policy-analyst-senate",
    title: "Policy Analyst",
    posted_at: null,
    first_seen_at: "2026-03-05T12:00:00Z",
    member_committees: null,
  };

  function renderClosed(similar: () => Response) {
    vi.spyOn(globalThis, "fetch").mockImplementation((input) =>
      Promise.resolve(
        String(input).endsWith("/similar")
          ? similar()
          : new Response(JSON.stringify({ ...mockJob, status: "closed" })),
      ),
    );
    return render(
      <MemoryRouter initialEntries={[`/jobs/${mockJob.slug}`]}>
        <Routes>
          <Route path="/jobs/:slug" element={<JobDetail />} />
        </Routes>
      </MemoryRouter>,
    );
  }

  it("offers similar open jobs, not an application, on a closed job", async () => {
    renderClosed(() => new Response(JSON.stringify([similarJob])));
    const link = await screen.findByRole("link", { name: "Policy Analyst" });
    expect(link).toHaveAttribute("href", "/jobs/policy-analyst-senate");
    expect(screen.getByText("This position is closed.")).toBeInTheDocument();
    expect(screen.queryByText(/Apply directly/)).not.toBeInTheDocument();
    expect(screen.getByRole("link", { name: /View Original Posting/i })).toBeInTheDocument();
  });

  it("still shows a closed job when similar jobs can't be loaded", async () => {
    renderClosed(() => new Response("not found", { status: 404 }));
    await screen.findByText("This position is closed.");
    expect(screen.getByText(/seeking a qualified legislative analyst/)).toBeInTheDocument();
    expect(screen.queryByText("Similar Open Positions")).not.toBeInTheDocument();
  });

  it("links to an alert for the job's category, without asking for similar jobs", async () => {
    renderWithRoute(mockJob);
    const link = await screen.findByRole("link", { name: "Subscribe to Job Alerts" });
    expect(link).toHaveAttribute("href", "/subscribe?role_kind=policy");
    expect(screen.queryByText("This position is closed.")).not.toBeInTheDocument();
    expect(fetch).toHaveBeenCalledTimes(1);
  });

  it("links to an internship alert from an internship", async () => {
    renderWithRoute({ ...mockJob, title: "Spring 2027 Internship" });
    const link = await screen.findByRole("link", { name: "Subscribe to Job Alerts" });
    expect(link).toHaveAttribute("href", "/subscribe?q=intern");
  });

  it("shows when an undated job was added", async () => {
    renderWithRoute({ ...mockJob, posted_at: null as unknown as string, first_seen_at: "2026-03-05T12:00:00Z" } as typeof mockJob);
    expect(await screen.findByText("Added")).toBeInTheDocument();
    expect(screen.getByText("Mar 5, 2026")).toBeInTheDocument();
    expect(screen.queryByText("Posted")).not.toBeInTheDocument();
  });
});
