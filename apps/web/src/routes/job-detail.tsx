import { useEffect, useState } from "react";
import { useParams, Link } from "react-router";
import type { JobDetail as JobDetailType, JobListItem } from "../lib/api";
import {
  getJob,
  getSimilarJobs,
  formatDate,
  formatRoleKind,
  formatSalary,
  getEmployerDisplay,
  getListedDate,
} from "../lib/api";
import { AlertPrompt } from "../components/alert-prompt";
import { JobCard } from "../components/job-card";
import { StatusBadge } from "../components/status-badge";
import { CapitolLoader } from "../components/capitol-art";
import { alertLink } from "../lib/alert-link";
import { buildJobPosting } from "../lib/job-posting";

export function JobDetail() {
  const { slug } = useParams<{ slug: string }>();
  const [job, setJob] = useState<JobDetailType | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [similar, setSimilar] = useState<JobListItem[]>([]);

  useEffect(() => {
    if (!slug) return;
    // Similar jobs link from one job page to another, so drop the last job's
    // state and ignore its answer if it arrives late.
    let current = true;
    setLoading(true);
    setError(null);
    setSimilar([]);
    getJob(slug)
      .then((loaded) => {
        if (!current) return;
        setJob(loaded);
        if (loaded.status === "closed") {
          getSimilarJobs(slug).then((jobs) => { if (current) setSimilar(jobs); });
        }
      })
      .catch(() => { if (current) setError("Unable to load this position."); })
      .finally(() => { if (current) setLoading(false); });
    return () => { current = false; };
  }, [slug]);

  useEffect(() => {
    if (!job) return;
    const { employer: org } = getEmployerDisplay(job);
    const jsonLd = buildJobPosting(job, org);
    if (!jsonLd) return;
    const script = document.createElement("script");
    script.type = "application/ld+json";
    script.textContent = JSON.stringify(jsonLd);
    document.head.appendChild(script);
    return () => { document.head.removeChild(script); };
  }, [job]);

  useEffect(() => {
    if (!job) return;
    const { employer: org } = getEmployerDisplay(job);
    document.title = `${job.title} at ${org} — Hill Jobs`;
    return () => { document.title = "Hill Jobs — Legislative Branch Careers"; };
  }, [job]);

  if (loading) {
    return (
      <CapitolLoader label="Loading job..." className="py-32" />
    );
  }

  if (error || !job) {
    return (
      <main className="mx-auto max-w-3xl px-6 py-16 text-center">
        <h1 className="font-display text-2xl font-bold text-slate-900">Position Not Found</h1>
        <p className="mt-2 text-sm text-slate-500 font-body">{error || "This job may have been removed."}</p>
        <Link to="/" className="mt-6 inline-block text-sm font-medium text-navy-700 hover:text-navy-500 font-body">
          &larr; Back to search
        </Link>
      </main>
    );
  }

  const { employer, office } = getEmployerDisplay(job);
  const listed = getListedDate(job);
  const closed = job.status === "closed";
  // Internships are filed under many categories, so their alert searches for the word.
  const internship = /\bintern(s|ships?)?\b/i.test(job.title);

  const alertPrompt = (
    <AlertPrompt
      heading="Get jobs like this by email"
      text={
        internship
          ? 'New jobs that match the search "intern" are emailed every Monday.'
          : `New ${formatRoleKind(job.role_kind)} jobs are emailed every Monday.`
      }
      to={alertLink(internship ? { q: "intern" } : { role_kind: job.role_kind })}
    />
  );

  return (
    <main className="mx-auto max-w-3xl px-6 py-10">
      <Link
        to="/"
        className="inline-flex items-center gap-1 text-sm font-medium text-navy-600 hover:text-navy-800 font-body transition-colors mb-8"
      >
        <svg className="h-4 w-4" viewBox="0 0 20 20" fill="currentColor" aria-hidden="true">
          <path
            fillRule="evenodd"
            d="M17 10a.75.75 0 01-.75.75H5.612l4.158 3.96a.75.75 0 11-1.04 1.08l-5.5-5.25a.75.75 0 010-1.08l5.5-5.25a.75.75 0 111.04 1.08L5.612 9.25H16.25A.75.75 0 0117 10z"
            clipRule="evenodd"
          />
        </svg>
        Back to search
      </Link>

      {/* Header */}
      <header className="mb-8">
        <div className="flex items-start gap-3 mb-3">
          <h1 className="font-display text-3xl font-bold text-navy-900 leading-tight md:text-4xl">
            {job.title}
          </h1>
          <StatusBadge status={job.status} />
        </div>
        <p className="text-lg text-slate-600 font-body">{employer}</p>
        {office && <p className="text-sm text-slate-400 font-body mt-1">{office}</p>}
      </header>

      {closed && (
        <section className="mb-10 space-y-6">
          <p className="rounded-lg border border-slate-300 bg-slate-100 p-4 text-sm font-medium text-slate-700 font-body">
            This position is closed.
          </p>
          {similar.length > 0 && (
            <div>
              <h2 className="mb-4 font-display text-2xl font-bold text-navy-900">Similar Open Positions</h2>
              <div className="grid gap-4 sm:grid-cols-2">
                {similar.map((other) => (
                  <JobCard key={other.slug} job={other} />
                ))}
              </div>
            </div>
          )}
          {alertPrompt}
        </section>
      )}

      {/* Metadata */}
      <dl className="grid grid-cols-2 gap-x-8 gap-y-4 rounded-lg border border-slate-200 bg-slate-50/50 p-5 mb-8 text-sm font-body sm:grid-cols-4">
        {job.role_kind && (
          <div>
            <dt className="text-xs font-semibold uppercase tracking-wider text-slate-400">Category</dt>
            <dd className="mt-1 font-medium text-slate-700">{formatRoleKind(job.role_kind)}</dd>
          </div>
        )}
        {job.location_text && (
          <div>
            <dt className="text-xs font-semibold uppercase tracking-wider text-slate-400">Location</dt>
            <dd className="mt-1 font-medium text-slate-700">{job.location_text}</dd>
          </div>
        )}
        <div>
          <dt className="text-xs font-semibold uppercase tracking-wider text-slate-400">Salary</dt>
          <dd className={`mt-1 font-medium ${job.salary_min != null ? "text-slate-700" : "text-slate-400"}`}>
            {formatSalary(job)}
          </dd>
        </div>
        {listed && (
          <div>
            <dt className="text-xs font-semibold uppercase tracking-wider text-slate-400">{listed.label}</dt>
            <dd className="mt-1 font-medium text-slate-700">{listed.date}</dd>
          </div>
        )}
        {job.closing_at && (
          <div>
            <dt className="text-xs font-semibold uppercase tracking-wider text-slate-400">Closes</dt>
            <dd className="mt-1 font-medium text-slate-700">{formatDate(job.closing_at)}</dd>
          </div>
        )}
      </dl>

      {job.member_committees && job.member_committees.length > 0 && (
        <div className="mb-8">
          <h2 className="text-xs font-semibold uppercase tracking-wider text-slate-400 mb-2 font-body">
            Member&apos;s Committee Assignments
          </h2>
          <div className="flex flex-wrap gap-2">
            {job.member_committees.map((name) => (
              <span
                key={name}
                className="inline-flex items-center rounded border border-amber-200 bg-amber-50 px-2 py-1 text-xs font-body text-amber-700"
              >
                {name}
              </span>
            ))}
          </div>
        </div>
      )}

      {/* Description */}
      <div
        className="prose prose-slate max-w-none font-body prose-headings:font-display prose-headings:text-navy-900 prose-a:text-navy-600 prose-a:no-underline hover:prose-a:underline"
        dangerouslySetInnerHTML={{ __html: job.description_html }}
      />

      {/* CTA */}
      <div className="mt-10 flex flex-col items-start gap-4 rounded-lg border border-gold-200 bg-gold-50/50 p-6">
        {!closed && (
          <p className="text-sm text-slate-600 font-body">
            Interested in this position? Apply directly on the original posting.
          </p>
        )}
        <a
          href={job.source_url}
          target="_blank"
          rel="noopener noreferrer"
          className="inline-flex items-center gap-2 rounded-md bg-navy-800 px-5 py-2.5 text-sm font-semibold text-white font-body transition-colors hover:bg-navy-700 focus:outline-none focus:ring-2 focus:ring-navy-600 focus:ring-offset-2"
        >
          View Original Posting
          <svg className="h-4 w-4" viewBox="0 0 20 20" fill="currentColor" aria-hidden="true">
            <path
              fillRule="evenodd"
              d="M4.25 5.5a.75.75 0 00-.75.75v8.5c0 .414.336.75.75.75h8.5a.75.75 0 00.75-.75v-4a.75.75 0 011.5 0v4A2.25 2.25 0 0112.75 17h-8.5A2.25 2.25 0 012 14.75v-8.5A2.25 2.25 0 014.25 4h5a.75.75 0 010 1.5h-5zm7.25-.75a.75.75 0 01.75-.75h3.5a.75.75 0 01.75.75v3.5a.75.75 0 01-1.5 0V6.31l-5.47 5.47a.75.75 0 01-1.06-1.06l5.47-5.47H12.25a.75.75 0 01-.75-.75z"
              clipRule="evenodd"
            />
          </svg>
        </a>
      </div>

      {!closed && <div className="mt-6">{alertPrompt}</div>}
    </main>
  );
}
