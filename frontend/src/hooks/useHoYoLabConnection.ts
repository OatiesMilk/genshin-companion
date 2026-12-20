import { useCallback, useEffect, useRef, useState } from "react";
import { api, ApiError, SignInCancellationError } from "../lib/api";
import { enqueueSettingsMutation, publishCommittedSettings } from "../lib/welcomeState";

export type ConnectionMethod = "signin" | "firefox";

export function connectionError(method: ConnectionMethod, error: unknown): string {
  if (error instanceof SignInCancellationError) {
    return "Couldn’t confirm cancellation. Close the sign-in window before retrying.";
  }
  if (error instanceof ApiError && error.status === 409) {
    return "Another connection is active or changed. Check your session before retrying.";
  }
  if (method === "firefox") {
    return "Couldn’t import from Firefox. Check that you’re signed in to HoYoLAB in Firefox or choose “Paste sign-in info manually” below.";
  }
  if (error instanceof DOMException && error.name === "AbortError") return "Sign-in cancelled.";
  if (error instanceof ApiError) {
    switch (error.status) {
      case 400: return "Sign-in cancelled.";
      case 408: return "Sign-in timed out. Select Connect HoYoLAB to try again.";
      case 503: return "The sign-in window is unavailable. Check the Microsoft Edge WebView2 Runtime on Windows or use Firefox or manual paste.";
    }
  }
  return "Couldn’t connect to HoYoLAB. Try again or use Firefox or manual paste.";
}

export function useHoYoLabConnection(open: boolean) {
  const [pending, setPending] = useState<ConnectionMethod | null>(null);
  const controller = useRef<AbortController | null>(null);
  const cancel = useCallback(() => controller.current?.abort(), []);
  useEffect(() => {
    if (!open) return;
    window.addEventListener("pagehide", cancel);
    return () => {
      window.removeEventListener("pagehide", cancel);
      cancel();
    };
  }, [open, cancel]);

  async function connect(method: ConnectionMethod, remember: boolean) {
    const attempt = new AbortController();
    controller.current = attempt;
    setPending(method);
    try {
      return await enqueueSettingsMutation(async () => {
        attempt.signal.throwIfAborted();
        const next = method === "signin"
          ? await api.signInHoYoLab(remember, attempt.signal)
          : await api.importBrowserCookies({ browser: "firefox", persist_cookies: remember });
        publishCommittedSettings(next);
        if (!next.has_hoyolab_cookies) throw new Error("Session changed");
        return next;
      });
    } finally {
      if (controller.current === attempt) {
        controller.current = null;
        setPending(null);
      }
    }
  }

  return { pending, connect, cancel };
}
