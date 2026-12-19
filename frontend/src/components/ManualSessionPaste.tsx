import { useId, type ReactNode } from "react";
import { CaretDown, CheckCircle } from "@phosphor-icons/react";
import type { useManualSession } from "../hooks/useManualSession";

export function HoYoLabLink() {
  return (
    <a
      href="https://www.hoyolab.com"
      target="_blank"
      rel="noopener noreferrer"
      className="font-semibold text-ui-gold-text underline underline-offset-2"
    >
      HoYoLAB
    </a>
  );
}

type ManualSessionPasteProps = ReturnType<typeof useManualSession>["field"] & {
  disabled: boolean;
  nextAction: string;
  children?: ReactNode;
};

export function ManualSessionPaste({
  expanded, incomplete, ready, onToggle, onPaste, disabled, nextAction, children,
}: ManualSessionPasteProps) {
  const id = useId();
  return (
    <div className="pt-2 border-t border-ui-subtle space-y-2">
      <div className="flex items-center justify-between gap-2">
        <button
          type="button"
          disabled={disabled}
          aria-expanded={expanded}
          aria-controls={id}
          onClick={onToggle}
          className="inline-flex items-center gap-1 text-sm font-medium text-ui-secondary hover:text-ui-primary disabled:opacity-50"
        >
          <CaretDown className={`w-4 h-4 ${expanded ? "rotate-180" : ""}`} />
          Paste sign-in info manually
        </button>
        {children}
      </div>
      <div id={id} hidden={!expanded} className="space-y-2 text-sm leading-relaxed text-ui-secondary">
        {expanded && (
          <>
            <p className="font-medium text-ui-primary">
              Anyone with this text could use your account. Paste it only
              here and never share it. Companion won’t ask for your password.
            </p>
            <ol className="list-decimal pl-5 space-y-1.5 marker:text-ui-gold-text marker:font-semibold">
              <li>Open <HoYoLabLink /> in Brave, Chrome or Edge and sign in to your Genshin account.</li>
              <li>
                On that page, press <strong>Ctrl + Shift + I</strong> to open the
                browser tools. Click <strong>Network</strong> (look under <strong>»</strong> if hidden).
              </li>
              <li>
                Press <strong>Ctrl + R</strong> to reload. Click <strong>Doc</strong>,
                then the first HoYoLAB page in the list.
              </li>
              <li>
                Click <strong>Headers</strong> and scroll to <strong>Request Headers</strong>.
                Right-click the text beside <strong>Cookie</strong> and choose <strong>Copy value</strong>.
              </li>
              <li>
                Return here, click the box and press <strong>Ctrl + V</strong>.
                If you use clipboard history, remove this item with <strong>Windows + V</strong>.
              </li>
            </ol>
            <div aria-live="polite">
              {ready ? (
                <div className="ui-badge-ok flex items-center gap-2 rounded-lg border px-2.5 py-2">
                  <CheckCircle className="h-4 w-4 shrink-0" weight="fill" />
                  <span>Sign-in info ready. {nextAction}</span>
                  <button
                    type="button"
                    disabled={disabled}
                    className="ml-auto font-semibold underline"
                    onClick={() => onPaste("")}
                  >
                    Clear
                  </button>
                </div>
              ) : (
                <>
                  <input
                    type="password"
                    autoComplete="off"
                    spellCheck={false}
                    disabled={disabled}
                    aria-label="HoYoLAB sign-in info"
                    aria-invalid={incomplete}
                    aria-describedby={incomplete ? `${id}-help` : undefined}
                    value=""
                    onPaste={(event) => {
                      event.preventDefault();
                      onPaste(event.clipboardData.getData("text/plain"));
                    }}
                    onChange={(event) => {
                      onPaste(event.currentTarget.value);
                      event.currentTarget.value = "";
                    }}
                    placeholder="Paste your HoYoLAB sign-in info here"
                    className="w-full rounded-lg bg-ui-inset border border-ui-subtle focus:border-ui-gold px-2.5 py-2 text-sm text-ui-primary placeholder:text-ui-muted outline-none"
                  />
                  {incomplete && (
                    <p id={`${id}-help`} className="ui-badge-err mt-2 rounded-lg border px-2.5 py-2">
                      That looks incomplete. Check you’re signed in, reload HoYoLAB
                      and copy the whole Cookie value again. Close this guide to continue without pasting.
                    </p>
                  )}
                </>
              )}
            </div>
          </>
        )}
      </div>
    </div>
  );
}
