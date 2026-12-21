import { useEffect, useId, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { makeJobFromRole } from "../../api/companyRoles";
import type { CompanyRole, RoleUpdate } from "../../api/companyRoles";
import { extractApiDetail } from "../../lib/api-errors";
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

/**
 * A referral still needs a tailored resume to send, so a picked role goes
 * through the same steps as any job: this opens its job, making it first
 * from the role (description and fit score included) when you have none.
 */
export function RoleJobAction({ role, onError }: { role: CompanyRole; onError: (message: string) => void }) {
  const navigate = useNavigate();
  const [busy, setBusy] = useState(false);
  if (role.history?.job_id) {
    return (
      <Link className="ui-button ui-button-secondary ui-button-sm" to={`/jobs/${role.history.job_id}`}>
        Open job
      </Link>
    );
  }
  return (
    <Button
      size="sm"
      aria-disabled={busy || !role.has_description ? "true" : undefined}
      title={role.has_description ? undefined : "Scan the company again to read its description first"}
      onClick={async () => {
        if (busy || !role.has_description) return;
        setBusy(true);
        try {
          const { job_id } = await makeJobFromRole(role.id);
          navigate(`/jobs/${job_id}`);
        } catch (err: unknown) {
          onError(extractApiDetail(err));
          setBusy(false);
        }
      }}
    >
      {busy ? "Opening…" : "Prepare application"}
    </Button>
  );
}
