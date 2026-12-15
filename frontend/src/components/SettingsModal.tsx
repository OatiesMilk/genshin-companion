import { useEffect, useRef, useState, type ChangeEvent, type FormEvent } from "react";
import {
  AlertTriangle,
  CheckCircle2,
  Database,
  Download,
  Lock,
  Settings,
  Upload,
  X,
} from "lucide-react";
import { api } from "../lib/api";
import type {
  AppSettingsResponse,
  BackupExportPayload,
} from "../types/api";

interface SettingsModalProps {
  open: boolean;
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

const SERVER_REGIONS = [
  { value: "", label: "Auto (from UID)" },
  { value: "asia", label: "Asia (UTC+8)" },
  { value: "america", label: "America (UTC-5)" },
  { value: "europe", label: "Europe (UTC+1)" },
  { value: "sar", label: "TW / HK / MO (UTC+8)" },
];

export function SettingsModal({
  open,
  onClose,
  onSettingsSaved,
}: SettingsModalProps) {
  const [loading, setLoading] = useState(false);
  const [saving, setSaving] = useState(false);
  const [exporting, setExporting] = useState(false);
  const [importing, setImporting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  const [settings, setSettings] = useState<AppSettingsResponse | null>(null);
  const [mockMode, setMockMode] = useState(false);
  const [serverRegion, setServerRegion] = useState("");
  const [artifactHotkey, setArtifactHotkey] = useState("F9");
  const [monitorIndex, setMonitorIndex] = useState(1);
  const [genshinUid, setGenshinUid] = useState("");

  // Write-only masked cookie inputs (never populated from GET)
  const [ltuidV2, setLtuidV2] = useState("");
  const [ltokenV2, setLtokenV2] = useState("");
  const [ltmidV2, setLtmidV2] = useState("");

  // Pending backup restore preview
  const [pendingBackup, setPendingBackup] = useState<{
    filename: string;
    payload: BackupExportPayload;
    totalRows: number;
  } | null>(null);
  const fileInputRef = useRef<HTMLInputElement | null>(null);

  useEffect(() => {
    if (!open) return;
    let cancelled = false;
    setLoading(true);
    setError(null);
    setNotice(null);
    setPendingBackup(null);
    setLtuidV2("");
    setLtokenV2("");
    setLtmidV2("");

    void api
      .getSettings()
      .then((res) => {
        if (cancelled) return;
        setSettings(res);
        setMockMode(res.mock_mode);
        setServerRegion(res.server_region);
        setArtifactHotkey(res.artifact_hotkey);
        setMonitorIndex(res.monitor_index);
        setGenshinUid(res.genshin_uid !== null ? String(res.genshin_uid) : "");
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
  }, [open]);

  useEffect(() => {
    if (!open) return;
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [open, onClose]);

  if (!open) return null;

  const handleSave = async (e: FormEvent) => {
    e.preventDefault();
    setSaving(true);
    setError(null);
    setNotice(null);
    try {
      const trimmedUid = genshinUid.trim();
      const parsedUid = trimmedUid ? Number.parseInt(trimmedUid, 10) : null;
      if (trimmedUid && (!Number.isInteger(parsedUid) || (parsedUid ?? 0) < 1)) {
        setError("Genshin UID must be a positive number.");
        setSaving(false);
        return;
      }

      const updated = await api.updateSettings({
        mock_mode: mockMode,
        server_region: serverRegion,
        artifact_hotkey: artifactHotkey,
        monitor_index: monitorIndex,
        genshin_uid: parsedUid,
        clear_genshin_uid: trimmedUid === "",
        ...(ltuidV2.trim() ? { ltuid_v2: ltuidV2.trim() } : {}),
        ...(ltokenV2.trim() ? { ltoken_v2: ltokenV2.trim() } : {}),
        ...(ltmidV2.trim() ? { ltmid_v2: ltmidV2.trim() } : {}),
      });
      setSettings(updated);
      setLtuidV2("");
      setLtokenV2("");
      setLtmidV2("");
      setNotice("Settings saved to .env.");
      onSettingsSaved?.();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to save settings.");
    } finally {
      setSaving(false);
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
      <div className="w-full max-w-md max-h-[88vh] flex flex-col rounded-2xl bg-ui-surface border border-ui-strong shadow-popover overflow-hidden">
        {/* Header */}
        <div className="flex items-center justify-between gap-2 px-4 py-3 border-b border-ui-subtle">
          <div className="flex items-center gap-2">
            <Settings className="w-4 h-4 text-ui-secondary" />
            <h2 className="text-sm font-bold text-ui-primary">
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
              className="ui-badge-err flex items-start gap-2 rounded-xl border px-3 py-2 text-xs"
            >
              <AlertTriangle className="w-4 h-4 shrink-0 mt-0.5" />
              <span>{error}</span>
            </div>
          )}

          {notice && (
            <div className="ui-badge-ok flex items-center gap-2 rounded-xl border px-3 py-2 text-xs">
              <CheckCircle2 className="w-4 h-4 shrink-0" />
              <span>{notice}</span>
            </div>
          )}

          {loading ? (
            <div className="space-y-3 animate-pulse">
              <div className="h-9 rounded-lg bg-ui-inset" />
              <div className="h-9 rounded-lg bg-ui-inset" />
              <div className="h-24 rounded-lg bg-ui-inset" />
            </div>
          ) : (
            <form onSubmit={(e) => void handleSave(e)} className="space-y-4">
              {/* General Settings */}
              <div className="rounded-xl bg-ui-card border border-ui-subtle p-3.5 space-y-3">
                <div className="text-[10px] font-semibold uppercase tracking-wider text-ui-muted">
                  App Preferences
                </div>

                <div className="grid grid-cols-2 gap-2.5">
                  <div>
                    <label className="block text-[11px] font-medium text-ui-secondary mb-1">
                      Server Region
                    </label>
                    <select
                      value={serverRegion}
                      onChange={(e) => setServerRegion(e.target.value)}
                      className="w-full rounded-lg bg-ui-inset border border-ui-subtle focus:border-ui-gold px-2.5 py-1.5 text-xs text-ui-primary outline-none"
                    >
                      {SERVER_REGIONS.map((r) => (
                        <option key={r.value} value={r.value}>
                          {r.label}
                        </option>
                      ))}
                    </select>
                  </div>

                  <div>
                    <label className="block text-[11px] font-medium text-ui-secondary mb-1">
                      Artifact Hotkey
                    </label>
                    <select
                      value={artifactHotkey}
                      onChange={(e) => setArtifactHotkey(e.target.value)}
                      className="w-full rounded-lg bg-ui-inset border border-ui-subtle focus:border-ui-gold px-2.5 py-1.5 text-xs text-ui-primary outline-none"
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
                    <label className="block text-[11px] font-medium text-ui-secondary mb-1">
                      Genshin UID (Optional)
                    </label>
                    <input
                      type="text"
                      inputMode="numeric"
                      value={genshinUid}
                      onChange={(e) => setGenshinUid(e.target.value)}
                      placeholder="e.g. 811815871"
                      className="w-full rounded-lg bg-ui-inset border border-ui-subtle focus:border-ui-gold px-2.5 py-1.5 text-xs text-ui-primary placeholder:text-ui-muted outline-none tabular-nums"
                    />
                  </div>

                  <div>
                    <label className="block text-[11px] font-medium text-ui-secondary mb-1">
                      Game Monitor #
                    </label>
                    <input
                      type="number"
                      min={1}
                      max={8}
                      value={monitorIndex}
                      onChange={(e) =>
                        setMonitorIndex(
                          Math.min(8, Math.max(1, Number(e.target.value) || 1))
                        )
                      }
                      className="w-full rounded-lg bg-ui-inset border border-ui-subtle focus:border-ui-gold px-2.5 py-1.5 text-xs text-ui-primary outline-none tabular-nums"
                    />
                  </div>
                </div>

                <label className="flex items-center justify-between gap-2 pt-1 cursor-pointer">
                  <div>
                    <div className="text-xs font-medium text-ui-primary">
                      Offline Mock Mode
                    </div>
                    <div className="text-[10px] text-ui-muted">
                      Use local mock data instead of live HoYoLAB sync
                    </div>
                  </div>
                  <input
                    type="checkbox"
                    checked={mockMode}
                    onChange={(e) => setMockMode(e.target.checked)}
                    className="h-4 w-4 accent-[var(--accent-gold)]"
                  />
                </label>
              </div>

              {/* Write-only Masked HoYoLAB Cookies */}
              <div className="rounded-xl bg-ui-card border border-ui-subtle p-3.5 space-y-2.5">
                <div className="flex items-center justify-between gap-2">
                  <div className="flex items-center gap-1.5 text-[10px] font-semibold uppercase tracking-wider text-ui-muted">
                    <Lock className="w-3 h-3" />
                    <span>HoYoLAB v2 Cookies (Write-Only)</span>
                  </div>
                  {settings?.has_hoyolab_cookies ? (
                    <span className="inline-flex items-center gap-1 rounded-full bg-ui-inset border border-ui-subtle px-2 py-0.5 text-[10px] font-semibold text-ui-primary">
                      <span className="h-1.5 w-1.5 rounded-full bg-emerald-500" />
                      Configured
                    </span>
                  ) : (
                    <span className="text-[10px] text-ui-muted">Not set</span>
                  )}
                </div>

                <p className="text-[10px] leading-relaxed text-ui-muted">
                  Leave blank to keep existing cookies. Saved cookies are never
                  displayed back.
                </p>

                <div className="space-y-2">
                  <input
                    type="password"
                    autoComplete="off"
                    value={ltuidV2}
                    onChange={(e) => setLtuidV2(e.target.value)}
                    placeholder="ltuid_v2 (enter new value to update)"
                    className="w-full rounded-lg bg-ui-inset border border-ui-subtle focus:border-ui-gold px-2.5 py-1.5 text-xs text-ui-primary placeholder:text-ui-muted outline-none"
                  />
                  <input
                    type="password"
                    autoComplete="off"
                    value={ltokenV2}
                    onChange={(e) => setLtokenV2(e.target.value)}
                    placeholder="ltoken_v2 (enter new value to update)"
                    className="w-full rounded-lg bg-ui-inset border border-ui-subtle focus:border-ui-gold px-2.5 py-1.5 text-xs text-ui-primary placeholder:text-ui-muted outline-none"
                  />
                  <input
                    type="password"
                    autoComplete="off"
                    value={ltmidV2}
                    onChange={(e) => setLtmidV2(e.target.value)}
                    placeholder="ltmid_v2 (enter new value to update)"
                    className="w-full rounded-lg bg-ui-inset border border-ui-subtle focus:border-ui-gold px-2.5 py-1.5 text-xs text-ui-primary placeholder:text-ui-muted outline-none"
                  />
                </div>
              </div>

              <button
                type="submit"
                disabled={saving}
                className="w-full rounded-lg bg-ui-gold hover:bg-ui-gold-hover disabled:opacity-50 py-2 text-xs font-bold text-ui-gold-ink transition-colors duration-150"
              >
                {saving ? "Saving Settings..." : "Save Settings"}
              </button>
            </form>
          )}

          {/* 1-Click SQLite Backup & Restore */}
          <div className="rounded-xl bg-ui-card border border-ui-subtle p-3.5 space-y-2.5">
            <div className="flex items-center gap-1.5 text-[10px] font-semibold uppercase tracking-wider text-ui-muted">
              <Database className="w-3.5 h-3.5" />
              <span>Progress Backup &amp; Restore</span>
            </div>
            <p className="text-[11px] text-ui-secondary leading-relaxed">
              Export or restore all local progress (pins, collected oculi/chests,
              character &amp; weapon builds, timers, and artifact history) as a
              single JSON file.
            </p>

            <div className="grid grid-cols-2 gap-2">
              <button
                type="button"
                disabled={exporting}
                onClick={() => void handleExportBackup()}
                className="inline-flex items-center justify-center gap-1.5 rounded-lg bg-ui-inset hover:bg-ui-hover border border-ui-subtle px-3 py-2 text-xs font-semibold text-ui-primary disabled:opacity-50 transition-colors duration-150"
              >
                <Download className="w-3.5 h-3.5" />
                <span>{exporting ? "Exporting..." : "Download Backup"}</span>
              </button>

              <button
                type="button"
                disabled={importing}
                onClick={() => fileInputRef.current?.click()}
                className="inline-flex items-center justify-center gap-1.5 rounded-lg bg-ui-inset hover:bg-ui-hover border border-ui-subtle px-3 py-2 text-xs font-semibold text-ui-primary disabled:opacity-50 transition-colors duration-150"
              >
                <Upload className="w-3.5 h-3.5" />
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
                <div className="text-[11px] font-semibold text-ui-primary">
                  Restore {pendingBackup.filename}?
                </div>
                <div className="text-[10px] text-ui-secondary">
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
                    className="rounded-md bg-ui-card hover:bg-ui-hover border border-ui-subtle px-2.5 py-1 text-[11px] font-medium text-ui-secondary"
                  >
                    Cancel
                  </button>
                  <button
                    type="button"
                    disabled={importing}
                    onClick={() => void handleConfirmRestore()}
                    className="rounded-md bg-ui-gold hover:bg-ui-gold-hover px-2.5 py-1 text-[11px] font-bold text-ui-gold-ink disabled:opacity-50"
                  >
                    {importing ? "Restoring..." : "Confirm Restore"}
                  </button>
                </div>
              </div>
            )}
          </div>
        </div>
      </div>
    </div>
  );
}
