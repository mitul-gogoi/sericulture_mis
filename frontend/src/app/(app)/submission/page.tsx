"use client";
import { useEffect, useState, useMemo } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import { useQuery, useQueries } from "@tanstack/react-query";
import api, { fmtErr } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { CheckCircle, ArrowRight, ArrowLeft } from "@phosphor-icons/react";
import { toast } from "sonner";
import type { FigDetail, Yield, ByproductEntry, Scheme, StapOptions, LossReason, StapOption, Stock, SilkTypeActivityProduct, MeetingDetail } from "@/lib/types";
import FileUpload from "@/components/FileUpload";
import { OutputsTable, OutputRowState, OutputsState } from "@/components/OutputsTable";
import { InputsTable, InputRowState } from "@/components/InputsTable";
import { CropLine } from "@/components/CropLine";

const STEPS = ["Meeting", "Attendance", "Submission", "Review"];

/** One activity's worth of data for one farmer: the inputs it consumed (once, however
 *  many products it produces) and a row per output, keyed by that output's STAP id.
 *  Keying inputs per activity rather than per output is the point -- Eri Rearing has one
 *  Eri Egg input feeding both cocoon and pupa, and capturing it twice double-counted it. */
type ActivityState = {
  outputs: OutputsState;
  inputs: InputRowState;
  // Which crop these figures belong to. Null is normal: a silk type with no crop seasons
  // configured has no lot to point at, and those submissions work exactly as before.
  crop_lot_id?: string | null;
  harvest_date?: string | null;
};

function emptyActivity(): ActivityState {
  return { outputs: {}, inputs: {} };
}

function prevMonthOf(dateStr: string): string | null {
  if (!dateStr) return null;
  const d = new Date(dateStr);
  d.setMonth(d.getMonth() - 1);
  return d.toISOString().slice(0, 7);
}

type FarmerStatus = "not-started" | "in-progress" | "done";

function farmerStatus(farmerId: string, activityIds: string[], entries: Record<string, Record<string, ActivityState>>): FarmerStatus {
  const byActivity = entries[farmerId];
  if (!byActivity || Object.keys(byActivity).length === 0) return "not-started";
  const touched = (a: ActivityState | undefined) =>
    !!a && (Object.keys(a.inputs).length > 0
            || Object.values(a.outputs).some((o) => o.actual || o.planned));
  if (!activityIds.some((aid) => touched(byActivity[aid]))) return "not-started";
  // "Done" means every activity has at least one output figure. Nothing is mandatory, so
  // this is only a progress hint for the sidebar, never a gate on submitting.
  const allDone = activityIds.length > 0 && activityIds.every(
    (aid) => Object.values(byActivity[aid]?.outputs || {}).some((o) => o.actual));
  return allDone ? "done" : "in-progress";
}

export default function MonthlySubmissionPage() {
  const { user } = useAuth();
  const router = useRouter();
  const searchParams = useSearchParams();
  const correctMeetingId = searchParams.get("correctMeetingId");
  const isCorrection = !!correctMeetingId;
  const [step, setStep] = useState(0);
  const [meeting, setMeeting] = useState({
    meeting_title: "", meeting_date: "", meeting_time: "", meeting_venue: "",
    meeting_details: "", next_meeting_date: "", minutes_path: null as string | null,
  });
  const [attendance, setAttendance] = useState<Record<string, boolean>>({});
  const [entries, setEntries] = useState<Record<string, Record<string, ActivityState>>>({});

  const { data: allStaps = [] } = useQuery<SilkTypeActivityProduct[]>({
    queryKey: ["master-stap-all"],
    queryFn: async () => (await api.get("/master/silk-type-activity-products?all=true")).data,
  });
  const stapMeta = useMemo(
    () => Object.fromEntries(allStaps.map((s) => [s.id, s])),
    [allStaps],
  );

  /** The farmer's stored STAPs mapped to their distinct ACTIVITIES, in process order.
   *
   *  Deliberately discards which specific STAPs they hold: stap_ids is a snapshot from
   *  registration, so if an output is added to an activity later, a stap-driven form would
   *  never show it to farmers registered before the change. The activity is what they are
   *  registered for; its current outputs come from the catalogue. */
  const farmerActivities = (farmerStapIds: string[]) => {
    const seen = new Map<string, { activity_id: string; activity_name: string; step_no: number; anyStapId: string }>();
    for (const sid of farmerStapIds) {
      const meta = stapMeta[sid];
      if (!meta || seen.has(meta.activity_id)) continue;
      seen.set(meta.activity_id, {
        activity_id: meta.activity_id, activity_name: meta.activity_name,
        step_no: meta.step_no ?? 0, anyStapId: sid,
      });
    }
    return [...seen.values()].sort((a, b) => a.step_no - b.step_no);
  };

  /** stap_id -> activity_id, for folding stored entries (which are per-output) back into
   *  the activity-keyed form state. */
  const activityOfStap = useMemo(() => {
    const m: Record<string, string> = {};
    for (const st of allStaps) m[st.id] = st.activity_id;
    return m;
  }, [allStaps]);
  const [submitted, setSubmitted] = useState(false);
  const [selectedFarmerId, setSelectedFarmerId] = useState<string | null>(null);

  useEffect(() => { if (user && user.role !== "FIG_PRESIDENT") router.replace("/dashboard"); }, [user, router]);

  const { data: fig } = useQuery<FigDetail>({
    queryKey: ["fig", user?.fig_id], queryFn: async () => (await api.get(`/figs/${user!.fig_id}`)).data,
    enabled: !!user?.fig_id,
  });

  useEffect(() => {
    if (fig) {
      setMeeting((m) => ({ ...m, meeting_venue: m.meeting_venue || fig.meeting_venue || "" }));
      if (!isCorrection) {
        const att: Record<string, boolean> = {};
        fig.members.forEach((mm) => { att[mm.farmer_id] = true; });
        setAttendance(att);
      }
    }
  }, [fig, isCorrection]);

  const { data: correctionSource } = useQuery<MeetingDetail>({
    queryKey: ["meeting-correction-source", correctMeetingId],
    queryFn: async () => (await api.get(`/meetings/${correctMeetingId}`)).data,
    enabled: isCorrection,
  });

  const [prefilledFromCorrection, setPrefilledFromCorrection] = useState(false);
  useEffect(() => {
    if (!correctionSource || prefilledFromCorrection) return;
    const cm = correctionSource.meeting;
    setMeeting({
      meeting_title: cm.meeting_title, meeting_date: cm.meeting_date, meeting_time: cm.meeting_time || "",
      meeting_venue: cm.meeting_venue, meeting_details: cm.meeting_details || "",
      next_meeting_date: cm.next_meeting_date || "", minutes_path: cm.minutes_path || null,
    });

    const att: Record<string, boolean> = {};
    correctionSource.attendance.forEach((a) => { att[a.farmer_id] = a.is_present; });
    setAttendance(att);

    // Stored entries are one per OUTPUT; fold them back under their activity, merging the
    // inputs (which were recorded against whichever output happened to carry them).
    const newEntries: Record<string, Record<string, ActivityState>> = {};
    for (const e of correctionSource.entries) {
      const activityId = (e as { activity_id?: string }).activity_id || activityOfStap[e.stap_id];
      if (!activityId) continue;
      const farmerMap = newEntries[e.farmer_id] || (newEntries[e.farmer_id] = {});
      const act = farmerMap[activityId] || (farmerMap[activityId] = emptyActivity());
      act.outputs[e.stap_id] = {
        planned: String(e.output.planned_yield), actual: String(e.output.actual_yield),
        next_plan: String(e.output.next_month_plan), stock: String(e.output.stock_balance),
        sold_qty: String(e.output.sold_quantity), sold_rate: String(e.output.sold_rate),
        loss_reason_id: e.output.loss_reason_id || undefined,
      };
      for (const i of e.inputs) {
        act.inputs[i.product_id] = {
          quantity: String(i.quantity), source_type_id: i.source_type_id || undefined,
          scheme_id: i.scheme_id || undefined,
        };
      }
    }
    setEntries(newEntries);
    setPrefilledFromCorrection(true);
  }, [correctionSource, prefilledFromCorrection, activityOfStap]);

  const meetingMonth = meeting.meeting_date ? meeting.meeting_date.slice(0, 7) : undefined;

  const { data: drafts } = useQuery<Record<string, { stap_id: string; [k: string]: unknown }[]>>({
    queryKey: ["fig-drafts", user?.fig_id, meetingMonth],
    queryFn: async () => (await api.get("/meetings/drafts", { params: { fig_id: user!.fig_id, month: meetingMonth } })).data,
    enabled: !!user?.fig_id && !!meetingMonth && !isCorrection,
  });

  const [draftsApplied, setDraftsApplied] = useState<string | null>(null);
  useEffect(() => {
    if (!drafts || isCorrection || draftsApplied === meetingMonth) return;
    setEntries((prev) => {
      const next = { ...prev };
      for (const [farmerId, draftEntries] of Object.entries(drafts)) {
          const farmerEntries = { ...(next[farmerId] || {}) };
          for (const e of draftEntries as any[]) {
            const activityId = e.activity_id || activityOfStap[e.stap_id];
            if (!activityId) continue;
            const act = farmerEntries[activityId] || (farmerEntries[activityId] = emptyActivity());
            // Carry the member's own crop choice through — they know which crop they are
            // reporting on better than the President does. Only if not already set.
            if (!act.crop_lot_id && e.crop_lot_id) act.crop_lot_id = e.crop_lot_id as string;
            if (!act.harvest_date && e.harvest_date) act.harvest_date = e.harvest_date as string;
            // Never clobber a figure the FIG President has already typed for this output.
            if (act.outputs[e.stap_id]) continue;
            act.outputs[e.stap_id] = {
              planned: e.planned, actual: e.actual, next_plan: e.next_plan, stock: e.stock,
              sold_qty: e.sold_qty, sold_rate: e.sold_rate, loss_reason_id: e.loss_reason_id || undefined,
            };
            for (const i of e.inputs || []) {
              if (act.inputs[i.product_id]) continue;
              act.inputs[i.product_id] = { quantity: String(i.quantity), source_type_id: i.source_type_id || undefined, scheme_id: i.scheme_id || undefined };
            }
          }
          next[farmerId] = farmerEntries;
      }
      return next;
    });
    setDraftsApplied(meetingMonth || null);
  }, [drafts, isCorrection, meetingMonth, draftsApplied, activityOfStap]);

  const next = () => setStep((s) => Math.min(STEPS.length - 1, s + 1));
  const prev = () => setStep((s) => Math.max(0, s - 1));

  const presentMembers = useMemo(
    () => (fig ? fig.members.filter((m) => attendance[m.farmer_id]) : []),
    [fig, attendance],
  );

  useEffect(() => {
    if (step === 2 && presentMembers.length > 0 && !selectedFarmerId) {
      setSelectedFarmerId(presentMembers[0].farmer_id);
    }
  }, [step, presentMembers, selectedFarmerId]);


  const prevMonth = useMemo(() => prevMonthOf(meeting.meeting_date), [meeting.meeting_date]);

  const { data: prevYields = [] } = useQuery<Yield[]>({
    queryKey: ["yields-prev", user?.fig_id, prevMonth],
    queryFn: async () => (await api.get(`/yields?fig_id=${user!.fig_id}&month=${prevMonth}`)).data,
    enabled: !!user?.fig_id && !!prevMonth,
  });

  const { data: prevByproducts = [] } = useQuery<ByproductEntry[]>({
    queryKey: ["byproducts-prev", user?.fig_id, prevMonth],
    queryFn: async () => (await api.get(`/byproducts?fig_id=${user!.fig_id}&month=${prevMonth}`)).data,
    enabled: !!user?.fig_id && !!prevMonth,
  });

  useEffect(() => {
    if (!prevYields.length) return;
    setEntries((prev) => {
      const next = { ...prev };
      for (const py of prevYields) {
        const activityId = activityOfStap[py.stap_id];
        if (!activityId) continue;
        const farmerEntries = { ...(next[py.farmer_id] || {}) };
        const act = farmerEntries[activityId] || emptyActivity();
        const row = act.outputs[py.stap_id] || {};
        // Only seed an untouched field: last month's Next Month Plan becomes this month's
        // Planned Qty, but never over a figure someone has already typed.
        if (row.planned === undefined || row.planned === "") {
          farmerEntries[activityId] = {
            ...act,
            outputs: { ...act.outputs, [py.stap_id]: { ...row, planned: String(py.next_month_plan ?? "") } },
          };
          next[py.farmer_id] = farmerEntries;
        }
      }
      return next;
    });
  }, [prevYields, activityOfStap]);

  

  // One representative STAP per activity: the endpoint is activity-scoped, so which one
  // we pass is irrelevant, and this collapses N product-fetches into one per activity.
  const distinctStapIds = useMemo(
    () => Array.from(new Map(presentMembers
      .flatMap((m) => farmerActivities(m.farmer?.stap_ids || []))
      .map((a) => [a.activity_id, a.anyStapId])).values()),
    [presentMembers],
  );

  const optionsQueries = useQueries({
    queries: distinctStapIds.map((stapId) => ({
      queryKey: ["stap-options", stapId],
      queryFn: async () => (await api.get(`/master/silk-type-activity-products/${stapId}/options`)).data as StapOptions,
    })),
  });

  // Keyed by activity_id (which the response now carries) rather than by the STAP we
  // happened to query with -- the render loop and the entry state are both activity-based.
  const optionsByActivity = useMemo(() => {
    const m: Record<string, StapOptions> = {};
    for (const q of optionsQueries) {
      const d = q?.data as StapOptions | undefined;
      if (d?.activity_id) m[d.activity_id] = d;
    }
    return m;
  }, [optionsQueries]);


  const { data: schemes = [] } = useQuery<Scheme[]>({
    queryKey: ["schemes"],
    queryFn: async () => (await api.get(`/schemes`)).data,
  });

  const { data: lossReasons = [] } = useQuery<LossReason[]>({
    queryKey: ["loss-reasons"],
    queryFn: async () => (await api.get(`/master/loss-reasons`)).data,
  });

  const { data: stockRows = [] } = useQuery<Stock[]>({
    queryKey: ["stock-fig", user?.fig_id],
    queryFn: async () => (await api.get(`/stock?fig_id=${user!.fig_id}`)).data,
    enabled: !!user?.fig_id,
  });

  const stockByFarmerProduct = useMemo(() => {
    const m: Record<string, number> = {};
    for (const s of stockRows) m[`${s.farmer_id}:${s.product_id}`] = s.closing_balance;
    return m;
  }, [stockRows]);

  function getEntry(farmerId: string, activityId: string): ActivityState {
    return entries[farmerId]?.[activityId] || emptyActivity();
  }

  /** One output row of one activity. */
  function updateOutput(farmerId: string, activityId: string, stapId: string, field: string, val: string) {
    setEntries((prev) => {
      const act = prev[farmerId]?.[activityId] || emptyActivity();
      return {
        ...prev,
        [farmerId]: {
          ...prev[farmerId],
          [activityId]: {
            ...act,
            outputs: { ...act.outputs, [stapId]: { ...act.outputs[stapId], [field]: val } },
          },
        },
      };
    });
  }

  /** Activity-level fields that are not per-output: which crop, and when it was harvested. */
  function setActivityField(farmerId: string, activityId: string,
                            field: "crop_lot_id" | "harvest_date", val: string | null) {
    setEntries((prev) => {
      const act = prev[farmerId]?.[activityId] || emptyActivity();
      return {
        ...prev,
        [farmerId]: { ...prev[farmerId], [activityId]: { ...act, [field]: val } },
      };
    });
  }

  /** The activity's inputs -- captured once, however many products it produces. */
  function updateInput(farmerId: string, activityId: string, productId: string, field: string, val: string) {
    setEntries((prev) => {
      const act = prev[farmerId]?.[activityId] || emptyActivity();
      return {
        ...prev,
        [farmerId]: {
          ...prev[farmerId],
          [activityId]: {
            ...act,
            inputs: { ...act.inputs, [productId]: { ...act.inputs[productId], [field]: val } },
          },
        },
      };
    });
  }

  
  // Review-step counters. "Yield entries" counts touched OUTPUT rows, since that is what
  // becomes a stored row; inputs are counted once per activity, matching how they are saved.
  const flatActivities = useMemo(
    () => Object.values(entries).flatMap((byActivity) => Object.values(byActivity)),
    [entries],
  );
  const outputEntryCount = flatActivities.reduce(
    (n, a) => n + Object.values(a.outputs).filter(
      (o) => o.planned || o.actual || o.next_plan || o.stock || o.sold_qty || o.sold_rate || o.loss_reason_id).length, 0);
  const inputEntryCount = flatActivities.reduce((n, a) => n + Object.keys(a.inputs).length, 0);

  const submit = async () => {
    try {
      const entriesArr: Record<string, unknown>[] = [];
      for (const [farmerId, byActivity] of Object.entries(entries)) {
        for (const [activityId, act] of Object.entries(byActivity)) {
          const opts = optionsByActivity[activityId];
          const inputOpts = opts?.inputs || [];

          // The activity's inputs, captured ONCE however many products it produces.
          // Attaching them to every output is what double-counted consumption before.
          const inputs = Object.entries(act.inputs)
            .map(([pid, iv]) => {
              const opt = inputOpts.find((o) => o.product_id === pid);
              const defaultId = opt?.allowed_source_types.find((s) => s.is_own_source)?.id ?? opt?.allowed_source_types[0]?.id;
              const sourceTypeId = iv.source_type_id || defaultId || "";
              const selected = opt?.allowed_source_types.find((s) => s.id === sourceTypeId);
              return {
                product_id: pid,
                quantity: parseFloat(iv.quantity || "0") || 0,
                source_type_id: sourceTypeId,
                scheme_id: selected?.requires_scheme ? (iv.scheme_id || null) : null,
              };
            })
            .filter((e) => e.quantity > 0);

          // One entry per output the officer actually touched. Nothing is mandatory, so an
          // untouched output creates no row -- a farmer who produced cocoon but no pupa this
          // month should not get a zero-filled pupa record.
          const touchedOutputs = Object.entries(act.outputs).filter(([, o]) =>
            o.planned || o.actual || o.next_plan || o.stock || o.sold_qty || o.sold_rate || o.loss_reason_id);

          // Inputs with no output at all still count: eggs are fed one month and the cocoons
          // harvested the next. Hang them on the activity's first output so the consumption
          // is recorded rather than silently dropped.
          const rows = touchedOutputs.length > 0
            ? touchedOutputs
            : (inputs.length > 0 && opts?.outputs.length ? [[opts.outputs[0].stap_id, {}] as [string, typeof act.outputs[string]]] : []);

          rows.forEach(([stapId, o], idx) => {
            entriesArr.push({
              farmer_id: farmerId, stap_id: stapId,
              crop_lot_id: act.crop_lot_id || null,
              harvest_date: act.harvest_date || null,
              planned: o.planned, actual: o.actual, next_plan: o.next_plan, stock: o.stock,
              sold_qty: o.sold_qty, sold_rate: o.sold_rate, loss_reason_id: o.loss_reason_id || null,
              byproducts: [],
              inputs: idx === 0 ? inputs : [],
            });
          });
        }
      }
      const body = {
        ...meeting, next_meeting_date: meeting.next_meeting_date || null,
        attendance: Object.entries(attendance).map(([fid, p]) => ({ farmer_id: fid, is_present: p })),
        entries: entriesArr,
      };
      if (isCorrection) {
        await api.post(`/meetings/${correctMeetingId}/corrections`, body);
        toast.success("Correction submitted for review");
      } else {
        await api.post("/meetings", { fig_id: user!.fig_id, ...body });
        toast.success("Submitted successfully");
      }
      setSubmitted(true);
    } catch (e: any) { toast.error(fmtErr(e.response?.data?.detail)); }
  };

  if (submitted) {
    return (
      <div className="card p-10 text-center">
        <CheckCircle size={56} weight="duotone" color="#2D5134" className="mx-auto" />
        <h2 className="font-heading text-2xl font-bold mt-4">{isCorrection ? "Correction submitted" : "Submission recorded"}</h2>
        <p className="mt-2" style={{ color: "var(--text-muted)" }}>
          {isCorrection
            ? "Awaiting State Admin review — your original submission stays live and unchanged until the correction is accepted."
            : "Your meeting and yield data is locked for this month."}
        </p>
      </div>
    );
  }

  if (!fig || (isCorrection && !prefilledFromCorrection)) return <div>Loading…</div>;

  return (
    <div>
      <div className="mb-5">
        <h1 className="font-heading text-3xl font-extrabold">{isCorrection ? "Correct monthly meeting & yield" : "Monthly meeting & yield"}</h1>
        <p className="text-sm mt-1" style={{ color: "var(--text-muted)" }}>{fig.fig_name} · {fig.fig_code}</p>
        {isCorrection && (
          <p className="text-xs mt-1" style={{ color: "var(--warning)" }}>
            Editing an already-submitted month for {correctionSource?.meeting.meeting_month} — this won&apos;t take effect until your State Admin accepts it.
          </p>
        )}
      </div>

      <div className="flex gap-1 mb-6">
        {STEPS.map((label, i) => (
          <div key={label} className={`wizard-step ${i === step ? "active" : ""} ${i < step ? "done" : ""}`}>
            <span className="num">{i < step ? "✓" : i + 1}</span><span>{label}</span>
          </div>
        ))}
      </div>

      <div className="card p-6">
        {step === 0 && (
          <div className="grid grid-cols-2 gap-4">
            <div className="col-span-2"><label className="label-tag">Meeting title</label><input data-testid="meeting-title" className="input mt-1" value={meeting.meeting_title} onChange={(e) => setMeeting({ ...meeting, meeting_title: e.target.value })} /></div>
            <div><label className="label-tag">Date</label><input type="date" data-testid="meeting-date" className="input mt-1" value={meeting.meeting_date} onChange={(e) => setMeeting({ ...meeting, meeting_date: e.target.value })} /></div>
            <div><label className="label-tag">Time</label><input type="time" className="input mt-1" value={meeting.meeting_time} onChange={(e) => setMeeting({ ...meeting, meeting_time: e.target.value })} /></div>
            <div className="col-span-2"><label className="label-tag">Venue</label><input className="input mt-1" value={meeting.meeting_venue} onChange={(e) => setMeeting({ ...meeting, meeting_venue: e.target.value })} /></div>
            <div className="col-span-2"><label className="label-tag">Details</label><textarea className="input mt-1" rows={3} value={meeting.meeting_details} onChange={(e) => setMeeting({ ...meeting, meeting_details: e.target.value })} /></div>
            <div className="col-span-2">
              <label className="label-tag">Minutes of meeting</label>
              <div className="mt-1">
                <FileUpload label="Upload minutes of meeting" testId="meeting-minutes-upload"
                  value={meeting.minutes_path} onChange={(p) => setMeeting({ ...meeting, minutes_path: p })}
                  category="fig_minutes" month={meeting.meeting_date ? meeting.meeting_date.slice(0, 7) : undefined} />
              </div>
            </div>
            <div><label className="label-tag">Next meeting</label><input type="date" className="input mt-1" value={meeting.next_meeting_date} onChange={(e) => setMeeting({ ...meeting, next_meeting_date: e.target.value })} /></div>
          </div>
        )}

        {step === 1 && (
          <table className="seri-table">
            <thead><tr><th>Member</th><th>Mobile</th><th>Present</th></tr></thead>
            <tbody>
              {fig.members.map((m) => (
                <tr key={m.farmer_id}>
                  <td className="font-semibold">{m.farmer?.first_name} {m.farmer?.last_name}</td>
                  <td>{m.farmer?.mobile_no}</td>
                  <td><input type="checkbox" data-testid={`attendance-${m.farmer_id}`} checked={!!attendance[m.farmer_id]} onChange={(e) => setAttendance({ ...attendance, [m.farmer_id]: e.target.checked })} /></td>
                </tr>
              ))}
            </tbody>
          </table>
        )}

        {step === 2 && (
          <div className="space-y-3">
            <p className="text-sm" style={{ color: "var(--text-muted)" }}>
              Record every activity each present member is doing this month — inputs consumed and outputs (primary + byproducts) produced.
            </p>
            <div className="flex flex-col md:flex-row gap-4" style={{ minHeight: 400 }}>
              <div className="w-full md:w-56 flex-shrink-0 border rounded overflow-y-auto max-h-48 md:max-h-[600px]" style={{ borderColor: "var(--border)" }} data-testid="submission-farmer-sidebar">
                {presentMembers.map((m) => {
                  const farmer = m.farmer;
                  const activityIds = farmerActivities(farmer?.stap_ids || []).map((a) => a.activity_id);
                  const status = farmerStatus(m.farmer_id, activityIds, entries);
                  const isSelected = m.farmer_id === selectedFarmerId;
                  return (
                    <button key={m.farmer_id} type="button" onClick={() => setSelectedFarmerId(m.farmer_id)}
                      className="w-full text-left px-3 py-2 text-sm border-b last:border-b-0 flex items-center gap-2"
                      style={{ borderColor: "var(--border)", background: isSelected ? "var(--primary)" : "transparent", color: isSelected ? "white" : "inherit" }}
                      data-testid={`submission-farmer-tab-${m.farmer_id}`}
                    >
                      <span style={{
                        width: 8, height: 8, borderRadius: "50%", flexShrink: 0,
                        background: status === "done" ? "#2D5134" : status === "in-progress" ? "#D9A441" : "var(--border)",
                      }} />
                      <span className="truncate">{farmer?.first_name} {farmer?.last_name}</span>
                    </button>
                  );
                })}
              </div>

              <div className="flex-1 min-w-0" data-testid="submission-farmer-detail">
                {(() => {
                  const m = presentMembers.find((mm) => mm.farmer_id === selectedFarmerId);
                  if (!m) return <p className="text-sm p-4" style={{ color: "var(--text-muted)" }}>Select a member to begin.</p>;
                  const farmer = m.farmer;
                  const acts = farmerActivities(farmer?.stap_ids || []);
                  return (
                    <div className="card p-4">
                      <div className="font-semibold mb-3">{farmer?.first_name} {farmer?.last_name}</div>
                      {acts.length === 0 && (
                        <p className="text-sm" style={{ color: "var(--text-muted)" }}>
                          No activities are assigned to this farmer.
                        </p>
                      )}
                      {acts.map((act, idx) => {
                        const opts = optionsByActivity[act.activity_id];
                        const state = getEntry(m.farmer_id, act.activity_id);
                        return (
                          <div key={act.activity_id} className={idx > 0 ? "border-t pt-3 mt-3" : ""} style={{ borderColor: "var(--border)" }}>
                            <div className="flex items-center gap-2 mb-2">
                              <span className="font-semibold text-sm">{act.activity_name}</span>
                            </div>
                            <CropLine
                              farmerId={m.farmer_id}
                              activityId={act.activity_id}
                              activityName={act.activity_name}
                              value={state.crop_lot_id}
                              harvestDate={state.harvest_date}
                              onChange={(lotId) => setActivityField(m.farmer_id, act.activity_id, "crop_lot_id", lotId)}
                              onHarvestDateChange={(d) => setActivityField(m.farmer_id, act.activity_id, "harvest_date", d)}
                            />
                            {!opts ? (
                              <p className="text-sm" style={{ color: "var(--text-muted)" }}>Loading options…</p>
                            ) : (
                              <>
                                {opts.inputs.length > 0 && (
                                  <>
                                    <div className="label-tag mb-1">Inputs</div>
                                    <InputsTable
                                      options={opts.inputs}
                                      schemes={schemes}
                                      value={state.inputs}
                                      onChange={(productId, field, val) => updateInput(m.farmer_id, act.activity_id, productId, field, val)}
                                      getAutoFillQty={(producingStapId, productId) => {
                                        const stock = stockByFarmerProduct[`${m.farmer_id}:${productId}`] || 0;
                                        const producingActivity = producingStapId ? activityOfStap[producingStapId] : undefined;
                                        const cycleOutput = producingActivity && producingStapId
                                          ? parseFloat(getEntry(m.farmer_id, producingActivity).outputs[producingStapId]?.actual || "0") || 0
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
                                  onChange={(stapId, field, val) => updateOutput(m.farmer_id, act.activity_id, stapId, field, val)}
                                  lossReasons={lossReasons}
                                />
                              </>
                            )}
                          </div>
                        );
                      })}
                    </div>
                  );
                })()}
              </div>
            </div>
          </div>
        )}

        {step === 3 && (
          <div className="space-y-4">
            <div className="card p-4" style={{ background: "var(--bg)" }}><div className="label-tag">Meeting</div><div className="font-semibold text-lg mt-1">{meeting.meeting_title}</div><div className="text-sm">{meeting.meeting_date} · {meeting.meeting_venue}</div></div>
            <div className="card p-4" style={{ background: "var(--bg)" }}><div className="label-tag">Attendance</div><div className="font-semibold text-lg mt-1">{Object.values(attendance).filter(Boolean).length} present / {fig.members.length} total</div></div>
            <div className="card p-4" style={{ background: "var(--bg)" }}><div className="label-tag">Output entries</div><div className="font-semibold text-lg mt-1">{outputEntryCount}</div></div>
            <div className="card p-4" style={{ background: "var(--bg)" }}><div className="label-tag">Input entries</div><div className="font-semibold text-lg mt-1">{inputEntryCount}</div></div>
                        <div className="text-xs" style={{ color: "var(--text-muted)" }}>
              {isCorrection
                ? "This correction will be sent to your State Admin for review — nothing changes until it's accepted."
                : "Once submitted, this monthly report becomes immutable."}
            </div>
          </div>
        )}

        <div className="flex justify-between mt-6">
          <button className="btn-secondary inline-flex items-center gap-2" onClick={prev} disabled={step === 0}><ArrowLeft size={14} weight="bold" />Back</button>
          {step < STEPS.length - 1 ? (
            <button data-testid="wizard-next" className="btn-primary inline-flex items-center gap-2" onClick={next}>Next<ArrowRight size={14} weight="bold" /></button>
          ) : (
            <button data-testid="wizard-submit" className="btn-primary inline-flex items-center gap-2" onClick={submit}>
              {isCorrection ? "Submit correction for review" : "Submit final"}<CheckCircle size={14} weight="bold" />
            </button>
          )}
        </div>
      </div>
    </div>
  );
}
