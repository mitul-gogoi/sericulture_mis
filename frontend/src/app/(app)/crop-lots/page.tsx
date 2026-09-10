"use client";
import { useState, useMemo } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Plant, Plus, X } from "@phosphor-icons/react";
import { toast } from "sonner";
import api, { fmtErr } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import type { CropLot, Farmer, SilkTypeActivityProduct, CropLotOptions } from "@/lib/types";

const STATUS_BADGE: Record<string, string> = {
  PLANNED: "badge-muted",
  IN_REARING: "badge-warning",
  HARVESTING: "badge-warning",
  CLOSED: "badge-success",
  ABANDONED: "badge-error",
};
const STATUSES = ["PLANNED", "IN_REARING", "HARVESTING", "CLOSED", "ABANDONED"];
const fmtDate = (d: string | null) => (d ? new Date(d).toLocaleDateString() : "—");

/**
 * Crops — opening one, and following it to harvest.
 *
 * Deliberately small and phone-first. A crop has to be recorded when it starts, not at
 * month-end: with monthly-only reporting you learn about a crop up to a month late, and for a
 * 25-30 day Mulberry cycle that means learning about it after the harvest, which would make
 * the whole supply forecast worthless.
 */
export default function CropLotsPage() {
  const { user } = useAuth();
  const qc = useQueryClient();
  const isFarmer = user?.role === "FARMER";
  const canWrite = ["FARMER", "FIG_PRESIDENT", "DISTRICT_ADMIN"].includes(user?.role || "");
  const [showForm, setShowForm] = useState(false);
  const [openOnly, setOpenOnly] = useState(true);

  const [form, setForm] = useState({
    farmer_id: "", activity_id: "", crop_season_id: "",
    start_date: "", input_qty: "", remarks: "",
  });

  const { data: lots = [], isLoading } = useQuery<CropLot[]>({
    queryKey: ["crop-lots", openOnly],
    queryFn: async () => (await api.get("/crop-lots", { params: { open_only: openOnly } })).data,
  });

  // Whose crops this user may open. A farmer only ever acts for themselves, so the picker is
  // skipped entirely for them.
  const { data: farmers = [] } = useQuery<Farmer[]>({
    queryKey: ["crop-lot-farmers"],
    queryFn: async () => (await api.get("/farmers")).data,
    enabled: canWrite && !isFarmer,
  });

  const { data: allStaps = [] } = useQuery<SilkTypeActivityProduct[]>({
    queryKey: ["master-stap-all"],
    queryFn: async () => (await api.get("/master/silk-type-activity-products?all=true")).data,
  });

  const targetFarmerId = isFarmer ? (user?.farmer_id || "") : form.farmer_id;

  /** The chosen farmer's distinct activities — the same activity-level resolution the
   *  submission forms use, so the two always offer the same list. */
  const activities = useMemo(() => {
    const f = farmers.find((x) => x.id === targetFarmerId);
    const stapIds: string[] = (isFarmer ? [] : f?.stap_ids) || [];
    const seen = new Map<string, string>();
    for (const sid of stapIds) {
      const meta = allStaps.find((s) => s.id === sid);
      if (meta && !seen.has(meta.activity_id)) seen.set(meta.activity_id, meta.activity_name);
    }
    return [...seen.entries()].map(([id, name]) => ({ id, name }));
  }, [farmers, targetFarmerId, allStaps, isFarmer]);

  const { data: opts } = useQuery<CropLotOptions>({
    queryKey: ["crop-lot-options", targetFarmerId, form.activity_id],
    queryFn: async () =>
      (await api.get("/crop-lots/options", {
        params: { farmer_id: targetFarmerId, activity_id: form.activity_id },
      })).data,
    enabled: !!targetFarmerId && !!form.activity_id,
  });

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    try {
      const created = await api.post("/crop-lots", {
        farmer_id: targetFarmerId,
        activity_id: form.activity_id,
        crop_season_id: form.crop_season_id || opts?.suggested_season_id || null,
        start_date: form.start_date || null,
        input_qty: form.input_qty ? Number(form.input_qty) : null,
        remarks: form.remarks || null,
      });
      toast.success(`Crop opened — ${created.data.lot_code}`);
      setShowForm(false);
      setForm({ farmer_id: "", activity_id: "", crop_season_id: "", start_date: "", input_qty: "", remarks: "" });
      qc.invalidateQueries({ queryKey: ["crop-lots"] });
    } catch (err) {
      toast.error(fmtErr(err));
    }
  };

  const setStatus = async (lot: CropLot, status: string) => {
    try {
      await api.patch(`/crop-lots/${lot.id}`, { status });
      toast.success(`${lot.lot_code} → ${status.replace("_", " ").toLowerCase()}`);
      qc.invalidateQueries({ queryKey: ["crop-lots"] });
    } catch (err) {
      toast.error(fmtErr(err));
    }
  };

  return (
    <div>
      <div className="flex flex-wrap items-center justify-between gap-2 mb-4">
        <div>
          <h1 className="font-heading text-xl font-bold">Crops</h1>
          <p className="text-sm" style={{ color: "var(--text-muted)" }}>
            Record a crop the day it starts — brushing date and quantity. That is what lets the
            system forecast a harvest, and what keeps one crop under one number across every
            month it runs into.
          </p>
        </div>
        {canWrite && (
          <button className="btn-primary inline-flex items-center gap-1" onClick={() => setShowForm(true)}
                  data-testid="open-crop">
            <Plus size={16} weight="bold" /> Start a crop
          </button>
        )}
      </div>

      <label className="flex items-center gap-2 text-sm mb-3">
        <input type="checkbox" checked={openOnly} onChange={(e) => setOpenOnly(e.target.checked)} />
        Show only crops still running
      </label>

      <div className="card overflow-hidden">
        <div className="overflow-x-auto">
          <table className="seri-table">
            <thead>
              <tr>
                <th>Lot</th><th>Farmer</th><th>Silk / Activity</th><th>Season</th>
                <th>Started</th><th>Input</th><th>Expected harvest</th><th>Expected output</th>
                <th>Status</th>{canWrite && <th></th>}
              </tr>
            </thead>
            <tbody>
              {isLoading && <tr><td colSpan={canWrite ? 10 : 9}>Loading…</td></tr>}
              {!isLoading && lots.length === 0 && (
                <tr><td colSpan={canWrite ? 10 : 9} style={{ color: "var(--text-muted)" }}>
                  No crops recorded yet.
                </td></tr>
              )}
              {lots.map((l) => (
                <tr key={l.id}>
                  <td className="font-mono text-xs">{l.lot_code}</td>
                  <td>{l.farmer_name}</td>
                  <td>{l.silk_type_name} · {l.activity_name}</td>
                  <td>{l.season_name} {l.crop_year}</td>
                  <td>{fmtDate(l.start_date)}</td>
                  <td>{l.input_qty ? `${l.input_qty} ${l.input_unit_of_measure || ""}` : "—"}</td>
                  <td>{fmtDate(l.expected_harvest_date)}</td>
                  <td>{l.expected_output_qty ?? "—"}</td>
                  <td><span className={`badge ${STATUS_BADGE[l.status] || "badge-muted"}`}>
                    {l.status.replace("_", " ")}
                  </span></td>
                  {canWrite && (
                    <td>
                      <select className="input text-xs" value={l.status}
                              onChange={(e) => setStatus(l, e.target.value)}
                              data-testid={`crop-status-${l.id}`}>
                        {STATUSES.map((s) => <option key={s} value={s}>{s.replace("_", " ")}</option>)}
                      </select>
                    </td>
                  )}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>

      {showForm && (
        <div className="fixed inset-0 z-50 flex items-center justify-center p-4" style={{ background: "rgba(0,0,0,0.4)" }}>
          <form onSubmit={submit} className="card w-full max-w-lg p-5">
            <div className="flex items-center justify-between mb-4">
              <h2 className="font-heading font-bold inline-flex items-center gap-2">
                <Plant size={18} weight="bold" /> Start a crop
              </h2>
              <button type="button" onClick={() => setShowForm(false)}><X size={18} /></button>
            </div>

            {!isFarmer && (
              <div className="mb-3">
                <label className="label-tag">Farmer</label>
                <select className="input mt-1" required value={form.farmer_id}
                        onChange={(e) => setForm({ ...form, farmer_id: e.target.value, activity_id: "", crop_season_id: "" })}>
                  <option value="">— Select —</option>
                  {farmers.map((f) => (
                    <option key={f.id} value={f.id}>{f.first_name} {f.last_name} ({f.farmer_code})</option>
                  ))}
                </select>
              </div>
            )}

            <div className="mb-3">
              <label className="label-tag">Activity</label>
              <select className="input mt-1" required value={form.activity_id}
                      onChange={(e) => setForm({ ...form, activity_id: e.target.value, crop_season_id: "" })}>
                <option value="">— Select —</option>
                {activities.map((a) => <option key={a.id} value={a.id}>{a.name}</option>)}
              </select>
            </div>

            {form.activity_id && opts && opts.seasons.length === 0 && (
              <p className="text-sm mb-3" style={{ color: "var(--warning)" }}>
                This silk type has no crop seasons set up yet, so a crop cannot be opened for it.
                A State Admin adds them under Master Data → Crop Seasons.
              </p>
            )}

            {opts && opts.seasons.length > 0 && (
              <>
                <div className="mb-3">
                  <label className="label-tag">Crop season</label>
                  <select className="input mt-1" required
                          value={form.crop_season_id || opts.suggested_season_id || ""}
                          onChange={(e) => setForm({ ...form, crop_season_id: e.target.value })}>
                    {opts.seasons.map((s) => <option key={s.id} value={s.id}>{s.season_name}</option>)}
                  </select>
                </div>
                <div className="grid grid-cols-1 sm:grid-cols-2 gap-3 mb-3">
                  <div>
                    <label className="label-tag">Started on (brushing date)</label>
                    <input type="date" className="input mt-1" value={form.start_date}
                           onChange={(e) => setForm({ ...form, start_date: e.target.value })} />
                  </div>
                  <div>
                    <label className="label-tag">Input quantity</label>
                    <input type="number" step="any" className="input mt-1" placeholder="e.g. 500"
                           value={form.input_qty}
                           onChange={(e) => setForm({ ...form, input_qty: e.target.value })} />
                  </div>
                </div>
                <div className="mb-4">
                  <label className="label-tag">Remarks</label>
                  <input className="input mt-1" value={form.remarks}
                         onChange={(e) => setForm({ ...form, remarks: e.target.value })} />
                </div>
              </>
            )}

            <div className="flex justify-end gap-2">
              <button type="button" className="btn-secondary" onClick={() => setShowForm(false)}>Cancel</button>
              <button type="submit" className="btn-primary"
                      disabled={!opts || opts.seasons.length === 0}>Open crop</button>
            </div>
          </form>
        </div>
      )}
    </div>
  );
}
