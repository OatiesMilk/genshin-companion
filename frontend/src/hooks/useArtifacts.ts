import { useCallback, useEffect, useRef, useState } from "react";
import { api } from "../lib/api";
import { downloadGoodJson } from "../lib/goodExport";
import type { ArtifactScanRequest, ScannedArtifact } from "../types/api";

type OperationError = {
  kind: "history" | "export";
  message: string;
};

export type ArtifactError =
  | OperationError
  | { kind: "scan"; message: string; operation: OperationError | null };

export function upsertScannedArtifact(
  list: ScannedArtifact[],
  artifact: ScannedArtifact
): ScannedArtifact[] {
  // SQLite allocates scan IDs in save order, before WebSocket and HTTP delivery.
  const next = list.filter((item) => item.id !== artifact.id);
  const index = next.findIndex((item) => item.id < artifact.id);
  next.splice(index < 0 ? next.length : index, 0, artifact);
  return next;
}

export function useArtifacts() {
  const [artifacts, setArtifacts] = useState<ScannedArtifact[]>([]);
  const [selection, setSelectedId] = useState<number | null>(null);
  const [loading, setLoading] = useState(true);
  const [scanning, setScanning] = useState(false);
  const [exporting, setExporting] = useState(false);
  const [operation, setOperation] = useState<OperationError | null>(null);
  const [scanError, setScanError] = useState<string | null>(null);
  const [hotkeyLabel, setHotkeyLabel] = useState("F9");
  const pendingHistory = useRef<Set<number> | null>(null);
  const latestScan = useRef(0);
  const removed = useRef(new Set<number>());
  const ignoreDeliveriesThrough = useRef(0);

  const loadHistory = useCallback(async () => {
    // Only IDs touched during this request take precedence over its snapshot.
    const changed = new Set<number>();
    pendingHistory.current = changed;
    setLoading(true);
    try {
      const { items } = await api.getArtifactHistory(50, 0);
      if (pendingHistory.current !== changed) return;
      for (const item of items) latestScan.current = Math.max(latestScan.current, item.id);
      setArtifacts((current) => {
        const snapshot = items.filter((item) => !changed.has(item.id));
        return current.filter((item) => changed.has(item.id)).reduce(upsertScannedArtifact, snapshot);
      });
      setOperation((current) => current?.kind === "history" ? null : current);
    } catch (err) {
      if (pendingHistory.current !== changed) return;
      setOperation({
        kind: "history",
        message: err instanceof Error ? err.message : "Failed to load artifact history.",
      });
    } finally {
      if (pendingHistory.current === changed) {
        pendingHistory.current = null;
        setLoading(false);
      }
    }
  }, []);

  useEffect(() => {
    let active = true;
    void loadHistory();
    void api.getArtifactConfig().then(({ hotkey }) => {
      if (active && hotkey.trim()) setHotkeyLabel(hotkey.trim().toUpperCase());
    }).catch(() => undefined);
    return () => {
      active = false;
      pendingHistory.current = null;
    };
  }, [loadHistory]);

  const handleWsArtifact = useCallback((artifact: ScannedArtifact) => {
    if (artifact.id <= ignoreDeliveriesThrough.current || removed.current.has(artifact.id)) return;
    pendingHistory.current?.add(artifact.id);
    setArtifacts((prev) => upsertScannedArtifact(prev, artifact));
    if (artifact.id <= latestScan.current) return;
    latestScan.current = artifact.id;
    setSelectedId(artifact.id);
    setScanError(null);
    setLoading(false);
  }, []);

  const handleWsArtifactError = useCallback((detail: string) => {
    setScanError(detail);
  }, []);

  const scanNow = useCallback(async (payload?: ArtifactScanRequest) => {
    setScanning(true);
    try {
      const scanned = await api.scanArtifact(payload);
      handleWsArtifact(scanned);
      return scanned;
    } catch (err) {
      setScanError(err instanceof Error ? err.message : "Failed to scan artifact.");
      return null;
    } finally {
      setScanning(false);
    }
  }, [handleWsArtifact]);

  const deleteItem = useCallback(async (artifactId: number) => {
    setOperation(null);
    try {
      await api.deleteArtifact(artifactId);
      pendingHistory.current?.add(artifactId);
      removed.current.add(artifactId);
      setArtifacts((prev) => prev.filter((item) => item.id !== artifactId));
      setSelectedId((id) => id === artifactId ? null : id);
      return true;
    } catch (err) {
      setOperation({
        kind: "history",
        message: err instanceof Error ? err.message : "Failed to delete artifact.",
      });
      return false;
    }
  }, []);

  const clearHistory = useCallback(async () => {
    setOperation(null);
    const atStart = latestScan.current;
    try {
      const deletedThrough = await api.clearArtifactHistory();
      const through = Math.max(atStart, deletedThrough ?? 0);
      pendingHistory.current = null;
      // Older servers omit the cutoff. Let the refresh decide which concurrent
      // scans survived, without letting their duplicate deliveries override it.
      ignoreDeliveriesThrough.current = Math.max(
        ignoreDeliveriesThrough.current, latestScan.current, through
      );
      removed.current.clear();
      setLoading(false);
      setArtifacts((items) => items.filter((item) => item.id > through));
      setSelectedId((id) => id !== null && id > through ? id : null);
      if (latestScan.current > atStart) void loadHistory();
      return true;
    } catch (err) {
      setOperation({
        kind: "history",
        message: err instanceof Error ? err.message : "Failed to clear artifact history.",
      });
      return false;
    }
  }, [loadHistory]);

  const exportGood = useCallback(async () => {
    setExporting(true);
    setOperation(null);
    try {
      const data = await api.exportArtifactsGood();
      downloadGoodJson(data);
    } catch (err) {
      setOperation({
        kind: "export",
        message: err instanceof Error ? err.message : "Failed to export GOOD JSON.",
      });
    } finally {
      setExporting(false);
    }
  }, []);

  const error: ArtifactError | null = scanError === null
    ? operation
    : { kind: "scan", message: scanError, operation };
  const selectedArtifact =
    artifacts.find((item) => item.id === selection) ?? artifacts[0] ?? null;

  return {
    artifacts,
    selectedId: selectedArtifact?.id ?? null,
    selectedArtifact,
    loading,
    scanning,
    exporting,
    error,
    hotkeyLabel,
    setSelectedId,
    loadHistory,
    scanNow,
    deleteItem,
    clearHistory,
    exportGood,
    handleWsArtifact,
    handleWsArtifactError,
  };
}
