import type { MeetingDetailOutput, MeetingDetailByproduct, MeetingDetailInput } from "./types";

/** Only what grouping needs, so this works for both a FIG meeting's entries and a solo
 *  farmer's submission entries -- they differ elsewhere (the meeting one also names the
 *  farmer) but are identical in the shape that matters here. */
export interface GroupableEntry {
  activity_id?: string;
  activity_name: string;
  output: MeetingDetailOutput;
  byproducts: MeetingDetailByproduct[];
  inputs: MeetingDetailInput[];
}

export interface ActivityGroup {
  activity_id: string;
  activity_name: string;
  outputs: MeetingDetailOutput[];
  inputs: MeetingDetailInput[];
}

/** Collapse stored entries — one per OUTPUT — into one block per ACTIVITY.
 *
 *  A submission stores one row per product, so an activity with two outputs (Eri Rearing
 *  gives cocoon and pupa) produced two entries that both carried the same activity name AND
 *  the same input list. Rendered directly that showed "Eri Rearing" twice with Eri Egg
 *  listed under each, which reads as though the egg were consumed twice.
 *
 *  Inputs are de-duplicated by product: they are saved once per activity now, but a
 *  submission recorded before that fix has a copy on each output row.
 */
export function groupByActivity(entries: GroupableEntry[]): ActivityGroup[] {
  const groups = new Map<string, ActivityGroup>();
  for (const e of entries) {
    const key = e.activity_id || e.activity_name;
    let g = groups.get(key);
    if (!g) {
      g = { activity_id: key, activity_name: e.activity_name, outputs: [], inputs: [] };
      groups.set(key, g);
    }
    g.outputs.push(e.output);
    // Byproducts are a retired concept, but historical rows may still carry them; show them
    // as ordinary outputs rather than dropping data.
    for (const b of e.byproducts) {
      g.outputs.push({
        product_name: b.product_name, planned_yield: b.planned_quantity, actual_yield: b.quantity,
        next_month_plan: b.next_month_plan, stock_balance: b.stock_balance,
        sold_quantity: b.sold_quantity, sold_rate: b.sold_rate, earning: b.earning,
        loss_reason_id: b.loss_reason_id, loss_reason_name: b.loss_reason_name,
      });
    }
    for (const i of e.inputs) {
      if (!g.inputs.some((x) => x.product_id === i.product_id)) g.inputs.push(i);
    }
  }
  return [...groups.values()];
}
