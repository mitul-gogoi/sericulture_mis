"use client";
import { useQuery } from "@tanstack/react-query";
import { MasterCrud } from "@/components/MasterCrud";
import api from "@/lib/api";
import type { SilkType, CropSeason } from "@/lib/types";

const MONTHS = [
  "January", "February", "March", "April", "May", "June",
  "July", "August", "September", "October", "November", "December",
];
const monthOptions = MONTHS.map((m, i) => ({ value: String(i + 1), label: m }));
const monthName = (n: number | null) => (n && n >= 1 && n <= 12 ? MONTHS[n - 1] : "—");

export default function CropSeasonsPage() {
  const { data: silkTypes = [] } = useQuery<SilkType[]>({
    queryKey: ["master-silk-types-all"],
    queryFn: async () => (await api.get("/master/silk-types?all=true")).data,
  });

  // The whole point of typical_cycle_days: show the admin what it will actually produce.
  const harvestPreview = (form: Record<string, string>) => {
    const days = Number(form.typical_cycle_days);
    if (!days || days <= 0) return null;
    return `→ A crop brushed on the 1st would be forecast to harvest about ${days} days later.`;
  };

  return (
    <MasterCrud<CropSeason>
      title="Crop Seasons"
      description="The crop calendar for each silk type — Muga's Jethua, Aherua and so on. A crop is the real unit of production; a calendar month is only a reporting boundary, which is why a crop brushed in one month and harvested in the next currently reads as a failure followed by production from nothing. Muga's six crops are pre-loaded; Eri and Mulberry are intentionally empty for the Directorate to fill in. Until a silk type has at least one season here, no crop lot can be opened for it and its farmers keep submitting exactly as they do today."
      endpoint="crop-seasons"
      queryKey="master-crop-seasons"
      searchOn={["silk_type_name", "season_name"]}
      addLabel="Add Crop Season"
      hasUsageCheck
      columns={[
        { key: "silk_type_name", label: "Silk Type" },
        { key: "sequence", label: "#" },
        { key: "season_name", label: "Crop Season" },
        { key: "typical_start_month", label: "Typical Start", render: (r) => monthName(r.typical_start_month) },
        { key: "typical_end_month", label: "Typical End", render: (r) => monthName(r.typical_end_month) },
        { key: "typical_cycle_days", label: "Cycle (days)", render: (r) => (r.typical_cycle_days ? `${r.typical_cycle_days}` : "—") },
      ]}
      fields={[
        { name: "silk_type_id", label: "Silk Type", type: "select", required: true,
          options: silkTypes.map((s) => ({ value: s.id, label: s.silk_type_name })) },
        { name: "season_name", label: "Crop Season Name", type: "text", required: true, placeholder: "e.g. Jethua" },
        { name: "sequence", label: "Order within the year", type: "number", required: true, placeholder: "e.g. 2" },
        { name: "typical_start_month", label: "Typical Start Month", type: "select", options: monthOptions },
        // May be earlier than the start month — Jarua runs December into January.
        { name: "typical_end_month", label: "Typical End Month", type: "select", options: monthOptions },
        { name: "typical_cycle_days", label: "Typical Cycle (days, brushing → harvest)", type: "number",
          placeholder: "e.g. 50", helperText: harvestPreview },
      ]}
      emptyForm={{ silk_type_id: "", season_name: "", sequence: "0", typical_start_month: "", typical_end_month: "", typical_cycle_days: "" }}
      toForm={(r) => ({
        silk_type_id: r.silk_type_id,
        season_name: r.season_name,
        sequence: String(r.sequence ?? 0),
        typical_start_month: r.typical_start_month ? String(r.typical_start_month) : "",
        typical_end_month: r.typical_end_month ? String(r.typical_end_month) : "",
        typical_cycle_days: r.typical_cycle_days ? String(r.typical_cycle_days) : "",
      })}
      buildPayload={(f) => ({
        silk_type_id: f.silk_type_id,
        season_name: f.season_name,
        sequence: Number(f.sequence) || 0,
        // Empty string must become null, not 0 — the backend validates 1..12.
        typical_start_month: f.typical_start_month ? Number(f.typical_start_month) : null,
        typical_end_month: f.typical_end_month ? Number(f.typical_end_month) : null,
        typical_cycle_days: f.typical_cycle_days ? Number(f.typical_cycle_days) : null,
      })}
    />
  );
}
