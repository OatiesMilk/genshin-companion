import { useCallback, useEffect, useRef, useState } from "react";
import { api } from "../lib/api";
import type { MapAssetsStatusResponse } from "../types/api";

interface UseMapAssetsSyncOptions {
  onSynced?: () => void;
}

export function useMapAssetsSync({
  onSynced,
}: UseMapAssetsSyncOptions = {}) {
  const [mapAssetsStatus, setMapAssetsStatus] =
    useState<MapAssetsStatusResponse | null>(null);
  const statusEpochRef = useRef(0);
  const prevSyncStateRef = useRef<string | null>(null);
  const onSyncedRef = useRef(onSynced);
  onSyncedRef.current = onSynced;

  const commitMapAssetsStatus = useCallback(
    (next: MapAssetsStatusResponse) => {
      statusEpochRef.current += 1;
      const prevState = prevSyncStateRef.current;
      prevSyncStateRef.current = next.state;
      setMapAssetsStatus(next);

      if (prevState === "syncing" && next.state === "completed") {
        onSyncedRef.current?.();
      }
    },
    []
  );

  useEffect(() => {
    let cancelled = false;
    const startupEpoch = statusEpochRef.current;
    void api
      .getMapAssetsStatus(false)
      .then((status) => {
        if (cancelled || statusEpochRef.current !== startupEpoch) {
          return;
        }
        commitMapAssetsStatus(status);
      })
      .catch(() => {
        // Silent in background when offline or dev backend is unavailable
      });
    return () => {
      cancelled = true;
    };
  }, [commitMapAssetsStatus]);

  const mapSyncing = mapAssetsStatus?.state === "syncing";
  useEffect(() => {
    if (!mapSyncing) return;
    let cancelled = false;
    let pollInFlight = false;

    const timer = window.setInterval(() => {
      if (pollInFlight) return;
      pollInFlight = true;
      const pollEpoch = statusEpochRef.current;
      void api
        .getMapAssetsStatus(false)
        .then((status) => {
          if (cancelled || statusEpochRef.current !== pollEpoch) {
            return;
          }
          commitMapAssetsStatus(status);
        })
        .catch(() => {
          // Keep last status on transient poll failure
        })
        .finally(() => {
          pollInFlight = false;
        });
    }, 1000);

    return () => {
      cancelled = true;
      window.clearInterval(timer);
    };
  }, [mapSyncing, commitMapAssetsStatus]);

  return {
    mapAssetsStatus,
    updateMapAssetsStatus: commitMapAssetsStatus,
  };
}
