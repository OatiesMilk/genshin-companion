import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { api } from "../lib/api";
import { filterMapPins } from "../lib/mapCoords";
import {
  filterPinsForSubmap,
  isSubMapKey,
  resolveEffectiveFloorMode,
  type FloorViewOverride,
} from "../lib/submapHelpers";
import type {
  MapConfigResponse,
  MapPinCreate,
  MapPinResponse,
  MapPinUpdate,
  MaterialNodeActionResponse,
  MaterialOverlayResponse,
  PinCategory,
  PlayerPosition,
  SubMapInfo,
  SubMapKey,
  TrackerStatusResponse,
  UndergroundFloorOverlay,
} from "../types/api";
import type { WsConnectionState } from "./useWebSocket";

export function upsertMapPin(
  pins: MapPinResponse[],
  pin: MapPinResponse
): MapPinResponse[] {
  const exists = pins.some((item) => item.id === pin.id);
  if (exists) {
    return pins.map((item) => (item.id === pin.id ? pin : item));
  }
  return [...pins, pin];
}

export function removeMapPinById(
  pins: MapPinResponse[],
  pinId: number
): MapPinResponse[] {
  return pins.filter((item) => item.id !== pinId);
}

interface UseExplorationMapOptions {
  wsState: WsConnectionState;
  onMaterialNodeChanged?: (
    result: MaterialNodeActionResponse
  ) => void | Promise<void>;
}

export function useExplorationMap({
  wsState,
  onMaterialNodeChanged,
}: UseExplorationMapOptions) {
  const [pins, setPins] = useState<MapPinResponse[]>([]);
  const [pinsLoading, setPinsLoading] = useState(true);
  const [categoryFilter, setCategoryFilter] = useState<PinCategory | "all">(
    "all"
  );
  const [hideCollected, setHideCollected] = useState(false);
  const [searchQuery, setSearchQuery] = useState("");

  const [activeMapKey, setActiveMapKey] = useState<SubMapKey>("teyvat");
  const [submaps, setSubmaps] = useState<SubMapInfo[]>([]);
  const [undergroundFloors, setUndergroundFloors] = useState<
    UndergroundFloorOverlay[]
  >([]);
  const [manualFloorOverride, setManualFloorOverride] =
    useState<FloorViewOverride>(null);
  const [selectedFloorId, setSelectedFloorId] = useState<number | null>(null);

  const [trackerStatus, setTrackerStatus] =
    useState<TrackerStatusResponse | null>(null);
  const [mapConfig, setMapConfig] = useState<MapConfigResponse | null>(null);
  const [mapAssetRevision, setMapAssetRevision] = useState(0);
  const [trackerBusy, setTrackerBusy] = useState(false);
  const [playerPosition, setPlayerPosition] = useState<PlayerPosition | null>(
    null
  );
  const [autoFollow, setAutoFollow] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const [activeMaterialOverlay, setActiveMaterialOverlay] =
    useState<MaterialOverlayResponse | null>(null);
  const [materialOverlayLoading, setMaterialOverlayLoading] = useState(false);
  const [materialOverlayFocusSeq, setMaterialOverlayFocusSeq] = useState(0);

  const prevWsStateRef = useRef<WsConnectionState | null>(null);
  const activeMapKeyRef = useRef<SubMapKey>(activeMapKey);
  activeMapKeyRef.current = activeMapKey;
  const trackerStatusRef = useRef<TrackerStatusResponse | null>(trackerStatus);
  trackerStatusRef.current = trackerStatus;
  const selectSubmapSeqRef = useRef(0);
  const onMaterialNodeChangedRef = useRef(onMaterialNodeChanged);
  onMaterialNodeChangedRef.current = onMaterialNodeChanged;

  const applyStatusUpdate = useCallback((status: TrackerStatusResponse) => {
    setTrackerStatus(status);
    setPlayerPosition(status.last_position);
    if (status.last_error) {
      setError(status.last_error);
    } else if (status.running) {
      setError(null);
    }
  }, []);

  const refreshTrackerStatus = useCallback(async () => {
    try {
      const status = await api.getTrackerStatus();
      applyStatusUpdate(status);
    } catch (err) {
      setError(
        err instanceof Error
          ? err.message
          : "Failed to load minimap tracker status."
      );
    }
  }, [applyStatusUpdate]);

  const refreshPins = useCallback(async () => {
    setPinsLoading(true);
    try {
      const nextPins = await api.getMapPins();
      setPins(nextPins);
      setError(null);
    } catch (err) {
      setError(
        err instanceof Error ? err.message : "Failed to load map pins."
      );
    } finally {
      setPinsLoading(false);
    }
  }, []);

  // Hydrate initial tracker status, map pins, sub-maps, and underground floors on mount
  useEffect(() => {
    let active = true;

    async function bootstrap() {
      const [statusRes, pinsRes, configRes, submapsRes, floorsRes] =
        await Promise.allSettled([
          api.getTrackerStatus(),
          api.getMapPins(),
          api.getMapConfig(),
          api.getSubmaps(),
          api.getUndergroundFloors("teyvat"),
        ]);

      if (!active) return;

      if (submapsRes.status === "fulfilled") {
        setSubmaps(submapsRes.value);
      }

      if (floorsRes.status === "fulfilled") {
        setUndergroundFloors(floorsRes.value.floors);
      }

      if (configRes.status === "fulfilled") {
        setMapConfig(configRes.value);
      }

      if (statusRes.status === "fulfilled") {
        applyStatusUpdate(statusRes.value);
        const backendMapKey = statusRes.value.active_map_key;
        if (
          statusRes.value.running &&
          isSubMapKey(backendMapKey) &&
          backendMapKey !== "teyvat"
        ) {
          activeMapKeyRef.current = backendMapKey;
          setActiveMapKey(backendMapKey);
          try {
            const submapConfig = await api.getSubmapConfig(backendMapKey);
            if (active && activeMapKeyRef.current === backendMapKey) {
              setMapConfig(submapConfig);
            }
          } catch {
            // Keep fallback config if sub-map config fetch fails
          }
        }
      } else {
        setError(
          statusRes.reason instanceof Error
            ? statusRes.reason.message
            : "Failed to load minimap tracker status."
        );
      }

      if (pinsRes.status === "fulfilled") {
        setPins(pinsRes.value);
      } else if (statusRes.status === "fulfilled") {
        setError(
          pinsRes.reason instanceof Error
            ? pinsRes.reason.message
            : "Failed to load map pins."
        );
      }
      setPinsLoading(false);
    }

    void bootstrap();
    return () => {
      active = false;
    };
  }, [applyStatusUpdate]);

  // Re-fetch tracker status whenever WebSocket transitions to "live"
  useEffect(() => {
    const prev = prevWsStateRef.current;
    prevWsStateRef.current = wsState;
    if (prev !== null && prev !== "live" && wsState === "live") {
      void refreshTrackerStatus();
    }
  }, [wsState, refreshTrackerStatus]);

  const handleWsPlayerPosition = useCallback((position: PlayerPosition) => {
    setPlayerPosition(position);
  }, []);

  const handleWsTrackerStatus = useCallback(
    (status: TrackerStatusResponse) => {
      applyStatusUpdate(status);
    },
    [applyStatusUpdate]
  );

  const selectSubmap = useCallback(async (mapKey: SubMapKey) => {
    const seq = ++selectSubmapSeqRef.current;
    setError(null);
    const currentStatus = trackerStatusRef.current;

    if (currentStatus?.running) {
      setTrackerBusy(true);
      try {
        const nextStatus = await api.switchTrackerMap(mapKey);
        if (seq !== selectSubmapSeqRef.current) {
          return false;
        }
        const syncedMapKey = isSubMapKey(nextStatus.active_map_key)
          ? nextStatus.active_map_key
          : mapKey;
        activeMapKeyRef.current = syncedMapKey;
        setTrackerStatus(nextStatus);
        setPlayerPosition(null);
        setActiveMapKey(syncedMapKey);
        setMapConfig(null);
        setManualFloorOverride(null);
        setSelectedFloorId(null);
        if (syncedMapKey !== "teyvat") {
          setActiveMaterialOverlay(null);
        }
        try {
          const nextConfig = await api.getSubmapConfig(syncedMapKey);
          if (seq === selectSubmapSeqRef.current) {
            setMapConfig(nextConfig);
          }
          return true;
        } catch (err) {
          if (seq === selectSubmapSeqRef.current) {
            setMapConfig(null);
            setError(
              err instanceof Error
                ? err.message
                : `Failed to load map config for ${syncedMapKey}.`
            );
          }
          return false;
        }
      } catch (err) {
        if (seq === selectSubmapSeqRef.current) {
          setError(
            err instanceof Error
              ? err.message
              : `Failed to switch minimap tracker to ${mapKey}.`
          );
          const syncedRunningKey = currentStatus.active_map_key;
          if (isSubMapKey(syncedRunningKey)) {
            activeMapKeyRef.current = syncedRunningKey;
            setActiveMapKey(syncedRunningKey);
          }
        }
        return false;
      } finally {
        setTrackerBusy(false);
      }
    }

    activeMapKeyRef.current = mapKey;
    setActiveMapKey(mapKey);
    setMapConfig(null);
    setManualFloorOverride(null);
    setSelectedFloorId(null);
    setPlayerPosition((prev) => (prev?.region === mapKey ? prev : null));
    if (mapKey !== "teyvat") {
      setActiveMaterialOverlay(null);
    }

    try {
      const nextConfig = await api.getSubmapConfig(mapKey);
      if (seq === selectSubmapSeqRef.current) {
        setMapConfig(nextConfig);
      }
    } catch (err) {
      if (seq === selectSubmapSeqRef.current) {
        setError(
          err instanceof Error
            ? err.message
            : `Failed to load map config for ${mapKey}.`
        );
      }
    }

    try {
      const nextStatus = await api.switchTrackerMap(mapKey);
      if (seq === selectSubmapSeqRef.current) {
        setTrackerStatus(nextStatus);
      }
    } catch {
      // Ignore non-fatal idle backend region sync errors
    }

    return true;
  }, []);

  const startTracker = useCallback(async () => {
    setTrackerBusy(true);
    setError(null);
    try {
      const status = await api.startTracker({
        region: activeMapKeyRef.current,
      });
      applyStatusUpdate(status);
      return status;
    } catch (err) {
      setError(
        err instanceof Error ? err.message : "Failed to start minimap tracker."
      );
      return null;
    } finally {
      setTrackerBusy(false);
    }
  }, [applyStatusUpdate]);

  const stopTracker = useCallback(async () => {
    setTrackerBusy(true);
    setError(null);
    try {
      const status = await api.stopTracker();
      applyStatusUpdate(status);
      return status;
    } catch (err) {
      setError(
        err instanceof Error ? err.message : "Failed to stop minimap tracker."
      );
      return null;
    } finally {
      setTrackerBusy(false);
    }
  }, [applyStatusUpdate]);

  const toggleTracker = useCallback(async () => {
    if (trackerStatus?.running) {
      return stopTracker();
    }
    return startTracker();
  }, [trackerStatus?.running, startTracker, stopTracker]);

  const createPin = useCallback(async (payload: MapPinCreate) => {
    setError(null);
    try {
      const created = await api.createMapPin(payload);
      setPins((prev) => upsertMapPin(prev, created));
      return created;
    } catch (err) {
      const message =
        err instanceof Error ? err.message : "Failed to create map pin.";
      setError(message);
      throw err;
    }
  }, []);

  const updatePin = useCallback(
    async (pinId: number, payload: MapPinUpdate) => {
      setError(null);
      try {
        const updated = await api.updateMapPin(pinId, payload);
        setPins((prev) => upsertMapPin(prev, updated));
        return updated;
      } catch (err) {
        setError(
          err instanceof Error ? err.message : "Failed to update map pin."
        );
        return null;
      }
    },
    []
  );

  const togglePinCollected = useCallback(
    async (pin: MapPinResponse) => {
      return updatePin(pin.id, { collected: !pin.collected });
    },
    [updatePin]
  );

  const deletePin = useCallback(async (pinId: number) => {
    setError(null);
    try {
      await api.deleteMapPin(pinId);
      setPins((prev) => removeMapPinById(prev, pinId));
      return true;
    } catch (err) {
      setError(
        err instanceof Error ? err.message : "Failed to delete map pin."
      );
      return false;
    }
  }, []);

  const dismissError = useCallback(() => {
    setError(null);
  }, []);

  const showMaterialOnMap = useCallback(
    async (materialKey: string) => {
      if (activeMapKeyRef.current !== "teyvat") {
        const switched = await selectSubmap("teyvat");
        if (!switched) {
          return null;
        }
      }
      setAutoFollow(false);
      setMaterialOverlayLoading(true);
      setError(null);
      try {
        const overlay = await api.getMaterialOverlay(materialKey);
        setActiveMaterialOverlay(overlay);
        setMaterialOverlayFocusSeq((seq) => seq + 1);
        return overlay;
      } catch (err) {
        setError(
          err instanceof Error
            ? err.message
            : "Failed to load material overlay."
        );
        return null;
      } finally {
        setMaterialOverlayLoading(false);
      }
    },
    [selectSubmap]
  );

  const refreshMaterialOverlay = useCallback(async (materialKey: string) => {
    try {
      const overlay = await api.getMaterialOverlay(materialKey);
      setActiveMaterialOverlay((prev) =>
        prev && prev.material_key === overlay.material_key ? overlay : prev
      );
      return overlay;
    } catch (err) {
      setError(
        err instanceof Error
          ? err.message
          : "Failed to refresh material overlay."
      );
      return null;
    }
  }, []);

  const clearMaterialOverlay = useCallback(() => {
    setActiveMaterialOverlay(null);
  }, []);

  const collectMaterialNode = useCallback(
    async (materialKey: string, nodeId: string) => {
      setError(null);
      try {
        const res = await api.collectMaterialNode(materialKey, nodeId);
        setActiveMaterialOverlay(res.overlay);
        await onMaterialNodeChangedRef.current?.(res);
        return res;
      } catch (err) {
        setError(
          err instanceof Error
            ? err.message
            : "Failed to mark material node collected."
        );
        return null;
      }
    },
    []
  );

  const uncollectMaterialNode = useCallback(
    async (materialKey: string, nodeId: string) => {
      setError(null);
      try {
        const res = await api.uncollectMaterialNode(materialKey, nodeId);
        setActiveMaterialOverlay(res.overlay);
        await onMaterialNodeChangedRef.current?.(res);
        return res;
      } catch (err) {
        setError(
          err instanceof Error
            ? err.message
            : "Failed to uncollect material node."
        );
        return null;
      }
    },
    []
  );

  const trackerAction = useCallback(async (action: "sync" | number | null) => {
    setTrackerBusy(true);
    setError(null);
    try {
      const status = await (action === "sync" ? api.quickSync() : api.setFloorLock(action));
      applyStatusUpdate(status);
      if (action !== "sync") {
        setSelectedFloorId(null);
        setManualFloorOverride(null);
      }
      return true;
    } catch (err) {
      setError(err instanceof Error ? err.message : "Tracker update failed.");
      return false;
    } finally {
      setTrackerBusy(false);
    }
  }, [applyStatusUpdate]);

  const lockedId = trackerStatus?.locked_floor_id ?? null;
  const detectedUnderground =
    activeMapKey === "teyvat" &&
    playerPosition?.region === "teyvat" &&
    Boolean(playerPosition.is_underground);

  const effectiveFloorMode = lockedId !== null ? "underground" : resolveEffectiveFloorMode(
    manualFloorOverride,
    detectedUnderground
  );

  const activeFloorId = lockedId ?? (
    activeMapKey === "teyvat" && playerPosition?.region === "teyvat"
      ? (playerPosition.active_floor_id ?? null)
      : null);

  const activeFloorName =
    activeMapKey === "teyvat" && playerPosition?.region === "teyvat"
      ? (playerPosition.active_floor_name ?? null)
      : null;

  const refreshMapAssets = useCallback(async () => {
    const currentKey = activeMapKeyRef.current;
    const [configRes, submapsRes, floorsRes] = await Promise.allSettled([
      api.getSubmapConfig(currentKey),
      api.getSubmaps(),
      api.getUndergroundFloors("teyvat"),
    ]);
    if (submapsRes.status === "fulfilled") {
      setSubmaps(submapsRes.value);
    }
    if (floorsRes.status === "fulfilled") {
      setUndergroundFloors(floorsRes.value.floors);
    }
    if (
      configRes.status === "fulfilled" &&
      activeMapKeyRef.current === currentKey
    ) {
      setMapConfig(configRes.value);
    }
    setMapAssetRevision((prev) => prev + 1);
  }, []);

  const filteredPins = useMemo(
    () =>
      filterMapPins(filterPinsForSubmap(pins, activeMapKey), {
        category: categoryFilter,
        hideCollected,
        search: searchQuery,
      }),
    [pins, activeMapKey, categoryFilter, hideCollected, searchQuery]
  );

  return {
    activeMapKey,
    submaps,
    selectSubmap,
    undergroundFloors,
    manualFloorOverride,
    setManualFloorOverride,
    detectedUnderground,
    effectiveFloorMode,
    selectedFloorId: lockedId ?? selectedFloorId,
    setSelectedFloorId,
    trackerAction,
    activeFloorId,
    activeFloorName,
    pins,
    filteredPins,
    pinsLoading,
    categoryFilter,
    setCategoryFilter,
    hideCollected,
    setHideCollected,
    searchQuery,
    setSearchQuery,
    trackerStatus,
    mapConfig,
    mapAssetRevision,
    refreshMapAssets,
    trackerBusy,
    playerPosition,
    autoFollow,
    setAutoFollow,
    error,
    dismissError,
    refreshPins,
    refreshTrackerStatus,
    startTracker,
    stopTracker,
    toggleTracker,
    createPin,
    updatePin,
    togglePinCollected,
    deletePin,
    activeMaterialOverlay,
    materialOverlayLoading,
    materialOverlayFocusSeq,
    showMaterialOnMap,
    refreshMaterialOverlay,
    clearMaterialOverlay,
    collectMaterialNode,
    uncollectMaterialNode,
    handleWsPlayerPosition,
    handleWsTrackerStatus,
  };
}
