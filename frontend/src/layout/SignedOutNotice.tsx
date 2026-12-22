import { useEffect, useState } from "react";
import { SIGNED_OUT_EVENT } from "../api/client";

/** Shown once the server says the sign-in has ended. Loading the page again
 * leads to the sign-in; until then what is on screen stays, so text that was
 * not saved yet can be copied. */
export function SignedOutNotice() {
  const [signedOut, setSignedOut] = useState(false);

  useEffect(() => {
    const show = () => setSignedOut(true);
    window.addEventListener(SIGNED_OUT_EVENT, show);
    return () => window.removeEventListener(SIGNED_OUT_EVENT, show);
  }, []);

  if (!signedOut) return null;
  return (
    <div role="alert" className="signed-out-notice">
      <span>Your sign-in has ended. Copy any text you have not saved, then sign in again.</span>
      <button type="button" onClick={() => window.location.reload()}>
        Sign in again
      </button>
    </div>
  );
}
