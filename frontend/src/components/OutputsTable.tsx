"use client";
import type { StapOutputOption, LossReason } from "@/lib/types";

export type OutputRowState = {
  planned?: string; actual?: string; sold_qty?: string; sold_rate?: string;
  stock?: string; next_plan?: string; loss_reason_id?: string;
};
/** Every output of one activity, keyed by its STAP id. */
export type OutputsState = Record<string, OutputRowState>;

interface OutputsTableProps {
  /** All outputs of the activity, as equals. Eri Rearing gives cocoon AND pupa. */
  outputs: StapOutputOption[];
  value: OutputsState;
  onChange: (stapId: string, field: string, val: string) => void;
  lossReasons: LossReason[];
}

function OutputRow({ name, uom, value, onChange, lossReasons }: {
  name: string; uom: string;
  value: OutputRowState; onChange: (field: string, val: string) => void; lossReasons: LossReason[];
}) {
  return (
    <tr>
      <td>{name} <span style={{ color: "var(--text-muted)" }}>({uom})</span></td>
      <td><input type="number" className="input" value={value.planned || ""}
        onChange={(e) => onChange("planned", e.target.value)} /></td>
      <td><input type="number" className="input" value={value.actual || ""}
        onChange={(e) => onChange("actual", e.target.value)} /></td>
      <td><input type="number" className="input" value={value.sold_qty || ""}
        onChange={(e) => onChange("sold_qty", e.target.value)} /></td>
      <td><input type="number" className="input" value={value.sold_rate || ""}
        onChange={(e) => onChange("sold_rate", e.target.value)} /></td>
      <td><input type="number" className="input" value={value.stock || ""}
        onChange={(e) => onChange("stock", e.target.value)} /></td>
      <td><input type="number" className="input" value={value.next_plan || ""}
        onChange={(e) => onChange("next_plan", e.target.value)} /></td>
      <td>
        <select className="input" value={value.loss_reason_id || ""}
          onChange={(e) => onChange("loss_reason_id", e.target.value)}>
          <option value="">—</option>
          {lossReasons.map((lr) => <option key={lr.id} value={lr.id}>{lr.reason_name}</option>)}
        </select>
      </td>
    </tr>
  );
}

/** One table per activity, one row per product it produces.
 *
 *  There is no Category column and no primary/byproduct distinction: an activity simply
 *  produces one or more products, all of equal weight. Every field may be left blank —
 *  nothing here is mandatory, because a farmer registered against an activity they have
 *  not started yet will legitimately have the whole table empty for months.
 */
export function OutputsTable({ outputs, value, onChange, lossReasons }: OutputsTableProps) {
  if (outputs.length === 0) return null;

  return (
    <div className="overflow-x-auto">
      <table className="seri-table">
        <thead>
          <tr>
            <th>Product</th><th>Planned Qty</th><th>Qty Produced</th>
            <th>Qty Sold</th><th>Sold Rate</th><th>Current Stock</th><th>Next Month Plan</th><th>Loss Reason</th>
          </tr>
        </thead>
        <tbody>
          {outputs.map((o) => (
            <OutputRow key={o.stap_id} name={o.product_name} uom={o.unit_of_measure}
              value={value[o.stap_id] || {}}
              onChange={(field, val) => onChange(o.stap_id, field, val)}
              lossReasons={lossReasons} />
          ))}
        </tbody>
      </table>
    </div>
  );
}
