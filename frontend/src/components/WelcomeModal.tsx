import { useCallback, useEffect, useRef, useState } from "react";
import {
  ArrowLeft,
  ArrowRight,
  CaretDown,
  CheckCircle,
  Globe,
  Lock,
  Monitor,
  Sparkle,
  Warning,
  X,
} from "@phosphor-icons/react";
import { api } from "../lib/api";
import {
  enqueueSettingsMutation,
  getCommittedSettingsRevision,
  getLatestCommittedSettings,
  markWelcomeDismissed,
  normalizeServerRegionForWelcome,
  publishCommittedSettings,
  reconcileWelcomeStep2WithCommitted,
  subscribeCommittedSettings,
  WELCOME_SERVER_REGIONS,
  type WelcomeStep2Field,
  type WelcomeStep2Snapshot,
} from "../lib/welcomeState";
import type { AppSettingsResponse, BrowserChoice } from "../types/api";

export interface WelcomeModalProps {
  open: boolean;
  settings: AppSettingsResponse | null;
  onClose: () => void;
  onSettingsSaved?: () => void;
}

const FUNCTION_KEYS = [
  "F1",
  "F2",
  "F3",
  "F4",
  "F5",
  "F6",
  "F7",
  "F8",
  "F9",
  "F10",
  "F11",
  "F12",
];

const BROWSER_CHOICES: { value: BrowserChoice; label: string }[] = [
  { value: "firefox", label: "Firefox (Recommended · All Profiles)" },
  { value: "auto", label: "Auto-detect Browser (Firefox / Edge / Chrome / Brave)" },
  { value: "edge", label: "Microsoft Edge" },
  { value: "chrome", label: "Google Chrome" },
  { value: "brave", label: "Brave" },
];

export function WelcomeModal({
  open,
  settings,
  onClose,
}: WelcomeModalProps) {
  const [step, setStep] = useState<1 | 2>(1);
  const [browserChoice, setBrowserChoice] = useState<BrowserChoice>("firefox");
  const [rememberCookies, setRememberCookies] = useState(false);
  const [showManualPaste, setShowManualPaste] = useState(false);
  const [cookieHeader, setCookieHeader] = useState("");
  const [importingBrowser, setImportingBrowser] = useState(false);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [connectedNotice, setConnectedNotice] = useState<string | null>(null);

  const [monitorIndex, setMonitorIndex] = useState(1);
  const [artifactHotkey, setArtifactHotkey] = useState("F9");
  const [serverRegion, setServerRegion] = useState("");
  const wasOpenRef = useRef(false);
  const mountedRef = useRef(true);
  const rememberDirtyRef = useRef(false);
  const rememberEditSeqRef = useRef(0);
  const baseRevisionRef = useRef(getCommittedSettingsRevision());
  const dirtyStep2FieldsRef = useRef<Set<WelcomeStep2Field>>(new Set());
  const step2SnapshotRef = useRef<WelcomeStep2Snapshot>({
    monitorIndex,
    artifactHotkey,
    serverRegion,
  });
  step2SnapshotRef.current = {
    monitorIndex,
    artifactHotkey,
    serverRegion,
  };
  const welcomeMutationBusy = importingBrowser || saving;

  const applyCommittedStep2Fields = useCallback(
    (committed: AppSettingsResponse) => {
      const nextStep2 = reconcileWelcomeStep2WithCommitted(
        step2SnapshotRef.current,
        committed,
        dirtyStep2FieldsRef.current
      );
      step2SnapshotRef.current = nextStep2;
      baseRevisionRef.current = getCommittedSettingsRevision();
      setMonitorIndex(nextStep2.monitorIndex);
      setArtifactHotkey(nextStep2.artifactHotkey);
      setServerRegion(nextStep2.serverRegion);
    },
    []
  );

  useEffect(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
    };
  }, []);

  useEffect(() => {
    if (!open) {
      wasOpenRef.current = false;
      return;
    }
    if (wasOpenRef.current) {
      return;
    }
    wasOpenRef.current = true;
    rememberDirtyRef.current = false;
    rememberEditSeqRef.current = 0;
    baseRevisionRef.current = getCommittedSettingsRevision();
    dirtyStep2FieldsRef.current.clear();
    setStep(1);
    setBrowserChoice("firefox");
    setRememberCookies(false);
    setShowManualPaste(false);
    setCookieHeader("");
    setError(null);
    setConnectedNotice(null);
    const initMonitorIndex = settings?.monitor_index ?? 1;
    const initArtifactHotkey = settings?.artifact_hotkey || "F9";
    const initServerRegion = normalizeServerRegionForWelcome(
      settings?.server_region ?? ""
    );
    step2SnapshotRef.current = {
      monitorIndex: initMonitorIndex,
      artifactHotkey: initArtifactHotkey,
      serverRegion: initServerRegion,
    };
    setMonitorIndex(initMonitorIndex);
    setArtifactHotkey(initArtifactHotkey);
    setServerRegion(initServerRegion);
  }, [open, settings]);

  useEffect(() => {
    if (!open) return;
    return subscribeCommittedSettings((committed) => {
      applyCommittedStep2Fields(committed);
    });
  }, [open, applyCommittedStep2Fields]);

  const handleDismiss = useCallback(() => {
    markWelcomeDismissed();
    onClose();
  }, [onClose]);

  useEffect(() => {
    if (!open) return;
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        handleDismiss();
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [open, handleDismiss]);

  if (!open) return null;

  const handleImportFromBrowser = async () => {
    if (welcomeMutationBusy) return;
    const submittedRememberSeq = rememberEditSeqRef.current;
    setImportingBrowser(true);
    setError(null);
    try {
      const updated = await enqueueSettingsMutation(async () => {
        const next = await api.importBrowserCookies({
          browser: browserChoice,
          persist_cookies: rememberCookies,
        });
        publishCommittedSettings(next);
        return next;
      });
      if (!mountedRef.current) return;
      if (rememberEditSeqRef.current === submittedRememberSeq) {
        rememberDirtyRef.current = false;
        setRememberCookies(updated.cookie_storage === "env");
      }
      setCookieHeader("");
      setShowManualPaste(false);
      applyCommittedStep2Fields(updated);
      setConnectedNotice(
        updated.cookie_storage === "env"
          ? "HoYoLAB connected and saved locally."
          : "HoYoLAB connected (RAM only — clears when you quit)."
      );
      setStep(2);
    } catch (err) {
      if (!mountedRef.current) return;
      setError(
        err instanceof Error
          ? err.message
          : "Could not import HoYoLAB cookies from browser."
      );
    } finally {
      if (mountedRef.current) {
        setImportingBrowser(false);
      }
    }
  };

  const handleStartUsingCompanion = async () => {
    if (welcomeMutationBusy) return;
    const submittedBaseRevision = baseRevisionRef.current;
    const submittedStep2: WelcomeStep2Snapshot = { ...step2SnapshotRef.current };
    const submittedDirtyStep2 = new Set(dirtyStep2FieldsRef.current);
    const submittedRememberCookies = rememberCookies;
    const submittedRememberDirty = rememberDirtyRef.current;
    const submittedCookieHeader = showManualPaste ? cookieHeader.trim() : "";

    setSaving(true);
    setError(null);
    try {
      await enqueueSettingsMutation(async () => {
        const latestCommitted =
          getCommittedSettingsRevision() > submittedBaseRevision
            ? getLatestCommittedSettings()
            : null;
        const effectiveStep2 = latestCommitted
          ? reconcileWelcomeStep2WithCommitted(
              submittedStep2,
              latestCommitted,
              submittedDirtyStep2
            )
          : submittedStep2;

        const next = await api.updateSettings({
          monitor_index: effectiveStep2.monitorIndex,
          artifact_hotkey: effectiveStep2.artifactHotkey,
          server_region: effectiveStep2.serverRegion,
          ...(submittedRememberDirty || submittedCookieHeader
            ? { persist_cookies: submittedRememberCookies }
            : {}),
          ...(submittedCookieHeader
            ? { cookie_header: submittedCookieHeader }
            : {}),
        });
        publishCommittedSettings(next);
        return next;
      });
      if (!mountedRef.current) return;
      markWelcomeDismissed();
      onClose();
    } catch (err) {
      if (!mountedRef.current) return;
      setError(
        err instanceof Error ? err.message : "Failed to save setup preferences."
      );
    } finally {
      if (mountedRef.current) {
        setSaving(false);
      }
    }
  };

  return (
    <div
      role="dialog"
      aria-modal="true"
      aria-label="Welcome to Genshin Companion"
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/65 p-4 backdrop-blur-sm"
      onClick={(e) => {
        if (e.target === e.currentTarget) handleDismiss();
      }}
    >
      <div className="w-full max-w-md max-h-[90vh] flex flex-col rounded-2xl bg-ui-surface border border-ui-strong shadow-popover overflow-hidden">
        {/* Header */}
        <div className="flex items-center justify-between gap-2 px-4 py-3 border-b border-ui-subtle">
          <div className="flex items-center gap-2 min-w-0">
            <Sparkle className="w-4 h-4 text-ui-gold-text shrink-0" weight="duotone" />
            <div className="min-w-0">
              <h2 className="text-sm font-bold text-ui-primary truncate">
                Welcome to Genshin Companion
              </h2>
              <p className="text-[10px] font-medium text-ui-muted">
                Step {step} of 2 ·{" "}
                {step === 1
                  ? "Connect HoYoLAB (Optional)"
                  : "Quick Display & Hotkey Check"}
              </p>
            </div>
          </div>
          <button
            type="button"
            onClick={handleDismiss}
            aria-label="Close welcome wizard"
            className="rounded-lg p-1 text-ui-secondary hover:text-ui-primary hover:bg-ui-hover transition-colors duration-150"
          >
            <X className="w-4 h-4" />
          </button>
        </div>

        {/* Step Indicator */}
        <div className="grid grid-cols-2 gap-1.5 px-4 pt-3">
          <div
            className={`h-1 rounded-full transition-colors ${
              step === 1 ? "bg-ui-gold" : "bg-ui-gold/60"
            }`}
          />
          <div
            className={`h-1 rounded-full transition-colors ${
              step === 2 ? "bg-ui-gold" : "bg-ui-inset"
            }`}
          />
        </div>

        {/* Body */}
        <div className="flex-1 overflow-y-auto teyvat-scroll p-4 space-y-3.5">
          {error && (
            <div
              role="alert"
              className="ui-badge-err flex items-start gap-2 rounded-xl border px-3 py-2 text-xs"
            >
              <Warning className="w-4 h-4 shrink-0 mt-0.5" weight="fill" />
              <span>{error}</span>
            </div>
          )}

          {connectedNotice && (
            <div className="ui-badge-ok flex items-center gap-2 rounded-xl border px-3 py-2 text-xs">
              <CheckCircle className="w-4 h-4 shrink-0" weight="fill" />
              <span>{connectedNotice}</span>
            </div>
          )}

          {step === 1 ? (
            <>
              <div className="rounded-xl bg-ui-card border border-ui-subtle p-3.5 space-y-3">
                <div className="flex items-center justify-between gap-2">
                  <div className="flex items-center gap-1.5 text-[10px] font-semibold uppercase tracking-wider text-ui-muted">
                    <Lock className="w-3.5 h-3.5" weight="duotone" />
                    <span>Connect HoYoLAB (Optional)</span>
                  </div>
                  <span className="rounded-full bg-ui-gold-soft border border-ui-gold-border px-2 py-0.5 text-[10px] font-semibold text-ui-gold-text">
                    Firefox Supported
                  </span>
                </div>

                <p className="text-xs leading-relaxed text-ui-secondary">
                  Unlock live Resin, Commissions, Serenitea Pot, and Expeditions.
                  Log into{" "}
                  <span className="font-semibold text-ui-primary">
                    hoyolab.com
                  </span>{" "}
                  in{" "}
                  <span className="font-semibold text-ui-primary">Firefox</span>{" "}
                  (including container tabs), Edge, Chrome, or Brave, then click
                  Import.
                </p>

                <div className="flex items-center gap-2">
                  <select
                    aria-label="Browser to import HoYoLAB cookies from"
                    value={browserChoice}
                    onChange={(e) =>
                      setBrowserChoice(e.target.value as BrowserChoice)
                    }
                    className="flex-1 min-w-0 rounded-lg bg-ui-inset border border-ui-subtle focus:border-ui-gold px-2.5 py-1.5 text-xs text-ui-primary outline-none"
                  >
                    {BROWSER_CHOICES.map((b) => (
                      <option key={b.value} value={b.value}>
                        {b.label}
                      </option>
                    ))}
                  </select>

                  <button
                    type="button"
                    disabled={welcomeMutationBusy}
                    onClick={() => void handleImportFromBrowser()}
                    className="shrink-0 inline-flex items-center gap-1.5 rounded-lg bg-ui-gold hover:bg-ui-gold-hover disabled:opacity-50 px-3 py-1.5 text-xs font-semibold text-ui-gold-ink transition-colors duration-150"
                  >
                    <Globe className="w-3.5 h-3.5" />
                    <span>
                      {importingBrowser ? "Importing..." : "1-Click Import"}
                    </span>
                  </button>
                </div>

                <label className="flex items-center justify-between gap-2 cursor-pointer pt-0.5">
                  <div>
                    <div className="text-xs font-medium text-ui-primary">
                      Remember on this PC
                    </div>
                    <div className="text-[10px] text-ui-muted">
                      Off by default = RAM-only session (cleared when you quit)
                    </div>
                  </div>
                  <input
                    type="checkbox"
                    checked={rememberCookies}
                    disabled={welcomeMutationBusy}
                    onChange={(e) => {
                      const nextRemember = e.target.checked;
                      rememberDirtyRef.current = true;
                      rememberEditSeqRef.current += 1;
                      setRememberCookies(nextRemember);
                      if (connectedNotice) {
                        setConnectedNotice(
                          nextRemember
                            ? "HoYoLAB connected (will save locally when you finish)."
                            : "HoYoLAB connected (RAM only when you finish)."
                        );
                      }
                    }}
                    className="h-4 w-4 accent-[var(--accent-gold)] disabled:opacity-50"
                  />
                </label>

                <div className="pt-2 border-t border-ui-subtle space-y-2">
                  <button
                    type="button"
                    onClick={() => setShowManualPaste((prev) => !prev)}
                    className="inline-flex items-center gap-1 text-[11px] font-medium text-ui-secondary hover:text-ui-primary transition-colors"
                  >
                    <CaretDown
                      className={`w-3 h-3 transition-transform duration-150 ${
                        showManualPaste ? "rotate-180" : ""
                      }`}
                    />
                    <span>Manual cookie paste</span>
                  </button>

                  {showManualPaste && (
                    <input
                      type="password"
                      autoComplete="off"
                      value={cookieHeader}
                      onChange={(e) => setCookieHeader(e.target.value)}
                      placeholder="Paste full HoYoLAB cookie string (ltuid_v2=...; ltoken_v2=...)"
                      className="w-full rounded-lg bg-ui-inset border border-ui-subtle focus:border-ui-gold px-2.5 py-1.5 text-xs text-ui-primary placeholder:text-ui-muted outline-none"
                    />
                  )}
                </div>
              </div>

              <div className="rounded-xl bg-ui-card border border-ui-subtle p-3.5 space-y-2.5">
                <p className="text-[11px] leading-relaxed text-ui-secondary">
                  Use the Interactive Map, Minimap Tracker, Planner, and F9
                  Artifact Scorer without HoYoLAB.
                </p>

                <div className="flex flex-wrap items-center justify-between gap-2">
                  <button
                    type="button"
                    onClick={handleDismiss}
                    className="rounded-lg bg-ui-inset hover:bg-ui-hover border border-ui-subtle px-3 py-1.5 text-xs font-semibold text-ui-secondary hover:text-ui-primary transition-colors duration-150"
                  >
                    Skip for now
                  </button>

                  <button
                    type="button"
                    disabled={welcomeMutationBusy}
                    onClick={() => {
                      setError(null);
                      setStep(2);
                    }}
                    className="inline-flex items-center gap-1.5 rounded-lg bg-ui-gold hover:bg-ui-gold-hover disabled:opacity-50 px-3.5 py-1.5 text-xs font-semibold text-ui-gold-ink transition-colors duration-150"
                  >
                    <span>Next: Display &amp; Hotkey</span>
                    <ArrowRight className="w-3.5 h-3.5" />
                  </button>
                </div>
              </div>
            </>
          ) : (
            <>
              <div className="rounded-xl bg-ui-card border border-ui-subtle p-3.5 space-y-3">
                <div className="flex items-center gap-1.5 text-[10px] font-semibold uppercase tracking-wider text-ui-muted">
                  <Monitor className="w-3.5 h-3.5" weight="duotone" />
                  <span>Display &amp; Capture Check</span>
                </div>

                {/* Game Monitor */}
                <div className="space-y-1.5">
                  <label className="block text-[11px] font-medium text-ui-secondary">
                    Game Monitor #
                  </label>
                  <div className="flex items-center gap-2">
                    <div className="grid grid-cols-3 gap-1.5 flex-1">
                      {[1, 2, 3].map((idx) => (
                        <button
                          key={idx}
                          type="button"
                          onClick={() => {
                            dirtyStep2FieldsRef.current.add("monitorIndex");
                            step2SnapshotRef.current = {
                              ...step2SnapshotRef.current,
                              monitorIndex: idx,
                            };
                            setMonitorIndex(idx);
                          }}
                          className={`rounded-lg border px-2.5 py-1.5 text-xs font-semibold tabular-nums transition-colors duration-150 ${
                            monitorIndex === idx
                              ? "bg-ui-gold-soft border-ui-gold-border text-ui-gold-text"
                              : "bg-ui-inset border-ui-subtle text-ui-secondary hover:text-ui-primary hover:bg-ui-hover"
                          }`}
                        >
                          Monitor {idx}
                        </button>
                      ))}
                    </div>
                    <input
                      type="number"
                      aria-label="Custom game monitor index"
                      min={1}
                      max={8}
                      value={monitorIndex}
                      onChange={(e) => {
                        const nextVal = Math.min(
                          8,
                          Math.max(1, Number(e.target.value) || 1)
                        );
                        dirtyStep2FieldsRef.current.add("monitorIndex");
                        step2SnapshotRef.current = {
                          ...step2SnapshotRef.current,
                          monitorIndex: nextVal,
                        };
                        setMonitorIndex(nextVal);
                      }}
                      className="w-16 rounded-lg bg-ui-inset border border-ui-subtle focus:border-ui-gold px-2 py-1.5 text-xs text-ui-primary text-center outline-none tabular-nums"
                    />
                  </div>
                </div>

                {/* Artifact Hotkey & Server Region */}
                <div className="grid grid-cols-2 gap-2.5">
                  <div>
                    <label
                      htmlFor="welcome-artifact-hotkey"
                      className="block text-[11px] font-medium text-ui-secondary mb-1"
                    >
                      Artifact Scan Hotkey
                    </label>
                    <select
                      id="welcome-artifact-hotkey"
                      value={artifactHotkey}
                      onChange={(e) => {
                        const nextVal = e.target.value;
                        dirtyStep2FieldsRef.current.add("artifactHotkey");
                        step2SnapshotRef.current = {
                          ...step2SnapshotRef.current,
                          artifactHotkey: nextVal,
                        };
                        setArtifactHotkey(nextVal);
                      }}
                      className="w-full rounded-lg bg-ui-inset border border-ui-subtle focus:border-ui-gold px-2.5 py-1.5 text-xs text-ui-primary outline-none"
                    >
                      {FUNCTION_KEYS.map((fk) => (
                        <option key={fk} value={fk}>
                          {fk}
                        </option>
                      ))}
                    </select>
                  </div>

                  <div>
                    <label
                      htmlFor="welcome-server-region"
                      className="block text-[11px] font-medium text-ui-secondary mb-1"
                    >
                      Server Region
                    </label>
                    <select
                      id="welcome-server-region"
                      value={serverRegion}
                      onChange={(e) => {
                        const nextVal = e.target.value;
                        dirtyStep2FieldsRef.current.add("serverRegion");
                        step2SnapshotRef.current = {
                          ...step2SnapshotRef.current,
                          serverRegion: nextVal,
                        };
                        setServerRegion(nextVal);
                      }}
                      className="w-full rounded-lg bg-ui-inset border border-ui-subtle focus:border-ui-gold px-2.5 py-1.5 text-xs text-ui-primary outline-none"
                    >
                      <option value="">Auto (from UID)</option>
                      {WELCOME_SERVER_REGIONS.map((region) => (
                        <option key={region.value} value={region.value}>
                          {region.label}
                        </option>
                      ))}
                    </select>
                  </div>
                </div>

                <div className="rounded-lg bg-ui-inset border border-ui-subtle px-3 py-2 text-[11px] leading-relaxed text-ui-secondary">
                  Run Genshin Impact in{" "}
                  <span className="font-semibold text-ui-primary">
                    16:9 Borderless Windowed (English UI)
                  </span>{" "}
                  so passive minimap tracking and {artifactHotkey} artifact OCR
                  align cleanly.
                </div>
              </div>

              <div className="flex items-center justify-between gap-2">
                <button
                  type="button"
                  disabled={welcomeMutationBusy}
                  onClick={() => {
                    setError(null);
                    setStep(1);
                  }}
                  className="inline-flex items-center gap-1.5 rounded-lg bg-ui-inset hover:bg-ui-hover border border-ui-subtle px-3 py-2 text-xs font-semibold text-ui-secondary hover:text-ui-primary disabled:opacity-50 transition-colors duration-150"
                >
                  <ArrowLeft className="w-3.5 h-3.5" />
                  <span>Back</span>
                </button>

                <button
                  type="button"
                  disabled={welcomeMutationBusy}
                  onClick={() => void handleStartUsingCompanion()}
                  className="inline-flex items-center gap-1.5 rounded-lg bg-ui-gold hover:bg-ui-gold-hover disabled:opacity-50 px-4 py-2 text-xs font-bold text-ui-gold-ink transition-colors duration-150"
                >
                  <span>
                    {saving ? "Saving..." : "Start Using Companion"}
                  </span>
                </button>
              </div>
            </>
          )}
        </div>
      </div>
    </div>
  );
}
