import { useEffect, useState, useCallback } from "react";
import { Link, useSearchParams } from "react-router";
import type { JobSearchResponse, MemberItem, OrganizationItem, StateItem, CommitteeItem } from "../lib/api";
import { searchJobs, getOrganizations, getMembers, getRoleKinds, getStates, getCommittees } from "../lib/api";
import { SearchForm } from "../components/search-form";
import { Filters } from "../components/filters";
import { JobCard } from "../components/job-card";
import { Pagination } from "../components/pagination";
import { AlertPrompt } from "../components/alert-prompt";
import { alertLink } from "../lib/alert-link";
import { CapitolHeroArt, CapitolLoader } from "../components/capitol-art";

export function Home() {
  const [searchParams, setSearchParams] = useSearchParams();
  const [results, setResults] = useState<JobSearchResponse | null>(null);
  const [organizations, setOrganizations] = useState<OrganizationItem[]>([]);
  const [members, setMembers] = useState<MemberItem[]>([]);
  const [roleKinds, setRoleKinds] = useState<string[]>([]);
  const [states, setStates] = useState<StateItem[]>([]);
  const [committees, setCommittees] = useState<CommitteeItem[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const q = searchParams.get("q") || "";
  const roleKind = searchParams.get("role_kind") || "";
  const organization = searchParams.get("organization") || "";
  const member = searchParams.get("member") || "";
  const party = searchParams.get("party") || "";
  const state = searchParams.get("state") || "";
  const committee = searchParams.get("committee") || "";
  const subcommittee = searchParams.get("subcommittee") || "";
  const freshness = searchParams.get("freshness") || searchParams.get("posted_since_days") || "";
  const salary = searchParams.get("salary") || "";
  const page = Number(searchParams.get("page")) || 1;

  const updateParam = useCallback(
    (key: string, value: string) => {
      setSearchParams((prev) => {
        const next = new URLSearchParams(prev);
        if (value) {
          next.set(key, value);
        } else {
          next.delete(key);
        }
        if (key !== "page") next.delete("page");
        return next;
      });
    },
    [setSearchParams],
  );

  const handleCommitteeChange = useCallback(
    (value: string) => {
      setSearchParams((prev) => {
        const next = new URLSearchParams(prev);
        if (value) {
          next.set("committee", value);
        } else {
          next.delete("committee");
        }
        next.delete("subcommittee");
        next.delete("page");
        return next;
      });
    },
    [setSearchParams],
  );

  const effectiveCommittee = subcommittee || committee;

  const correctedQuery = (!loading && results?.corrected_query) || "";
  const alertTo = alertLink({
    q: correctedQuery || q,
    role_kind: roleKind,
    organization,
    member,
    party,
    state,
    committee,
    subcommittee,
    freshness,
    salary,
  });
  const hasSearch = alertTo !== alertLink();

  useEffect(() => {
    Promise.all([getOrganizations(), getMembers(), getRoleKinds(), getStates(), getCommittees()])
      .then(([orgs, mems, kinds, sts, cmts]) => {
        setOrganizations(orgs);
        setMembers(mems);
        setRoleKinds(kinds);
        setStates(sts);
        setCommittees(cmts);
      })
      .catch(() => {});
  }, []);

  useEffect(() => {
    setLoading(true);
    setError(null);
    searchJobs({
      q: q || undefined,
      role_kind: roleKind || undefined,
      organization: organization || undefined,
      member: member || undefined,
      party: party || undefined,
      state: state || undefined,
      committee: effectiveCommittee || undefined,
      posted_since_days: freshness && freshness !== "older_30" ? Number(freshness) : undefined,
      posted_before_days: freshness === "older_30" ? 30 : undefined,
      salary_min: salary !== "" ? Number(salary) : undefined,
      page,
    })
      .then(setResults)
      .catch(() => setError("Unable to load jobs. Please try again."))
      .finally(() => setLoading(false));
  }, [q, roleKind, organization, member, party, state, effectiveCommittee, freshness, salary, page]);

  return (
    <>
      {/* Hero */}
      <section className="relative overflow-hidden bg-navy-900 pb-8 pt-16 sm:pb-16 md:py-24">
        {/* Wide enough that the flags over the wings clear the search box */}
        <CapitolHeroArt className="pointer-events-none absolute bottom-0 left-1/2 w-[150%] max-w-none -translate-x-1/2 text-gold-400 md:w-[72rem]" />
        <div className="relative mx-auto max-w-5xl px-6 text-center">
          <h1 className="font-display text-4xl font-bold tracking-tight text-white [text-shadow:0_0_16px_#162237,0_0_32px_#162237] md:text-5xl lg:text-6xl">
            Your Next Career on
            <br />
            <span className="text-gold-400">the Hill</span> Starts Here
          </h1>
          <p className="mx-auto mt-4 max-w-xl text-base text-navy-200 font-body [text-shadow:0_0_10px_#162237,0_0_20px_#162237] md:text-lg">
            Search open positions across the Senate, House, Capitol Police,
            Library of Congress, and Architect of the Capitol.
          </p>
          <div className="mt-8 flex justify-center">
            <SearchForm
              initialQuery={q}
              onSearch={(value) => updateParam("q", value)}
            />
          </div>
        </div>
      </section>

      {/* Results */}
      <main className="mx-auto max-w-5xl px-6 py-8">
        <div className="mb-6 flex flex-col gap-4 sm:flex-row sm:items-center sm:justify-between">
          <Filters
            roleKinds={roleKinds}
            organizations={organizations}
            members={members}
            states={states}
            committees={committees}
            selectedRoleKind={roleKind}
            selectedOrganization={organization}
            selectedMember={member}
            selectedParty={party}
            selectedState={state}
            selectedCommittee={committee}
            selectedSubcommittee={subcommittee}
            selectedFreshness={freshness}
            selectedSalary={salary}
            onRoleKindChange={(v) => updateParam("role_kind", v)}
            onOrganizationChange={(v) => updateParam("organization", v)}
            onMemberChange={(v) => updateParam("member", v)}
            onPartyChange={(v) => updateParam("party", v)}
            onStateChange={(v) => updateParam("state", v)}
            onCommitteeChange={handleCommitteeChange}
            onSubcommitteeChange={(v) => updateParam("subcommittee", v)}
            onFreshnessChange={(v) => updateParam("freshness", v)}
            onSalaryChange={(v) => updateParam("salary", v)}
          />
          {results && !loading && (
            <div className="flex items-center justify-between gap-4 whitespace-nowrap text-sm font-body sm:flex-col sm:items-end sm:gap-1">
              <p className="text-slate-500">
                {results.total} {results.total === 1 ? "position" : "positions"} found
              </p>
              {results.total > 0 && (
                <Link to={alertTo} className="font-medium text-navy-700 underline hover:text-navy-500">
                  Get these by email
                </Link>
              )}
            </div>
          )}
        </div>

        {error && (
          <div className="rounded-md border border-rose-200 bg-rose-50 p-4 text-sm text-rose-700 font-body">
            {error}
          </div>
        )}

        {loading && <CapitolLoader label="Loading jobs..." className="py-20" />}

        {!loading && results && results.items.length === 0 && (
          <div className="py-20 text-center">
            <p className="text-lg font-display text-slate-400">No positions found</p>
            <p className="mt-1 text-sm text-slate-400 font-body">
              Try broadening your search or adjusting filters.
            </p>
            {hasSearch && (
              <AlertPrompt
                heading="Get an email when one is posted"
                text="New jobs that match this search are emailed every Monday."
                to={alertTo}
                className="mx-auto mt-8 max-w-2xl"
              />
            )}
          </div>
        )}

        {!loading && results && results.items.length > 0 && (
          <>
            {correctedQuery && (
              <p className="mb-4 text-sm text-slate-600 font-body">
                No positions match “{q}”. Showing results for <strong>{correctedQuery}</strong>.
              </p>
            )}
            <div className="grid gap-4 sm:grid-cols-2">
              {results.items.map((job) => (
                <JobCard key={job.slug} job={job} />
              ))}
            </div>
            <Pagination
              page={results.page}
              pageSize={results.page_size}
              total={results.total}
              onPageChange={(p) => updateParam("page", String(p))}
            />
            <AlertPrompt
              heading={hasSearch ? "Get these jobs by email" : "Get new jobs by email"}
              text={
                hasSearch
                  ? "New jobs that match this search are emailed every Monday."
                  : "New jobs are emailed every Monday. Filters are optional."
              }
              to={alertTo}
              className="mt-8"
            />
          </>
        )}
      </main>

      {/* FAQ */}
      <section className="border-t border-slate-200 bg-white py-12">
        <div className="mx-auto max-w-3xl px-6">
          <h2 className="font-display text-2xl font-bold text-navy-900 mb-6">
            Frequently Asked Questions
          </h2>
          <div className="divide-y divide-slate-200 border-y border-slate-200">
            <details className="group">
              <summary className="flex cursor-pointer items-center justify-between py-4 text-sm font-body font-medium text-slate-700 hover:text-navy-900">
                Where does this data come from?
                <span className="ml-2 text-gold-500 transition-transform group-open:rotate-45">+</span>
              </summary>
              <p className="pb-4 text-sm font-body text-slate-500 leading-relaxed">
                Hill Jobs collects publicly posted job listings from the official career
                pages of legislative branch employers, including the U.S. Senate, the
                U.S. House of Representatives, the U.S. Capitol Police, the Library of
                Congress, and the Architect of the Capitol.
              </p>
            </details>
            <details className="group">
              <summary className="flex cursor-pointer items-center justify-between py-4 text-sm font-body font-medium text-slate-700 hover:text-navy-900">
                How often are listings updated?
                <span className="ml-2 text-gold-500 transition-transform group-open:rotate-45">+</span>
              </summary>
              <p className="pb-4 text-sm font-body text-slate-500 leading-relaxed">
                Most listings are refreshed daily and typically appear within
                24 hours of being posted on their original career page. House
                positions sourced from the House Employment Bulletin
                are updated weekly.
              </p>
            </details>
            <details className="group">
              <summary className="flex cursor-pointer items-center justify-between py-4 text-sm font-body font-medium text-slate-700 hover:text-navy-900">
                Can I apply for jobs through Hill Jobs?
                <span className="ml-2 text-gold-500 transition-transform group-open:rotate-45">+</span>
              </summary>
              <p className="pb-4 text-sm font-body text-slate-500 leading-relaxed">
                No. Hill Jobs is a search tool only. Each listing links directly to the
                original posting where you can review full details and submit your
                application.
              </p>
            </details>
            <details className="group">
              <summary className="flex cursor-pointer items-center justify-between py-4 text-sm font-body font-medium text-slate-700 hover:text-navy-900">
                Is this an official government website?
                <span className="ml-2 text-gold-500 transition-transform group-open:rotate-45">+</span>
              </summary>
              <p className="pb-4 text-sm font-body text-slate-500 leading-relaxed">
                No. Hill Jobs is not affiliated with or endorsed by the U.S. Congress or
                any government agency. It is a project
                by{" "}
                <a
                  href="https://www.learningjourneyai.com/"
                  className="text-gold-600 underline hover:text-gold-700"
                  target="_blank"
                  rel="noopener noreferrer"
                >
                  Learning Journey AI
                </a>.
              </p>
            </details>
          </div>
        </div>
      </section>
    </>
  );
}
