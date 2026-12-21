import { useEffect, useId, useState } from "react";
import type { CompanyRole, RoleUpdate } from "../../api/companyRoles";
import { Button } from "../ui";
import { REFERRAL_STAGES } from "./referralModel";

interface ReferralTrackerProps {
  role: CompanyRole;
  onUpdate: (role: CompanyRole, update: RoleUpdate) => Promise<void>;
  /** Show the note field; the shortlist rows keep it inside their details. */
  withNote?: boolean;
}

/**
 * Pick a role for a referral, then move it through the stages. The note
 * saves when the field loses focus, so nothing needs a separate Save.
 */
export function ReferralTracker({ role, onUpdate, withNote = false }: ReferralTrackerProps) {
  const ids = useId();
  const [note, setNote] = useState(role.referral_note ?? "");

  useEffect(() => {
    setNote(role.referral_note ?? "");
  }, [role.referral_note]);

  if (!role.referral_stage) {
    return (
      <Button variant="secondary" size="sm" onClick={() => void onUpdate(role, { referral_stage: "picked" })}>
        Pick
      </Button>
    );
  }

  return (
    <div className="referral-tracker">
      <label className="referral-stage" htmlFor={`${ids}-stage`}>
        <span className="visually-hidden">Referral stage for {role.title}</span>
        <select
          id={`${ids}-stage`}
          value={role.referral_stage}
          onChange={(e) => void onUpdate(role, { referral_stage: e.target.value as RoleUpdate["referral_stage"] })}
        >
          {REFERRAL_STAGES.map((stage) => (
            <option key={stage.value} value={stage.value}>
              {stage.label}
            </option>
          ))}
        </select>
      </label>
      <Button variant="ghost" size="sm" onClick={() => void onUpdate(role, { referral_stage: null })}>
        Unpick
      </Button>
      {withNote ? (
        <label className="field referral-note" htmlFor={`${ids}-note`}>
          <span>Note</span>
          <textarea
            id={`${ids}-note`}
            rows={2}
            maxLength={2000}
            placeholder="Who you asked, what they said"
            value={note}
            onChange={(e) => setNote(e.target.value)}
            onBlur={() => {
              if (note.trim() !== (role.referral_note ?? "")) void onUpdate(role, { referral_note: note });
            }}
          />
        </label>
      ) : null}
    </div>
  );
}
