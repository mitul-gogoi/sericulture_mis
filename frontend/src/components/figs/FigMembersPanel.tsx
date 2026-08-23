"use client";
import type { FigMember, Farmer } from "@/lib/types";

export function FigMembersPanel({
  members, canManage, detailUnassignedFarmers, memberFarmer, setMemberFarmer, onAddMember,
  onRemoveMember, minMembers,
}: {
  members: FigMember[]; canManage: boolean; detailUnassignedFarmers: Farmer[];
  memberFarmer: string; setMemberFarmer: (v: string) => void; onAddMember: () => void;
  onRemoveMember: (m: FigMember) => void;
  /** Configured minimum FIG strength, from Master Data. */
  minMembers: number;
}) {
  // Mirrors the server's two refusals so the officer sees WHY before clicking, rather than
  // finding out from a 400. The server still enforces both — this is only the affordance.
  const atMinimum = members.length <= minMembers;
  const blockedReason = (m: FigMember) =>
    m.role === "President"
      ? "Assign the presidency to another member before removing this one"
      : atMinimum
        ? `This FIG is at the minimum of ${minMembers} members — add a replacement first`
        : null;

  return (
    <>
      <h4 className="font-heading font-bold mb-3">Members</h4>
      {canManage && atMinimum && (
        <p className="text-xs mb-2" style={{ color: "var(--text-muted)" }}>
          At the minimum of {minMembers} members — add a replacement before removing anyone.
        </p>
      )}
      <table className="seri-table mb-4">
        <thead><tr><th>Name</th><th>Mobile</th><th>Role</th>{canManage && <th />}</tr></thead>
        <tbody>
          {members?.map((m) => {
            const blocked = blockedReason(m);
            return (
              <tr key={m.id}>
                <td className="font-semibold">{m.farmer ? `${m.farmer.first_name} ${m.farmer.last_name}` : "—"}</td>
                <td>{m.farmer?.mobile_no}</td>
                <td><span className={`badge ${m.role === "President" ? "badge-success" : "badge-muted"}`}>{m.role}</span></td>
                {canManage && (
                  <td className="text-right">
                    <button type="button" data-testid={`remove-member-${m.id}`}
                            className="btn-secondary text-xs px-2 py-1"
                            disabled={!!blocked} title={blocked ?? "Remove from this FIG"}
                            onClick={() => onRemoveMember(m)}>
                      Remove
                    </button>
                  </td>
                )}
              </tr>
            );
          })}
        </tbody>
      </table>
      {canManage && (
        <div className="border-t pt-4 mt-4" style={{ borderColor: "var(--border)" }}>
          <h4 className="font-heading font-bold mb-3">Add member</h4>
          <div className="flex gap-2">
            <select className="input flex-1" value={memberFarmer} onChange={(e) => setMemberFarmer(e.target.value)}>
              <option value="">Select farmer</option>
              {detailUnassignedFarmers.map((f) => <option key={f.id} value={f.id}>{f.first_name} {f.last_name} · {f.mobile_no}</option>)}
            </select>
            <button onClick={onAddMember} disabled={!memberFarmer} className="btn-primary">Add</button>
          </div>
        </div>
      )}
    </>
  );
}
