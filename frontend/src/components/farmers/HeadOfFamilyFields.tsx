"use client";
import FileUpload from "@/components/FileUpload";

/** Relation of the farmer to the head of their family. Mirrors HEAD_RELATIONS in
 *  backend/app/routers/farmers.py — keep the two in step. */
export const HEAD_RELATIONS = ["Self", "Spouse", "Son", "Daughter", "Father", "Mother",
  "Brother", "Sister", "Other"] as const;

/** Head of family + annual income, shared verbatim by the Register and Edit modals so the
 *  two cannot drift.
 *
 *  Two behaviours worth knowing:
 *  - Relation "Self" hides the Aadhaar box entirely and the server reuses the farmer's own
 *    number. That is what makes a one-farmer household count as exactly one family, with
 *    no chance of a typo splitting it in two.
 *  - On Edit, `existingMasked` is shown until the officer clicks into the field, exactly
 *    like the farmer's own Aadhaar — an untouched masked value must never be written back
 *    over the stored fingerprint.
 */
export function HeadOfFamilyFields({
  headName, headRelation, headAadhaar, individualIncome, householdIncome, incomeProofPath,
  onChange, existingMasked, aadhaarDirty, onAadhaarFocus, onKeepExisting,
}: {
  headName: string;
  headRelation: string;
  headAadhaar: string;
  individualIncome: string;
  householdIncome: string;
  incomeProofPath: string | null;
  onChange: (patch: Record<string, unknown>) => void;
  /** Edit mode only: the stored "********1234" for the head. */
  existingMasked?: string | null;
  aadhaarDirty?: boolean;
  onAadhaarFocus?: () => void;
  onKeepExisting?: () => void;
}) {
  const isSelf = headRelation === "Self";
  const editing = existingMasked !== undefined;
  const shownAadhaar = editing && !aadhaarDirty ? (existingMasked ?? "") : headAadhaar;

  return (
    <>
      <div className="col-span-full">
        <p className="text-xs" style={{ color: "var(--text-muted)" }}>
          Who heads this farmer&apos;s household. Farmers who name the same head are counted as
          one family. The head&apos;s Aadhaar is never stored in readable form — only a one-way
          fingerprint and the last 4 digits are kept.
        </p>
      </div>

      <div>
        <label className="label-tag">Head of family (name) *</label>
        <input required className="input mt-1" data-testid="head-name" value={headName}
               onChange={(e) => onChange({ head_name: e.target.value })} />
      </div>

      <div>
        <label className="label-tag">Relation to head *</label>
        <select required className="input mt-1" data-testid="head-relation" value={headRelation}
                onChange={(e) => onChange({ head_relation: e.target.value })}>
          <option value="">— Select —</option>
          {HEAD_RELATIONS.map((r) => <option key={r} value={r}>{r}</option>)}
        </select>
      </div>

      {isSelf ? (
        <div>
          <label className="label-tag">Head of family (Aadhaar)</label>
          <input className="input mt-1" disabled value="Same as the farmer's own" />
        </div>
      ) : (
        <div>
          <label className="label-tag">Head of family (Aadhaar) *</label>
          <input required className="input mt-1" data-testid="head-aadhaar" maxLength={14}
                 inputMode="numeric" placeholder="12-digit Aadhaar" value={shownAadhaar}
                 onFocus={onAadhaarFocus}
                 onChange={(e) => onChange({ head_aadhaar_no: e.target.value })} />
          {editing && aadhaarDirty && (
            <button type="button" className="text-xs mt-1 underline"
                    style={{ color: "var(--text-muted)" }} onClick={onKeepExisting}>
              Keep existing Aadhaar
            </button>
          )}
        </div>
      )}

      <div>
        <label className="label-tag">Individual income (annual, ₹)</label>
        <input type="number" min={0} className="input mt-1" data-testid="individual-income"
               value={individualIncome}
               onChange={(e) => onChange({ individual_income_annual: e.target.value })} />
      </div>

      <div>
        <label className="label-tag">Household income (annual, ₹)</label>
        <input type="number" min={0} className="input mt-1" data-testid="household-income"
               value={householdIncome}
               onChange={(e) => onChange({ household_income_annual: e.target.value })} />
      </div>

      <div>
        <label className="label-tag">Household income — supporting document</label>
        <FileUpload category="income_proof" value={incomeProofPath}
                    onChange={(p) => onChange({ income_proof_path: p })} />
      </div>
    </>
  );
}
