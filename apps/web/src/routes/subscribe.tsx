import { useEffect, useState, useCallback } from "react";
import { useSearchParams } from "react-router";
import type { MemberItem, OrganizationItem, StateItem, CommitteeItem } from "../lib/api";
import { getOrganizations, getMembers, getRoleKinds, getStates, getCommittees, subscribe } from "../lib/api";
import { Filters } from "../components/filters";
import { KeywordsField } from "../components/keywords-field";

export function Subscribe() {
  // Links from a search or a job page carry their filters (see alertLink).
  const [searchParams] = useSearchParams();
  const initial = (key: string) => searchParams.get(key) || "";

  const [email, setEmail] = useState("");
  const [keywords, setKeywords] = useState(initial("q"));
  const [roleKind, setRoleKind] = useState(initial("role_kind"));
  const [organization, setOrganization] = useState(initial("organization"));
  const [member, setMember] = useState(initial("member"));
  const [party, setParty] = useState(initial("party"));
  const [state, setState] = useState(initial("state"));
  const [committee, setCommittee] = useState(initial("committee"));
  const [subcommittee, setSubcommittee] = useState(initial("subcommittee"));
  const [freshness, setFreshness] = useState(initial("freshness"));
  const [salary, setSalary] = useState(initial("salary"));

  const [organizations, setOrganizations] = useState<OrganizationItem[]>([]);
  const [members, setMembers] = useState<MemberItem[]>([]);
  const [roleKinds, setRoleKinds] = useState<string[]>([]);
  const [states, setStates] = useState<StateItem[]>([]);
  const [committees, setCommittees] = useState<CommitteeItem[]>([]);

  const [submitting, setSubmitting] = useState(false);
  const [successMessage, setSuccessMessage] = useState<string | null>(null);
  const [needsConfirmation, setNeedsConfirmation] = useState(false);
  const [error, setError] = useState<string | null>(null);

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

  const handleCommitteeChange = useCallback((value: string) => {
    setCommittee(value);
    setSubcommittee("");
  }, []);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setSubmitting(true);
    setError(null);

    const filters: Record<string, string> = {};
    if (keywords.trim()) filters.q = keywords.trim();
    if (roleKind) filters.role_kind = roleKind;
    if (organization) filters.organization = organization;
    if (member) filters.member = member;
    if (party) filters.party = party;
    if (state) filters.state = state;
    const effectiveCommittee = subcommittee || committee;
    if (effectiveCommittee) filters.committee = effectiveCommittee;
    if (freshness) filters.freshness = freshness;
    if (salary) filters.salary_min = salary;

    try {
      const res = await subscribe(email, filters);
      setSuccessMessage(res.message);
      setNeedsConfirmation(res.message !== "Subscription filters updated.");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Something went wrong.");
    } finally {
      setSubmitting(false);
    }
  };

  if (successMessage) {
    return (
      <main className="mx-auto max-w-xl px-6 py-20 text-center">
        <div className="rounded-lg border border-emerald-200 bg-emerald-50 p-8">
          <svg className="mx-auto h-12 w-12 text-emerald-500" fill="none" viewBox="0 0 24 24" stroke="currentColor">
            <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M3 19v-8.93a2 2 0 01.89-1.664l7-4.666a2 2 0 012.22 0l7 4.666A2 2 0 0121 10.07V19M3 19a2 2 0 002 2h14a2 2 0 002-2M3 19l6.75-4.5M21 19l-6.75-4.5M3 10l6.75 4.5M21 10l-6.75 4.5m0 0l-1.14.76a2 2 0 01-2.22 0l-1.14-.76" />
          </svg>
          <h2 className="mt-4 font-display text-xl font-bold text-emerald-800">
            {needsConfirmation ? "Check your email" : successMessage}
          </h2>
          <p className="mt-2 font-body text-sm text-emerald-700">
            {needsConfirmation ? (
              <>
                We sent a confirmation link to <strong>{email}</strong>. Click it to activate your weekly digest.
              </>
            ) : (
              <>
                Your weekly digest preferences for <strong>{email}</strong> have been updated.
              </>
            )}
          </p>
        </div>
      </main>
    );
  }

  return (
    <main className="mx-auto max-w-2xl px-6 py-12">
      <div className="text-center mb-8">
        <h1 className="font-display text-3xl font-bold text-navy-900">Weekly Job Alerts</h1>
        <p className="mt-2 font-body text-slate-500">
          Get a weekly email with new positions matching your preferences.
        </p>
      </div>

      <form onSubmit={handleSubmit} className="space-y-6">
        <div>
          <label htmlFor="email" className="block text-sm font-body font-medium text-slate-700 mb-1">
            Email address
          </label>
          <input
            id="email"
            type="email"
            required
            value={email}
            onChange={(e) => setEmail(e.target.value)}
            placeholder="you@example.com"
            className="w-full rounded-md border border-slate-300 px-3 py-2 text-sm font-body text-slate-700 focus:border-gold-400 focus:outline-none focus:ring-2 focus:ring-gold-400/30"
          />
        </div>

        <KeywordsField value={keywords} onChange={setKeywords} />

        <div>
          <p className="block text-sm font-body font-medium text-slate-700 mb-2">
            Filter preferences
          </p>
          <p className="text-xs font-body text-slate-400 mb-3">
            Leave filters empty to get every new job. Each email lists the week's new jobs, or every open job from the last 30 days if you pick "Last 30 days". Each email address has one alert, so subscribing again replaces its filters.
          </p>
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
            onRoleKindChange={setRoleKind}
            onOrganizationChange={setOrganization}
            onMemberChange={setMember}
            onPartyChange={setParty}
            onStateChange={setState}
            onCommitteeChange={handleCommitteeChange}
            onSubcommitteeChange={setSubcommittee}
            onFreshnessChange={setFreshness}
            onSalaryChange={setSalary}
            showOlderThan30={false}
          />
        </div>

        {error && (
          <div className="rounded-md border border-rose-200 bg-rose-50 p-3 text-sm text-rose-700 font-body">
            {error}
          </div>
        )}

        <button
          type="submit"
          disabled={submitting}
          className="w-full rounded-md bg-gold-400 px-4 py-2.5 text-sm font-display font-bold text-navy-900 hover:bg-gold-300 focus:outline-none focus:ring-2 focus:ring-gold-400/50 disabled:opacity-50"
        >
          {submitting ? "Subscribing..." : "Subscribe to Weekly Digest"}
        </button>
      </form>
    </main>
  );
}
