import "leaflet/dist/leaflet.css";

import L from "leaflet";
import {
  AlertTriangle,
  CheckCircle2,
  ChevronDown,
  Clock,
  Compass,
  Crosshair,
  Eye,
  EyeOff,
  Flower2,
  Layers,
  LocateFixed,
  MapPin,
  Minus,
  Navigation,
  Play,
  Plus,
  RefreshCw,
  Search,
  ShieldCheck,
  Skull,
  Square,
  Trash2,
  X,
} from "lucide-react";
import {
  useEffect,
  useMemo,
  useRef,
  useState,
  type FormEvent,
} from "react";
import { createPortal } from "react-dom";
import type { WsConnectionState } from "../hooks/useWebSocket";
import { api } from "../lib/api";
import {
  inferRegionFromWorld,
  latLngToWorld,
  MAP_BOUNDS,
  MAX_BOUNDS,
  normalizeAngle,
  TEYVAT_REGIONS,
  worldToLatLng,
} from "../lib/mapCoords";
import { getOverlayRemainingSummary } from "../lib/m4Helpers";
import { formatDurationDHMS, getRemainingSecondsToIso } from "../lib/resin";
import {
  findNearbyUndergroundFloors,
  findVisibleUndergroundFloors,
  getSubmapDisplayMeta,
  isMapConfigForActiveSubmap,
  shouldShowPlayerOnSubmap,
  SUBMAP_ORDER,
  type EffectiveFloorMode,
  type FloorViewOverride,
} from "../lib/submapHelpers";
import { createTeyvatGridLayer } from "../lib/teyvatTiles";
import type {
  ExplorationLayerKey,
  ExplorationLayerNode,
  ExplorationLayerResponse,
  ExplorationLayerSummary,
  MapConfigResponse,
  MapPinCreate,
  MapPinResponse,
  MapPinUpdate,
  MaterialCategoryType,
  MaterialNodeActionResponse,
  MaterialOverlayResponse,
  MaterialSpawnNode,
  PinCategory,
  PlayerPosition,
  SubMapInfo,
  SubMapKey,
  TrackerStatusResponse,
  UndergroundFloorOverlay,
} from "../types/api";

interface ExplorationMapProps {
  sidebarCollapsed: boolean;
  wsState: WsConnectionState;
  serverDay?: string;
  serverTimezone?: string;
  activeMapKey?: SubMapKey;
  submaps?: SubMapInfo[];
  onSelectSubmap?: (mapKey: SubMapKey) => Promise<boolean> | void;
  undergroundFloors?: UndergroundFloorOverlay[];
  manualFloorOverride?: FloorViewOverride;
  onManualFloorOverrideChange?: (override: FloorViewOverride) => void;
  detectedUnderground?: boolean;
  effectiveFloorMode?: EffectiveFloorMode;
  selectedFloorId?: number | null;
  onSelectedFloorIdChange?: (floorId: number | null) => void;
  activeFloorId?: number | null;
  activeFloorName?: string | null;
  pins: MapPinResponse[];
  filteredPins: MapPinResponse[];
  pinsLoading: boolean;
  categoryFilter: PinCategory | "all";
  onCategoryFilterChange: (category: PinCategory | "all") => void;
  hideCollected: boolean;
  onHideCollectedChange: (hide: boolean) => void;
  searchQuery: string;
  onSearchQueryChange: (query: string) => void;
  trackerStatus: TrackerStatusResponse | null;
  mapConfig?: MapConfigResponse | null;
  trackerBusy: boolean;
  playerPosition: PlayerPosition | null;
  autoFollow: boolean;
  onAutoFollowChange: (enabled: boolean) => void;
  error: string | null;
  onDismissError: () => void;
  onToggleTracker: () => Promise<TrackerStatusResponse | null>;
  onCreatePin: (payload: MapPinCreate) => Promise<MapPinResponse>;
  onUpdatePin?: (
    pinId: number,
    payload: MapPinUpdate
  ) => Promise<MapPinResponse | null>;
  onTogglePinCollected: (pin: MapPinResponse) => Promise<MapPinResponse | null>;
  onDeletePin: (pinId: number) => Promise<boolean>;
  nowMs?: number;
  activeMaterialOverlay?: MaterialOverlayResponse | null;
  materialOverlayLoading?: boolean;
  materialOverlayFocusSeq?: number;
  onClearMaterialOverlay?: () => void;
  onCollectMaterialNode?: (
    materialKey: string,
    nodeId: string
  ) => Promise<MaterialNodeActionResponse | null>;
  onUncollectMaterialNode?: (
    materialKey: string,
    nodeId: string
  ) => Promise<MaterialNodeActionResponse | null>;
}

interface PinCategoryStyle {
  label: string;
  shortLabel: string;
  color: string;
  ring: string;
  badgeClass: string;
}

const EXPLORATION_LAYER_STYLE: Record<
  ExplorationLayerKey,
  {
    color: string;
    radius: number;
    shortLabel: string;
    subtypes: Array<{ value: string; label: string }>;
  }
> = {
  waypoints: {
    color: "#4CC2F1",
    radius: 5,
    shortLabel: "Waypoints",
    subtypes: [
      { value: "Teleport Waypoint", label: "Teleport Waypoint" },
      { value: "Statue of The Seven", label: "Statue of The Seven" },
    ],
  },
  domains: {
    color: "#818CF8",
    radius: 6,
    shortLabel: "Domains",
    subtypes: [{ value: "Domain", label: "Domain" }],
  },
  oculi: {
    color: "#74C2A8",
    radius: 5.5,
    shortLabel: "Oculi",
    subtypes: [
      { value: "Anemoculus", label: "Anemoculus" },
      { value: "Geoculus", label: "Geoculus" },
      { value: "Electroculus", label: "Electroculus" },
      { value: "Dendroculus", label: "Dendroculus" },
      { value: "Hydroculus", label: "Hydroculus" },
      { value: "Pyroculus", label: "Pyroculus" },
      { value: "Lunoculus", label: "Lunoculus (Nod-Krai)" },
      { value: "Cryoculus", label: "Cryoculus (Snezhnaya)" },
    ],
  },
  shrines: {
    color: "#D4AF37",
    radius: 6,
    shortLabel: "Shrines",
    subtypes: [
      { value: "Mondstadt Shrine of Depths", label: "Mondstadt" },
      { value: "Liyue Shrine of Depths", label: "Liyue" },
      { value: "Inazuma Shrine of Depths", label: "Inazuma" },
      { value: "Sumeru Shrine of Depths", label: "Sumeru" },
      { value: "Fontaine Shrine of Depths", label: "Fontaine" },
      { value: "Natlan Shrines of Depths", label: "Natlan" },
      { value: "Borderland Shrine of Depths", label: "Nod-Krai" },
      { value: "Snezhnaya Shrine of Depths", label: "Snezhnaya" },
    ],
  },
  chests: {
    color: "#F59E0B",
    radius: 4.5,
    shortLabel: "Chests",
    subtypes: [
      { value: "Common Chest", label: "Common" },
      { value: "Exquisite Chest", label: "Exquisite" },
      { value: "Precious Chest", label: "Precious" },
      { value: "Luxurious Chest", label: "Luxurious" },
      { value: "Remarkable Chest", label: "Remarkable" },
    ],
  },
  collectibles: {
    color: "#38BDF8",
    radius: 5.5,
    shortLabel: "Collectibles",
    subtypes: [
      { value: "Key Sigil I", label: "Key Sigil I" },
      { value: "Key Sigil II", label: "Key Sigil II" },
      { value: "Key Sigil III", label: "Key Sigil III" },
      { value: "Key Sigil IV", label: "Key Sigil IV" },
      { value: "Key Sigil V", label: "Key Sigil V" },
      { value: "Lumenspar", label: "Lumenspar" },
    ],
  },
};

function createEmptyEnabledSubtypes(): Record<ExplorationLayerKey, string[]> {
  return {
    waypoints: [],
    domains: [],
    oculi: [],
    shrines: [],
    chests: [],
    collectibles: [],
  };
}

const PIN_CATEGORY_STYLES: Record<PinCategory, PinCategoryStyle> = {
  waypoint: {
    label: "Waypoints",
    shortLabel: "Waypoint",
    color: "#4CC2F1",
    ring: "rgba(76, 194, 241, 0.35)",
    badgeClass: "bg-sky-500/15 text-sky-300 border-sky-500/35",
  },
  oculus: {
    label: "Oculi",
    shortLabel: "Oculus",
    color: "#34D399",
    ring: "rgba(52, 211, 153, 0.35)",
    badgeClass: "bg-emerald-500/15 text-emerald-300 border-emerald-500/35",
  },
  chest: {
    label: "Chests",
    shortLabel: "Chest",
    color: "#F0C75E",
    ring: "rgba(240, 199, 94, 0.35)",
    badgeClass: "bg-[#D4AF37]/15 text-[#F0C75E] border-[#D4AF37]/35",
  },
  specialty: {
    label: "Specialties",
    shortLabel: "Specialty",
    color: "#A78BFA",
    ring: "rgba(167, 139, 250, 0.35)",
    badgeClass: "bg-violet-500/15 text-violet-300 border-violet-500/35",
  },
  boss: {
    label: "Bosses",
    shortLabel: "Boss",
    color: "#F87171",
    ring: "rgba(248, 113, 113, 0.35)",
    badgeClass: "bg-rose-500/15 text-rose-300 border-rose-500/35",
  },
  domain: {
    label: "Domains",
    shortLabel: "Domain",
    color: "#60A5FA",
    ring: "rgba(96, 165, 250, 0.35)",
    badgeClass: "bg-blue-500/15 text-blue-300 border-blue-500/35",
  },
  custom: {
    label: "Custom",
    shortLabel: "Custom",
    color: "#FBBF24",
    ring: "rgba(251, 191, 36, 0.35)",
    badgeClass: "bg-amber-500/15 text-amber-300 border-amber-500/35",
  },
};

const CATEGORY_FILTER_ORDER: (PinCategory | "all")[] = [
  "all",
  "waypoint",
  "oculus",
  "chest",
  "specialty",
  "boss",
  "domain",
  "custom",
];

function buildPinIconHtml(pin: MapPinResponse): string {
  const style = PIN_CATEGORY_STYLES[pin.category];
  const opacity = pin.collected ? "0.45" : "1";
  const routeBadge =
    pin.route_order !== null && Number.isFinite(pin.route_order)
      ? `<span style="position:absolute;top:-6px;right:-7px;min-width:15px;height:15px;padding:0 3px;border-radius:9999px;background:#0B101B;border:1px solid ${style.color};color:#F0C75E;font-size:9px;font-weight:700;display:flex;align-items:center;justify-content:center;line-height:1;">${pin.route_order}</span>`
      : "";
  const collectedBadge = pin.collected
    ? `<span style="position:absolute;bottom:-4px;right:-4px;width:12px;height:12px;border-radius:9999px;background:#10B981;border:1.5px solid #0B101B;color:#0B101B;font-size:8px;font-weight:900;display:flex;align-items:center;justify-content:center;line-height:1;">✓</span>`
    : "";

  return `
    <div style="position:relative;width:24px;height:24px;display:flex;align-items:center;justify-content:center;opacity:${opacity};">
      <div style="width:20px;height:20px;border-radius:9999px;background:#111827;border:2px solid ${style.color};box-shadow:0 0 10px ${style.ring};display:flex;align-items:center;justify-content:center;">
        <div style="width:7px;height:7px;border-radius:9999px;background:${style.color};"></div>
      </div>
      ${routeBadge}
      ${collectedBadge}
    </div>
  `;
}

function buildMaterialNodeIconHtml(
  node: MaterialSpawnNode,
  category: MaterialCategoryType
): string {
  const isBoss = category === "world_boss";
  const primaryColor = isBoss ? "#EF7938" : "#F0C75E";
  const innerColor = isBoss ? "#EF7938" : "#A5C83B";
  const ringColor = isBoss
    ? "rgba(239, 121, 56, 0.55)"
    : "rgba(240, 199, 94, 0.55)";
  const opacity = node.collected ? "0.45" : "1";
  const size = isBoss ? 30 : 26;
  const outerRing = !node.collected
    ? `<div style="position:absolute;inset:-3px;border-radius:9999px;border:1.5px solid ${ringColor};background:${isBoss ? "rgba(239,121,56,0.14)" : "rgba(240,199,94,0.14)"};"></div>`
    : "";
  const collectedBadge = node.collected
    ? `<span style="position:absolute;bottom:-4px;right:-4px;width:13px;height:13px;border-radius:9999px;background:#10B981;border:1.5px solid #0B101B;color:#0B101B;font-size:8px;font-weight:900;display:flex;align-items:center;justify-content:center;line-height:1;">✓</span>`
    : "";

  return `
    <div style="position:relative;width:${size}px;height:${size}px;display:flex;align-items:center;justify-content:center;opacity:${opacity};">
      ${outerRing}
      <div style="position:relative;width:${size - 4}px;height:${size - 4}px;border-radius:9999px;background:#0B101B;border:2.5px solid ${primaryColor};box-shadow:0 0 12px ${ringColor};display:flex;align-items:center;justify-content:center;">
        <div style="width:9px;height:9px;border-radius:9999px;background:${innerColor};"></div>
      </div>
      ${collectedBadge}
    </div>
  `;
}

function buildPlayerIconHtml(
  angle: number,
  running: boolean,
  stale: boolean
): string {
  const safeAngle = normalizeAngle(angle);
  const pulseRing =
    running && !stale
      ? `<div style="position:absolute;inset:2px;border-radius:9999px;border:1.5px solid rgba(76,194,241,0.55);background:rgba(76,194,241,0.12);"></div>`
      : stale
        ? `<div style="position:absolute;inset:2px;border-radius:9999px;border:1.5px dashed rgba(244,63,94,0.65);background:rgba(244,63,94,0.12);"></div>`
        : "";
  const opacity = stale ? "0.45" : "1";

  return `
    <div style="position:relative;width:36px;height:36px;display:flex;align-items:center;justify-content:center;opacity:${opacity};">
      ${pulseRing}
      <div class="teyvat-player-arrow" style="width:28px;height:28px;display:flex;align-items:center;justify-content:center;transform:rotate(${safeAngle}deg);transform-origin:center center;transition:transform 80ms linear;">
        <svg viewBox="0 0 32 32" width="26" height="26" aria-hidden="true" style="filter:drop-shadow(0 0 6px rgba(240,199,94,0.65));">
          <polygon points="16,3 26,26 16,21 6,26" fill="#F0C75E" stroke="#0B101B" stroke-width="2" stroke-linejoin="round" />
          <polygon points="16,6 21,21 16,18.5" fill="#4CC2F1" opacity="0.85" />
        </svg>
      </div>
    </div>
  `;
}

interface PendingPinDraft {
  x: number;
  y: number;
  title: string;
  category: PinCategory;
  region: string;
  notes: string;
  routeOrder: string;
}

export function ExplorationMap({
  sidebarCollapsed,
  wsState,
  serverDay,
  serverTimezone,
  activeMapKey = "teyvat",
  submaps = [],
  onSelectSubmap,
  undergroundFloors = [],
  manualFloorOverride = null,
  onManualFloorOverrideChange,
  detectedUnderground = false,
  effectiveFloorMode = "surface",
  selectedFloorId = null,
  onSelectedFloorIdChange,
  activeFloorId = null,
  activeFloorName = null,
  pins,
  filteredPins,
  pinsLoading,
  categoryFilter,
  onCategoryFilterChange,
  hideCollected,
  onHideCollectedChange,
  searchQuery,
  onSearchQueryChange,
  trackerStatus,
  mapConfig,
  trackerBusy,
  playerPosition,
  autoFollow,
  onAutoFollowChange,
  error,
  onDismissError,
  onToggleTracker,
  onCreatePin,
  onUpdatePin,
  onTogglePinCollected,
  onDeletePin,
  nowMs,
  activeMaterialOverlay = null,
  materialOverlayLoading = false,
  materialOverlayFocusSeq = 0,
  onClearMaterialOverlay,
  onCollectMaterialNode,
  onUncollectMaterialNode,
}: ExplorationMapProps) {
  const containerRef = useRef<HTMLDivElement | null>(null);
  const mapRef = useRef<L.Map | null>(null);
  const gridLayerRef = useRef<L.GridLayer | null>(null);
  const referenceOverlayRef = useRef<L.ImageOverlay | null>(null);
  const hdTileLayerRef = useRef<L.TileLayer | null>(null);
  const undergroundLayerRef = useRef<L.LayerGroup | null>(null);
  const undergroundOverlayCacheRef = useRef<
    Map<number, { imageUrl: string; overlay: L.ImageOverlay }>
  >(new Map());
  const pinsLayerRef = useRef<L.LayerGroup | null>(null);
  const materialLayerRef = useRef<L.LayerGroup | null>(null);
  const explorationLayerRef = useRef<L.LayerGroup | null>(null);
  const explorationCanvasRef = useRef<L.Canvas | null>(null);
  const playerMarkerRef = useRef<L.Marker | null>(null);
  const popupRef = useRef<L.Popup | null>(null);
  const popupDomRef = useRef<HTMLDivElement | null>(null);
  const prevPlayerVisualKeyRef = useRef<string | null>(null);
  const lastFittedOverlayKeyRef = useRef<string | null>(null);
  const prevActiveMapKeyRef = useRef<SubMapKey>(activeMapKey);
  const prevFocusedFloorIdRef = useRef<number | null>(null);

  const [selectedPinId, setSelectedPinId] = useState<number | null>(null);
  const [selectedMaterialNodeId, setSelectedMaterialNodeId] = useState<
    string | null
  >(null);
  const [routeOrderDraft, setRouteOrderDraft] = useState<string>("");
  const [addPinMode, setAddPinMode] = useState(false);
  const [pendingPinDraft, setPendingPinDraft] =
    useState<PendingPinDraft | null>(null);
  const [creatingPin, setCreatingPin] = useState(false);
  const [pinActionBusyId, setPinActionBusyId] = useState<number | null>(null);
  const [materialNodeBusyId, setMaterialNodeBusyId] = useState<string | null>(
    null
  );
  const [layerSummaries, setLayerSummaries] = useState<
    ExplorationLayerSummary[]
  >([]);
  const [enabledSubtypes, setEnabledSubtypes] = useState<
    Record<ExplorationLayerKey, string[]>
  >(() => createEmptyEnabledSubtypes());
  const [viewportWorldBounds, setViewportWorldBounds] = useState<
    [number, number, number, number] | null
  >(null);
  const [showMyPins, setShowMyPins] = useState(true);
  const [openDropdown, setOpenDropdown] = useState<
    ExplorationLayerKey | "my_pins" | null
  >(null);
  const filterBarRef = useRef<HTMLDivElement | null>(null);
  const [loadedLayers, setLoadedLayers] = useState<
    Partial<Record<ExplorationLayerKey, ExplorationLayerResponse>>
  >({});
  const [loadingLayerKeys, setLoadingLayerKeys] = useState<
    Partial<Record<ExplorationLayerKey, boolean>>
  >({});
  const [selectedExplorationRef, setSelectedExplorationRef] = useState<{
    layerKey: ExplorationLayerKey;
    nodeId: string;
  } | null>(null);
  const [explorationNodeBusyId, setExplorationNodeBusyId] = useState<
    string | null
  >(null);
  const [resyncBusy, setResyncBusy] = useState(false);

  const addPinModeRef = useRef(addPinMode);
  const autoFollowRef = useRef(autoFollow);
  const playerPositionRef = useRef(playerPosition);
  const activeMapKeyRef = useRef(activeMapKey);
  const effectiveFloorModeRef = useRef(effectiveFloorMode);
  const onAutoFollowChangeRef = useRef(onAutoFollowChange);

  addPinModeRef.current = addPinMode;
  autoFollowRef.current = autoFollow;
  playerPositionRef.current = playerPosition;
  activeMapKeyRef.current = activeMapKey;
  effectiveFloorModeRef.current = effectiveFloorMode;
  onAutoFollowChangeRef.current = onAutoFollowChange;

  const selectedPin = useMemo(
    () => pins.find((item) => item.id === selectedPinId) ?? null,
    [pins, selectedPinId]
  );

  const selectedMaterialNode = useMemo(
    () =>
      activeMaterialOverlay?.nodes.find(
        (node) => node.node_id === selectedMaterialNodeId
      ) ?? null,
    [activeMaterialOverlay, selectedMaterialNodeId]
  );

  const selectedExplorationNode = useMemo<ExplorationLayerNode | null>(() => {
    if (!selectedExplorationRef) return null;
    const layer = loadedLayers[selectedExplorationRef.layerKey];
    if (!layer) return null;
    return (
      layer.nodes.find((n) => n.node_id === selectedExplorationRef.nodeId) ??
      null
    );
  }, [loadedLayers, selectedExplorationRef]);

  // Fetch exploration layer summaries whenever activeMapKey changes and reset per-submap layer UI state
  useEffect(() => {
    let active = true;
    const isSwitch = prevActiveMapKeyRef.current !== activeMapKey;
    prevActiveMapKeyRef.current = activeMapKey;

    setEnabledSubtypes(createEmptyEnabledSubtypes());
    setLoadedLayers({});
    setLoadingLayerKeys({});
    setOpenDropdown(null);
    setSelectedExplorationRef(null);

    if (isSwitch) {
      setAddPinMode(false);
      setPendingPinDraft(null);
      setSelectedPinId(null);
      setSelectedMaterialNodeId(null);
      prevFocusedFloorIdRef.current = null;
      mapRef.current?.closePopup();
      mapRef.current?.setView([0, 0], 2, { animate: false });
    }

    setLayerSummaries([]);
    void api
      .getSubmapExplorationLayers(activeMapKey)
      .then((items) => {
        if (active && activeMapKeyRef.current === activeMapKey) {
          setLayerSummaries(items);
        }
      })
      .catch(() => {
        // Optional local cache; fail silently when unavailable
      });
    return () => {
      active = false;
    };
  }, [activeMapKey]);

  // Detect overlapping/stacked nodes within 32 world units so players can toggle
  // closely packed specialties (e.g. 2-3 Violetgrass on the same cliff) from one popup.
  const overlappingMaterialNodes = useMemo(() => {
    if (!activeMaterialOverlay || !selectedMaterialNode) return [];
    return activeMaterialOverlay.nodes
      .filter(
        (node) =>
          Math.hypot(
            node.x - selectedMaterialNode.x,
            node.y - selectedMaterialNode.y
          ) <= 32
      )
      .sort((a, b) => {
        if (a.node_id === selectedMaterialNode.node_id) return -1;
        if (b.node_id === selectedMaterialNode.node_id) return 1;
        if (a.collected !== b.collected) return a.collected ? 1 : -1;
        return a.node_id.localeCompare(b.node_id);
      });
  }, [activeMaterialOverlay, selectedMaterialNode]);

  // Initialize self-hosted Leaflet map once
  useEffect(() => {
    const container = containerRef.current;
    if (!container) return;

    if (!popupDomRef.current) {
      popupDomRef.current = document.createElement("div");
    }

    const map = L.map(container, {
      crs: L.CRS.Simple,
      center: [0, 0],
      zoom: 2,
      minZoom: 0,
      maxZoom: 7,
      maxBounds: MAX_BOUNDS,
      maxBoundsViscosity: 0.75,
      zoomControl: false,
      attributionControl: false,
    });

    const gridLayer = createTeyvatGridLayer().setZIndex(1);
    gridLayerRef.current = gridLayer;
    if (activeMapKeyRef.current === "teyvat") {
      gridLayer.addTo(map);
    }

    const undergroundLayer = L.layerGroup().addTo(map);
    const explorationCanvas = L.canvas({ padding: 0.5 });
    const explorationLayer = L.layerGroup().addTo(map);
    const pinsLayer = L.layerGroup().addTo(map);
    const materialLayer = L.layerGroup().addTo(map);

    const syncViewportBounds = () => {
      const bounds = map.getBounds();
      const sw = latLngToWorld(bounds.getSouth(), bounds.getWest());
      const ne = latLngToWorld(bounds.getNorth(), bounds.getEast());
      setViewportWorldBounds([sw.x, sw.y, ne.x, ne.y]);
    };
    syncViewportBounds();

    const popup = L.popup({
      className: "teyvat-leaflet-popup",
      closeButton: true,
      minWidth: 230,
      maxWidth: 280,
      offset: [0, -10],
    }).setContent(popupDomRef.current);

    map.on("dragstart", () => {
      if (autoFollowRef.current) {
        onAutoFollowChangeRef.current(false);
      }
    });

    map.on("moveend", syncViewportBounds);
    map.on("zoomend", syncViewportBounds);

    map.on("popupclose", () => {
      setSelectedPinId(null);
      setSelectedMaterialNodeId(null);
      setSelectedExplorationRef(null);
    });

    map.on("click", (ev: L.LeafletMouseEvent) => {
      if (!addPinModeRef.current || activeMapKeyRef.current !== "teyvat") return;
      const world = latLngToWorld(ev.latlng.lat, ev.latlng.lng);
      setPendingPinDraft({
        x: world.x,
        y: world.y,
        title: "",
        category: "custom",
        region: inferRegionFromWorld(world.x, world.y),
        notes: "",
        routeOrder: "",
      });
    });

    const resizeObserver = new ResizeObserver(() => {
      map.invalidateSize({ pan: false });
      syncViewportBounds();
    });
    resizeObserver.observe(container);

    mapRef.current = map;
    undergroundLayerRef.current = undergroundLayer;
    pinsLayerRef.current = pinsLayer;
    materialLayerRef.current = materialLayer;
    explorationLayerRef.current = explorationLayer;
    explorationCanvasRef.current = explorationCanvas;
    popupRef.current = popup;

    const undergroundOverlayCache = undergroundOverlayCacheRef.current;

    return () => {
      resizeObserver.disconnect();
      map.remove();
      undergroundOverlayCache.clear();
      mapRef.current = null;
      gridLayerRef.current = null;
      undergroundLayerRef.current = null;
      pinsLayerRef.current = null;
      materialLayerRef.current = null;
      explorationLayerRef.current = null;
      explorationCanvasRef.current = null;
      playerMarkerRef.current = null;
      popupRef.current = null;
    };
  }, []);

  // Re-measure Leaflet viewport whenever sidebar collapses/expands (including after 300ms transition)
  useEffect(() => {
    const map = mapRef.current;
    if (!map) return;

    map.invalidateSize({ pan: false });
    const timer = window.setTimeout(() => {
      map.invalidateSize({ pan: false });
      const pos = playerPositionRef.current;
      if (
        autoFollowRef.current &&
        shouldShowPlayerOnSubmap(pos, activeMapKeyRef.current) &&
        pos
      ) {
        const latLng = worldToLatLng(pos.x, pos.y);
        map.panTo(latLng, { animate: false });
      }
    }, 320);

    return () => {
      window.clearTimeout(timer);
    };
  }, [sidebarCollapsed]);

  // Toggle crosshair cursor class while Add Pin mode is armed
  useEffect(() => {
    const container = containerRef.current;
    if (!container) return;
    container.classList.toggle("teyvat-add-pin-cursor", addPinMode);
  }, [addPinMode]);

  // Esc key cancels Add Pin mode or draft popover
  useEffect(() => {
    if (!addPinMode && !pendingPinDraft) return;
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        setPendingPinDraft(null);
        setAddPinMode(false);
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => {
      window.removeEventListener("keydown", onKeyDown);
    };
  }, [addPinMode, pendingPinDraft]);

  // Close layer subtype dropdown on outside click or Escape
  useEffect(() => {
    if (!openDropdown) return;
    const onPointerDown = (ev: MouseEvent) => {
      if (
        filterBarRef.current &&
        !filterBarRef.current.contains(ev.target as Node)
      ) {
        setOpenDropdown(null);
      }
    };
    const onKeyDown = (ev: KeyboardEvent) => {
      if (ev.key === "Escape") {
        setOpenDropdown(null);
      }
    };
    window.addEventListener("mousedown", onPointerDown);
    window.addEventListener("keydown", onKeyDown);
    return () => {
      window.removeEventListener("mousedown", onPointerDown);
      window.removeEventListener("keydown", onKeyDown);
    };
  }, [openDropdown]);

  // Render personal/custom pins onto pinsLayerRef (Teyvat-only when My Pins is enabled)
  useEffect(() => {
    const map = mapRef.current;
    const layer = pinsLayerRef.current;
    const popup = popupRef.current;
    if (!map || !layer || !popup) return;

    layer.clearLayers();
    if (activeMapKey !== "teyvat" || !showMyPins) return;

    for (const pin of filteredPins) {
      const marker = L.marker(worldToLatLng(pin.x, pin.y), {
        title: pin.title,
        icon: L.divIcon({
          className: "teyvat-pin-icon",
          html: buildPinIconHtml(pin),
          iconSize: [24, 24],
          iconAnchor: [12, 12],
        }),
      });

      marker.on("click", () => {
        if (addPinModeRef.current) return;
        setSelectedMaterialNodeId(null);
        setSelectedExplorationRef(null);
        setSelectedPinId(pin.id);
        popup.setLatLng(worldToLatLng(pin.x, pin.y));
        popup.openOn(map);
      });

      marker.addTo(layer);
    }
  }, [activeMapKey, filteredPins, showMyPins]);

  // Render dedicated Material Overlay nodes onto materialLayerRef
  useEffect(() => {
    const map = mapRef.current;
    const layer = materialLayerRef.current;
    const popup = popupRef.current;
    if (!map || !layer || !popup) return;

    layer.clearLayers();

    if (activeMapKey !== "teyvat" || !activeMaterialOverlay) {
      lastFittedOverlayKeyRef.current = null;
      return;
    }

    const isBoss = activeMaterialOverlay.category === "world_boss";
    const iconSize: [number, number] = isBoss ? [30, 30] : [26, 26];
    const iconAnchor: [number, number] = isBoss ? [15, 15] : [13, 13];

    for (const node of activeMaterialOverlay.nodes) {
      const marker = L.marker(worldToLatLng(node.x, node.y), {
        title: `${activeMaterialOverlay.material_name} (${node.region})`,
        zIndexOffset: node.collected ? 420 : 560,
        icon: L.divIcon({
          className: "teyvat-material-icon",
          html: buildMaterialNodeIconHtml(node, activeMaterialOverlay.category),
          iconSize,
          iconAnchor,
        }),
      });

      marker.on("click", () => {
        if (addPinModeRef.current) return;
        setSelectedPinId(null);
        setSelectedExplorationRef(null);
        setSelectedMaterialNodeId(node.node_id);
        popup.setLatLng(worldToLatLng(node.x, node.y));
        popup.openOn(map);
      });

      marker.addTo(layer);
    }

    const focusKey = `${activeMaterialOverlay.material_key}:${materialOverlayFocusSeq}`;
    if (
      lastFittedOverlayKeyRef.current !== focusKey &&
      activeMaterialOverlay.nodes.length > 0
    ) {
      lastFittedOverlayKeyRef.current = focusKey;
      if (activeMaterialOverlay.nodes.length === 1) {
        const only = activeMaterialOverlay.nodes[0];
        map.setView(
          worldToLatLng(only.x, only.y),
          Math.max(map.getZoom(), 3),
          { animate: true }
        );
      } else {
        const bounds = L.latLngBounds(
          activeMaterialOverlay.nodes.map((node) =>
            worldToLatLng(node.x, node.y)
          )
        );
        map.fitBounds(bounds, {
          padding: [64, 64],
          maxZoom: 4,
          animate: true,
        });
      }
    }
  }, [activeMapKey, activeMaterialOverlay, materialOverlayFocusSeq]);

  // Render enabled Official Teyvat Exploration Layers via 60fps Leaflet Canvas renderer
  useEffect(() => {
    const map = mapRef.current;
    const layerGroup = explorationLayerRef.current;
    const canvasRenderer = explorationCanvasRef.current;
    const popup = popupRef.current;
    if (!map || !layerGroup || !canvasRenderer || !popup) return;

    layerGroup.clearLayers();
    const query = searchQuery.trim().toLowerCase();

    (Object.keys(enabledSubtypes) as ExplorationLayerKey[]).forEach(
      (layerKey) => {
        const selected = enabledSubtypes[layerKey];
        if (selected.length === 0) return;
        const data = loadedLayers[layerKey];
        if (!data) return;

        const selectedSet = new Set(selected);
        const style = EXPLORATION_LAYER_STYLE[layerKey];
        for (const node of data.nodes) {
          if (!selectedSet.has(node.subtype)) continue;
          if (hideCollected && node.collected) continue;
          if (query && !node.subtype.toLowerCase().includes(query)) continue;
          const marker = L.circleMarker(worldToLatLng(node.x, node.y), {
            renderer: canvasRenderer,
            radius: node.collected ? style.radius - 1 : style.radius,
            color: node.collected ? "#64748B" : "#0B101B",
            weight: 1.5,
            fillColor: node.collected ? "#334155" : style.color,
            fillOpacity: node.collected ? 0.45 : 0.92,
          });
          marker.on("click", () => {
            if (addPinModeRef.current) return;
            setSelectedPinId(null);
            setSelectedMaterialNodeId(null);
            setSelectedExplorationRef({ layerKey, nodeId: node.node_id });
            popup.setLatLng(worldToLatLng(node.x, node.y));
            popup.openOn(map);
          });
          marker.addTo(layerGroup);
        }
      }
    );
  }, [enabledSubtypes, loadedLayers, hideCollected, searchQuery]);

  // Close popup if selected pin was deleted or filtered out
  useEffect(() => {
    const map = mapRef.current;
    if (!map || selectedPinId === null) return;
    if (!selectedPin) {
      map.closePopup();
      setSelectedPinId(null);
    }
  }, [selectedPin, selectedPinId]);

  // Close popup if active material overlay is cleared or selected node disappears
  useEffect(() => {
    const map = mapRef.current;
    if (!map || selectedMaterialNodeId === null) return;
    if (!selectedMaterialNode) {
      map.closePopup();
      setSelectedMaterialNodeId(null);
    }
  }, [selectedMaterialNode, selectedMaterialNodeId]);

  useEffect(() => {
    setRouteOrderDraft(
      selectedPin?.route_order !== null && selectedPin?.route_order !== undefined
        ? String(selectedPin.route_order)
        : ""
    );
  }, [selectedPin?.id, selectedPin?.route_order]);

  // Mount shared backend reference map overlay + HD tile layer for activeMapKey
  useEffect(() => {
    const map = mapRef.current;
    if (!map) return;

    if (hdTileLayerRef.current) {
      hdTileLayerRef.current.remove();
      hdTileLayerRef.current = null;
    }
    if (referenceOverlayRef.current) {
      referenceOverlayRef.current.remove();
      referenceOverlayRef.current = null;
    }

    const matchedConfig = isMapConfigForActiveSubmap(mapConfig, activeMapKey)
      ? mapConfig
      : null;
    const maxZoom = matchedConfig?.max_zoom ?? 5;
    const defaultMeta = getSubmapDisplayMeta(activeMapKey);
    const maxNativeZoom =
      matchedConfig?.max_native_zoom ?? defaultMeta.defaultMaxNativeZoom;
    const isUndergroundView =
      activeMapKey === "teyvat" && effectiveFloorModeRef.current === "underground";
    const surfaceOpacity = isUndergroundView ? 0.28 : 0.96;
    const tileOpacity = isUndergroundView ? 0.28 : 1;
    map.setMaxZoom(maxZoom);

    if (matchedConfig?.has_reference_map && matchedConfig.reference_url) {
      const overlay = L.imageOverlay(matchedConfig.reference_url, MAP_BOUNDS, {
        interactive: false,
        opacity: surfaceOpacity,
        pane: "tilePane",
        zIndex: 2,
      }).addTo(map);
      referenceOverlayRef.current = overlay;
    }

    if (matchedConfig?.tiles_url) {
      const cacheBustedUrl = matchedConfig.tiles_url.includes("?")
        ? `${matchedConfig.tiles_url}&v=p0_2`
        : `${matchedConfig.tiles_url}?v=p0_2`;
      const hdLayer = L.tileLayer(cacheBustedUrl, {
        minZoom: 3,
        maxZoom,
        maxNativeZoom,
        bounds: MAP_BOUNDS,
        noWrap: true,
        tileSize: 256,
        opacity: tileOpacity,
        zIndex: 10,
      }).addTo(map);
      hdTileLayerRef.current = hdLayer;
    }

    return () => {
      if (hdTileLayerRef.current) {
        hdTileLayerRef.current.remove();
        hdTileLayerRef.current = null;
      }
      if (referenceOverlayRef.current) {
        referenceOverlayRef.current.remove();
        referenceOverlayRef.current = null;
      }
    };
  }, [
    activeMapKey,
    mapConfig?.map_key,
    mapConfig?.has_reference_map,
    mapConfig?.reference_url,
    mapConfig?.tiles_url,
    mapConfig?.max_zoom,
    mapConfig?.max_native_zoom,
  ]);

  // Toggle TeyvatGridLayer visibility on sub-maps & dim surface layers in Teyvat underground mode
  useEffect(() => {
    const map = mapRef.current;
    const gridLayer = gridLayerRef.current;
    const isUndergroundView =
      activeMapKey === "teyvat" && effectiveFloorMode === "underground";
    const surfaceOpacity = isUndergroundView ? 0.28 : 0.96;
    const tileAndGridOpacity = isUndergroundView ? 0.28 : 1;

    referenceOverlayRef.current?.setOpacity(surfaceOpacity);
    hdTileLayerRef.current?.setOpacity(tileAndGridOpacity);

    if (map && gridLayer) {
      if (activeMapKey === "teyvat") {
        if (!map.hasLayer(gridLayer)) {
          gridLayer.addTo(map);
        }
        gridLayer.setOpacity(tileAndGridOpacity);
      } else if (map.hasLayer(gridLayer)) {
        map.removeLayer(gridLayer);
      }
    }
  }, [activeMapKey, effectiveFloorMode]);

  const visibleUndergroundFloors = useMemo(() => {
    if (activeMapKey !== "teyvat" || effectiveFloorMode !== "underground") {
      return [];
    }
    return findVisibleUndergroundFloors(
      undergroundFloors,
      viewportWorldBounds,
      activeFloorId,
      selectedFloorId,
      25
    );
  }, [
    activeMapKey,
    effectiveFloorMode,
    undergroundFloors,
    viewportWorldBounds,
    activeFloorId,
    selectedFloorId,
  ]);

  const nearbyCachedFloors = useMemo(() => {
    if (activeMapKey !== "teyvat") return [];
    return findNearbyUndergroundFloors(undergroundFloors, viewportWorldBounds, 30);
  }, [activeMapKey, undergroundFloors, viewportWorldBounds]);

  const activeFloorObj = useMemo(() => {
    if (activeMapKey !== "teyvat" || activeFloorId === null) return null;
    return undergroundFloors.find((f) => f.floor_id === activeFloorId) ?? null;
  }, [activeMapKey, undergroundFloors, activeFloorId]);

  const cachedFloorOptions = useMemo(() => {
    if (!activeFloorObj || !activeFloorObj.has_local_image) {
      return nearbyCachedFloors;
    }
    if (nearbyCachedFloors.some((f) => f.floor_id === activeFloorObj.floor_id)) {
      return nearbyCachedFloors;
    }
    return [activeFloorObj, ...nearbyCachedFloors];
  }, [nearbyCachedFloors, activeFloorObj]);

  // Mount & reconcile cached underground L.imageOverlays (capped at <= 25)
  useEffect(() => {
    const undergroundLayer = undergroundLayerRef.current;
    if (!undergroundLayer) return;

    const cache = undergroundOverlayCacheRef.current;
    const desiredIds = new Set(visibleUndergroundFloors.map((f) => f.floor_id));

    for (const [floorId, entry] of cache.entries()) {
      const floor = visibleUndergroundFloors.find((f) => f.floor_id === floorId);
      if (!desiredIds.has(floorId) || !floor || floor.image_url !== entry.imageUrl) {
        undergroundLayer.removeLayer(entry.overlay);
        cache.delete(floorId);
      }
    }

    for (const floor of visibleUndergroundFloors) {
      if (cache.has(floor.floor_id)) continue;
      const overlay = L.imageOverlay(floor.image_url, floor.lat_lng_bounds, {
        interactive: false,
        opacity: 0.96,
        pane: "tilePane",
        zIndex: 20,
      });
      overlay.addTo(undergroundLayer);
      cache.set(floor.floor_id, { imageUrl: floor.image_url, overlay });
    }
  }, [visibleUndergroundFloors]);

  // Smoothly pan to detected activeFloorId when underground mode is active and autoFollow is off
  useEffect(() => {
    const map = mapRef.current;
    if (!map) return;
    if (activeMapKey !== "teyvat" || effectiveFloorMode !== "underground") {
      prevFocusedFloorIdRef.current = null;
      return;
    }
    const targetFloorId = selectedFloorId ?? activeFloorId;
    if (targetFloorId === null) {
      prevFocusedFloorIdRef.current = null;
      return;
    }
    if (targetFloorId === prevFocusedFloorIdRef.current) return;
    prevFocusedFloorIdRef.current = targetFloorId;

    if (autoFollowRef.current && selectedFloorId === null) return;
    const floor = undergroundFloors.find((f) => f.floor_id === targetFloorId);
    if (floor) {
      map.fitBounds(floor.lat_lng_bounds, {
        padding: [48, 48],
        maxZoom: 5,
        animate: true,
      });
    }
  }, [
    activeMapKey,
    effectiveFloorMode,
    activeFloorId,
    selectedFloorId,
    undergroundFloors,
  ]);

  const visiblePlayerPosition = shouldShowPlayerOnSubmap(
    playerPosition,
    activeMapKey
  )
    ? playerPosition
    : null;

  // Update live rotating player arrow marker & auto-follow pan (gated on region === activeMapKey)
  useEffect(() => {
    const map = mapRef.current;
    if (!map) return;

    const running = Boolean(trackerStatus?.running);
    const isStale =
      running &&
      Boolean(trackerStatus?.fix_lost || visiblePlayerPosition?.stale);
    const visualKey = `${running}:${isStale}`;
    if (!visiblePlayerPosition) {
      if (playerMarkerRef.current) {
        playerMarkerRef.current.remove();
        playerMarkerRef.current = null;
      }
      return;
    }

    const latLng = worldToLatLng(
      visiblePlayerPosition.x,
      visiblePlayerPosition.y
    );
    const safeAngle = normalizeAngle(visiblePlayerPosition.angle);

    if (!playerMarkerRef.current) {
      const marker = L.marker(latLng, {
        interactive: false,
        zIndexOffset: 1000,
        icon: L.divIcon({
          className: "teyvat-player-icon",
          html: buildPlayerIconHtml(safeAngle, running, isStale),
          iconSize: [36, 36],
          iconAnchor: [18, 18],
        }),
      }).addTo(map);
      playerMarkerRef.current = marker;
      prevPlayerVisualKeyRef.current = visualKey;
    } else {
      playerMarkerRef.current.setLatLng(latLng);
      const markerEl = playerMarkerRef.current.getElement();
      const arrowEl = markerEl?.querySelector(
        ".teyvat-player-arrow"
      ) as HTMLElement | null;
      if (arrowEl && prevPlayerVisualKeyRef.current === visualKey) {
        arrowEl.style.transform = `rotate(${safeAngle}deg)`;
      } else {
        playerMarkerRef.current.setIcon(
          L.divIcon({
            className: "teyvat-player-icon",
            html: buildPlayerIconHtml(safeAngle, running, isStale),
            iconSize: [36, 36],
            iconAnchor: [18, 18],
          })
        );
        prevPlayerVisualKeyRef.current = visualKey;
      }
    }

    if (autoFollow && !isStale) {
      map.panTo(latLng, { animate: true, duration: 0.1, noMoveStart: true });
    }
  }, [
    visiblePlayerPosition,
    autoFollow,
    trackerStatus?.running,
    trackerStatus?.fix_lost,
  ]);

  const handleToggleAutoFollow = () => {
    const next = !autoFollow;
    onAutoFollowChange(next);
    if (next && mapRef.current && visiblePlayerPosition) {
      const latLng = worldToLatLng(
        visiblePlayerPosition.x,
        visiblePlayerPosition.y
      );
      mapRef.current.setView(
        latLng,
        Math.max(mapRef.current.getZoom(), 2),
        { animate: true }
      );
    }
  };

  const handleCenterOnPlayerOrOrigin = () => {
    const map = mapRef.current;
    if (!map) return;
    if (visiblePlayerPosition) {
      map.setView(
        worldToLatLng(visiblePlayerPosition.x, visiblePlayerPosition.y),
        Math.max(map.getZoom(), 2),
        { animate: true }
      );
    } else {
      map.setView([0, 0], 2, { animate: true });
    }
  };

  const handleFocusUndergroundFloor = (floor: UndergroundFloorOverlay) => {
    if (autoFollow) {
      onAutoFollowChange(false);
    }
    mapRef.current?.fitBounds(floor.lat_lng_bounds, {
      padding: [48, 48],
      maxZoom: 5,
      animate: true,
    });
  };

  const handleSubmitPendingPin = async (event: FormEvent) => {
    event.preventDefault();
    if (!pendingPinDraft) return;
    const trimmedTitle = pendingPinDraft.title.trim();
    if (!trimmedTitle) return;

    setCreatingPin(true);
    try {
      const parsedOrder = pendingPinDraft.routeOrder.trim()
        ? Number.parseInt(pendingPinDraft.routeOrder.trim(), 10)
        : null;
      const validRouteOrder =
        parsedOrder !== null && Number.isInteger(parsedOrder) && parsedOrder >= 1 && parsedOrder <= 999
          ? parsedOrder
          : null;
      const created = await onCreatePin({
        title: trimmedTitle,
        category: pendingPinDraft.category,
        region: pendingPinDraft.region.trim() || "Teyvat",
        x: pendingPinDraft.x,
        y: pendingPinDraft.y,
        notes: pendingPinDraft.notes.trim(),
        is_custom: true,
        route_order: validRouteOrder,
      });
      setPendingPinDraft(null);
      setAddPinMode(false);
      if (mapRef.current && popupRef.current) {
        setSelectedMaterialNodeId(null);
        setSelectedPinId(created.id);
        popupRef.current.setLatLng(worldToLatLng(created.x, created.y));
        popupRef.current.openOn(mapRef.current);
      }
    } catch {
      // error state is handled by useExplorationMap
    } finally {
      setCreatingPin(false);
    }
  };

  const handleToggleCollected = async (pin: MapPinResponse) => {
    setPinActionBusyId(pin.id);
    try {
      await onTogglePinCollected(pin);
    } finally {
      setPinActionBusyId(null);
    }
  };

  const handleDeletePin = async (pin: MapPinResponse) => {
    setPinActionBusyId(pin.id);
    try {
      const deleted = await onDeletePin(pin.id);
      if (deleted) {
        mapRef.current?.closePopup();
        setSelectedPinId(null);
      }
    } finally {
      setPinActionBusyId(null);
    }
  };

  const handleUpdateRouteOrder = async (
    pin: MapPinResponse,
    nextOrder: number | null
  ) => {
    if (!onUpdatePin) return;
    setPinActionBusyId(pin.id);
    try {
      await onUpdatePin(pin.id, { route_order: nextOrder });
    } finally {
      setPinActionBusyId(null);
    }
  };

  const handleToggleMaterialNodeCollected = async (
    materialKey: string,
    node: MaterialSpawnNode
  ) => {
    setMaterialNodeBusyId(node.node_id);
    try {
      if (node.collected) {
        await onUncollectMaterialNode?.(materialKey, node.node_id);
      } else {
        await onCollectMaterialNode?.(materialKey, node.node_id);
      }
    } finally {
      setMaterialNodeBusyId(null);
    }
  };

  const handleCollectAllOverlapping = async (
    materialKey: string,
    nodes: MaterialSpawnNode[]
  ) => {
    const uncollected = nodes.filter((n) => !n.collected);
    if (uncollected.length === 0) return;
    setMaterialNodeBusyId("__batch__");
    try {
      for (const node of uncollected) {
        await onCollectMaterialNode?.(materialKey, node.node_id);
      }
    } finally {
      setMaterialNodeBusyId(null);
    }
  };

  const ensureExplorationLayerLoaded = async (
    layerKey: ExplorationLayerKey
  ) => {
    const requestMapKey = activeMapKeyRef.current;
    if (loadedLayers[layerKey] || loadingLayerKeys[layerKey]) return;
    setLoadingLayerKeys((prev) => ({ ...prev, [layerKey]: true }));
    try {
      const res = await api.getSubmapExplorationLayer(requestMapKey, layerKey);
      if (activeMapKeyRef.current !== requestMapKey) return;
      setLoadedLayers((prev) => ({ ...prev, [layerKey]: res }));
    } catch {
      if (activeMapKeyRef.current === requestMapKey) {
        setEnabledSubtypes((prev) => ({ ...prev, [layerKey]: [] }));
      }
    } finally {
      if (activeMapKeyRef.current === requestMapKey) {
        setLoadingLayerKeys((prev) => ({ ...prev, [layerKey]: false }));
      }
    }
  };

  const handleToggleLayerSubtype = async (
    layerKey: ExplorationLayerKey,
    subtype: string
  ) => {
    const current = enabledSubtypes[layerKey];
    const exists = current.includes(subtype);
    const next = exists
      ? current.filter((s) => s !== subtype)
      : [...current, subtype];
    setEnabledSubtypes((prev) => ({ ...prev, [layerKey]: next }));
    if (next.length === 0 && selectedExplorationRef?.layerKey === layerKey) {
      mapRef.current?.closePopup();
      setSelectedExplorationRef(null);
    }
    if (next.length > 0) {
      await ensureExplorationLayerLoaded(layerKey);
    }
  };

  const handleSetAllLayerSubtypes = async (
    layerKey: ExplorationLayerKey,
    enableAll: boolean
  ) => {
    const loaded = loadedLayers[layerKey];
    const dynamicSubtypes = loaded
      ? Array.from(new Set(loaded.nodes.map((n) => n.subtype)))
      : [];
    const styleSubtypes = EXPLORATION_LAYER_STYLE[layerKey].subtypes.map(
      (s) => s.value
    );
    const allSubtypes = Array.from(
      new Set([...styleSubtypes, ...dynamicSubtypes])
    );
    const next = enableAll ? allSubtypes : [];
    setEnabledSubtypes((prev) => ({ ...prev, [layerKey]: next }));
    if (!enableAll && selectedExplorationRef?.layerKey === layerKey) {
      mapRef.current?.closePopup();
      setSelectedExplorationRef(null);
    }
    if (enableAll) {
      await ensureExplorationLayerLoaded(layerKey);
    }
  };

  const handleToggleExplorationNodeCollected = async (
    node: ExplorationLayerNode
  ) => {
    const requestMapKey = activeMapKeyRef.current;
    setExplorationNodeBusyId(node.node_id);
    try {
      const res = node.collected
        ? await api.uncollectSubmapExplorationNode(
            requestMapKey,
            node.layer_key,
            node.node_id
          )
        : await api.collectSubmapExplorationNode(
            requestMapKey,
            node.layer_key,
            node.node_id
          );

      if (activeMapKeyRef.current !== requestMapKey) return;

      setLoadedLayers((prev) => {
        const existing = prev[node.layer_key];
        if (!existing) return prev;
        return {
          ...prev,
          [node.layer_key]: {
            ...existing,
            collected_count: res.collected_count,
            nodes: existing.nodes.map((n) =>
              n.node_id === node.node_id ? { ...n, collected: res.collected } : n
            ),
          },
        };
      });
      setLayerSummaries((prev) =>
        prev.map((s) =>
          s.layer_key === node.layer_key
            ? { ...s, collected_count: res.collected_count }
            : s
        )
      );
    } finally {
      setExplorationNodeBusyId(null);
    }
  };

  const activeMeta = getSubmapDisplayMeta(activeMapKey);
  const isRunning = Boolean(trackerStatus?.running);
  const isFixLost =
    isRunning &&
    Boolean(trackerStatus?.fix_lost || visiblePlayerPosition?.stale);
  const confidencePct =
    visiblePlayerPosition !== null
      ? Math.round(visiblePlayerPosition.confidence * 100)
      : null;
  const confidenceThreshold = trackerStatus?.confidence_threshold ?? 0.55;
  const confidenceToneClass = !isRunning
    ? "bg-[#111827]/90 border-[#1E293B] text-slate-400"
    : isFixLost
      ? "bg-rose-500/15 border-rose-500/40 text-rose-300"
      : visiblePlayerPosition && visiblePlayerPosition.confidence >= 0.75
        ? "bg-emerald-500/15 border-emerald-500/35 text-emerald-300"
        : visiblePlayerPosition &&
            visiblePlayerPosition.confidence >= confidenceThreshold
          ? "bg-amber-500/15 border-amber-500/35 text-amber-300"
          : "bg-[#111827]/90 border-[#1E293B] text-slate-300";

  return (
    <section
      aria-label="Teyvat Exploration Map"
      className="relative flex-1 h-full overflow-hidden bg-[#0B101B] select-none transition-all duration-300"
    >
      {/* Self-hosted Leaflet Container */}
      <div
        ref={containerRef}
        className="absolute inset-0 h-full w-full z-0"
      />

      {/* Top HUD Overlay */}
      <div className="pointer-events-none absolute top-4 left-4 right-4 z-20 flex flex-col gap-2.5">
        <div className="flex flex-wrap items-start justify-between gap-2.5">
          {/* Left HUD Cluster */}
          <div className="pointer-events-auto flex flex-wrap items-center gap-2">
            <div className="flex items-center gap-2 px-3 py-1.5 rounded-xl bg-[#111827]/92 border border-[#1E293B] shadow-xl backdrop-blur-md">
              <Compass className="w-4 h-4 text-[#D4AF37]" />
              <span className="text-xs font-semibold tracking-wider uppercase text-[#F0C75E]">
                {activeMapKey === "teyvat"
                  ? "Teyvat Exploration Map"
                  : activeMeta.name}
              </span>
              {trackerStatus?.mode === "mock" && (
                <span className="rounded bg-[#D4AF37]/15 border border-[#D4AF37]/35 px-1.5 py-0.5 text-[10px] font-bold tracking-wider text-[#F0C75E]">
                  MOCK
                </span>
              )}
            </div>

            {/* Sub-Map Switcher Segmented Control */}
            <div
              role="group"
              aria-label="Sub-Map Switcher"
              className="flex flex-wrap items-center gap-0.5 rounded-xl bg-[#111827]/92 border border-[#1E293B] p-1 shadow-xl backdrop-blur-md"
            >
              {SUBMAP_ORDER.map((key) => {
                const meta = getSubmapDisplayMeta(key);
                const info = submaps.find((s) => s.map_key === key);
                const active = activeMapKey === key;
                const label = info?.short_label ?? meta.shortLabel;
                const fullName = info?.name ?? meta.name;
                return (
                  <button
                    key={key}
                    type="button"
                    disabled={trackerBusy}
                    aria-pressed={active}
                    aria-label={fullName}
                    title={fullName}
                    onClick={() => void onSelectSubmap?.(key)}
                    className={`rounded-lg px-2 py-1 text-[11px] font-semibold transition-colors disabled:opacity-50 ${
                      active
                        ? "bg-[#D4AF37]/20 border border-[#D4AF37]/50 text-[#F0C75E]"
                        : "border border-transparent text-slate-400 hover:text-slate-200 hover:bg-[#161F30]"
                    }`}
                  >
                    {label}
                  </button>
                );
              })}
            </div>

            <div className="flex items-center gap-2 px-3 py-1.5 rounded-xl bg-[#111827]/90 border border-[#1E293B] text-xs text-slate-300 tabular-nums shadow-lg backdrop-blur-md">
              <MapPin className="w-3.5 h-3.5 text-[#4CC2F1]" />
              <span>
                {visiblePlayerPosition
                  ? `${visiblePlayerPosition.x.toFixed(1)}, ${visiblePlayerPosition.y.toFixed(1)}`
                  : "0.0, 0.0"}
              </span>
              <span className="text-slate-600">|</span>
              <span className="inline-flex items-center gap-1 text-[#F0C75E]">
                <Navigation className="w-3 h-3" />
                {visiblePlayerPosition
                  ? `${normalizeAngle(visiblePlayerPosition.angle).toFixed(0)}°`
                  : "0°"}
              </span>
              {serverDay && (
                <>
                  <span className="hidden xl:inline text-slate-600">|</span>
                  <span className="hidden xl:inline text-slate-400">
                    {serverTimezone ?? "UTC+8"} · {serverDay}
                  </span>
                </>
              )}
            </div>
          </div>

          {/* Right HUD Cluster (offset when sidebar collapsed so it clears fixed Expand Panel button) */}
          <div
            className={`pointer-events-auto flex flex-wrap items-center gap-2 ${
              sidebarCollapsed ? "mr-36" : ""
            }`}
          >
            {/* Confidence / Signal Status Indicator */}
            <div
              className={`inline-flex items-center gap-1.5 px-2.5 py-1.5 rounded-xl border text-xs font-semibold tabular-nums shadow-lg backdrop-blur-md ${confidenceToneClass}`}
            >
              <span
                className={`h-2 w-2 rounded-full ${
                  isFixLost
                    ? "bg-rose-400"
                    : isRunning
                      ? "bg-emerald-400 animate-pulse"
                      : "bg-slate-500"
                }`}
              />
              <span>
                {!isRunning
                  ? "Tracker Idle"
                  : isFixLost
                    ? "Signal Lost (Stale)"
                    : `Confidence: ${confidencePct !== null ? `${confidencePct}%` : "Syncing"}`}
              </span>
            </div>

            {/* Start / Stop Minimap Tracker */}
            <button
              type="button"
              onClick={() => void onToggleTracker()}
              disabled={trackerBusy}
              className={`inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl border text-xs font-semibold shadow-lg backdrop-blur-md transition-colors disabled:opacity-50 ${
                isRunning
                  ? "bg-rose-500/15 hover:bg-rose-500/25 border-rose-500/40 text-rose-200"
                  : "bg-emerald-500/15 hover:bg-emerald-500/25 border-emerald-500/40 text-emerald-200"
              }`}
            >
              {isRunning ? (
                <>
                  <Square className="w-3.5 h-3.5 fill-current" />
                  <span>{trackerBusy ? "Stopping..." : "Stop Tracker"}</span>
                </>
              ) : (
                <>
                  <Play className="w-3.5 h-3.5 fill-current" />
                  <span>{trackerBusy ? "Starting..." : "Start Tracker"}</span>
                </>
              )}
            </button>

            {/* Re-sync button (forces immediate fresh global + city lock) */}
            {isRunning && (
              <button
                type="button"
                disabled={resyncBusy}
                onClick={() => {
                  setResyncBusy(true);
                  void api
                    .resyncTracker()
                    .catch(() => {})
                    .finally(() => setResyncBusy(false));
                }}
                title="Force fresh global + city position re-lock"
                className="inline-flex items-center gap-1.5 px-2.5 py-1.5 rounded-xl border border-[#1E293B] bg-[#111827]/90 hover:border-[#D4AF37]/50 hover:text-[#F0C75E] text-xs font-semibold text-slate-300 shadow-lg backdrop-blur-md transition-colors disabled:opacity-50"
              >
                <RefreshCw
                  className={`w-3.5 h-3.5 ${resyncBusy ? "animate-spin" : ""}`}
                />
                <span>Re-sync</span>
              </button>
            )}

            {/* Auto-Follow Toggle */}
            <button
              type="button"
              onClick={handleToggleAutoFollow}
              aria-pressed={autoFollow}
              title="Toggle Auto-Follow on player position"
              className={`inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl border text-xs font-semibold shadow-lg backdrop-blur-md transition-colors ${
                autoFollow
                  ? "bg-[#4CC2F1]/15 border-[#4CC2F1]/45 text-[#4CC2F1]"
                  : "bg-[#111827]/90 border-[#1E293B] text-slate-300 hover:text-slate-100"
              }`}
            >
              <LocateFixed className="w-3.5 h-3.5" />
              <span>Auto-Follow</span>
            </button>

            {/* Add Custom Pin Mode (Teyvat-only) */}
            {activeMapKey === "teyvat" && (
              <button
                type="button"
                onClick={() => {
                  setAddPinMode((prev) => !prev);
                  setPendingPinDraft(null);
                }}
                aria-pressed={addPinMode}
                className={`inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl border text-xs font-semibold shadow-lg backdrop-blur-md transition-colors ${
                  addPinMode
                    ? "bg-[#D4AF37]/20 border-[#F0C75E]/60 text-[#F0C75E]"
                    : "bg-[#111827]/90 border-[#1E293B] text-slate-200 hover:border-[#D4AF37]/40 hover:text-[#F0C75E]"
                }`}
              >
                <Plus className="w-3.5 h-3.5" />
                <span>{addPinMode ? "Cancel Pin" : "Add Pin"}</span>
              </button>
            )}
          </div>
        </div>

        {/* Unified Single-Row Map Layer & Filter Bar */}
        <div
          ref={filterBarRef}
          className="pointer-events-auto flex flex-wrap items-center gap-1.5"
        >
          <div className="flex flex-wrap items-center gap-1 rounded-xl bg-[#111827]/90 border border-[#1E293B] p-1 shadow-lg backdrop-blur-md">
            {/* Official Teyvat Layer Chips with Subtype Popovers */}
            {layerSummaries.map((summary) => {
              if (summary.total_count === 0) return null;
              const style = EXPLORATION_LAYER_STYLE[summary.layer_key];
              const selected = enabledSubtypes[summary.layer_key];
              const activeCount = selected.length;
              const isSingleSubtype = style.subtypes.length === 1;
              const isOpen = openDropdown === summary.layer_key;
              const loading = Boolean(loadingLayerKeys[summary.layer_key]);
              const loaded = loadedLayers[summary.layer_key];
              const visibleSubtypes =
                activeMapKey !== "teyvat" && loaded
                  ? (() => {
                      const present = style.subtypes.filter((sub) =>
                        loaded.nodes.some((n) => n.subtype === sub.value)
                      );
                      const knownValues = new Set(
                        style.subtypes.map((s) => s.value)
                      );
                      const extras = Array.from(
                        new Set(
                          loaded.nodes
                            .map((n) => n.subtype)
                            .filter((v) => !knownValues.has(v))
                        )
                      ).map((v) => ({ value: v, label: v }));
                      const combined = [...present, ...extras];
                      return combined.length > 0 ? combined : style.subtypes;
                    })()
                  : style.subtypes;

              return (
                <div key={summary.layer_key} className="relative">
                  <button
                    type="button"
                    disabled={loading}
                    aria-pressed={activeCount > 0}
                    aria-expanded={isSingleSubtype ? undefined : isOpen}
                    onClick={() => {
                      if (isSingleSubtype) {
                        void handleToggleLayerSubtype(
                          summary.layer_key,
                          style.subtypes[0].value
                        );
                      } else {
                        setOpenDropdown(isOpen ? null : summary.layer_key);
                        if (!loaded) {
                          void ensureExplorationLayerLoaded(summary.layer_key);
                        }
                      }
                    }}
                    className={`inline-flex items-center gap-1.5 rounded-lg px-2 py-1 text-[11px] font-medium transition-colors tabular-nums ${
                      activeCount > 0
                        ? "bg-[#161F30] text-[#F0C75E] border border-[#D4AF37]/45"
                        : isOpen
                          ? "bg-[#161F30] text-slate-100 border border-[#2D3B55]"
                          : "text-slate-400 hover:text-slate-200 border border-transparent"
                    }`}
                  >
                    <span
                      className="h-2 w-2 rounded-full"
                      style={{ backgroundColor: style.color }}
                    />
                    <span>{style.shortLabel}</span>
                    {loading ? (
                      <span className="text-[10px] text-slate-500">...</span>
                    ) : activeCount > 0 && !isSingleSubtype ? (
                      <span className="rounded bg-[#D4AF37]/20 px-1 text-[10px] font-semibold text-[#F0C75E]">
                        {activeCount === style.subtypes.length
                          ? "All"
                          : activeCount}
                      </span>
                    ) : null}
                    {!isSingleSubtype && (
                      <ChevronDown
                        className={`w-3 h-3 text-slate-500 transition-transform ${
                          isOpen ? "rotate-180 text-[#F0C75E]" : ""
                        }`}
                      />
                    )}
                  </button>

                  {!isSingleSubtype && isOpen && (
                    <div className="absolute left-0 top-full mt-1.5 z-50 w-56 rounded-xl bg-[#0F172A]/95 border border-[#2D3B55] p-2 shadow-2xl backdrop-blur-md">
                      <div className="flex items-center justify-between gap-2 pb-1.5 mb-1.5 border-b border-[#1E293B]">
                        <span className="text-[10px] font-semibold uppercase tracking-wider text-slate-400">
                          {summary.label}
                        </span>
                        <div className="flex items-center gap-1">
                          <button
                            type="button"
                            onClick={() =>
                              void handleSetAllLayerSubtypes(
                                summary.layer_key,
                                true
                              )
                            }
                            className="rounded px-1.5 py-0.5 text-[10px] font-semibold text-[#F0C75E] hover:bg-[#D4AF37]/15"
                          >
                            All
                          </button>
                          <button
                            type="button"
                            onClick={() =>
                              void handleSetAllLayerSubtypes(
                                summary.layer_key,
                                false
                              )
                            }
                            className="rounded px-1.5 py-0.5 text-[10px] font-semibold text-slate-400 hover:bg-slate-800 hover:text-slate-200"
                          >
                            None
                          </button>
                        </div>
                      </div>

                      <div className="max-h-60 overflow-y-auto space-y-0.5">
                        {visibleSubtypes.map((sub) => {
                          const checked = selected.includes(sub.value);
                          const subCount = loaded
                            ? loaded.nodes.filter(
                                (n) => n.subtype === sub.value
                              ).length
                            : null;
                          return (
                            <button
                              key={sub.value}
                              type="button"
                              onClick={() =>
                                void handleToggleLayerSubtype(
                                  summary.layer_key,
                                  sub.value
                                )
                              }
                              className={`flex w-full items-center justify-between gap-2 rounded-lg px-2 py-1.5 text-[11px] transition-colors ${
                                checked
                                  ? "bg-[#D4AF37]/15 text-[#F0C75E] font-semibold"
                                  : "text-slate-300 hover:bg-[#161F30]"
                              }`}
                            >
                              <span className="flex items-center gap-2 truncate">
                                <span
                                  className={`flex h-3.5 w-3.5 shrink-0 items-center justify-center rounded border text-[9px] ${
                                    checked
                                      ? "bg-[#D4AF37] border-[#F0C75E] text-[#0B101B] font-bold"
                                      : "border-slate-600 bg-[#0B101B]"
                                  }`}
                                >
                                  {checked ? "✓" : ""}
                                </span>
                                <span className="truncate">{sub.label}</span>
                              </span>
                              {subCount !== null && (
                                <span className="text-[10px] text-slate-500 tabular-nums">
                                  {subCount}
                                </span>
                              )}
                            </button>
                          );
                        })}
                      </div>
                    </div>
                  )}
                </div>
              );
            })}

            {activeMapKey === "teyvat" &&
              layerSummaries.some((s) => s.total_count > 0) && (
                <span className="mx-0.5 h-4 w-px bg-[#1E293B]" />
              )}

            {/* Personal / Custom Pins Dropdown (Teyvat-only) */}
            {activeMapKey === "teyvat" && (
              <div className="relative">
                <button
                  type="button"
                  aria-pressed={showMyPins}
                  aria-expanded={openDropdown === "my_pins"}
                  onClick={() =>
                    setOpenDropdown(openDropdown === "my_pins" ? null : "my_pins")
                  }
                  className={`inline-flex items-center gap-1.5 rounded-lg px-2 py-1 text-[11px] font-medium transition-colors ${
                    showMyPins
                      ? "bg-[#161F30] text-[#F0C75E] border border-[#D4AF37]/40"
                      : "text-slate-400 hover:text-slate-200 border border-transparent"
                  }`}
                >
                  <span className="h-2 w-2 rounded-full bg-[#F0C75E]" />
                  <span>
                    My Pins
                    {showMyPins && categoryFilter !== "all"
                      ? `: ${PIN_CATEGORY_STYLES[categoryFilter].shortLabel}`
                      : ""}
                  </span>
                  <ChevronDown
                    className={`w-3 h-3 text-slate-500 transition-transform ${
                      openDropdown === "my_pins" ? "rotate-180 text-[#F0C75E]" : ""
                    }`}
                  />
                </button>

                {openDropdown === "my_pins" && (
                  <div className="absolute left-0 top-full mt-1.5 z-50 w-48 rounded-xl bg-[#0F172A]/95 border border-[#2D3B55] p-2 shadow-2xl backdrop-blur-md space-y-1.5">
                    <button
                      type="button"
                      onClick={() => setShowMyPins((prev) => !prev)}
                      className={`flex w-full items-center justify-between rounded-lg border px-2 py-1.5 text-[11px] font-semibold transition-colors ${
                        showMyPins
                          ? "bg-emerald-500/15 border-emerald-500/40 text-emerald-300"
                          : "bg-[#0B101B] border-[#1E293B] text-slate-400"
                      }`}
                    >
                      <span>Show My Pins</span>
                      <span>{showMyPins ? "ON" : "OFF"}</span>
                    </button>

                    {showMyPins && (
                      <div className="pt-1 border-t border-[#1E293B] space-y-0.5">
                        {CATEGORY_FILTER_ORDER.map((category) => {
                          const active = categoryFilter === category;
                          const label =
                            category === "all"
                              ? "All Categories"
                              : PIN_CATEGORY_STYLES[category].label;
                          const dotColor =
                            category === "all"
                              ? "#F0C75E"
                              : PIN_CATEGORY_STYLES[category].color;
                          return (
                            <button
                              key={category}
                              type="button"
                              onClick={() => onCategoryFilterChange(category)}
                              className={`flex w-full items-center gap-2 rounded-lg px-2 py-1 text-[11px] transition-colors ${
                                active
                                  ? "bg-[#D4AF37]/15 text-[#F0C75E] font-semibold"
                                  : "text-slate-300 hover:bg-[#161F30]"
                              }`}
                            >
                              <span
                                className="h-1.5 w-1.5 rounded-full"
                                style={{ backgroundColor: dotColor }}
                              />
                              <span>{label}</span>
                            </button>
                          );
                        })}
                      </div>
                    )}
                  </div>
                )}
              </div>
            )}
          </div>

          {/* Surface / Underground Floor Switcher (Teyvat-only) */}
          {activeMapKey === "teyvat" && (
            <div
              role="group"
              aria-label="Floor View Switcher"
              className="flex flex-wrap items-center gap-1 rounded-xl bg-[#111827]/90 border border-[#1E293B] p-1 shadow-lg backdrop-blur-md"
            >
              <button
                type="button"
                aria-pressed={effectiveFloorMode === "surface"}
                onClick={() => onManualFloorOverrideChange?.("surface")}
                className={`rounded-lg px-2 py-1 text-[11px] font-semibold transition-colors ${
                  effectiveFloorMode === "surface"
                    ? "bg-[#161F30] text-[#F0C75E] border border-[#D4AF37]/45"
                    : "text-slate-400 hover:text-slate-200 border border-transparent"
                }`}
              >
                Surface
              </button>
              <button
                type="button"
                aria-pressed={effectiveFloorMode === "underground"}
                onClick={() => onManualFloorOverrideChange?.("underground")}
                className={`inline-flex items-center gap-1 rounded-lg px-2 py-1 text-[11px] font-semibold transition-colors ${
                  effectiveFloorMode === "underground"
                    ? "bg-[#4CC2F1]/15 text-[#4CC2F1] border border-[#4CC2F1]/45"
                    : "text-slate-400 hover:text-slate-200 border border-transparent"
                }`}
              >
                <Layers className="w-3 h-3" />
                <span>Underground</span>
              </button>
              <button
                type="button"
                aria-pressed={manualFloorOverride === null}
                title={
                  manualFloorOverride === null
                    ? `Auto floor detection active (${detectedUnderground ? "Underground" : "Surface"})`
                    : "Reset to automatic surface/underground detection"
                }
                onClick={() => {
                  onManualFloorOverrideChange?.(null);
                  onSelectedFloorIdChange?.(null);
                }}
                className={`rounded-lg px-1.5 py-1 text-[10px] font-bold uppercase tracking-wider transition-colors ${
                  manualFloorOverride === null
                    ? "bg-emerald-500/15 border border-emerald-500/40 text-emerald-300"
                    : "border border-transparent text-slate-400 hover:text-slate-200 hover:bg-[#161F30]"
                }`}
              >
                Auto
              </button>

              {effectiveFloorMode === "underground" &&
                cachedFloorOptions.length > 0 && (
                  <select
                    aria-label="Underground floor overlay"
                    value={selectedFloorId !== null ? String(selectedFloorId) : ""}
                    onChange={(e) => {
                      const raw = e.target.value;
                      if (!raw) {
                        onSelectedFloorIdChange?.(null);
                        return;
                      }
                      const floorId = Number.parseInt(raw, 10);
                      if (Number.isFinite(floorId)) {
                        onSelectedFloorIdChange?.(floorId);
                        const targetFloor = undergroundFloors.find(
                          (f) => f.floor_id === floorId
                        );
                        if (targetFloor) {
                          handleFocusUndergroundFloor(targetFloor);
                        }
                      }
                    }}
                    className="max-w-[180px] rounded-lg bg-[#0B101B] border border-[#2D3B55] focus:border-[#4CC2F1]/60 px-2 py-1 text-[11px] text-slate-200 outline-none"
                  >
                    <option value="">
                      {activeFloorName
                        ? `Tracked: ${activeFloorName}`
                        : `Nearby Caves (${nearbyCachedFloors.length})`}
                    </option>
                    {cachedFloorOptions.map((floor) => (
                      <option key={floor.floor_id} value={String(floor.floor_id)}>
                        {floor.short_name
                          ? `${floor.name} (${floor.short_name})`
                          : floor.name}
                        {floor.region ? ` · ${floor.region}` : ""}
                      </option>
                    ))}
                  </select>
                )}

              {effectiveFloorMode === "underground" && activeFloorObj && (
                <button
                  type="button"
                  onClick={() => handleFocusUndergroundFloor(activeFloorObj)}
                  title={`Center on ${activeFloorObj.name}`}
                  className="rounded-lg bg-[#4CC2F1]/15 hover:bg-[#4CC2F1]/25 border border-[#4CC2F1]/40 px-2 py-1 text-[10px] font-semibold text-[#4CC2F1] truncate max-w-[160px]"
                >
                  {activeFloorObj.short_name || activeFloorObj.name}
                </button>
              )}
            </div>
          )}

          <button
            type="button"
            onClick={() => onHideCollectedChange(!hideCollected)}
            aria-pressed={hideCollected}
            className={`inline-flex items-center gap-1.5 rounded-xl border px-2.5 py-1.5 text-[11px] font-medium shadow-lg backdrop-blur-md transition-colors ${
              hideCollected
                ? "bg-emerald-500/15 border-emerald-500/40 text-emerald-300"
                : "bg-[#111827]/90 border-[#1E293B] text-slate-300 hover:text-slate-100"
            }`}
          >
            {hideCollected ? (
              <EyeOff className="w-3.5 h-3.5" />
            ) : (
              <Eye className="w-3.5 h-3.5" />
            )}
            <span>Hide Collected</span>
          </button>

          <div className="relative flex items-center">
            <Search className="pointer-events-none absolute left-2.5 w-3.5 h-3.5 text-slate-500" />
            <input
              type="text"
              value={searchQuery}
              onChange={(e) => onSearchQueryChange(e.target.value)}
              placeholder="Filter pins..."
              aria-label="Filter map pins"
              className="w-36 focus:w-48 transition-all rounded-xl bg-[#111827]/90 border border-[#1E293B] focus:border-[#D4AF37]/50 pl-8 pr-7 py-1.5 text-[11px] text-slate-200 placeholder:text-slate-500 outline-none shadow-lg backdrop-blur-md"
            />
            {searchQuery.length > 0 && (
              <button
                type="button"
                onClick={() => onSearchQueryChange("")}
                aria-label="Clear pin filter"
                className="absolute right-2 text-slate-400 hover:text-slate-200"
              >
                <X className="w-3 h-3" />
              </button>
            )}
          </div>
        </div>

        {/* Active Material Overlay Banner */}
        {(activeMaterialOverlay || materialOverlayLoading) && (
          <div className="pointer-events-auto flex flex-wrap items-center justify-between gap-2 self-start rounded-xl bg-[#111827]/95 border border-[#D4AF37]/55 px-3.5 py-2 text-xs shadow-xl backdrop-blur-md">
            {materialOverlayLoading && !activeMaterialOverlay ? (
              <span className="text-[#F0C75E] font-medium">
                Loading material spawn nodes...
              </span>
            ) : activeMaterialOverlay ? (
              <>
                <div className="flex items-center gap-2">
                  {activeMaterialOverlay.category === "world_boss" ? (
                    <Skull className="w-4 h-4 text-[#EF7938] shrink-0" />
                  ) : (
                    <Flower2 className="w-4 h-4 text-[#A5C83B] shrink-0" />
                  )}
                  <span className="font-semibold text-[#F0C75E] tabular-nums">
                    {getOverlayRemainingSummary(activeMaterialOverlay)}
                  </span>
                </div>
                {onClearMaterialOverlay && (
                  <button
                    type="button"
                    onClick={() => {
                      mapRef.current?.closePopup();
                      setSelectedMaterialNodeId(null);
                      onClearMaterialOverlay();
                    }}
                    className="rounded-lg bg-[#161F30] hover:bg-[#1C263B] border border-[#2D3B55] px-2 py-0.5 text-[11px] font-semibold text-slate-200 hover:text-[#F0C75E] transition-colors"
                  >
                    Clear
                  </button>
                )}
              </>
            ) : null}
          </div>
        )}

        {/* Dismissible Error Banner */}
        {error && (
          <div
            role="alert"
            className="pointer-events-auto flex items-center justify-between gap-3 rounded-xl bg-rose-950/90 border border-rose-500/45 px-3.5 py-2 text-xs text-rose-100 shadow-xl backdrop-blur-md max-w-2xl"
          >
            <div className="flex items-center gap-2 min-w-0">
              <AlertTriangle className="w-4 h-4 text-rose-400 shrink-0" />
              <span className="truncate">{error}</span>
            </div>
            <button
              type="button"
              onClick={onDismissError}
              aria-label="Dismiss map error"
              className="shrink-0 rounded-md px-2 py-0.5 text-[11px] font-semibold text-rose-200 hover:bg-rose-500/20"
            >
              Dismiss
            </button>
          </div>
        )}

        {/* Armed Add Pin Instruction Pill */}
        {addPinMode && !pendingPinDraft && (
          <div className="pointer-events-none inline-flex items-center gap-2 self-start rounded-xl bg-[#111827]/95 border border-[#F0C75E]/45 px-3 py-1.5 text-xs text-[#F0C75E] shadow-xl backdrop-blur-md">
            <Crosshair className="w-3.5 h-3.5" />
            <span>Click anywhere on the map to place a pin (Esc to cancel)</span>
          </div>
        )}
      </div>

      {/* Inline Pin Creation Popover */}
      {pendingPinDraft && (
        <div className="absolute top-28 right-4 z-30 w-80 rounded-2xl bg-[#111827]/95 border border-[#D4AF37]/45 p-4 shadow-2xl backdrop-blur-md">
          <div className="flex items-center justify-between mb-3">
            <div>
              <h3 className="text-xs font-bold uppercase tracking-wider text-[#F0C75E]">
                New Map Pin
              </h3>
              <p className="text-[11px] text-slate-400 tabular-nums mt-0.5">
                World ({pendingPinDraft.x.toFixed(1)},{" "}
                {pendingPinDraft.y.toFixed(1)})
              </p>
            </div>
            <button
              type="button"
              onClick={() => setPendingPinDraft(null)}
              aria-label="Close new pin form"
              className="rounded-lg p-1 text-slate-400 hover:text-slate-100 hover:bg-[#161F30]"
            >
              <X className="w-4 h-4" />
            </button>
          </div>

          <form onSubmit={(e) => void handleSubmitPendingPin(e)} className="space-y-2.5">
            <div>
              <label className="block text-[11px] font-medium text-slate-300 mb-1">
                Title
              </label>
              <input
                type="text"
                required
                maxLength={120}
                autoFocus
                value={pendingPinDraft.title}
                onChange={(e) =>
                  setPendingPinDraft((prev) =>
                    prev ? { ...prev, title: e.target.value } : null
                  )
                }
                placeholder="e.g. Philanemo Mushroom Route #1"
                className="w-full rounded-lg bg-[#0B101B] border border-[#1E293B] focus:border-[#D4AF37]/60 px-2.5 py-1.5 text-xs text-slate-100 outline-none"
              />
            </div>

            <div className="grid grid-cols-2 gap-2">
              <div>
                <label className="block text-[11px] font-medium text-slate-300 mb-1">
                  Category
                </label>
                <select
                  value={pendingPinDraft.category}
                  onChange={(e) =>
                    setPendingPinDraft((prev) =>
                      prev
                        ? { ...prev, category: e.target.value as PinCategory }
                        : null
                    )
                  }
                  className="w-full rounded-lg bg-[#0B101B] border border-[#1E293B] focus:border-[#D4AF37]/60 px-2 py-1.5 text-xs text-slate-100 outline-none"
                >
                  {(Object.keys(PIN_CATEGORY_STYLES) as PinCategory[]).map(
                    (cat) => (
                      <option key={cat} value={cat}>
                        {PIN_CATEGORY_STYLES[cat].shortLabel}
                      </option>
                    )
                  )}
                </select>
              </div>

              <div>
                <label className="block text-[11px] font-medium text-slate-300 mb-1">
                  Region
                </label>
                <select
                  value={pendingPinDraft.region}
                  onChange={(e) =>
                    setPendingPinDraft((prev) =>
                      prev ? { ...prev, region: e.target.value } : null
                    )
                  }
                  className="w-full rounded-lg bg-[#0B101B] border border-[#1E293B] focus:border-[#D4AF37]/60 px-2 py-1.5 text-xs text-slate-100 outline-none"
                >
                  {TEYVAT_REGIONS.map((region) => (
                    <option key={region} value={region}>
                      {region}
                    </option>
                  ))}
                  <option value="Teyvat">Teyvat</option>
                </select>
              </div>
            </div>

            <div>
              <label className="block text-[11px] font-medium text-slate-300 mb-1">
                Route Order # (optional, 1–999)
              </label>
              <input
                type="number"
                min={1}
                max={999}
                value={pendingPinDraft.routeOrder}
                onChange={(e) =>
                  setPendingPinDraft((prev) =>
                    prev ? { ...prev, routeOrder: e.target.value } : null
                  )
                }
                placeholder="e.g. 1, 2, 3..."
                className="w-full rounded-lg bg-[#0B101B] border border-[#1E293B] focus:border-[#D4AF37]/60 px-2.5 py-1.5 text-xs text-slate-100 outline-none tabular-nums"
              />
            </div>

            <div>
              <label className="block text-[11px] font-medium text-slate-300 mb-1">
                Notes (optional)
              </label>
              <textarea
                rows={2}
                maxLength={500}
                value={pendingPinDraft.notes}
                onChange={(e) =>
                  setPendingPinDraft((prev) =>
                    prev ? { ...prev, notes: e.target.value } : null
                  )
                }
                placeholder="Cliff ledge, respawn notes..."
                className="w-full rounded-lg bg-[#0B101B] border border-[#1E293B] focus:border-[#D4AF37]/60 px-2.5 py-1.5 text-xs text-slate-100 outline-none resize-none"
              />
            </div>

            <div className="flex items-center justify-end gap-2 pt-1">
              <button
                type="button"
                onClick={() => setPendingPinDraft(null)}
                className="rounded-lg px-3 py-1.5 text-xs font-medium text-slate-300 hover:bg-[#161F30]"
              >
                Cancel
              </button>
              <button
                type="submit"
                disabled={creatingPin || !pendingPinDraft.title.trim()}
                className="rounded-lg bg-[#D4AF37] hover:bg-[#F0C75E] px-3 py-1.5 text-xs font-bold text-[#0B101B] disabled:opacity-50 transition-colors"
              >
                {creatingPin ? "Saving..." : "Save Pin"}
              </button>
            </div>
          </form>
        </div>
      )}

      {/* Bottom Status & Zoom Controls */}
      <div className="pointer-events-none absolute bottom-4 left-4 right-4 z-20 flex items-center justify-between gap-3">
        <div className="pointer-events-auto flex items-center gap-2 rounded-xl bg-[#111827]/90 border border-[#1E293B] px-3 py-1.5 text-[11px] text-slate-400 shadow-lg backdrop-blur-md">
          <span className="tabular-nums text-slate-300">
            {activeMapKey === "teyvat"
              ? pinsLoading
                ? "Loading pins..."
                : `Pins: ${filteredPins.length} / ${pins.length}`
              : `${activeMeta.shortLabel} Sub-Map`}
          </span>
          <span className="text-slate-600">·</span>
          <span className="inline-flex items-center gap-1">
            <ShieldCheck className="w-3.5 h-3.5 text-emerald-400" />
            <span>Passive Read-Only</span>
          </span>
          <span className="hidden sm:inline text-slate-600">·</span>
          <span className="hidden sm:inline text-slate-400">
            WS: {wsState === "live" ? "Live" : wsState === "reconnecting" ? "Syncing" : "Offline"}
          </span>
        </div>

        <div className="pointer-events-auto flex items-center gap-1 rounded-xl bg-[#111827]/90 border border-[#1E293B] p-1 shadow-lg backdrop-blur-md">
          <button
            type="button"
            onClick={() => mapRef.current?.zoomIn()}
            aria-label="Zoom in"
            title="Zoom in"
            className="rounded-lg p-1.5 text-slate-300 hover:bg-[#161F30] hover:text-[#F0C75E] transition-colors"
          >
            <Plus className="w-4 h-4" />
          </button>
          <button
            type="button"
            onClick={() => mapRef.current?.zoomOut()}
            aria-label="Zoom out"
            title="Zoom out"
            className="rounded-lg p-1.5 text-slate-300 hover:bg-[#161F30] hover:text-[#F0C75E] transition-colors"
          >
            <Minus className="w-4 h-4" />
          </button>
          <button
            type="button"
            onClick={handleCenterOnPlayerOrOrigin}
            aria-label="Center map"
            title="Center on player"
            className="rounded-lg p-1.5 text-slate-300 hover:bg-[#161F30] hover:text-[#4CC2F1] transition-colors"
          >
            <LocateFixed className="w-4 h-4" />
          </button>
        </div>
      </div>

      {/* React Portal inside Leaflet Popup for Safe Interactive Pin Actions */}
      {selectedPin &&
        popupDomRef.current &&
        createPortal(
          <div className="p-3.5 text-slate-200 space-y-2.5">
            <div className="flex items-start justify-between gap-2 pr-4">
              <div className="min-w-0">
                <span
                  className={`inline-flex items-center rounded-md border px-1.5 py-0.5 text-[10px] font-semibold uppercase tracking-wider ${
                    PIN_CATEGORY_STYLES[selectedPin.category].badgeClass
                  }`}
                >
                  {PIN_CATEGORY_STYLES[selectedPin.category].shortLabel}
                </span>
                <h4 className="mt-1.5 text-xs font-bold text-slate-100 leading-snug">
                  {selectedPin.title}
                </h4>
              </div>
            </div>

            <div className="text-[11px] text-slate-400 tabular-nums flex items-center gap-2">
              <span>{selectedPin.region}</span>
              <span className="text-slate-600">·</span>
              <span>
                ({selectedPin.x.toFixed(1)}, {selectedPin.y.toFixed(1)})
              </span>
            </div>

            {selectedPin.notes && (
              <p className="text-[11px] leading-relaxed text-slate-300 bg-[#0B101B]/80 border border-[#1E293B] rounded-lg px-2.5 py-1.5">
                {selectedPin.notes}
              </p>
            )}

            {onUpdatePin && (
              <div className="flex items-center gap-1.5 pt-0.5">
                <label className="text-[10px] font-semibold uppercase tracking-wider text-slate-400 shrink-0">
                  Route #
                </label>
                <input
                  type="number"
                  min={1}
                  max={999}
                  value={routeOrderDraft}
                  onChange={(e) => setRouteOrderDraft(e.target.value)}
                  placeholder="None"
                  aria-label="Pin route order"
                  className="w-16 rounded-md bg-[#0B101B] border border-[#1E293B] focus:border-[#D4AF37]/60 px-2 py-1 text-[11px] text-slate-100 outline-none tabular-nums"
                />
                <button
                  type="button"
                  disabled={pinActionBusyId === selectedPin.id}
                  onClick={() => {
                    const trimmed = routeOrderDraft.trim();
                    const parsed = trimmed ? Number.parseInt(trimmed, 10) : null;
                    if (
                      parsed === null ||
                      (Number.isInteger(parsed) && parsed >= 1 && parsed <= 999)
                    ) {
                      void handleUpdateRouteOrder(selectedPin, parsed);
                    }
                  }}
                  className="rounded-md bg-[#D4AF37]/15 hover:bg-[#D4AF37]/25 border border-[#D4AF37]/40 px-2 py-1 text-[10px] font-semibold text-[#F0C75E] disabled:opacity-50"
                >
                  Set
                </button>
                {selectedPin.route_order !== null && (
                  <button
                    type="button"
                    disabled={pinActionBusyId === selectedPin.id}
                    onClick={() => {
                      setRouteOrderDraft("");
                      void handleUpdateRouteOrder(selectedPin, null);
                    }}
                    className="rounded-md bg-slate-800 hover:bg-slate-700 border border-slate-600 px-2 py-1 text-[10px] font-semibold text-slate-300 disabled:opacity-50"
                  >
                    Clear
                  </button>
                )}
              </div>
            )}

            <div className="flex items-center gap-2 pt-1">
              <button
                type="button"
                disabled={pinActionBusyId === selectedPin.id}
                onClick={() => void handleToggleCollected(selectedPin)}
                className={`flex-1 inline-flex items-center justify-center gap-1.5 rounded-lg border px-2.5 py-1.5 text-[11px] font-semibold transition-colors disabled:opacity-50 ${
                  selectedPin.collected
                    ? "bg-slate-800/80 border-slate-600 text-slate-200 hover:bg-slate-700"
                    : "bg-emerald-500/15 border-emerald-500/40 text-emerald-300 hover:bg-emerald-500/25"
                }`}
              >
                <CheckCircle2 className="w-3.5 h-3.5" />
                <span>
                  {selectedPin.collected ? "Unmark" : "Mark Collected"}
                </span>
              </button>

              {selectedPin.is_custom && (
                <button
                  type="button"
                  disabled={pinActionBusyId === selectedPin.id}
                  onClick={() => void handleDeletePin(selectedPin)}
                  aria-label="Delete custom pin"
                  title="Delete custom pin"
                  className="inline-flex items-center justify-center rounded-lg bg-rose-500/15 hover:bg-rose-500/25 border border-rose-500/40 p-1.5 text-rose-300 disabled:opacity-50 transition-colors"
                >
                  <Trash2 className="w-3.5 h-3.5" />
                </button>
              )}
            </div>
          </div>,
          popupDomRef.current
        )}

      {/* React Portal inside Leaflet Popup for Material Overlay Node */}
      {activeMaterialOverlay &&
        selectedMaterialNode &&
        !selectedPin &&
        popupDomRef.current &&
        createPortal(
          <div className="p-3.5 text-slate-200 space-y-2.5">
            <div className="flex items-start justify-between gap-2 pr-4">
              <div className="min-w-0">
                <span
                  className={`inline-flex items-center rounded-md border px-1.5 py-0.5 text-[10px] font-semibold uppercase tracking-wider ${
                    activeMaterialOverlay.category === "world_boss"
                      ? "bg-[#EF7938]/15 border-[#EF7938]/40 text-[#EF7938]"
                      : "bg-[#A5C83B]/15 border-[#A5C83B]/40 text-[#A5C83B]"
                  }`}
                >
                  {activeMaterialOverlay.category === "world_boss"
                    ? "World Boss"
                    : "Local Specialty"}
                </span>
                <h4 className="mt-1.5 text-xs font-bold text-slate-100 leading-snug">
                  {activeMaterialOverlay.material_name}
                </h4>
              </div>
            </div>

            <div className="text-[11px] text-slate-400 tabular-nums flex items-center gap-2">
              <span>{selectedMaterialNode.region}</span>
              <span className="text-slate-600">·</span>
              <span>
                ({selectedMaterialNode.x.toFixed(1)},{" "}
                {selectedMaterialNode.y.toFixed(1)})
              </span>
            </div>

            {selectedMaterialNode.description && (
              <p className="text-[11px] leading-relaxed text-slate-300 bg-[#0B101B]/80 border border-[#1E293B] rounded-lg px-2.5 py-1.5">
                {selectedMaterialNode.description}
              </p>
            )}

            {selectedMaterialNode.collected &&
              selectedMaterialNode.respawn_at && (
                <div className="flex items-center gap-1.5 rounded-lg bg-emerald-500/10 border border-emerald-500/30 px-2.5 py-1.5 text-[11px] text-emerald-300 tabular-nums">
                  <Clock className="w-3.5 h-3.5 shrink-0" />
                  <span>
                    {(() => {
                      const rem = getRemainingSecondsToIso(
                        selectedMaterialNode.respawn_at,
                        nowMs ?? Date.now()
                      );
                      return rem > 0
                        ? `Respawns in ${formatDurationDHMS(rem)}`
                        : "Respawning now...";
                    })()}
                  </span>
                </div>
              )}

            <div className="flex items-center gap-2 pt-0.5">
              <button
                type="button"
                disabled={
                  materialNodeBusyId === selectedMaterialNode.node_id ||
                  materialNodeBusyId === "__batch__"
                }
                onClick={() =>
                  void handleToggleMaterialNodeCollected(
                    activeMaterialOverlay.material_key,
                    selectedMaterialNode
                  )
                }
                className={`flex-1 inline-flex items-center justify-center gap-1.5 rounded-lg border px-2.5 py-1.5 text-[11px] font-semibold transition-colors disabled:opacity-50 ${
                  selectedMaterialNode.collected
                    ? "bg-slate-800/80 border-slate-600 text-slate-200 hover:bg-slate-700"
                    : "bg-[#D4AF37]/20 border-[#D4AF37]/50 text-[#F0C75E] hover:bg-[#D4AF37]/30"
                }`}
              >
                <CheckCircle2 className="w-3.5 h-3.5" />
                <span>
                  {materialNodeBusyId === selectedMaterialNode.node_id
                    ? "Syncing..."
                    : selectedMaterialNode.collected
                      ? "Uncollect"
                      : "Mark Collected"}
                </span>
              </button>
            </div>

            {overlappingMaterialNodes.length > 1 && (
              <div className="pt-2 border-t border-[#1E293B] space-y-1.5">
                <div className="flex items-center justify-between gap-2">
                  <span className="text-[10px] font-semibold uppercase tracking-wider text-slate-400">
                    Stacked nearby ({overlappingMaterialNodes.length})
                  </span>
                  {overlappingMaterialNodes.filter((n) => !n.collected).length >
                    1 && (
                    <button
                      type="button"
                      disabled={materialNodeBusyId !== null}
                      onClick={() =>
                        void handleCollectAllOverlapping(
                          activeMaterialOverlay.material_key,
                          overlappingMaterialNodes
                        )
                      }
                      className="rounded bg-[#D4AF37]/20 hover:bg-[#D4AF37]/30 border border-[#D4AF37]/40 px-1.5 py-0.5 text-[10px] font-semibold text-[#F0C75E] disabled:opacity-50"
                    >
                      {materialNodeBusyId === "__batch__"
                        ? "Syncing..."
                        : `Collect All (${overlappingMaterialNodes.filter((n) => !n.collected).length})`}
                    </button>
                  )}
                </div>
                <div className="max-h-28 overflow-y-auto space-y-1 pr-0.5">
                  {overlappingMaterialNodes.map((stackNode) => {
                    const isSelected =
                      stackNode.node_id === selectedMaterialNode.node_id;
                    const labelMatch = stackNode.description.match(/#\d+/);
                    const shortLabel = labelMatch
                      ? `${activeMaterialOverlay.material_name} ${labelMatch[0]}`
                      : stackNode.description || stackNode.node_id;
                    return (
                      <div
                        key={stackNode.node_id}
                        className={`flex items-center justify-between gap-1.5 rounded-md border px-2 py-1 text-[10px] ${
                          isSelected
                            ? "bg-[#151D2E] border-[#D4AF37]/40 text-slate-100"
                            : "bg-[#0B101B]/70 border-[#1E293B] text-slate-300"
                        }`}
                      >
                        <button
                          type="button"
                          onClick={() =>
                            setSelectedMaterialNodeId(stackNode.node_id)
                          }
                          className="truncate text-left hover:text-[#F0C75E] transition-colors flex-1 min-w-0"
                          title={stackNode.description || stackNode.node_id}
                        >
                          {stackNode.collected ? "✓ " : "○ "}
                          {shortLabel}
                        </button>
                        <button
                          type="button"
                          disabled={materialNodeBusyId !== null}
                          onClick={() =>
                            void handleToggleMaterialNodeCollected(
                              activeMaterialOverlay.material_key,
                              stackNode
                            )
                          }
                          className={`shrink-0 rounded border px-1.5 py-0.5 font-semibold transition-colors disabled:opacity-50 ${
                            stackNode.collected
                              ? "bg-slate-800 border-slate-600 text-slate-300 hover:bg-slate-700"
                              : "bg-[#D4AF37]/20 border-[#D4AF37]/40 text-[#F0C75E] hover:bg-[#D4AF37]/30"
                          }`}
                        >
                          {stackNode.collected ? "Undo" : "Collect"}
                        </button>
                      </div>
                    );
                  })}
                </div>
              </div>
            )}
          </div>,
          popupDomRef.current
        )}
      {/* React Portal inside Leaflet Popup for Official Exploration Layer Node */}
      {selectedExplorationNode &&
        !selectedPin &&
        !selectedMaterialNode &&
        popupDomRef.current &&
        createPortal(
          <div className="p-3.5 text-slate-200 space-y-2.5">
            <div className="pr-4">
              <span
                className="inline-flex items-center rounded-md border px-1.5 py-0.5 text-[10px] font-semibold uppercase tracking-wider"
                style={{
                  borderColor: `${EXPLORATION_LAYER_STYLE[selectedExplorationNode.layer_key].color}66`,
                  backgroundColor: `${EXPLORATION_LAYER_STYLE[selectedExplorationNode.layer_key].color}22`,
                  color:
                    EXPLORATION_LAYER_STYLE[selectedExplorationNode.layer_key]
                      .color,
                }}
              >
                {
                  EXPLORATION_LAYER_STYLE[selectedExplorationNode.layer_key]
                    .shortLabel
                }
              </span>
              <h4 className="mt-1.5 text-xs font-bold text-slate-100 leading-snug">
                {selectedExplorationNode.subtype}
              </h4>
            </div>

            <div className="text-[11px] text-slate-400 tabular-nums">
              ({selectedExplorationNode.x.toFixed(1)},{" "}
              {selectedExplorationNode.y.toFixed(1)})
            </div>

            <button
              type="button"
              disabled={
                explorationNodeBusyId === selectedExplorationNode.node_id
              }
              onClick={() =>
                void handleToggleExplorationNodeCollected(
                  selectedExplorationNode
                )
              }
              className={`w-full inline-flex items-center justify-center gap-1.5 rounded-lg border px-2.5 py-1.5 text-[11px] font-semibold transition-colors disabled:opacity-50 ${
                selectedExplorationNode.collected
                  ? "bg-slate-800/80 border-slate-600 text-slate-200 hover:bg-slate-700"
                  : "bg-emerald-500/15 border-emerald-500/40 text-emerald-300 hover:bg-emerald-500/25"
              }`}
            >
              <CheckCircle2 className="w-3.5 h-3.5" />
              <span>
                {explorationNodeBusyId === selectedExplorationNode.node_id
                  ? "Syncing..."
                  : selectedExplorationNode.collected
                    ? "Unmark Collected"
                    : "Mark Collected"}
              </span>
            </button>
          </div>,
          popupDomRef.current
        )}
    </section>
  );
}
