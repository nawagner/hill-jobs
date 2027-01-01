import { useEffect, useState, useCallback } from "react";
import { useParams } from "react-router";
import type { MemberItem, OrganizationItem, StateItem, CommitteeItem } from "../lib/api";
import {
  getOrganizations,
  getMembers,
  getRoleKinds,
  getStates,
  getCommittees,
  getPreferences,
  updatePreferences,
  unsubscribe,
} from "../lib/api";
import { Filters } from "../components/filters";
import { KeywordsField } from "../components/keywords-field";
import { CapitolLoader } from "../components/capitol-art";

function resolveCommitteeSelection(
  storedCommittee: string,
  committees: CommitteeItem[],
): { committee: string; subcommittee: string } {
  if (!storedCommittee) {
    return { committee: "", subcommittee: "" };
  }

  if (committees.some((committee) => committee.id === storedCommittee)) {
    return { committee: storedCommittee, subcommittee: "" };
  }

  const parentCommittee = committees.find((committee) =>
    committee.subcommittees.some((subcommittee) => subcommittee.id === storedCommittee),
  );

  if (parentCommittee) {
    return { committee: parentCommittee.id, subcommittee: storedCommittee };
  }

  return { committee: storedCommittee, subcommittee: "" };
}

export function Preferences() {
  const { token } = useParams<{ token: string }>();

  const [email, setEmail] = useState("");
  const [keywords, setKeywords] = useState("");
  const [roleKind, setRoleKind] = useState("");
  const [organization, setOrganization] = useState("");
  const [member, setMember] = useState("");
  const [party, setParty] = useState("");
  const [state, setState] = useState("");
  const [committee, setCommittee] = useState("");
  const [subcommittee, setSubcommittee] = useState("");
  const [freshness, setFreshness] = useState("");
  const [salary, setSalary] = useState("");

  const [organizations, setOrganizations] = useState<OrganizationItem[]>([]);
  const [members, setMembers] = useState<MemberItem[]>([]);
  const [roleKinds, setRoleKinds] = useState<string[]>([]);
  const [states, setStates] = useState<StateItem[]>([]);
  const [committees, setCommittees] = useState<CommitteeItem[]>([]);

  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [message, setMessage] = useState<{ type: "success" | "error"; text: string } | null>(null);
  const [unsubscribed, setUnsubscribed] = useState(false);

  useEffect(() => {
    if (!token) return;
    Promise.all([
      getPreferences(token),
      getOrganizations(),
      getMembers(),
      getRoleKinds(),
      getStates(),
      getCommittees(),
    ])
      .then(([prefs, orgs, mems, kinds, sts, cmts]) => {
        setEmail(prefs.email);
        const f = prefs.filters || {};
        const { committee, subcommittee } = resolveCommitteeSelection(
          f.committee || "",
          cmts,
        );
        setKeywords(f.q || "");
        setRoleKind(f.role_kind || "");
        setOrganization(f.organization || "");
        setMember(f.member || "");
        setParty(f.party || "");
        setState(f.state || "");
        setCommittee(committee);
        setSubcommittee(subcommittee);
        setFreshness(f.freshness || "");
        setSalary(f.salary_min || "");
        setOrganizations(orgs);
        setMembers(mems);
        setRoleKinds(kinds);
        setStates(sts);
        setCommittees(cmts);
      })
      .catch(() => setMessage({ type: "error", text: "Failed to load preferences." }))
      .finally(() => setLoading(false));
  }, [token]);

  const handleCommitteeChange = useCallback((value: string) => {
    setCommittee(value);
    setSubcommittee("");
  }, []);

  const handleSave = async () => {
    if (!token) return;
    setSaving(true);
    setMessage(null);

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
      const res = await updatePreferences(token, filters);
      setMessage({ type: "success", text: res.message });
    } catch (err) {
      setMessage({ type: "error", text: err instanceof Error ? err.message : "Update failed." });
    } finally {
      setSaving(false);
    }
  };

  const handleUnsubscribe = async () => {
    if (!token || !confirm("Are you sure you want to unsubscribe?")) return;
    try {
      await unsubscribe(token);
      setUnsubscribed(true);
    } catch (err) {
      setMessage({ type: "error", text: err instanceof Error ? err.message : "Unsubscribe failed." });
    }
  };

  if (unsubscribed) {
    return (
      <main className="mx-auto max-w-md px-6 py-20 text-center">
        <div className="rounded-lg border border-slate-200 bg-white p-8">
          <h1 className="font-display text-xl font-bold text-slate-800">Unsubscribed</h1>
          <p className="mt-2 font-body text-sm text-slate-500">
            You won't receive any more emails from Hill Jobs.
          </p>
        </div>
      </main>
    );
  }

  if (loading) {
    return (
      <main className="mx-auto max-w-md px-6 py-20">
        <CapitolLoader label="Loading preferences..." className="py-8" />
      </main>
    );
  }

  return (
    <main className="mx-auto max-w-2xl px-6 py-12">
      <div className="text-center mb-8">
        <h1 className="font-display text-3xl font-bold text-navy-900">Subscription Preferences</h1>
        <p className="mt-2 font-body text-sm text-slate-500">
          Manage your weekly digest filters for <strong>{email}</strong>.
        </p>
      </div>

      <div className="space-y-6">
        <KeywordsField value={keywords} onChange={setKeywords} />

        <div>
          <p className="block text-sm font-body font-medium text-slate-700 mb-2">
            Filter preferences
          </p>
          <p className="text-xs font-body text-slate-400 mb-3">
            Leave filters empty to get every new job. Each email lists the week's new jobs, or every open job from the last 30 days if you pick "Last 30 days".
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

        {message && (
          <div
            className={`rounded-md border p-3 text-sm font-body ${
              message.type === "success"
                ? "border-emerald-200 bg-emerald-50 text-emerald-700"
                : "border-rose-200 bg-rose-50 text-rose-700"
            }`}
          >
            {message.text}
          </div>
        )}

        <div className="flex gap-3">
          <button
            onClick={handleSave}
            disabled={saving}
            className="flex-1 rounded-md bg-gold-400 px-4 py-2.5 text-sm font-display font-bold text-navy-900 hover:bg-gold-300 focus:outline-none focus:ring-2 focus:ring-gold-400/50 disabled:opacity-50"
          >
            {saving ? "Saving..." : "Save Preferences"}
          </button>
          <button
            onClick={handleUnsubscribe}
            className="rounded-md border border-slate-300 px-4 py-2.5 text-sm font-body text-slate-600 hover:bg-slate-50 focus:outline-none focus:ring-2 focus:ring-slate-300/50"
          >
            Unsubscribe
          </button>
        </div>
      </div>
    </main>
  );
}
