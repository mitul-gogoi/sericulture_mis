"use client";
import { useEffect, useMemo, useState } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import { useQuery, useQueries } from "@tanstack/react-query";
import api, { fmtErr } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { CheckCircle } from "@phosphor-icons/react";
import { toast } from "sonner";
import type { Farmer, Scheme, StapOptions, LossReason, Stock, FarmerSubmissionDetail, SilkTypeActivityProduct } from "@/lib/types";
import { OutputsTable, OutputsState } from "@/components/OutputsTable";
import { InputsTable, InputRowState } from "@/components/InputsTable";
import { CropLine } from "@/components/CropLine";

/** One activity: inputs captured once, and a row per output keyed by its STAP id. */
type ActivityState = {
  outputs: OutputsState; inputs: InputRowState;
  // Which crop these figures belong to; null when the silk type has no crop calendar yet.
  crop_lot_id?: string | null; harvest_date?: string | null;
};
function emptyActivity(): ActivityState { return { outputs: {}, inputs: {} }; }

function currentMonth() { return new Date().toISOString().slice(0, 7); }

export default function FarmerSubmitPage() {
  const { user } = useAuth();
  const router = useRouter();
  const searchParams = useSearchParams();
  const correctSubmissionId = searchParams.get("correctSubmissionId");
  const isCorrection = !!correctSubmissionId;
  const [month, setMonth] = useState(currentMonth());
  const [entries, setEntries] = useState<Record<string, ActivityState>>({});
  const [submitted, setSubmitted] = useState(false);
  const [prefilled, setPrefilled] = useState(!isCorrection);

  useEffect(() => { if (user && user.role !== "FARMER") router.replace("/dashboard"); }, [user, router]);

  const { data: me } = useQuery<Farmer>({
    queryKey: ["farmer-me"], queryFn: async () => (await api.get("/farmers/me")).data, enabled: !!user,
  });

  const { data: allStaps = [] } = useQuery<SilkTypeActivityProduct[]>({
    queryKey: ["master-stap-all"],
    queryFn: async () => (await api.get("/master/silk-type-activity-products?all=true")).data,
  });
  const activityOfStap = useMemo(() => {
    const m: Record<string, string> = {};
    for (const st of allStaps) m[st.id] = st.activity_id;
    return m;
  }, [allStaps]);
  /** Distinct ACTIVITIES the farmer is registered for, in process order. Activity-driven so
   *  an output added after they registered still appears for them. */
  const acts = useMemo(() => {
    const seen = new Map<string, { activity_id: string; activity_name: string; step_no: number; anyStapId: string }>();
    for (const sid of me?.stap_ids || []) {
      const meta = allStaps.find((x) => x.id === sid);
      if (!meta || seen.has(meta.activity_id)) continue;
      seen.set(meta.activity_id, { activity_id: meta.activity_id, activity_name: meta.activity_name, step_no: meta.step_no ?? 0, anyStapId: sid });
    }
    return [...seen.values()].sort((a, b) => a.step_no - b.step_no);
  }, [me?.stap_ids, allStaps]);

  const { data: correctionSource } = useQuery<FarmerSubmissionDetail>({
    queryKey: ["farmer-submission-correction-source", correctSubmissionId],
    queryFn: async () => (await api.get(`/farmers/me/submissions/${correctSubmissionId}`)).data,
    enabled: isCorrection,
  });

  useEffect(() => {
    if (!correctionSource || prefilled) return;
    setMonth(correctionSource.submission.submission_month);
    const newEntries: Record<string, ActivityState> = {};
    for (const e of correctionSource.entries) {
      const activityId = (e as { activity_id?: string }).activity_id || activityOfStap[e.stap_id];
      if (!activityId) continue;
      const act = newEntries[activityId] || (newEntries[activityId] = emptyActivity());
      act.outputs[e.stap_id] = {
        planned: String(e.output.planned_yield), actual: String(e.output.actual_yield),
        next_plan: String(e.output.next_month_plan), stock: String(e.output.stock_balance),
        sold_qty: String(e.output.sold_quantity), sold_rate: String(e.output.sold_rate),
        loss_reason_id: e.output.loss_reason_id || undefined,
      };
      for (const i of e.inputs) {
        act.inputs[i.product_id] = { quantity: String(i.quantity), source_type_id: i.source_type_id || undefined, scheme_id: i.scheme_id || undefined };
      }
    }
    setEntries(newEntries);
    setPrefilled(true);
  }, [correctionSource, prefilled, activityOfStap]);

  const optionsQueries = useQueries({
    queries: acts.map((a) => ({
      queryKey: ["stap-options", a.anyStapId],
      queryFn: async () => (await api.get(`/master/silk-type-activity-products/${a.anyStapId}/options`)).data as StapOptions,
    })),
  });
  const optionsByActivity = useMemo(() => {
    const m: Record<string, StapOptions> = {};
    for (const q of optionsQueries) {
      const d = q?.data as StapOptions | undefined;
      if (d?.activity_id) m[d.activity_id] = d;
    }
    return m;
  }, [optionsQueries]);

  const { data: schemes = [] } = useQuery<Scheme[]>({ queryKey: ["schemes"], queryFn: async () => (await api.get("/schemes")).data });
  const { data: lossReasons = [] } = useQuery<LossReason[]>({ queryKey: ["loss-reasons"], queryFn: async () => (await api.get("/master/loss-reasons")).data });
  const { data: stockRows = [] } = useQuery<Stock[]>({ queryKey: ["stock-own"], queryFn: async () => (await api.get("/stock")).data, enabled: !!user });
  const stockByProduct = useMemo(() => {
    const m: Record<string, number> = {};
    for (const s of stockRows) m[s.product_id] = s.closing_balance;
    return m;
  }, [stockRows]);

  /** Activity-level fields that are not per-output: which crop, and when it was harvested. */
  function setActivityField(activityId: string, field: "crop_lot_id" | "harvest_date",
                            val: string | null) {
    setEntries((prev) => ({
      ...prev,
      [activityId]: { ...(prev[activityId] || emptyActivity()), [field]: val },
    }));
  }

  function getEntry(activityId: string): ActivityState { return entries[activityId] || emptyActivity(); }
  function updateOutput(activityId: string, stapId: string, field: string, val: string) {
    const a = getEntry(activityId);
    setEntries((prev) => ({ ...prev, [activityId]: { ...a, outputs: { ...a.outputs, [stapId]: { ...a.outputs[stapId], [field]: val } } } }));
  }
  function updateInput(activityId: string, productId: string, field: string, val: string) {
    const a = getEntry(activityId);
    setEntries((prev) => ({ ...prev, [activityId]: { ...a, inputs: { ...a.inputs, [productId]: { ...a.inputs[productId], [field]: val } } } }));
  }

  const submit = async () => {
    try {
      const entriesArr: Record<string, unknown>[] = [];
      for (const [activityId, v] of Object.entries(entries)) {
        const opts = optionsByActivity[activityId];
        const inputOpts = opts?.inputs || [];
        // The activity's inputs, captured once -- not repeated per output.
        const inputs = Object.entries(v.inputs)
          .map(([pid, iv]) => {
            const opt = inputOpts.find((o) => o.product_id === pid);
            const defaultId = opt?.allowed_source_types.find((s) => s.is_own_source)?.id ?? opt?.allowed_source_types[0]?.id;
            const sourceTypeId = iv.source_type_id || defaultId || "";
            const selected = opt?.allowed_source_types.find((s) => s.id === sourceTypeId);
            return { product_id: pid, quantity: parseFloat(iv.quantity || "0") || 0, source_type_id: sourceTypeId, scheme_id: selected?.requires_scheme ? (iv.scheme_id || null) : null };
          })
          .filter((e) => e.quantity > 0);
        const touchedOutputs = Object.entries(v.outputs).filter(([, o]) =>
          o.planned || o.actual || o.next_plan || o.stock || o.sold_qty || o.sold_rate || o.loss_reason_id);
        // Inputs consumed with nothing harvested yet still count.
        const rows = touchedOutputs.length > 0
          ? touchedOutputs
          : (inputs.length > 0 && opts?.outputs.length ? [[opts.outputs[0].stap_id, {}] as [string, typeof v.outputs[string]]] : []);
        rows.forEach(([stapId, o], idx) => {
          entriesArr.push({
            stap_id: stapId, crop_lot_id: v.crop_lot_id || null, harvest_date: v.harvest_date || null,
            planned: o.planned, actual: o.actual, next_plan: o.next_plan, stock: o.stock,
            sold_qty: o.sold_qty, sold_rate: o.sold_rate, loss_reason_id: o.loss_reason_id || null,
            byproducts: [], inputs: idx === 0 ? inputs : [],
          });
        });
      }
      if (isCorrection) {
        await api.post(`/farmers/me/submissions/${correctSubmissionId}/resubmit`, { entries: entriesArr });
        toast.success("Resubmission sent for review");
      } else {
        await api.post("/farmers/me/submissions", { submission_month: month, entries: entriesArr });
        toast.success("Submitted successfully");
      }
      setSubmitted(true);
    } catch (e: any) { toast.error(fmtErr(e.response?.data?.detail)); }
  };

  if (submitted) {
    return (
      <div className="card p-10 text-center">
        <CheckCircle size={56} weight="duotone" color="#2D5134" className="mx-auto" />
        <h2 className="font-heading text-2xl font-bold mt-4">{isCorrection ? "Resubmission sent" : "Submission recorded"}</h2>
        <p className="mt-2" style={{ color: "var(--text-muted)" }}>
          {isCorrection
            ? "Awaiting District Admin review — your original data stays live and unchanged until the resubmission is accepted."
            : "Your monthly production/stock data is now live and visible to your District/State Admin."}
        </p>
      </div>
    );
  }

  if (!me || (isCorrection && !prefilled)) return <div>Loading…</div>;

  return (
    <div>
      <div className="mb-5">
        <h1 className="font-heading text-3xl font-extrabold">{isCorrection ? "Resubmit monthly data" : "Submit this month's data"}</h1>
        <p className="text-sm mt-1" style={{ color: "var(--text-muted)" }}>{me.first_name} {me.last_name} · {me.farmer_code}</p>
      </div>

      <div className="card p-6">
        <div className="mb-4">
          <label className="label-tag">Month</label>
          <input type="month" className="input mt-1 w-48" value={month} onChange={(e) => setMonth(e.target.value)} disabled={isCorrection} />
        </div>

        {acts.length === 0 ? (
          <p className="text-sm" style={{ color: "var(--text-muted)" }}>You have no assigned activities to report against yet.</p>
        ) : (
          acts.map((act, idx) => {
            const opts = optionsByActivity[act.activity_id];
            const state = getEntry(act.activity_id);
            return (
              <div key={act.activity_id} className={idx > 0 ? "border-t pt-3 mt-3" : ""} style={{ borderColor: "var(--border)" }}>
                <div className="flex items-center gap-2 mb-2">
                  <span className="font-semibold text-sm">{act.activity_name}</span>
                </div>
                {user?.farmer_id && (
                  <CropLine
                    farmerId={user.farmer_id}
                    activityId={act.activity_id}
                    activityName={act.activity_name}
                    value={state.crop_lot_id}
                    harvestDate={state.harvest_date}
                    onChange={(lotId) => setActivityField(act.activity_id, "crop_lot_id", lotId)}
                    onHarvestDateChange={(d) => setActivityField(act.activity_id, "harvest_date", d)}
                  />
                )}
                {!opts ? (
                  <p className="text-sm" style={{ color: "var(--text-muted)" }}>Loading options…</p>
                ) : (
                  <>
                    {opts.inputs.length > 0 && (
                      <>
                        <div className="label-tag mb-1">Inputs</div>
                        <InputsTable
                          options={opts.inputs} schemes={schemes} value={state.inputs}
                          onChange={(productId, field, val) => updateInput(act.activity_id, productId, field, val)}
                          getAutoFillQty={(producingStapId, productId) => {
                            const stock = stockByProduct[productId] || 0;
                            const producingActivity = producingStapId ? activityOfStap[producingStapId] : undefined;
                            const cycleOutput = producingActivity && producingStapId
                              ? parseFloat(getEntry(producingActivity).outputs[producingStapId]?.actual || "0") || 0
                              : 0;
                            const total = stock + cycleOutput;
                            return total > 0 ? total : undefined;
                          }}
                        />
                      </>
                    )}
                    <div className="label-tag mt-3 mb-1">Outputs</div>
                    <OutputsTable
                      outputs={opts.outputs}
                      value={state.outputs}
                      onChange={(stapId, field, val) => updateOutput(act.activity_id, stapId, field, val)}
                      lossReasons={lossReasons}
                    />
                  </>
                )}
              </div>
            );
          })
        )}

        <div className="flex justify-end mt-6">
          <button data-testid="farmer-submit" className="btn-primary inline-flex items-center gap-2" onClick={submit} disabled={acts.length === 0}>
            {isCorrection ? "Submit resubmission for review" : "Submit"}<CheckCircle size={14} weight="bold" />
          </button>
        </div>
      </div>
    </div>
  );
}
