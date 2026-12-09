import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { api } from "../lib/api";
import { filterMapPins } from "../lib/mapCoords";
import type {
  MapConfigResponse,
  MapPinCreate,
  MapPinResponse,
  MapPinUpdate,
  MaterialNodeActionResponse,
  MaterialOverlayResponse,
  PinCategory,
  PlayerPosition,
  TrackerStatusResponse,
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

  const [trackerStatus, setTrackerStatus] =
    useState<TrackerStatusResponse | null>(null);
  const [mapConfig, setMapConfig] = useState<MapConfigResponse | null>(null);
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
  const onMaterialNodeChangedRef = useRef(onMaterialNodeChanged);
  onMaterialNodeChangedRef.current = onMaterialNodeChanged;

  const applyStatusUpdate = useCallback((status: TrackerStatusResponse) => {
    setTrackerStatus(status);
    if (status.last_position) {
      setPlayerPosition(status.last_position);
    }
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

  // Hydrate initial tracker status and map pins on mount
  useEffect(() => {
    let active = true;

    async function bootstrap() {
      const [statusRes, pinsRes, configRes] = await Promise.allSettled([
        api.getTrackerStatus(),
        api.getMapPins(),
        api.getMapConfig(),
      ]);

      if (!active) return;

      if (configRes.status === "fulfilled") {
        setMapConfig(configRes.value);
      }

      if (statusRes.status === "fulfilled") {
        applyStatusUpdate(statusRes.value);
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

  const startTracker = useCallback(async () => {
    setTrackerBusy(true);
    setError(null);
    try {
      const status = await api.startTracker({ region: "teyvat" });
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

  const showMaterialOnMap = useCallback(async (materialKey: string) => {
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
  }, []);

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

  const filteredPins = useMemo(
    () =>
      filterMapPins(pins, {
        category: categoryFilter,
        hideCollected,
        search: searchQuery,
      }),
    [pins, categoryFilter, hideCollected, searchQuery]
  );

  return {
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
