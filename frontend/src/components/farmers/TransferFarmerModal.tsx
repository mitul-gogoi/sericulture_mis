"use client";
import { useState } from "react";
import { X, MagnifyingGlass } from "@phosphor-icons/react";
import { toast } from "sonner";
import api from "@/lib/api";
import type { SericultureCircle } from "@/lib/types";

interface Lookup {
  farmer_id: string; farmer_code: string; name: string;
  district_name: string | null; is_active: boolean;
  in_your_district: boolean; can_pull: boolean; reason: string | null;
}

/** Bring a farmer who has moved into this district onto our books.
 *
 *  Deliberately a two-step, two-sided flow: the losing district deactivates first, then the
 *  gaining district pulls. That is why the lookup refuses while the farmer is still active —
 *  neither side can move someone unilaterally. Aadhaar is the search key because it is the
 *  one identifier guaranteed unique across the state; it is matched against the same blind
 *  index used for duplicate detection, so no plaintext is stored or compared.
 */
export function TransferFarmerModal({ circles, onClose, onTransferred }: {
  circles: SericultureCircle[];
  onClose: () => void;
  onTransferred: () => void;
}) {
  const [aadhaar, setAadhaar] = useState("");
  const [found, setFound] = useState<Lookup | null>(null);
  const [circleId, setCircleId] = useState("");
  const [busy, setBusy] = useState<null | "lookup" | "pull">(null);

  const err = (e: unknown) =>
    (e as { response?: { data?: { detail?: string } } })?.response?.data?.detail
      ?? "Something went wrong";

  const lookup = async () => {
    setBusy("lookup"); setFound(null);
    try {
      const { data } = await api.get("/farmers/transfer-lookup", { params: { aadhaar } });
      setFound(data);
    } catch (e) { toast.error(err(e)); } finally { setBusy(null); }
  };

  const pull = async () => {
    if (!found) return;
    setBusy("pull");
    try {
      const { data } = await api.post(`/farmers/${found.farmer_id}/transfer`,
                                      { seri_circle_id: circleId });
      toast.success(`${found.name} transferred in — ${data.farmer_code} kept`);
      onTransferred();
      onClose();
    } catch (e) { toast.error(err(e)); } finally { setBusy(null); }
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center p-4"
         style={{ background: "rgba(26,29,26,0.45)" }}>
      <div className="card w-full max-w-xl max-h-[90vh] overflow-y-auto">
        <div className="flex items-center justify-between p-5 border-b" style={{ borderColor: "var(--border)" }}>
          <h3 className="font-heading text-xl font-bold">Transfer a farmer into this district</h3>
          <button onClick={onClose}><X size={20} /></button>
        </div>

        <div className="p-5">
          <p className="text-sm mb-4" style={{ color: "var(--text-muted)" }}>
            Look the farmer up by Aadhaar. They must already have been deactivated by their
            current District Admin. Their farmer code, land, assets and history come with them.
          </p>

          <label className="label-tag">Farmer&apos;s Aadhaar</label>
          <div className="flex gap-2 mt-1">
            <input className="input flex-1" data-testid="transfer-aadhaar" inputMode="numeric"
                   maxLength={14} placeholder="12-digit Aadhaar" value={aadhaar}
                   onChange={(e) => setAadhaar(e.target.value)} />
            <button className="btn-primary inline-flex items-center gap-2"
                    data-testid="transfer-lookup"
                    disabled={!aadhaar || busy !== null} onClick={lookup}>
              <MagnifyingGlass size={16} weight="bold" />
              {busy === "lookup" ? "Searching…" : "Find"}
            </button>
          </div>

          {found && (
            <div className="mt-5 border-t pt-4" style={{ borderColor: "var(--border)" }}>
              <div className="font-semibold">{found.name}</div>
              <div className="text-sm" style={{ color: "var(--text-muted)" }}>
                {found.farmer_code} · {found.district_name ?? "—"} ·{" "}
                {found.is_active ? "Active" : "Deactivated"}
              </div>

              {found.can_pull ? (
                <div className="mt-4">
                  <label className="label-tag">Sericulture Circle in your district</label>
                  <select className="input mt-1" data-testid="transfer-circle" value={circleId}
                          onChange={(e) => setCircleId(e.target.value)}>
                    <option value="">Select</option>
                    {circles.map((c) => <option key={c.id} value={c.id}>{c.circle_name}</option>)}
                  </select>
                </div>
              ) : (
                <p className="text-sm mt-3 p-3 rounded" style={{ background: "#FBEFD6" }}>
                  {found.reason}
                </p>
              )}
            </div>
          )}
        </div>

        <div className="flex justify-end gap-2 p-5 border-t" style={{ borderColor: "var(--border)" }}>
          <button className="btn-secondary" onClick={onClose}>Cancel</button>
          <button className="btn-primary" data-testid="transfer-confirm"
                  disabled={!found?.can_pull || !circleId || busy !== null} onClick={pull}>
            {busy === "pull" ? "Transferring…" : "Transfer in"}
          </button>
        </div>
      </div>
    </div>
  );
}
