"use client";
import { useMemo, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { TrendUp, Info } from "@phosphor-icons/react";
import api from "@/lib/api";
import type { SilkType, SupplyForecast, SupplyForecastRow } from "@/lib/types";

const addMonths = (n: number) => {
  const d = new Date();
  d.setMonth(d.getMonth() + n);
  return d.toISOString().slice(0, 7);
};

const TIER_STYLE: Record<string, string> = {
  in_rearing: "badge-success",
  planned: "badge-warning",
  last_year: "badge-muted",
};

const fmt = (n: number) => (Number.isFinite(n) ? n.toLocaleString(undefined, { maximumFractionDigits: 1 }) : "—");

/**
 * The forward view. Everything else this system produces looks backwards; an FPC has to be
 * able to tell a buyer what is coming while there is still time to sell it.
 */
export default function SupplyPipelinePage() {
  const [fromMonth, setFromMonth] = useState(addMonths(0));
  const [toMonth, setToMonth] = useState(addMonths(3));
  const [silkTypeId, setSilkTypeId] = useState("");

  const { data: silkTypes = [] } = useQuery<SilkType[]>({
    queryKey: ["master-silk-types-all"],
    queryFn: async () => (await api.get("/master/silk-types?all=true")).data,
  });

  const { data, isLoading } = useQuery<SupplyForecast>({
    queryKey: ["supply-forecast", fromMonth, toMonth, silkTypeId],
    queryFn: async () => (await api.get("/reports/supply-forecast", {
      params: { from_month: fromMonth, to_month: toMonth, ...(silkTypeId ? { silk_type_id: silkTypeId } : {}) },
    })).data,
  });

  /** Product per month, with the tiers side by side rather than added together. */
  const grouped = useMemo(() => {
    const m = new Map<string, { month: string; product: string; unit: string | null; silk: string | null; tiers: Record<string, SupplyForecastRow> }>();
    for (const r of data?.rows || []) {
      const k = `${r.month}::${r.product_id}`;
      if (!m.has(k)) m.set(k, { month: r.month, product: r.product_name, unit: r.unit_of_measure, silk: r.silk_type_name, tiers: {} });
      m.get(k)!.tiers[r.tier] = r;
    }
    return [...m.values()].sort((a, b) => a.month.localeCompare(b.month) || a.product.localeCompare(b.product));
  }, [data]);

  return (
    <div>
      <div className="mb-4">
        <h1 className="font-heading text-xl font-bold inline-flex items-center gap-2">
          <TrendUp size={20} weight="bold" /> Supply pipeline
        </h1>
        <p className="text-sm mt-1" style={{ color: "var(--text-muted)" }}>
          What is expected to come out of the ground, and roughly when — so buyers can be found
          before the harvest rather than after it.
        </p>
      </div>

      <div className="card p-4 mb-4 flex flex-wrap items-end gap-3">
        <div>
          <label className="label-tag">From</label>
          <input type="month" className="input mt-1" value={fromMonth} onChange={(e) => setFromMonth(e.target.value)} />
        </div>
        <div>
          <label className="label-tag">To</label>
          <input type="month" className="input mt-1" value={toMonth} onChange={(e) => setToMonth(e.target.value)} />
        </div>
        <div>
          <label className="label-tag">Silk type</label>
          <select className="input mt-1" value={silkTypeId} onChange={(e) => setSilkTypeId(e.target.value)}>
            <option value="">All</option>
            {silkTypes.map((s) => <option key={s.id} value={s.id}>{s.silk_type_name}</option>)}
          </select>
        </div>
      </div>

      <div className="card p-4 mb-4 text-sm" style={{ background: "rgba(45,81,52,0.04)" }}>
        <div className="flex items-start gap-2">
          <Info size={16} weight="bold" style={{ color: "var(--primary)", flexShrink: 0, marginTop: 2 }} />
          <div>
            <strong>Read the range, not a single number.</strong> Figures are ranges taken from
            the conversion standards, and are split by how much is actually known:
            {" "}
            {(data?.tiers || []).map((t, i) => (
              <span key={t.key}>
                {i > 0 && " · "}
                <span className={`badge ${TIER_STYLE[t.key]}`}>{t.label}</span>{" "}
                <span style={{ color: "var(--text-muted)" }}>{t.confidence} confidence</span>
              </span>
            ))}
            . A crop already in the ground is nearly banked; a figure someone typed as next
            month&apos;s plan is not. Quantities are per product — cocoon, raw silk and fabric
            differ by roughly an order of magnitude.
          </div>
        </div>
      </div>

      <div className="card overflow-hidden mb-6">
        <div className="overflow-x-auto">
          <table className="seri-table">
            <thead>
              <tr>
                <th>Harvest month</th><th>Silk</th><th>Product</th>
                <th>In rearing</th><th>Planned</th><th>Same season last year</th><th>Crops</th>
              </tr>
            </thead>
            <tbody>
              {isLoading && <tr><td colSpan={7}>Loading…</td></tr>}
              {!isLoading && grouped.length === 0 && (
                <tr><td colSpan={7} style={{ color: "var(--text-muted)" }}>
                  Nothing expected in this window. Crops are recorded on the Crops page when they
                  start — until one is opened there is nothing to forecast from.
                </td></tr>
              )}
              {grouped.map((g) => (
                <tr key={`${g.month}-${g.product}`}>
                  <td className="font-semibold">{g.month}</td>
                  <td>{g.silk || "—"}</td>
                  <td>{g.product} {g.unit && <span style={{ color: "var(--text-muted)" }}>({g.unit})</span>}</td>
                  {(["in_rearing", "planned", "last_year"] as const).map((t) => {
                    const r = g.tiers[t];
                    return (
                      <td key={t}>
                        {r ? (r.min === r.max ? fmt(r.min) : `${fmt(r.min)} – ${fmt(r.max)}`) : "—"}
                      </td>
                    );
                  })}
                  <td>{g.tiers.in_rearing?.lots || "—"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>

      {(data?.by_fig?.length || 0) > 0 && (
        <div className="card overflow-hidden">
          <div className="p-4 border-b" style={{ borderColor: "var(--border)" }}>
            <h2 className="font-heading text-lg font-bold">Where it will be</h2>
            <p className="text-sm mt-0.5" style={{ color: "var(--text-muted)" }}>
              Crops in the ground, by FIG — so an FPC knows where to send trucks.
            </p>
          </div>
          <div className="overflow-x-auto">
            <table className="seri-table">
              <thead><tr><th>FIG</th><th>Product</th><th>Expected</th></tr></thead>
              <tbody>
                {(data?.by_fig || []).map((r) => (
                  <tr key={`${r.fig_id}-${r.product_id}`}>
                    <td className="font-semibold">{r.fig_name}</td>
                    <td>{r.product_name}</td>
                    <td>{fmt(r.min)} – {fmt(r.max)} {r.unit_of_measure}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}
    </div>
  );
}
