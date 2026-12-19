import { Globe, SignIn } from "@phosphor-icons/react";
import type { ConnectionMethod } from "../hooks/useHoYoLabConnection";
import { HoYoLabLink } from "./ManualSessionPaste";

type Props = {
  pending: ConnectionMethod | null;
  disabled: boolean;
  onConnect: (method: ConnectionMethod) => void;
  onCancel: () => void;
};

export function HoYoLabConnection({ pending, disabled, onConnect, onCancel }: Props) {
  return (
    <div className="space-y-3 text-sm text-ui-secondary">
      <p aria-live="polite">
        {pending === "signin"
          ? "Sign in to HoYoLAB in the new window, then select Connect. The window closes after 5 minutes."
          : "Sign in on the official HoYoLAB site in a private window, then select Connect to share your session with Companion."}
      </p>
      {pending === "signin" ? (
        <button type="button" onClick={onCancel}
          className="w-full rounded-lg border border-ui-strong py-2 font-semibold hover:bg-ui-hover">
          Cancel sign-in
        </button>
      ) : (
        <button type="button" disabled={disabled} onClick={() => onConnect("signin")}
          className="flex w-full items-center justify-center gap-2 rounded-lg bg-ui-gold py-2 font-bold text-ui-gold-ink hover:bg-ui-gold-hover disabled:opacity-50">
          <SignIn className="h-5 w-5" />
          Connect HoYoLAB
        </button>
      )}
      <div className="flex items-center justify-between gap-3">
        <span>Already signed in to <HoYoLabLink /> in Firefox?</span>
        <button type="button" disabled={disabled} onClick={() => onConnect("firefox")}
          className="inline-flex shrink-0 items-center gap-1.5 rounded-lg border border-ui-strong bg-ui-inset px-3 py-1.5 font-semibold text-ui-primary hover:bg-ui-hover disabled:opacity-50">
          <Globe className="h-4 w-4" />
          {pending === "firefox" ? "Importing..." : "Firefox 1-Click Import"}
        </button>
      </div>
    </div>
  );
}
