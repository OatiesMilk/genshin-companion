import { useCallback, useEffect, useLayoutEffect, useRef, useState, type ChangeEvent, type FormEvent } from "react";
import {
  ArrowsClockwise,
  CheckCircle,
  Database,
  DownloadSimple,
  GearSix,
  Globe,
  Lock,
  MapPin,
  SignOut,
  UploadSimple,
  Warning,
  X,
} from "@phosphor-icons/react";
import { api } from "../lib/api";
import { browserImportHelp, useManualSession } from "../hooks/useManualSession";
import { HoYoLabLink, ManualSessionPaste } from "./ManualSessionPaste";
import {
  buildReconciledSettingsUpdatePayload,
  clearUnchangedDirtyFields,
  createInitialFieldEditVersions,
  enqueueSettingsMutation,
  getCommittedSettingsRevision,
  getLatestCommittedSettings,
  publishCommittedSettings,
  reconcileSettingsFormWithCommitted,
  subscribeCommittedSettings,
  type SettingsFormField,
  type SettingsFormSnapshot,
} from "../lib/welcomeState";
import {
  formatDownloadProgress,
  isDirectAutoUpdateAvailable,
  isUpdatePollActive,
  startUpdateRestartWatcher,
  UPDATE_RESTART_TIMEOUT_MS,
} from "../lib/updater";
import type {
  AppSettingsResponse,
  HdrMode,
  OverlayPreferences,
  BackupExportPayload,
  BrowserChoice,
  MapAssetsStatusResponse,
  UpdateCheckResponse,
  UpdateInstallStatusResponse,
} from "../types/api";

interface SettingsModalProps {
  open: boolean;
  onClose: () => void;
  onSettingsSaved?: () => void;
  updateInfo?: UpdateCheckResponse | null;
  onUpdateInfoChange?: (info: UpdateCheckResponse) => void;
  mapAssetsStatus?: MapAssetsStatusResponse | null;
  onMapAssetsStatusChange?: (status: MapAssetsStatusResponse) => void;
  onMapAssetsSynced?: () => void;
  onReloadApp?: () => void;
  restartTimeoutMs?: number;
}

const UI_SCALES = ["Compact", "Comfortable", "Large"] as const;
const UI_SCALE_KEY = "genshin-companion-ui-scale";
type UiScale = (typeof UI_SCALES)[number];

function readUiScale(): UiScale {
  try {
    const saved = window.localStorage.getItem(UI_SCALE_KEY);
    return UI_SCALES.find((scale) => scale === saved) ?? "Comfortable";
  } catch {
    return "Comfortable";
  }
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

const SERVER_REGIONS = [
  { value: "", label: "Auto (from UID)" },
  { value: "asia", label: "Asia (UTC+8)" },
  { value: "america", label: "America (UTC-5)" },
  { value: "europe", label: "Europe (UTC+1)" },
  { value: "sar", label: "TW / HK / MO (UTC+8)" },
];

const BROWSER_CHOICES: { value: BrowserChoice; label: string }[] = [
  { value: "auto", label: "Auto-detect Browser" },
  { value: "edge", label: "Microsoft Edge" },
  { value: "chrome", label: "Google Chrome" },
  { value: "brave", label: "Brave" },
  { value: "firefox", label: "Firefox" },
];

export function SettingsModal({
  open,
  onClose,
  onSettingsSaved,
  updateInfo = null,
  onUpdateInfoChange,
  mapAssetsStatus = null,
  onMapAssetsStatusChange,
  onMapAssetsSynced,
  onReloadApp,
  restartTimeoutMs = UPDATE_RESTART_TIMEOUT_MS,
}: SettingsModalProps) {
  const [uiScale, setUiScale] = useState(readUiScale);
  useLayoutEffect(() => {
    document.documentElement.dataset.uiScale = uiScale;
  }, [uiScale]);

  function changeUiScale(scale: UiScale) {
    setUiScale(scale);
    try {
      window.localStorage.setItem(UI_SCALE_KEY, scale);
    } catch {
      // Keep the current selection usable when storage is blocked.
    }
  }

  const [loading, setLoading] = useState(false);
  const [saving, setSaving] = useState(false);
  const [importingBrowser, setImportingBrowser] = useState(false);
  const [disconnecting, setDisconnecting] = useState(false);
  const [exporting, setExporting] = useState(false);
  const [importing, setImporting] = useState(false);
  const [checkingUpdate, setCheckingUpdate] = useState(false);
  const [localUpdateInfo, setLocalUpdateInfo] =
    useState<UpdateCheckResponse | null>(null);
  const [installStatus, setInstallStatus] =
    useState<UpdateInstallStatusResponse | null>(null);
  const [startingDownload, setStartingDownload] = useState(false);
  const [applyingUpdate, setApplyingUpdate] = useState(false);
  const [checkingMapAssets, setCheckingMapAssets] = useState(false);
  const [startingMapSync, setStartingMapSync] = useState(false);
  const [localMapAssetsStatus, setLocalMapAssetsStatus] =
    useState<MapAssetsStatusResponse | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const prevMapSyncStateRef = useRef<string | null>(null);
  const onMapAssetsStatusChangeRef = useRef(onMapAssetsStatusChange);
  onMapAssetsStatusChangeRef.current = onMapAssetsStatusChange;
  const onMapAssetsSyncedRef = useRef(onMapAssetsSynced);
  onMapAssetsSyncedRef.current = onMapAssetsSynced;

  const [settings, setSettings] = useState<AppSettingsResponse | null>(null);
  const [serverRegion, setServerRegion] = useState("");
  const [artifactHotkey, setArtifactHotkey] = useState("F9");
  const [overlay, setOverlay] = useState<OverlayPreferences>({});
  const overlayKey = overlay.overlay_hotkey ?? settings?.overlay_hotkey ?? "F10";
  const overlayOpacity = overlay.overlay_opacity ?? settings?.overlay_opacity ?? 90;
  const overlayEnabled = overlay.overlay_enabled ?? settings?.overlay_enabled ?? false;
  const keyConflict = overlayKey === artifactHotkey;
  const [hdrMode, setHdrMode] = useState<HdrMode>();
  const [monitorIndex, setMonitorIndex] = useState(1);
  const [genshinUid, setGenshinUid] = useState("");

  // HoYoLAB browser import & session-only default
  const [browserChoice, setBrowserChoice] = useState<BrowserChoice>("auto");
  const [rememberCookies, setRememberCookies] = useState(false);
  const manual = useManualSession(open);

  // Pending backup restore preview
  const [pendingBackup, setPendingBackup] = useState<{
    filename: string;
    payload: BackupExportPayload;
    totalRows: number;
  } | null>(null);
  const fileInputRef = useRef<HTMLInputElement | null>(null);
  const mountedRef = useRef(true);
  const dirtyFieldsRef = useRef<Set<SettingsFormField>>(new Set());
  const nextEditSeqRef = useRef(0);
  const formSessionRef = useRef(0);
  const baseRevisionRef = useRef(getCommittedSettingsRevision());
  const fieldEditVersionRef = useRef<Record<SettingsFormField, number>>(
    createInitialFieldEditVersions()
  );
  const formSnapshotRef = useRef<SettingsFormSnapshot>({
    serverRegion,
    artifactHotkey,
    monitorIndex,
    genshinUid,
    rememberCookies,
  });
  formSnapshotRef.current = {
    serverRegion,
    artifactHotkey,
    monitorIndex,
    genshinUid,
    rememberCookies,
  };
  const settingsMutationBusy = saving || importingBrowser || disconnecting;

  const markFieldDirty = useCallback((field: SettingsFormField) => {
    dirtyFieldsRef.current.add(field);
    fieldEditVersionRef.current[field] = ++nextEditSeqRef.current;
  }, []);

  const applyCommittedSnapshot = useCallback(
    (committed: AppSettingsResponse) => {
      const nextForm = reconcileSettingsFormWithCommitted(
        formSnapshotRef.current,
        committed,
        dirtyFieldsRef.current
      );
      formSnapshotRef.current = nextForm;
      setSettings(committed);
      setServerRegion(nextForm.serverRegion);
      setArtifactHotkey(nextForm.artifactHotkey);
      setMonitorIndex(nextForm.monitorIndex);
      setGenshinUid(nextForm.genshinUid);
      setRememberCookies(nextForm.rememberCookies);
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
    if (!open) return;
    let cancelled = false;
    const startRevision = getCommittedSettingsRevision();
    formSessionRef.current += 1;
    baseRevisionRef.current = startRevision;
    dirtyFieldsRef.current.clear();
    setHdrMode(undefined);
    setOverlay({});
    fieldEditVersionRef.current = {
      serverRegion: ++nextEditSeqRef.current,
      artifactHotkey: ++nextEditSeqRef.current,
      monitorIndex: ++nextEditSeqRef.current,
      genshinUid: ++nextEditSeqRef.current,
      rememberCookies: ++nextEditSeqRef.current,
    };
    setLoading(true);
    setError(null);
    setNotice(null);
    setPendingBackup(null);

    void api
      .getSettings()
      .then((res) => {
        if (cancelled) return;
        const currentRevision = getCommittedSettingsRevision();
        const effective =
          currentRevision !== startRevision
            ? (getLatestCommittedSettings() ?? res)
            : res;
        baseRevisionRef.current =
          currentRevision !== startRevision ? currentRevision : startRevision;
        applyCommittedSnapshot(effective);
      })
      .catch((err) => {
        if (cancelled) return;
        setError(err instanceof Error ? err.message : "Failed to load settings.");
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });

    return () => {
      cancelled = true;
    };
  }, [open, applyCommittedSnapshot]);

  useEffect(() => {
    if (!open) return;
    return subscribeCommittedSettings((committed) => {
      baseRevisionRef.current = getCommittedSettingsRevision();
      applyCommittedSnapshot(committed);
    });
  }, [open, applyCommittedSnapshot]);

  useEffect(() => {
    if (!open || updateInfo) return;
    let cancelled = false;
    void api
      .checkAppUpdate()
      .then((info) => {
        if (cancelled) return;
        setLocalUpdateInfo(info);
        onUpdateInfoChange?.(info);
      })
      .catch(() => {
        // Ignore silent background check error
      });
    return () => {
      cancelled = true;
    };
  }, [open, updateInfo, onUpdateInfoChange]);

  useEffect(() => {
    if (!open) return;
    let cancelled = false;
    void api
      .getAppUpdateStatus()
      .then((status) => {
        if (!cancelled) setInstallStatus(status);
      })
      .catch(() => {
        // Ignore silent status check error
      });
    return () => {
      cancelled = true;
    };
  }, [open]);

  const shouldPollUpdateStatus = open && isUpdatePollActive(installStatus);
  useEffect(() => {
    if (!shouldPollUpdateStatus) return;
    let cancelled = false;
    const timer = window.setInterval(() => {
      void api
        .getAppUpdateStatus()
        .then((status) => {
          if (!cancelled) setInstallStatus(status);
        })
        .catch(() => {
          // Keep last status on transient poll failure
        });
    }, 400);
    return () => {
      cancelled = true;
      window.clearInterval(timer);
    };
  }, [shouldPollUpdateStatus]);

  const externallyManagedMapAssets = Boolean(onMapAssetsStatusChange);
  const effectiveMapAssets = localMapAssetsStatus ?? mapAssetsStatus;
  useEffect(() => {
    if (mapAssetsStatus) {
      setLocalMapAssetsStatus(mapAssetsStatus);
    }
  }, [mapAssetsStatus]);
  const applyMapAssetsStatus = useCallback((next: MapAssetsStatusResponse) => {
    setLocalMapAssetsStatus(next);
    onMapAssetsStatusChangeRef.current?.(next);
  }, []);

  useEffect(() => {
    if (!open || externallyManagedMapAssets || mapAssetsStatus) return;
    let cancelled = false;
    void api
      .getMapAssetsStatus(false)
      .then((status) => {
        if (!cancelled) applyMapAssetsStatus(status);
      })
      .catch(() => {
        // Ignore silent background map status failure
      });
    return () => {
      cancelled = true;
    };
  }, [open, externallyManagedMapAssets, mapAssetsStatus, applyMapAssetsStatus]);

  const mapSyncing = effectiveMapAssets?.state === "syncing";
  useEffect(() => {
    if (!open || externallyManagedMapAssets || !mapSyncing) return;
    let cancelled = false;
    const timer = window.setInterval(() => {
      void api
        .getMapAssetsStatus(false)
        .then((status) => {
          if (!cancelled) applyMapAssetsStatus(status);
        })
        .catch(() => {
          // Keep last status on transient poll failure
        });
    }, 1000);
    return () => {
      cancelled = true;
      window.clearInterval(timer);
    };
  }, [open, externallyManagedMapAssets, mapSyncing, applyMapAssetsStatus]);

  useEffect(() => {
    if (externallyManagedMapAssets) return;
    const nextState = effectiveMapAssets?.state ?? null;
    const prevState = prevMapSyncStateRef.current;
    prevMapSyncStateRef.current = nextState;
    if (prevState === "syncing" && nextState === "completed") {
      onMapAssetsSyncedRef.current?.();
    }
  }, [externallyManagedMapAssets, effectiveMapAssets?.state]);

  const isInstallingUpdate = installStatus?.state === "installing";
  const installingInstanceId = installStatus?.server_instance_id ?? null;

  useEffect(() => {
    if (!isInstallingUpdate) return;
    return startUpdateRestartWatcher({
      previousInstanceId: installingInstanceId,
      checkStatus: () => api.getAppUpdateStatus(),
      onRestarted: () => {
        if (onReloadApp) {
          onReloadApp();
        } else {
          window.location.reload();
        }
      },
      onTimeout: (msg) => {
        setInstallStatus((prev) => ({
          state: "error",
          target_version: prev?.target_version ?? null,
          asset_name: prev?.asset_name ?? null,
          downloaded_bytes: prev?.downloaded_bytes ?? 0,
          total_bytes: prev?.total_bytes ?? null,
          progress_percent: null,
          message: msg,
          can_auto_update: prev?.can_auto_update ?? true,
          install_mode: prev?.install_mode ?? "installed",
          server_instance_id: prev?.server_instance_id,
        }));
        setError(msg);
      },
      timeoutMs: restartTimeoutMs,
    });
  }, [isInstallingUpdate, installingInstanceId, onReloadApp, restartTimeoutMs]);

  useEffect(() => {
    if (!open) return;
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [open, onClose]);

  if (!open) return null;

  const handleImportFromBrowser = async () => {
    if (settingsMutationBusy) return;
    const submittedSession = formSessionRef.current;
    setImportingBrowser(true);
    setError(null);
    setNotice(null);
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
      baseRevisionRef.current = getCommittedSettingsRevision();
      applyCommittedSnapshot(updated);
      if (submittedSession === formSessionRef.current) {
        manual.reset();
        setNotice(
          rememberCookies
            ? "HoYoLAB session imported and saved locally."
            : "HoYoLAB session connected (RAM only — clears when you quit)."
        );
      }
    } catch {
      if (!mountedRef.current || submittedSession !== formSessionRef.current) {
        return;
      }
      setError(browserImportHelp);
    } finally {
      if (mountedRef.current) {
        setImportingBrowser(false);
      }
    }
  };

  const handleDisconnectHoyolab = async () => {
    if (settingsMutationBusy) return;
    const submittedSession = formSessionRef.current;
    setDisconnecting(true);
    setError(null);
    setNotice(null);
    try {
      const updated = await enqueueSettingsMutation(async () => {
        const next = await api.updateSettings({ clear_hoyolab_cookies: true });
        publishCommittedSettings(next);
        return next;
      });
      if (!mountedRef.current) return;
      baseRevisionRef.current = getCommittedSettingsRevision();
      applyCommittedSnapshot(updated);
      if (submittedSession === formSessionRef.current) {
        manual.reset();
        setNotice("HoYoLAB session disconnected.");
      }
    } catch (err) {
      if (!mountedRef.current || submittedSession !== formSessionRef.current) {
        return;
      }
      setError(
        err instanceof Error ? err.message : "Failed to disconnect HoYoLAB."
      );
    } finally {
      if (mountedRef.current) {
        setDisconnecting(false);
      }
    }
  };

  const handleSave = async (e: FormEvent) => {
    e.preventDefault();
    if (settingsMutationBusy) return;
    if (manual.field.incomplete || keyConflict) return;
    const trimmedUid = genshinUid.trim();
    const parsedUid = trimmedUid ? Number.parseInt(trimmedUid, 10) : null;
    if (trimmedUid && (!Number.isInteger(parsedUid) || (parsedUid ?? 0) < 1)) {
      setError("Genshin UID must be a positive number.");
      return;
    }

    const submittedSession = formSessionRef.current;
    const submittedBaseRevision = baseRevisionRef.current;
    const submittedSnapshot: SettingsFormSnapshot = { ...formSnapshotRef.current };
    const submittedDirty = new Set<SettingsFormField>(dirtyFieldsRef.current);
    const submittedVersions = { ...fieldEditVersionRef.current };
    const submittedCookieHeader = manual.header;

    setSaving(true);
    setError(null);
    setNotice(null);
    try {
      const updated = await enqueueSettingsMutation(async () => {
        const payload = buildReconciledSettingsUpdatePayload(
          submittedSnapshot,
          submittedDirty,
          getCommittedSettingsRevision() > submittedBaseRevision
            ? getLatestCommittedSettings()
            : null,
          { cookieHeader: submittedCookieHeader }
        );
        if (hdrMode !== undefined) payload.hdr_mode = hdrMode;
        const next = await api.updateSettings({ ...payload, ...overlay });
        publishCommittedSettings(next);
        return next;
      });
      if (!mountedRef.current) return;
      clearUnchangedDirtyFields(
        dirtyFieldsRef.current,
        submittedVersions,
        fieldEditVersionRef.current
      );
      baseRevisionRef.current = getCommittedSettingsRevision();
      applyCommittedSnapshot(updated);
      if (submittedSession === formSessionRef.current) {
        manual.reset();
        setHdrMode(undefined);
        setOverlay({});
        setNotice(updated.overlay_error ?? "Settings saved.");
      }
    } catch (err) {
      if (!mountedRef.current || submittedSession !== formSessionRef.current) {
        return;
      }
      setError(
        submittedCookieHeader
          ? "Couldn’t save your sign-in. Try again or clear it and paste fresh sign-in info."
          : err instanceof Error ? err.message : "Failed to save settings."
      );
    } finally {
      if (mountedRef.current) {
        setSaving(false);
      }
    }
  };

  const handleExportBackup = async () => {
    setExporting(true);
    setError(null);
    setNotice(null);
    try {
      const data = await api.exportBackup();
      const blob = new Blob([JSON.stringify(data, null, 2)], {
        type: "application/json",
      });
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      const slug = new Date().toISOString().slice(0, 10);
      a.href = url;
      a.download = `genshin-companion-backup-${slug}.json`;
      document.body.appendChild(a);
      a.click();
      a.remove();
      URL.revokeObjectURL(url);
      setNotice("Backup JSON downloaded.");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to export backup.");
    } finally {
      setExporting(false);
    }
  };

  const handleFilePicked = async (e: ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    e.target.value = "";
    if (!file) return;
    setError(null);
    setNotice(null);
    try {
      const text = await file.text();
      const parsed = JSON.parse(text) as BackupExportPayload;
      if (
        !parsed ||
        typeof parsed !== "object" ||
        parsed.schema_version !== 1 ||
        !parsed.tables ||
        typeof parsed.tables !== "object"
      ) {
        setError("Invalid backup file format (expected schema_version: 1).");
        return;
      }
      const totalRows = Object.values(parsed.tables).reduce(
        (sum, rows) => sum + (Array.isArray(rows) ? rows.length : 0),
        0
      );
      setPendingBackup({
        filename: file.name,
        payload: parsed,
        totalRows,
      });
    } catch {
      setError("Could not parse backup JSON file.");
    }
  };

  const handleConfirmRestore = async () => {
    if (!pendingBackup) return;
    setImporting(true);
    setError(null);
    setNotice(null);
    try {
      const res = await api.importBackup(pendingBackup.payload);
      setPendingBackup(null);
      setNotice(
        `Restored ${res.total_rows} records cleanly. Reloading data...`
      );
      onSettingsSaved?.();
      window.setTimeout(() => window.location.reload(), 650);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to restore backup.");
    } finally {
      setImporting(false);
    }
  };

  const handleCheckUpdates = async () => {
    setCheckingUpdate(true);
    try {
      const next = await api.checkAppUpdate(true);
      setLocalUpdateInfo(next);
      onUpdateInfoChange?.(next);
      const status = await api.getAppUpdateStatus();
      setInstallStatus(status);
    } catch (err) {
      setError(
        err instanceof Error ? err.message : "Failed to check for updates."
      );
    } finally {
      setCheckingUpdate(false);
    }
  };

  const handleStartUpdateDownload = async () => {
    setStartingDownload(true);
    setError(null);
    setNotice(null);
    try {
      const status = await api.startAppUpdateDownload();
      setInstallStatus(status);
    } catch (err) {
      setError(
        err instanceof Error ? err.message : "Failed to start update download."
      );
    } finally {
      setStartingDownload(false);
    }
  };

  const handleApplyUpdate = async () => {
    setApplyingUpdate(true);
    setError(null);
    setNotice(null);
    try {
      const status = await api.applyAppUpdate();
      setInstallStatus(status);
      setNotice(
        status.message ??
          "Installing update... Genshin Companion will restart automatically."
      );
    } catch (err) {
      setError(
        err instanceof Error ? err.message : "Failed to start update installer."
      );
      void api
        .getAppUpdateStatus()
        .then((status) => {
          setInstallStatus(status);
        })
        .catch(() => {
          // Keep error banner if status refresh also fails
        });
    } finally {
      setApplyingUpdate(false);
    }
  };

  const handleCheckMapAssets = async () => {
    setCheckingMapAssets(true);
    setError(null);
    try {
      const next = await api.getMapAssetsStatus(true);
      applyMapAssetsStatus(next);
    } catch (err) {
      setError(
        err instanceof Error ? err.message : "Failed to check HoYoLAB map version."
      );
    } finally {
      setCheckingMapAssets(false);
    }
  };

  const handleSyncMapAssets = async () => {
    setStartingMapSync(true);
    setError(null);
    setNotice(null);
    try {
      const next = await api.syncMapAssets();
      applyMapAssetsStatus(next);
      if (next.state === "completed") {
        onMapAssetsSyncedRef.current?.();
      }
    } catch (err) {
      setError(
        err instanceof Error ? err.message : "Failed to start map data sync."
      );
    } finally {
      setStartingMapSync(false);
    }
  };

  const effectiveUpdate = updateInfo ?? localUpdateInfo;
  const rawUpdateUrl =
    effectiveUpdate?.download_url ?? effectiveUpdate?.release_url ?? null;
  const safeDownloadUrl =
    rawUpdateUrl && rawUpdateUrl.startsWith("https://") ? rawUpdateUrl : null;
  const safeReleaseUrl =
    effectiveUpdate?.release_url &&
    effectiveUpdate.release_url.startsWith("https://")
      ? effectiveUpdate.release_url
      : null;
  const canAutoUpdate = isDirectAutoUpdateAvailable(
    effectiveUpdate,
    installStatus
  );
  const installState = installStatus?.state ?? "idle";
  const isDownloadingOrVerifying = isUpdatePollActive(installStatus);

  const updateStatusText = (() => {
    if (!effectiveUpdate) {
      return "Check GitHub Releases for newer builds.";
    }
    switch (effectiveUpdate.status) {
      case "update_available":
        return `Update v${effectiveUpdate.latest_version ?? ""} is available${
          effectiveUpdate.asset_name ? ` (${effectiveUpdate.asset_name})` : ""
        }.`;
      case "up_to_date":
        return "You're running the latest version.";
      case "unconfigured":
        return "Set GITHUB_REPO (owner/repo) in .env to enable release checks.";
      case "offline_mock":
        return "Release checks are paused while offline mock mode is active.";
      case "error":
        return (
          effectiveUpdate.message ?? "Could not reach GitHub Releases right now."
        );
      default:
        return "Check GitHub Releases for newer builds.";
    }
  })();

  const storageLabel =
    settings?.cookie_storage === "session"
      ? "Session Only (RAM)"
      : settings?.cookie_storage === "env"
        ? "Saved Locally"
        : "Not Connected";

  return (
    <div
      role="dialog"
      aria-modal="true"
      aria-label="Genshin Companion Settings"
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 p-4 backdrop-blur-sm"
      onClick={(e) => {
        if (e.target === e.currentTarget) onClose();
      }}
    >
      <div className="w-full max-w-lg max-h-[88vh] flex flex-col rounded-2xl bg-ui-surface border border-ui-strong shadow-popover overflow-hidden">
        {/* Header */}
        <div className="flex items-center justify-between gap-2 px-4 py-3 border-b border-ui-subtle">
          <div className="flex items-center gap-2">
            <GearSix className="w-5 h-5 text-ui-secondary" weight="duotone" />
            <h2 className="text-base font-bold text-ui-primary">
              Settings &amp; Backup
            </h2>
          </div>
          <button
            type="button"
            onClick={onClose}
            aria-label="Close settings"
            className="rounded-lg p-1 text-ui-secondary hover:text-ui-primary hover:bg-ui-hover transition-colors duration-150"
          >
            <X className="w-4 h-4" />
          </button>
        </div>

        {/* Body */}
        <div className="flex-1 overflow-y-auto teyvat-scroll p-4 space-y-4">
          {error && (
            <div
              role="alert"
              className="ui-badge-err flex items-start gap-2 rounded-xl border px-3 py-2 text-sm"
            >
              <Warning className="w-4 h-4 shrink-0 mt-0.5" weight="fill" />
              <span>{error}</span>
            </div>
          )}

          {notice && (
            <div className="ui-badge-ok flex items-center gap-2 rounded-xl border px-3 py-2 text-sm">
              <CheckCircle className="w-4 h-4 shrink-0" weight="fill" />
              <span>{notice}</span>
            </div>
          )}

          <fieldset className="min-w-0">
            <legend className="mb-1.5 text-sm font-semibold text-ui-primary">UI Scale</legend>
            <div className="grid grid-cols-3 gap-1 rounded-xl border border-ui-subtle bg-ui-inset p-1">
              {UI_SCALES.map((scale) => (
                <label key={scale} className="cursor-pointer">
                  <input
                    type="radio"
                    name="ui-scale"
                    value={scale}
                    checked={uiScale === scale}
                    onChange={() => changeUiScale(scale)}
                    className="peer sr-only"
                  />
                  <span className="block rounded-lg py-1.5 text-center text-sm font-semibold text-ui-secondary hover:bg-ui-hover peer-checked:bg-ui-card peer-checked:text-ui-gold-text peer-checked:shadow-card peer-focus-visible:ring-2 peer-focus-visible:ring-ui-gold">
                    {scale}
                  </span>
                </label>
              ))}
            </div>
          </fieldset>

          {loading ? (
            <div className="space-y-3 animate-pulse">
              <div className="h-24 rounded-xl bg-ui-inset" />
              <div className="h-24 rounded-xl bg-ui-inset" />
            </div>
          ) : (
            <form onSubmit={(e) => void handleSave(e)} className="space-y-4">
              {/* HoYoLAB Session Connection (1-Click Browser Import + Session-Only Default) */}
              <div className="rounded-xl bg-ui-card border border-ui-subtle p-3.5 space-y-3">
                <div className="flex items-center justify-between gap-2">
                  <div className="flex items-center gap-1.5 text-sm font-semibold uppercase tracking-wider text-ui-muted">
                    <Lock className="w-5 h-5" weight="duotone" />
                    <span>HoYoLAB Session</span>
                  </div>
                  <span className="inline-flex items-center gap-1.5 rounded-full bg-ui-inset border border-ui-subtle px-2 py-0.5 text-xs font-semibold text-ui-primary">
                    <span
                      className={`h-1.5 w-1.5 rounded-full ${
                        settings?.has_hoyolab_cookies
                          ? "bg-emerald-500"
                          : "bg-zinc-400"
                      }`}
                    />
                    {storageLabel}
                  </span>
                </div>

                <p className="text-sm leading-relaxed text-ui-secondary">
                  <strong className="block text-ui-gold-text">1-Click Browser Import (Recommended)</strong>
                  Sign in to <HoYoLabLink />, choose your browser and click <strong>1-Click Import</strong>.
                </p>

                <div className="flex items-center gap-2">
                  <select
                    aria-label="Browser signed in to HoYoLAB"
                    value={browserChoice}
                    onChange={(e) =>
                      setBrowserChoice(e.target.value as BrowserChoice)
                    }
                    className="flex-1 min-w-0 rounded-lg bg-ui-inset border border-ui-subtle focus:border-ui-gold px-2.5 py-1.5 text-sm text-ui-primary outline-none"
                  >
                    {BROWSER_CHOICES.map((b) => (
                      <option key={b.value} value={b.value}>
                        {b.label}
                      </option>
                    ))}
                  </select>

                  <button
                    type="button"
                    disabled={settingsMutationBusy}
                    onClick={() => void handleImportFromBrowser()}
                    className="shrink-0 inline-flex items-center gap-1.5 rounded-lg bg-ui-gold hover:bg-ui-gold-hover disabled:opacity-50 px-3 py-1.5 text-sm font-semibold text-ui-gold-ink transition-colors duration-150"
                  >
                    <Globe className="w-4 h-4" />
                    <span>
                      {importingBrowser ? "Importing..." : "1-Click Import"}
                    </span>
                  </button>
                </div>

                <label className="flex items-center justify-between gap-2 cursor-pointer pt-0.5">
                  <div>
                    <div className="text-sm font-medium text-ui-primary">
                      Remember on this PC
                    </div>
                    <div className="text-xs text-ui-muted">
                      Leave off to forget your sign-in when you quit.
                    </div>
                  </div>
                  <input
                    type="checkbox"
                    checked={rememberCookies}
                    onChange={(e) => {
                      const nextVal = e.target.checked;
                      markFieldDirty("rememberCookies");
                      formSnapshotRef.current = {
                        ...formSnapshotRef.current,
                        rememberCookies: nextVal,
                      };
                      setRememberCookies(nextVal);
                    }}
                    className="h-4 w-4 accent-[var(--accent-gold)]"
                  />
                </label>

                <ManualSessionPaste
                  {...manual.field}
                  disabled={settingsMutationBusy}
                  nextAction="Click Save Preferences below."
                >
                  {settings?.has_hoyolab_cookies && (
                    <button
                      type="button"
                      disabled={settingsMutationBusy}
                      onClick={() => void handleDisconnectHoyolab()}
                      className="inline-flex items-center gap-1 rounded-md px-2 py-0.5 text-xs font-semibold text-rose-500 dark:text-rose-400 hover:bg-rose-500/10 disabled:opacity-50 transition-colors"
                    >
                      <SignOut className="w-4 h-4" />
                      <span>
                        {disconnecting ? "Clearing..." : "Disconnect"}
                      </span>
                    </button>
                  )}
                </ManualSessionPaste>
              </div>

              {/* General Preferences (No confusing Offline Mock Mode toggle) */}
              <div className="rounded-xl bg-ui-card border border-ui-subtle p-3.5 space-y-3">
                <div className="text-sm font-semibold uppercase tracking-wider text-ui-muted">
                  App Preferences
                </div>

                <div className="grid grid-cols-2 gap-2.5">
                  <div>
                    <label className="block text-sm font-medium text-ui-secondary mb-1">
                      Server Region
                    </label>
                    <select
                      value={serverRegion}
                      onChange={(e) => {
                        const nextVal = e.target.value;
                        markFieldDirty("serverRegion");
                        formSnapshotRef.current = {
                          ...formSnapshotRef.current,
                          serverRegion: nextVal,
                        };
                        setServerRegion(nextVal);
                      }}
                      className="w-full rounded-lg bg-ui-inset border border-ui-subtle focus:border-ui-gold px-2.5 py-1.5 text-sm text-ui-primary outline-none"
                    >
                      {SERVER_REGIONS.map((r) => (
                        <option key={r.value} value={r.value}>
                          {r.label}
                        </option>
                      ))}
                    </select>
                  </div>

                  <div>
                    <label className="block text-sm font-medium text-ui-secondary mb-1">
                      Artifact Hotkey
                    </label>
                    <select
                      value={artifactHotkey}
                      onChange={(e) => {
                        const nextVal = e.target.value;
                        markFieldDirty("artifactHotkey");
                        formSnapshotRef.current = {
                          ...formSnapshotRef.current,
                          artifactHotkey: nextVal,
                        };
                        setArtifactHotkey(nextVal);
                      }}
                      className="w-full rounded-lg bg-ui-inset border border-ui-subtle focus:border-ui-gold px-2.5 py-1.5 text-sm text-ui-primary outline-none"
                    >
                      {FUNCTION_KEYS.map((fk) => (
                        <option key={fk} value={fk}>
                          {fk}
                        </option>
                      ))}
                    </select>
                  </div>
                </div>

                <div className="grid grid-cols-2 gap-2.5">
                  <div>
                    <label className="block text-sm font-medium text-ui-secondary mb-1">
                      Genshin UID (Optional)
                    </label>
                    <input
                      type="text"
                      inputMode="numeric"
                      value={genshinUid}
                      onChange={(e) => {
                        const nextVal = e.target.value;
                        markFieldDirty("genshinUid");
                        formSnapshotRef.current = {
                          ...formSnapshotRef.current,
                          genshinUid: nextVal,
                        };
                        setGenshinUid(nextVal);
                      }}
                      placeholder="e.g. 811815871"
                      className="w-full rounded-lg bg-ui-inset border border-ui-subtle focus:border-ui-gold px-2.5 py-1.5 text-sm text-ui-primary placeholder:text-ui-muted outline-none tabular-nums"
                    />
                  </div>

                  <div>
                    <label className="block text-sm font-medium text-ui-secondary mb-1">
                      Game Monitor #
                    </label>
                    <input
                      type="number"
                      min={1}
                      max={8}
                      value={monitorIndex}
                      onChange={(e) => {
                        const nextVal = Math.min(
                          8,
                          Math.max(1, Number(e.target.value) || 1)
                        );
                        markFieldDirty("monitorIndex");
                        formSnapshotRef.current = {
                          ...formSnapshotRef.current,
                          monitorIndex: nextVal,
                        };
                        setMonitorIndex(nextVal);
                      }}
                      className="w-full rounded-lg bg-ui-inset border border-ui-subtle focus:border-ui-gold px-2.5 py-1.5 text-sm text-ui-primary outline-none tabular-nums"
                    />
                  </div>
                </div>
                <label className="block text-sm font-medium text-ui-secondary">
                  HDR capture compensation
                  <select
                    aria-label="HDR capture compensation"
                    value={hdrMode ?? settings?.hdr_mode ?? "auto"}
                    disabled={settingsMutationBusy}
                    onChange={(event) => setHdrMode(event.target.value as HdrMode)}
                    className="mt-1 w-full rounded-lg bg-ui-inset border border-ui-subtle px-2.5 py-1.5 text-sm text-ui-primary"
                  >
                    <option value="auto">Auto · Detect Windows HDR</option>
                    <option value="on">On · Correct washed-out captures</option>
                    <option value="off">Off · Original colors</option>
                  </select>
                  <span className="block mt-1 text-xs text-ui-muted">
                    Applies to map tracking and artifact scans.
                  </span>
                </label>
              </div>

              <fieldset disabled={settingsMutationBusy} className="space-y-3 rounded-xl border border-ui-subtle bg-ui-inset p-3 text-sm">
                <label className="flex items-center gap-2 font-semibold text-ui-primary">
                  <input type="checkbox" checked={overlayEnabled}
                    disabled={!settings?.overlay_available && !overlayEnabled}
                    onChange={e => setOverlay({ ...overlay, overlay_enabled: e.target.checked })} />
                  Floating overlay
                </label>
                <p className="text-xs text-ui-secondary">
                  {settings?.overlay_available
                    ? "Keep the standalone window on top. Drag it to dock and use the hotkey to show or hide it."
                    : "Available with the Windows tray launcher in live mode using Edge or Chrome."}
                </p>
                <div className="grid grid-cols-2 gap-4 text-ui-secondary">
                  <label>Pop / hide hotkey
                    <select aria-label="Overlay hotkey" value={overlayKey}
                      onChange={e => setOverlay({ ...overlay, overlay_hotkey: e.target.value })}
                      className="mt-1 block w-full rounded-lg border border-ui-subtle bg-ui-card px-2 py-1.5 text-sm text-ui-primary">
                      {FUNCTION_KEYS.filter(k => k !== "F12").map(k => (
                        <option key={k} disabled={k === artifactHotkey}>{k}</option>
                      ))}
                    </select>
                  </label>
                  <label>Opacity · {overlayOpacity}%
                    <input className="mt-3 block w-full" type="range" min="75" max="100"
                      aria-label="Overlay opacity" value={overlayOpacity}
                      onChange={e => setOverlay({ ...overlay, overlay_opacity: Number(e.target.value) })} />
                  </label>
                </div>
                {keyConflict && <p role="alert" className="text-sm text-ui-gold-text">Choose different artifact and overlay hotkeys.</p>}
                {settings?.overlay_error && <p className="text-xs text-ui-secondary">{settings.overlay_error}</p>}
              </fieldset>

              <button
                type="submit"
                disabled={settingsMutationBusy || manual.field.incomplete || keyConflict}
                className="w-full rounded-lg bg-ui-gold hover:bg-ui-gold-hover disabled:opacity-50 py-2 text-sm font-bold text-ui-gold-ink transition-colors duration-150"
              >
                {saving ? "Saving Settings..." : "Save Preferences"}
              </button>
            </form>
          )}

          {/* 1-Click SQLite Backup & Restore */}
          <div className="rounded-xl bg-ui-card border border-ui-subtle p-3.5 space-y-2.5">
            <div className="flex items-center gap-1.5 text-sm font-semibold uppercase tracking-wider text-ui-muted">
              <Database className="w-5 h-5" weight="duotone" />
              <span>Progress Backup &amp; Restore</span>
            </div>
            <p className="text-sm text-ui-secondary leading-relaxed">
              Export or restore all local progress (pins, collected oculi/chests,
              character &amp; weapon builds, timers, and artifact history) as a
              single JSON file.
            </p>

            <div className="grid grid-cols-2 gap-2">
              <button
                type="button"
                disabled={exporting}
                onClick={() => void handleExportBackup()}
                className="inline-flex items-center justify-center gap-1.5 rounded-lg bg-ui-inset hover:bg-ui-hover border border-ui-subtle px-3 py-2 text-sm font-semibold text-ui-primary disabled:opacity-50 transition-colors duration-150"
              >
                <DownloadSimple className="w-4 h-4" />
                <span>{exporting ? "Exporting..." : "Download Backup"}</span>
              </button>

              <button
                type="button"
                disabled={importing}
                onClick={() => fileInputRef.current?.click()}
                className="inline-flex items-center justify-center gap-1.5 rounded-lg bg-ui-inset hover:bg-ui-hover border border-ui-subtle px-3 py-2 text-sm font-semibold text-ui-primary disabled:opacity-50 transition-colors duration-150"
              >
                <UploadSimple className="w-4 h-4" />
                <span>Restore JSON</span>
              </button>
              <input
                ref={fileInputRef}
                type="file"
                accept="application/json,.json"
                onChange={(e) => void handleFilePicked(e)}
                className="hidden"
              />
            </div>

            {pendingBackup && (
              <div className="rounded-lg bg-ui-inset border border-ui-gold-border p-2.5 space-y-2">
                <div className="text-xs font-semibold text-ui-primary">
                  Restore {pendingBackup.filename}?
                </div>
                <div className="text-xs text-ui-secondary">
                  This will replace your current local progress with{" "}
                  <span className="font-bold text-ui-primary tabular-nums">
                    {pendingBackup.totalRows}
                  </span>{" "}
                  saved records from the backup file.
                </div>
                <div className="flex items-center justify-end gap-2">
                  <button
                    type="button"
                    disabled={importing}
                    onClick={() => setPendingBackup(null)}
                    className="rounded-md bg-ui-card hover:bg-ui-hover border border-ui-subtle px-2.5 py-1 text-xs font-medium text-ui-secondary"
                  >
                    Cancel
                  </button>
                  <button
                    type="button"
                    disabled={importing}
                    onClick={() => void handleConfirmRestore()}
                    className="rounded-md bg-ui-gold hover:bg-ui-gold-hover px-2.5 py-1 text-xs font-bold text-ui-gold-ink disabled:opacity-50"
                  >
                    {importing ? "Restoring..." : "Confirm Restore"}
                  </button>
                </div>
              </div>
            )}
          </div>

          {/* Map Data Updates */}
          <div className="rounded-xl bg-ui-card border border-ui-subtle p-3.5 space-y-2.5">
            <div className="flex items-center justify-between gap-2">
              <div className="flex items-center gap-1.5 text-sm font-semibold uppercase tracking-wider text-ui-muted">
                <MapPin className="w-5 h-5" weight="duotone" />
                <span>Map Data Updates</span>
              </div>
              <span className="inline-flex items-center rounded-full bg-ui-inset border border-ui-subtle px-2 py-0.5 text-xs font-semibold text-ui-primary tabular-nums">
                {effectiveMapAssets?.local_version
                  ? effectiveMapAssets.local_version.slice(0, 8)
                  : "Default"}
              </span>
            </div>

            <p className="text-sm text-ui-secondary leading-relaxed">
              {effectiveMapAssets?.state === "error" && effectiveMapAssets.error
                ? effectiveMapAssets.error
                : effectiveMapAssets?.stage ||
                  (effectiveMapAssets?.update_available
                    ? "New HoYoLAB map data available."
                    : "Check HoYoLAB for updated map tiles, waypoints, and underground floors.")}
            </p>

            {mapSyncing && (
              <div className="space-y-1.5">
                <div className="flex items-center justify-between text-xs text-ui-secondary tabular-nums">
                  <span>{effectiveMapAssets?.stage || "Syncing map data..."}</span>
                  {effectiveMapAssets?.progress_percent !== null &&
                    effectiveMapAssets?.progress_percent !== undefined && (
                      <span>{effectiveMapAssets.progress_percent.toFixed(0)}%</span>
                    )}
                </div>
                <div className="h-1.5 w-full overflow-hidden rounded-full bg-ui-inset">
                  <div
                    className="h-full rounded-full bg-ui-gold transition-all duration-200"
                    style={{
                      width: `${Math.max(
                        4,
                        Math.min(100, effectiveMapAssets?.progress_percent ?? 10)
                      )}%`,
                    }}
                  />
                </div>
              </div>
            )}

            <div className="flex flex-wrap items-center gap-2">
              <button
                type="button"
                disabled={checkingMapAssets || mapSyncing || startingMapSync}
                onClick={() => void handleCheckMapAssets()}
                className="inline-flex items-center justify-center gap-1.5 rounded-lg bg-ui-inset hover:bg-ui-hover border border-ui-subtle px-3 py-1.5 text-sm font-semibold text-ui-primary disabled:opacity-50 transition-colors duration-150"
              >
                <ArrowsClockwise
                  className={`w-4 h-4 ${checkingMapAssets ? "animate-spin" : ""}`}
                />
                <span>{checkingMapAssets ? "Checking..." : "Check Map"}</span>
              </button>

              <button
                type="button"
                disabled={checkingMapAssets || mapSyncing || startingMapSync}
                onClick={() => void handleSyncMapAssets()}
                className={`inline-flex items-center justify-center gap-1.5 rounded-lg px-3 py-1.5 text-sm font-bold disabled:opacity-50 transition-colors duration-150 ${
                  effectiveMapAssets?.update_available
                    ? "bg-ui-gold hover:bg-ui-gold-hover text-ui-gold-ink"
                    : "bg-ui-inset hover:bg-ui-hover border border-ui-subtle text-ui-primary"
                }`}
              >
                <DownloadSimple className="w-4 h-4" />
                <span>
                  {mapSyncing || startingMapSync
                    ? "Updating Map..."
                    : effectiveMapAssets?.update_available
                      ? "Update Map Data"
                      : "Refresh Map Data"}
                </span>
              </button>
            </div>
          </div>

          {/* App Updates */}
          <div className="rounded-xl bg-ui-card border border-ui-subtle p-3.5 space-y-2.5">
            <div className="flex items-center justify-between gap-2">
              <div className="flex items-center gap-1.5 text-sm font-semibold uppercase tracking-wider text-ui-muted">
                <ArrowsClockwise className="w-5 h-5" weight="duotone" />
                <span>App Updates</span>
              </div>
              <span className="inline-flex items-center rounded-full bg-ui-inset border border-ui-subtle px-2 py-0.5 text-xs font-semibold text-ui-primary tabular-nums">
                v{effectiveUpdate?.current_version ?? "0.4.5"}
              </span>
            </div>

            <p className="text-sm text-ui-secondary leading-relaxed">
              {updateStatusText}
            </p>

            {canAutoUpdate && isDownloadingOrVerifying && installStatus && (
              <div className="space-y-1.5">
                <div className="flex items-center justify-between text-xs text-ui-secondary tabular-nums">
                  <span>
                    {installStatus.state === "verifying"
                      ? "Verifying SHA-256 checksum..."
                      : formatDownloadProgress(
                          installStatus.downloaded_bytes,
                          installStatus.total_bytes
                        )}
                  </span>
                  {installStatus.progress_percent !== null && (
                    <span>{installStatus.progress_percent.toFixed(0)}%</span>
                  )}
                </div>
                <div className="h-1.5 w-full overflow-hidden rounded-full bg-ui-inset">
                  <div
                    className="h-full rounded-full bg-ui-gold transition-all duration-200"
                    style={{
                      width: `${Math.max(
                        4,
                        Math.min(100, installStatus.progress_percent ?? 15)
                      )}%`,
                    }}
                  />
                </div>
              </div>
            )}

            {canAutoUpdate &&
              installStatus?.message &&
              !isDownloadingOrVerifying &&
              (installState === "ready" ||
                installState === "installing" ||
                installState === "error") && (
                <p
                  className={`text-sm leading-relaxed ${
                    installState === "error"
                      ? "text-ui-red"
                      : "text-ui-emerald"
                  }`}
                >
                  {installStatus.message}
                </p>
              )}

            <div className="flex flex-wrap items-center gap-2">
              <button
                type="button"
                disabled={
                  checkingUpdate ||
                  isDownloadingOrVerifying ||
                  installState === "installing"
                }
                onClick={() => void handleCheckUpdates()}
                className="inline-flex items-center justify-center gap-1.5 rounded-lg bg-ui-inset hover:bg-ui-hover border border-ui-subtle px-3 py-1.5 text-sm font-semibold text-ui-primary disabled:opacity-50 transition-colors duration-150"
              >
                <ArrowsClockwise
                  className={`w-4 h-4 ${checkingUpdate ? "animate-spin" : ""}`}
                />
                <span>{checkingUpdate ? "Checking..." : "Check Now"}</span>
              </button>

              {canAutoUpdate ? (
                <>
                  {(installState === "idle" || installState === "error") && (
                    <button
                      type="button"
                      disabled={startingDownload}
                      onClick={() => void handleStartUpdateDownload()}
                      className="inline-flex items-center justify-center gap-1.5 rounded-lg bg-ui-gold hover:bg-ui-gold-hover px-3 py-1.5 text-sm font-bold text-ui-gold-ink disabled:opacity-50 transition-colors duration-150"
                    >
                      <DownloadSimple className="w-4 h-4" />
                      <span>
                        {startingDownload
                          ? "Starting..."
                          : `Download & Update to v${
                              effectiveUpdate?.latest_version ?? "Latest"
                            }`}
                      </span>
                    </button>
                  )}

                  {isDownloadingOrVerifying && (
                    <button
                      type="button"
                      disabled
                      className="inline-flex items-center justify-center gap-1.5 rounded-lg bg-ui-gold/70 px-3 py-1.5 text-sm font-bold text-ui-gold-ink opacity-80"
                    >
                      <ArrowsClockwise className="w-4 h-4 animate-spin" />
                      <span>
                        {installState === "verifying"
                          ? "Verifying..."
                          : "Downloading..."}
                      </span>
                    </button>
                  )}

                  {installState === "ready" && (
                    <button
                      type="button"
                      disabled={applyingUpdate}
                      onClick={() => void handleApplyUpdate()}
                      className="inline-flex items-center justify-center gap-1.5 rounded-lg bg-ui-gold hover:bg-ui-gold-hover px-3 py-1.5 text-sm font-bold text-ui-gold-ink disabled:opacity-50 transition-colors duration-150"
                    >
                      <CheckCircle className="w-4 h-4" />
                      <span>
                        {applyingUpdate
                          ? "Launching Installer..."
                          : `Restart & Install v${
                              installStatus?.target_version ??
                              effectiveUpdate?.latest_version ??
                              "Latest"
                            }`}
                      </span>
                    </button>
                  )}

                  {installState === "installing" && (
                    <button
                      type="button"
                      disabled
                      className="inline-flex items-center justify-center gap-1.5 rounded-lg bg-ui-gold/70 px-3 py-1.5 text-sm font-bold text-ui-gold-ink opacity-80"
                    >
                      <ArrowsClockwise className="w-4 h-4 animate-spin" />
                      <span>Updating & Restarting...</span>
                    </button>
                  )}

                  {safeReleaseUrl && (
                    <a
                      href={safeReleaseUrl}
                      target="_blank"
                      rel="noopener noreferrer"
                      className="text-xs font-medium text-ui-secondary hover:text-ui-primary underline underline-offset-2"
                    >
                      Release Notes
                    </a>
                  )}
                </>
              ) : (
                effectiveUpdate?.update_available &&
                safeDownloadUrl && (
                  <a
                    href={safeDownloadUrl}
                    target="_blank"
                    rel="noopener noreferrer"
                    className="inline-flex items-center justify-center gap-1.5 rounded-lg bg-ui-gold hover:bg-ui-gold-hover px-3 py-1.5 text-sm font-bold text-ui-gold-ink transition-colors duration-150"
                  >
                    <DownloadSimple className="w-4 h-4" />
                    <span>
                      Download v{effectiveUpdate.latest_version ?? "Latest"}
                    </span>
                  </a>
                )
              )}
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}
