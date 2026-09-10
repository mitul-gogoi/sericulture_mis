"use client";
import { useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Plant, CaretDown } from "@phosphor-icons/react";
import { toast } from "sonner";
import api, { fmtErr } from "@/lib/api";
import type { CropLotOptions } from "@/lib/types";

/**
 * The crop a month's figures belong to, shown once per activity block in every submission
 * form (FIG President's wizard, a farmer's own submission, and a FIG member's draft).
 *
 * Renders nothing at all when the silk type has no crop seasons configured — Eri and
 * Mulberry today. That degradation is deliberate and total: those farmers submit exactly as
 * they did before crop lots existed, rather than being blocked by a data gap they cannot fix
 * themselves.
 *
 * In the common case the open lot is already selected and the officer just leaves it alone.
 */
export function CropLine({
  farmerId, activityId, activityName, value, harvestDate, onChange, onHarvestDateChange, disabled,
}: {
  farmerId: string;
  activityId: string;
  activityName: string;
  value: string | null | undefined;
  harvestDate: string | null | undefined;
  onChange: (cropLotId: string | null) => void;
  onHarvestDateChange?: (d: string | null) => void;
  disabled?: boolean;
}) {
  const qc = useQueryClient();
  const [starting, setStarting] = useState(false);
  const [busy, setBusy] = useState(false);
  const [seasonId, setSeasonId] = useState("");
  const [startDate, setStartDate] = useState("");
  const [inputQty, setInputQty] = useState("");

  const { data: opts } = useQuery<CropLotOptions>({
    queryKey: ["crop-lot-options", farmerId, activityId],
    queryFn: async () =>
      (await api.get("/crop-lots/options", { params: { farmer_id: farmerId, activity_id: activityId } })).data,
    enabled: !!farmerId && !!activityId,
  });

  // No crop calendar for this silk type yet — say nothing and stay out of the way.
  if (!opts || opts.seasons.length === 0) return null;

  const selected = opts.open_lots.find((l) => l.id === value);

  const startCrop = async () => {
    setBusy(true);
    try {
      const created = await api.post("/crop-lots", {
        farmer_id: farmerId,
        activity_id: activityId,
        crop_season_id: seasonId || opts.suggested_season_id,
        start_date: startDate || null,
        input_qty: inputQty ? Number(inputQty) : null,
      });
      onChange(created.data.id);
      toast.success(`Crop opened — ${created.data.lot_code}`);
      setStarting(false);
      setSeasonId(""); setStartDate(""); setInputQty("");
      qc.invalidateQueries({ queryKey: ["crop-lot-options", farmerId, activityId] });
    } catch (e) {
      toast.error(fmtErr(e));
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="rounded-lg border p-3 mb-3" style={{ borderColor: "var(--border)", background: "rgba(45,81,52,0.04)" }}>
      <div className="flex flex-wrap items-center gap-2">
        <Plant size={16} weight="bold" style={{ color: "var(--primary)" }} />
        <span className="label-tag">Crop</span>
        <select
          className="input text-xs"
          style={{ maxWidth: 340 }}
          value={value || ""}
          disabled={disabled}
          onChange={(e) => onChange(e.target.value || null)}
          data-testid={`crop-lot-${activityId}`}
        >
          <option value="">— Not linked to a crop —</option>
          {opts.open_lots.map((l) => (
            <option key={l.id} value={l.id}>
              {l.season_name} {l.crop_year} · {l.lot_code}
            </option>
          ))}
        </select>
        {!disabled && (
          <button type="button" className="btn-secondary text-xs px-2 py-1"
                  onClick={() => { setStarting((v) => !v); setSeasonId(opts.suggested_season_id || ""); }}>
            <CaretDown size={12} weight="bold" /> Start a new crop
          </button>
        )}
        {selected?.expected_harvest_date && (
          <span className="text-xs" style={{ color: "var(--text-muted)" }}>
            Expected harvest {new Date(selected.expected_harvest_date).toLocaleDateString()}
          </span>
        )}
      </div>

      {selected && onHarvestDateChange && (
        <div className="flex items-center gap-2 mt-2">
          <span className="label-tag">Harvested on</span>
          {/* On the yield row, not only the lot: one crop's harvest can straddle a month end. */}
          <input type="date" className="input text-xs" style={{ maxWidth: 180 }}
                 value={harvestDate || ""} disabled={disabled}
                 onChange={(e) => onHarvestDateChange(e.target.value || null)} />
          <span className="text-xs" style={{ color: "var(--text-muted)" }}>optional</span>
        </div>
      )}

      {starting && (
        <div className="mt-3 grid grid-cols-1 sm:grid-cols-4 gap-2 items-end">
          <div>
            <label className="label-tag">Crop season</label>
            <select className="input mt-1 text-xs" value={seasonId} onChange={(e) => setSeasonId(e.target.value)}>
              {opts.seasons.map((s) => <option key={s.id} value={s.id}>{s.season_name}</option>)}
            </select>
          </div>
          <div>
            <label className="label-tag">Started on</label>
            <input type="date" className="input mt-1 text-xs" value={startDate}
                   onChange={(e) => setStartDate(e.target.value)} />
          </div>
          <div>
            <label className="label-tag">Input quantity</label>
            <input type="number" className="input mt-1 text-xs" placeholder="e.g. 500 DFL"
                   value={inputQty} onChange={(e) => setInputQty(e.target.value)} />
          </div>
          <button type="button" className="btn-primary text-xs py-2" disabled={busy} onClick={startCrop}>
            {busy ? "Opening…" : `Open crop for ${activityName}`}
          </button>
        </div>
      )}
    </div>
  );
}
