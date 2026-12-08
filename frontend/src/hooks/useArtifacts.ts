import { useCallback, useEffect, useState } from "react";
import { api } from "../lib/api";
import { downloadGoodJson } from "../lib/goodExport";
import type { ArtifactScanRequest, ScannedArtifact } from "../types/api";

export function upsertScannedArtifact(
  list: ScannedArtifact[],
  artifact: ScannedArtifact
): ScannedArtifact[] {
  return [artifact, ...list.filter((item) => item.id !== artifact.id)];
}

export function useArtifacts() {
  const [artifacts, setArtifacts] = useState<ScannedArtifact[]>([]);
  const [selectedId, setSelectedId] = useState<number | null>(null);
  const [loading, setLoading] = useState(true);
  const [scanning, setScanning] = useState(false);
  const [exporting, setExporting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [hotkeyLabel, setHotkeyLabel] = useState("F9");

  const loadHistory = useCallback(async () => {
    setLoading(true);
    try {
      const res = await api.getArtifactHistory(50, 0);
      setArtifacts(res.items);
      setSelectedId((prev) => {
        if (prev !== null && res.items.some((item) => item.id === prev)) {
          return prev;
        }
        return res.items[0]?.id ?? null;
      });
      setError(null);
    } catch (err) {
      setError(
        err instanceof Error ? err.message : "Failed to load artifact history."
      );
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    let active = true;

    async function bootstrap() {
      const [historyRes, configRes] = await Promise.allSettled([
        api.getArtifactHistory(50, 0),
        api.getArtifactConfig(),
      ]);

      if (!active) return;

      if (historyRes.status === "fulfilled") {
        const items = historyRes.value.items;
        setArtifacts(items);
        setSelectedId((prev) => {
          if (prev !== null && items.some((item) => item.id === prev)) {
            return prev;
          }
          return items[0]?.id ?? null;
        });
        setError(null);
      } else {
        setError(
          historyRes.reason instanceof Error
            ? historyRes.reason.message
            : "Failed to load artifact history."
        );
      }
      setLoading(false);

      if (
        configRes.status === "fulfilled" &&
        configRes.value.hotkey.trim().length > 0
      ) {
        setHotkeyLabel(configRes.value.hotkey.trim().toUpperCase());
      }
    }

    void bootstrap();
    return () => {
      active = false;
    };
  }, []);

  const handleWsArtifact = useCallback((artifact: ScannedArtifact) => {
    setArtifacts((prev) => upsertScannedArtifact(prev, artifact));
    setSelectedId(artifact.id);
    setError(null);
    setLoading(false);
  }, []);

  const handleWsArtifactError = useCallback((detail: string) => {
    setError(detail);
  }, []);

  const scanNow = useCallback(async (payload?: ArtifactScanRequest) => {
    setScanning(true);
    setError(null);
    try {
      const scanned = await api.scanArtifact(payload);
      setArtifacts((prev) => upsertScannedArtifact(prev, scanned));
      setSelectedId(scanned.id);
      setLoading(false);
      return scanned;
    } catch (err) {
      setError(
        err instanceof Error ? err.message : "Failed to scan artifact."
      );
      return null;
    } finally {
      setScanning(false);
    }
  }, []);

  const deleteItem = useCallback(async (artifactId: number) => {
    setError(null);
    try {
      await api.deleteArtifact(artifactId);
      setArtifacts((prev) => {
        const next = prev.filter((item) => item.id !== artifactId);
        setSelectedId((currentSelected) => {
          if (currentSelected === artifactId) {
            return next[0]?.id ?? null;
          }
          return currentSelected;
        });
        return next;
      });
    } catch (err) {
      setError(
        err instanceof Error ? err.message : "Failed to delete artifact."
      );
    }
  }, []);

  const clearHistory = useCallback(async () => {
    setError(null);
    try {
      await api.clearArtifactHistory();
      setArtifacts([]);
      setSelectedId(null);
    } catch (err) {
      setError(
        err instanceof Error ? err.message : "Failed to clear artifact history."
      );
    }
  }, []);

  const exportGood = useCallback(async () => {
    setExporting(true);
    setError(null);
    try {
      const data = await api.exportArtifactsGood();
      downloadGoodJson(data);
    } catch (err) {
      setError(
        err instanceof Error ? err.message : "Failed to export GOOD JSON."
      );
    } finally {
      setExporting(false);
    }
  }, []);

  const selectedArtifact =
    artifacts.find((item) => item.id === selectedId) ?? artifacts[0] ?? null;

  return {
    artifacts,
    selectedId,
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
