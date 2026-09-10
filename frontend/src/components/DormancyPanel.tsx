"use client";
import { useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { MoonStars, X } from "@phosphor-icons/react";
import { toast } from "sonner";
import api, { fmtErr } from "@/lib/api";
import type { SubmissionPause } from "@/lib/types";

const nextMonth = () => {
  const d = new Date();
  d.setMonth(d.getMonth() + 1);
  return d.toISOString().slice(0, 7);
};

/**
 * Declaring and cancelling dormancy — "we are not producing from October to January".
 *
 * A FIG that rears seasonally otherwise reads as Pending all through the off-season: the data
 * says they are late when they are not, and the noise buries whoever genuinely is late.
 *
 * Deliberately no approval step. A queue would put the FIG back in exactly the state this is
 * meant to clear — overdue-looking until someone acts on it. A District Admin overrides by
 * cancelling instead.
 */
export function DormancyPanel({ ownerType, ownerId, ownerName, canManage }: {
  ownerType: "FIG" | "FARMER";
  ownerId: string;
  ownerName: string;
  canManage: boolean;
}) {
  const qc = useQueryClient();
  const [showForm, setShowForm] = useState(false);
  const [busy, setBusy] = useState(false);
  const [form, setForm] = useState({
    from_month: new Date().toISOString().slice(0, 7),
    to_month: nextMonth(),
    reason_code: "OFF_SEASON",
    remarks: "",
  });

  const key = ["submission-pauses", ownerType, ownerId];
  const { data: pauses = [] } = useQuery<SubmissionPause[]>({
    queryKey: key,
    queryFn: async () =>
      (await api.get("/submission-pauses", { params: { active_only: true } })).data
        .filter((p: SubmissionPause) => p.owner_type === ownerType && p.owner_id === ownerId),
    enabled: !!ownerId,
  });
  const { data: reasons = [] } = useQuery<{ code: string; label: string }[]>({
    queryKey: ["pause-reason-codes"],
    queryFn: async () => (await api.get("/submission-pauses/reason-codes")).data,
  });

  const refresh = () => {
    qc.invalidateQueries({ queryKey: key });
    // Every count that reads the shared expectation helper moves with this.
    qc.invalidateQueries({ queryKey: ["submission-status"] });
    qc.invalidateQueries({ queryKey: ["dashboard"] });
    qc.invalidateQueries({ queryKey: ["farmer-summary"] });
  };

  const declare = async (e: React.FormEvent) => {
    e.preventDefault();
    setBusy(true);
    try {
      await api.post("/submission-pauses", { owner_type: ownerType, owner_id: ownerId, ...form });
      toast.success(`${ownerName} marked as not reporting until ${form.to_month}`);
      setShowForm(false);
      refresh();
    } catch (err) {
      toast.error(fmtErr(err));
    } finally {
      setBusy(false);
    }
  };

  const cancel = async (p: SubmissionPause) => {
    const reason = window.prompt(
      `Resume monthly reporting for ${ownerName}?\n\nWhy is it resuming?`, "Reporting resumed");
    if (!reason) return;
    try {
      await api.post(`/submission-pauses/${p.id}/cancel`, { cancel_reason: reason });
      toast.success("Monthly reporting resumed");
      refresh();
    } catch (err) {
      toast.error(fmtErr(err));
    }
  };

  return (
    <div>
      {pauses.length === 0 ? (
        <p className="text-sm" style={{ color: "var(--text-muted)" }}>
          Reporting every month. If {ownerType === "FIG" ? "the group is" : "you are"} not
          farming for a stretch, say so here and those months stop showing as pending.
        </p>
      ) : (
        <ul className="space-y-2">
          {pauses.map((p) => (
            <li key={p.id} className="flex flex-wrap items-center gap-2 text-sm">
              <MoonStars size={16} weight="bold" style={{ color: "var(--text-muted)" }} />
              <span>Not reporting <strong>{p.from_month}</strong> to <strong>{p.to_month}</strong></span>
              <span className="badge badge-muted">{p.reason_label}</span>
              {p.remarks && <span style={{ color: "var(--text-muted)" }}>· {p.remarks}</span>}
              {canManage && (
                <button className="btn-secondary text-xs px-2 py-1" onClick={() => cancel(p)}
                        data-testid={`resume-${p.id}`}>
                  Resume reporting
                </button>
              )}
            </li>
          ))}
        </ul>
      )}

      {canManage && !showForm && (
        <button className="btn-secondary text-xs px-2 py-1 mt-2 inline-flex items-center gap-1"
                onClick={() => setShowForm(true)} data-testid="declare-pause">
          <MoonStars size={14} weight="bold" /> Not farming for a while
        </button>
      )}

      {showForm && (
        <form onSubmit={declare} className="mt-3 rounded-lg border p-3"
              style={{ borderColor: "var(--border)" }}>
          <div className="flex items-center justify-between mb-2">
            <span className="label-tag">Pause monthly reporting</span>
            <button type="button" onClick={() => setShowForm(false)}><X size={14} /></button>
          </div>
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-2 mb-2">
            <div>
              <label className="label-tag">From</label>
              <input type="month" required className="input mt-1 text-xs" value={form.from_month}
                     onChange={(e) => setForm({ ...form, from_month: e.target.value })} />
            </div>
            <div>
              {/* Closed periods only. An open-ended pause would let a FIG vanish from every
                  report permanently, and the overdue flag that would have raised it is the
                  very thing being suppressed. */}
              <label className="label-tag">Until (reporting resumes after this)</label>
              <input type="month" required className="input mt-1 text-xs" value={form.to_month}
                     onChange={(e) => setForm({ ...form, to_month: e.target.value })} />
            </div>
          </div>
          <div className="mb-2">
            <label className="label-tag">Reason</label>
            <select className="input mt-1 text-xs" value={form.reason_code}
                    onChange={(e) => setForm({ ...form, reason_code: e.target.value })}>
              {reasons.map((r) => <option key={r.code} value={r.code}>{r.label}</option>)}
            </select>
          </div>
          <div className="mb-3">
            <label className="label-tag">Notes (optional)</label>
            <input className="input mt-1 text-xs" value={form.remarks}
                   onChange={(e) => setForm({ ...form, remarks: e.target.value })} />
          </div>
          <button type="submit" className="btn-primary text-xs py-2" disabled={busy}>
            {busy ? "Saving…" : "Confirm"}
          </button>
        </form>
      )}
    </div>
  );
}
