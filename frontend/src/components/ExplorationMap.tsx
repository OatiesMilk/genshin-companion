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
  Lock,
  Unlock,
  MapPin,
  Minus,
  Navigation,
  Play,
  Plus,
  RefreshCw,
  Route,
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
  buildGreedyMaterialRoute,
  buildOrderedPinRoute,
  findNearestUncollectedNode,
} from "../lib/routePlanner";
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
  compact?: boolean;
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
  onTrackerAction?: (action: "sync" | number | null) => Promise<boolean>;
  trackerStatus: TrackerStatusResponse | null;
  mapConfig?: MapConfigResponse | null;
  mapAssetRevision?: number;
  mapUpdateAvailable?: boolean;
  onOpenSettings?: () => void;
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
    badgeClass: "bg-[#D4AF37]/15 text-ui-gold-text border-[#D4AF37]/35",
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

const COLLECTED_BADGE = `<span class="absolute -bottom-1.5 -right-1.5 flex h-4 w-4 items-center justify-center rounded-full border border-[#0B101B] bg-emerald-500 text-xs font-black leading-none text-[#0B101B]">✓</span>`;

function buildPinIconHtml(pin: MapPinResponse): string {
  const style = PIN_CATEGORY_STYLES[pin.category];
  const opacity = pin.collected ? "0.45" : "1";
  const routeBadge =
    pin.route_order !== null && Number.isFinite(pin.route_order)
      ? `<span class="absolute -top-2 left-4 flex h-5 min-w-5 items-center justify-center rounded-full border bg-[#0B101B] px-1 text-xs font-bold leading-none text-[#F0C75E] tabular-nums" style="border-color:${style.color}">${pin.route_order}</span>`
      : "";

  return `
    <div style="position:relative;width:24px;height:24px;display:flex;align-items:center;justify-content:center;opacity:${opacity};">
      <div style="width:20px;height:20px;border-radius:9999px;background:#111827;border:2px solid ${style.color};box-shadow:0 0 10px ${style.ring};display:flex;align-items:center;justify-content:center;">
        <div style="width:7px;height:7px;border-radius:9999px;background:${style.color};"></div>
      </div>
      ${routeBadge}
      ${pin.collected ? COLLECTED_BADGE : ""}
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

  return `
    <div style="position:relative;width:${size}px;height:${size}px;display:flex;align-items:center;justify-content:center;opacity:${opacity};">
      ${outerRing}
      <div style="position:relative;width:${size - 4}px;height:${size - 4}px;border-radius:9999px;background:#0B101B;border:2.5px solid ${primaryColor};box-shadow:0 0 12px ${ringColor};display:flex;align-items:center;justify-content:center;">
        <div style="width:9px;height:9px;border-radius:9999px;background:${innerColor};"></div>
      </div>
      ${node.collected ? COLLECTED_BADGE : ""}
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
  compact = false,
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
  onTrackerAction,
  trackerStatus,
  mapConfig,
  mapAssetRevision = 0,
  mapUpdateAvailable = false,
  onOpenSettings,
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
  const routeLayerRef = useRef<L.LayerGroup | null>(null);
  const draftPinMarkerRef = useRef<L.Marker | null>(null);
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
  const [showRouteLine, setShowRouteLine] = useState(true);
  const [layersDrawerOpen, setLayersDrawerOpen] = useState(false);
  const [submapMenuOpen, setSubmapMenuOpen] = useState(false);
  const submapMenuRef = useRef<HTMLDivElement | null>(null);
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
  const lockedId = trackerStatus?.locked_floor_id ?? null;
  const [syncState, setSyncState] = useState<"idle" | "busy" | "done">("idle");
  useEffect(() => {
    if (syncState !== "done") return;
    const id = window.setTimeout(() => setSyncState("idle"), 3000);
    return () => window.clearTimeout(id);
  }, [syncState]);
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
  }, [activeMapKey, mapAssetRevision]);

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

    const undergroundLayer = L.layerGroup().addTo(map);
    const explorationCanvas = L.canvas({ padding: 0.5 });
    const explorationLayer = L.layerGroup().addTo(map);
    const routeLayer = L.layerGroup().addTo(map);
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
      minWidth: 320,
      maxWidth: 380,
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

    // Leaflet caches painted labels and popup dimensions across font changes.
    const scaleObserver = new MutationObserver(() => {
      if (map.hasLayer(gridLayer)) gridLayer.redraw();
      if (popup.isOpen()) popup.update();
    });
    scaleObserver.observe(document.documentElement, { attributeFilter: ["data-ui-scale"] });

    mapRef.current = map;
    undergroundLayerRef.current = undergroundLayer;
    routeLayerRef.current = routeLayer;
    pinsLayerRef.current = pinsLayer;
    materialLayerRef.current = materialLayer;
    explorationLayerRef.current = explorationLayer;
    explorationCanvasRef.current = explorationCanvas;
    popupRef.current = popup;

    const undergroundOverlayCache = undergroundOverlayCacheRef.current;

    return () => {
      resizeObserver.disconnect();
      scaleObserver.disconnect();
      map.remove();
      undergroundOverlayCache.clear();
      mapRef.current = null;
      gridLayerRef.current = null;
      undergroundLayerRef.current = null;
      if (draftPinMarkerRef.current) {
        draftPinMarkerRef.current.remove();
        draftPinMarkerRef.current = null;
      }
      routeLayerRef.current = null;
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

  // Show a live preview marker on the map at the exact clicked spot while drafting a new pin
  useEffect(() => {
    const map = mapRef.current;
    if (!map) return;

    if (!pendingPinDraft || activeMapKey !== "teyvat") {
      if (draftPinMarkerRef.current) {
        draftPinMarkerRef.current.remove();
        draftPinMarkerRef.current = null;
      }
      return;
    }

    const latLng = worldToLatLng(pendingPinDraft.x, pendingPinDraft.y);
    const previewHtml = `
      <div style="position:relative;width:28px;height:28px;display:flex;align-items:center;justify-content:center;">
        <span style="position:absolute;inset:0;border-radius:9999px;background:rgba(59,130,246,0.32);animation:ping 1.2s cubic-bezier(0,0,0.2,1) infinite;"></span>
        <span style="position:relative;width:14px;height:14px;border-radius:9999px;background:#3B82F6;border:2.5px solid #FFFFFF;box-shadow:0 2px 10px rgba(0,0,0,0.65);"></span>
      </div>
    `;

    if (!draftPinMarkerRef.current) {
      draftPinMarkerRef.current = L.marker(latLng, {
        interactive: false,
        zIndexOffset: 950,
        icon: L.divIcon({
          className: "teyvat-pin-icon",
          html: previewHtml,
          iconSize: [28, 28],
          iconAnchor: [14, 14],
        }),
      }).addTo(map);
    } else {
      draftPinMarkerRef.current.setLatLng(latLng);
    }
  }, [pendingPinDraft, activeMapKey]);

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

  // Close sub-map menu on outside click or Escape
  useEffect(() => {
    if (!submapMenuOpen) return;
    const onPointerDown = (ev: MouseEvent) => {
      if (
        submapMenuRef.current &&
        !submapMenuRef.current.contains(ev.target as Node)
      ) {
        setSubmapMenuOpen(false);
      }
    };
    const onKeyDown = (ev: KeyboardEvent) => {
      if (ev.key === "Escape") {
        setSubmapMenuOpen(false);
      }
    };
    document.addEventListener("mousedown", onPointerDown);
    window.addEventListener("keydown", onKeyDown);
    return () => {
      document.removeEventListener("mousedown", onPointerDown);
      window.removeEventListener("keydown", onKeyDown);
    };
  }, [submapMenuOpen]);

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

  const hasMapConfig = Boolean(mapConfig);
  const cfgMapKey = mapConfig?.map_key ?? "teyvat";
  const cfgHasReferenceMap = Boolean(mapConfig?.has_reference_map);
  const cfgReferenceUrl = mapConfig?.reference_url ?? null;
  const cfgTilesUrl = mapConfig?.tiles_url ?? null;
  const cfgMaxZoom = mapConfig?.max_zoom ?? 5;
  const cfgMaxNativeZoom = mapConfig?.max_native_zoom;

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

    const hasMatchedConfig = hasMapConfig && cfgMapKey === activeMapKey;
    const maxZoom = hasMatchedConfig ? cfgMaxZoom : 5;
    const defaultMeta = getSubmapDisplayMeta(activeMapKey);
    const maxNativeZoom =
      (hasMatchedConfig ? cfgMaxNativeZoom : undefined) ??
      defaultMeta.defaultMaxNativeZoom;
    const isUndergroundView =
      activeMapKey === "teyvat" && effectiveFloorModeRef.current === "underground";
    const surfaceOpacity = isUndergroundView ? 0.28 : 1;
    const tileOpacity = isUndergroundView ? 0.28 : 1;
    map.setMaxZoom(maxZoom);

    if (hasMatchedConfig && cfgHasReferenceMap && cfgReferenceUrl) {
      const refUrl = cfgReferenceUrl.includes("?")
        ? `${cfgReferenceUrl}&v=clean1_${mapAssetRevision}`
        : `${cfgReferenceUrl}?v=clean1_${mapAssetRevision}`;
      const overlay = L.imageOverlay(refUrl, MAP_BOUNDS, {
        interactive: false,
        opacity: surfaceOpacity,
        pane: "tilePane",
        zIndex: 2,
      }).addTo(map);
      referenceOverlayRef.current = overlay;
    }

    if (hasMatchedConfig && cfgTilesUrl) {
      const cacheBustedUrl = cfgTilesUrl.includes("?")
        ? `${cfgTilesUrl}&v=p0_2_${mapAssetRevision}`
        : `${cfgTilesUrl}?v=p0_2_${mapAssetRevision}`;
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
    hasMapConfig,
    cfgMapKey,
    cfgHasReferenceMap,
    cfgReferenceUrl,
    cfgTilesUrl,
    cfgMaxZoom,
    cfgMaxNativeZoom,
    mapAssetRevision,
  ]);

  // Only show fallback TeyvatGridLayer when no reference map image is available; dim surface layers in underground mode
  useEffect(() => {
    const map = mapRef.current;
    const gridLayer = gridLayerRef.current;
    const isUndergroundView =
      activeMapKey === "teyvat" && effectiveFloorMode === "underground";
    const surfaceOpacity = isUndergroundView ? 0.28 : 1;
    const tileAndGridOpacity = isUndergroundView ? 0.28 : 1;
    const shouldShowFallbackGrid =
      activeMapKey === "teyvat" &&
      isMapConfigForActiveSubmap(mapConfig, activeMapKey) &&
      mapConfig?.has_reference_map === false;

    referenceOverlayRef.current?.setOpacity(surfaceOpacity);
    hdTileLayerRef.current?.setOpacity(tileAndGridOpacity);

    if (map && gridLayer) {
      if (shouldShowFallbackGrid) {
        if (!map.hasLayer(gridLayer)) {
          gridLayer.addTo(map);
        }
        gridLayer.setOpacity(tileAndGridOpacity);
      } else if (map.hasLayer(gridLayer)) {
        map.removeLayer(gridLayer);
      }
    }
  }, [activeMapKey, effectiveFloorMode, mapConfig]);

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

  const nearestMaterialNode = useMemo(() => {
    if (activeMapKey !== "teyvat" || !activeMaterialOverlay) return null;
    return findNearestUncollectedNode(
      activeMaterialOverlay.nodes,
      visiblePlayerPosition
    );
  }, [activeMapKey, activeMaterialOverlay, visiblePlayerPosition]);

  const orderedPinRoute = useMemo(() => {
    if (activeMapKey !== "teyvat" || !showMyPins) return [];
    return buildOrderedPinRoute(filteredPins);
  }, [activeMapKey, showMyPins, filteredPins]);

  // Render dashed farming route polyline for active material overlay or numbered custom pins
  useEffect(() => {
    const routeLayer = routeLayerRef.current;
    if (!routeLayer) return;
    routeLayer.clearLayers();

    if (activeMapKey !== "teyvat" || !showRouteLine) return;

    let points: L.LatLngExpression[] = [];
    if (activeMaterialOverlay && activeMaterialOverlay.nodes.length > 0) {
      const greedy = buildGreedyMaterialRoute(
        activeMaterialOverlay.nodes,
        visiblePlayerPosition
      );
      if (greedy.length >= 1) {
        if (visiblePlayerPosition) {
          points.push(
            worldToLatLng(visiblePlayerPosition.x, visiblePlayerPosition.y)
          );
        }
        for (const wp of greedy) {
          points.push(worldToLatLng(wp.x, wp.y));
        }
      }
    } else if (orderedPinRoute.length >= 2) {
      points = orderedPinRoute.map((wp) => worldToLatLng(wp.x, wp.y));
    }

    if (points.length >= 2) {
      L.polyline(points, {
        color: "#3B82F6",
        weight: 2.5,
        opacity: 0.82,
        dashArray: "6 7",
        interactive: false,
      }).addTo(routeLayer);
    }
  }, [
    activeMapKey,
    showRouteLine,
    activeMaterialOverlay,
    orderedPinRoute,
    visiblePlayerPosition,
  ]);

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
      setShowMyPins(true);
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
  const confidenceToneClass = "ui-glass-bar text-ui-primary";

  const activeLayerCount =
    Object.values(enabledSubtypes).filter((arr) => arr.length > 0).length +
    (hideCollected ? 1 : 0) +
    (searchQuery.trim().length > 0 ? 1 : 0) +
    (effectiveFloorMode === "underground" ? 1 : 0);

  return (
    <section
      aria-label="Teyvat Exploration Map"
      className="relative flex-1 h-full overflow-hidden bg-ui-canvas select-none transition-colors duration-200"
    >
      {/* Self-hosted Leaflet Container */}
      <div
        ref={containerRef}
        className="absolute inset-0 h-full w-full z-0"
      />

      {/* Top HUD Overlay — Sleek Single Command Row */}
      <div className="pointer-events-none absolute top-3.5 left-3.5 right-3.5 z-20 flex flex-col gap-2">
        <div className="flex flex-wrap items-center justify-between gap-2">
          {/* Left Command Cluster: Sub-Map Dropdown + Compact Coords */}
          <div className="pointer-events-auto flex flex-wrap items-center gap-2">
            {/* Compact Sub-Map Selector Dropdown */}
            <div ref={submapMenuRef} className="relative">
              <button
                type="button"
                disabled={trackerBusy}
                aria-expanded={submapMenuOpen}
                aria-label="Switch map region"
                onClick={() => setSubmapMenuOpen((prev) => !prev)}
                className="ui-glass-bar inline-flex h-9 items-center gap-2 rounded-xl px-3 text-sm font-semibold text-ui-primary hover:bg-ui-hover/80 transition-colors duration-150 disabled:opacity-50"
              >
                <Compass className="w-4 h-4 text-ui-secondary shrink-0" />
                <span className="text-ui-primary tracking-wide">
                  {activeMeta.shortLabel}
                </span>
                {trackerStatus?.mode === "mock" && (
                  <span className="rounded bg-ui-gold-soft border border-ui-gold-border px-1 py-0.5 text-xs font-bold tracking-wider text-ui-gold-text">
                    MOCK
                  </span>
                )}
                <ChevronDown
                  className={`w-4 h-4 text-ui-muted transition-transform duration-150 ${
                    submapMenuOpen ? "rotate-180 text-ui-gold-text" : ""
                  }`}
                />
              </button>

              {submapMenuOpen && (
                <div
                  role="menu"
                  aria-label="Sub-Map Switcher"
                  className="ui-glass-panel absolute left-0 top-full mt-1.5 z-40 w-72 rounded-xl p-1.5 space-y-0.5"
                >
                  {SUBMAP_ORDER.map((key) => {
                    const meta = getSubmapDisplayMeta(key);
                    const info = submaps.find((s) => s.map_key === key);
                    const active = activeMapKey === key;
                    const fullName = info?.name ?? meta.name;
                    return (
                      <button
                        key={key}
                        type="button"
                        role="menuitem"
                        disabled={trackerBusy}
                        onClick={() => {
                          setSubmapMenuOpen(false);
                          void onSelectSubmap?.(key);
                        }}
                        className={`flex w-full items-center justify-between gap-2 rounded-lg px-2.5 py-1.5 text-sm font-medium transition-colors duration-150 ${
                          active
                            ? "bg-ui-gold-soft text-ui-gold-text font-semibold"
                            : "text-ui-primary hover:bg-ui-hover"
                        }`}
                      >
                        <span className="truncate">{fullName}</span>
                        {active && (
                          <span className="h-1.5 w-1.5 rounded-full bg-ui-gold shrink-0" />
                        )}
                      </button>
                    );
                  })}
                </div>
              )}
            </div>

            {/* Compact Live Coordinates & Bearing */}
            {!compact && <div className="ui-glass-bar inline-flex h-9 items-center gap-2 rounded-xl px-3 text-sm text-ui-secondary tabular-nums">
              <MapPin className="w-4 h-4 text-ui-muted shrink-0" />
              <span className="font-mono text-sm text-ui-primary">
                {visiblePlayerPosition
                  ? `${visiblePlayerPosition.x.toFixed(0)}, ${visiblePlayerPosition.y.toFixed(0)}`
                  : "0, 0"}
              </span>
              <span className="text-ui-muted">·</span>
              <span className="inline-flex items-center gap-1 font-mono text-sm text-ui-secondary">
                <Navigation className="w-4 h-4 text-ui-muted" />
                {visiblePlayerPosition
                  ? `${normalizeAngle(visiblePlayerPosition.angle).toFixed(0)}°`
                  : "0°"}
              </span>
              {serverDay && (
                <>
                  <span className="hidden 2xl:inline text-ui-muted">·</span>
                  <span className="hidden 2xl:inline text-sm text-ui-muted">
                    {serverTimezone ?? "UTC+8"} · {serverDay}
                  </span>
                </>
              )}
            </div>}
          </div>

          {/* Right Command Cluster (clears Expand Panel button when sidebar is collapsed) */}
          <div
            className={`pointer-events-auto flex flex-wrap items-center gap-1.5 ${
              compact ? "mr-28" : sidebarCollapsed ? "mr-40" : ""
            }`}
          >
            {mapUpdateAvailable && onOpenSettings && (
              <button
                type="button"
                onClick={onOpenSettings}
                title="New HoYoLAB map data available — open Settings to sync"
                className="ui-glass-bar inline-flex h-9 items-center gap-1.5 rounded-xl border border-ui-gold-border bg-ui-gold-soft px-2.5 text-sm font-semibold text-ui-gold-text hover:bg-ui-hover transition-colors duration-150"
              >
                <RefreshCw className="w-4 h-4" />
                <span className="hidden xl:inline">Map Update</span>
              </button>
            )}

            {/* Confidence / Signal Status Pill */}
            <div
              className={`inline-flex h-9 items-center gap-1.5 px-2.5 rounded-xl border text-sm font-semibold tabular-nums ${confidenceToneClass}`}
            >
              <span
                className={`h-2 w-2 rounded-full ${
                  trackerStatus?.paused_reason ? "bg-amber-400" : isFixLost
                    ? "bg-rose-400"
                    : isRunning
                      ? "bg-emerald-400 animate-pulse"
                      : "bg-slate-400"
                }`}
              />
              <span>
                {!isRunning
                  ? "Idle"
                  : trackerStatus?.paused_reason ? "Paused" : isFixLost
                    ? "Signal Lost"
                    : `${confidencePct !== null ? `${confidencePct}%` : "Syncing"}`}
              </span>
            </div>

            {/* Start / Stop Minimap Tracker (Solid high-contrast CTA over any map terrain) */}
            <button
              type="button"
              onClick={() => void onToggleTracker()}
              disabled={trackerBusy}
              className={`inline-flex h-9 items-center gap-1.5 px-3 rounded-xl text-sm font-semibold shadow-glass transition-colors duration-150 disabled:opacity-50 ${
                isRunning
                  ? "bg-rose-600 hover:bg-rose-700 text-white border border-rose-500/40"
                  : "bg-ui-gold hover:bg-ui-gold-hover text-ui-gold-ink border border-transparent"
              }`}
            >
              {isRunning ? (
                <>
                  <Square className="w-4 h-4 fill-current" />
                  <span>{trackerBusy ? "Stopping..." : "Stop"}</span>
                </>
              ) : (
                <>
                  <Play className="w-4 h-4 fill-current" />
                  <span>{trackerBusy ? "Starting..." : "Start Tracker"}</span>
                </>
              )}
            </button>

            {isRunning && trackerStatus?.mode === "live" && onTrackerAction && (
              <button
                type="button"
                disabled={trackerBusy || resyncBusy}
                title="Open the in-game map (M) and center your player arrow"
                onClick={async () => {
                  setSyncState("busy");
                  setSyncState(await onTrackerAction("sync") ? "done" : "idle");
                }}
                className="ui-glass-bar h-9 px-2.5 rounded-xl text-sm font-semibold text-ui-primary hover:text-ui-gold-text disabled:opacity-50"
              >
                {syncState === "busy" ? "Matching…" : syncState === "done" ? "Synced" : "Sync M"}
              </button>
            )}

            {/* Re-sync button */}
            {isRunning && (
              <button
                type="button"
                disabled={resyncBusy || trackerBusy}
                onClick={() => {
                  setResyncBusy(true);
                  void api
                    .resyncTracker()
                    .catch(() => {})
                    .finally(() => setResyncBusy(false));
                }}
                title="Force fresh global + city position re-lock"
                aria-label="Re-sync tracker"
                className="ui-glass-bar inline-flex h-9 items-center gap-1.5 px-2.5 rounded-xl text-sm font-semibold text-ui-primary hover:text-ui-gold-text transition-colors duration-150 disabled:opacity-50"
              >
                <RefreshCw
                  className={`w-4 h-4 ${resyncBusy ? "animate-spin" : ""}`}
                />
                <span className="hidden lg:inline">Re-sync</span>
              </button>
            )}

            {/* Auto-Follow Toggle */}
            <button
              type="button"
              onClick={handleToggleAutoFollow}
              aria-pressed={autoFollow}
              title="Toggle Auto-Follow on player position"
              className={`inline-flex h-9 items-center gap-1.5 px-2.5 rounded-xl border text-sm font-semibold shadow-glass transition-colors duration-150 ${
                autoFollow
                  ? "bg-ui-gold text-ui-gold-ink border-transparent"
                  : "ui-glass-bar text-ui-secondary hover:text-ui-primary"
              }`}
            >
              <LocateFixed className="w-4 h-4" />
              <span className="hidden lg:inline">Follow</span>
            </button>

            {/* Add Custom Pin Mode (Teyvat-only) */}
            {activeMapKey === "teyvat" && (
              <button
                type="button"
                onClick={() => {
                  setAddPinMode((prev) => {
                    const next = !prev;
                    if (next) {
                      setLayersDrawerOpen(false);
                      setSubmapMenuOpen(false);
                    }
                    return next;
                  });
                  setPendingPinDraft(null);
                }}
                aria-pressed={addPinMode}
                className={`inline-flex h-9 items-center gap-1.5 px-2.5 rounded-xl border text-sm font-semibold backdrop-blur-md shadow-glass transition-colors duration-150 ${
                  addPinMode
                    ? "bg-ui-gold-soft border-ui-gold text-ui-gold-text"
                    : "ui-glass-bar text-ui-primary hover:text-ui-gold-text"
                }`}
              >
                <Plus className="w-4 h-4" />
                <span>{addPinMode ? "Cancel" : "Add Pin"}</span>
              </button>
            )}
          </div>
        </div>

        {trackerStatus?.paused_reason && (
          <div role="status" className="ui-glass-bar self-start rounded-lg px-3 py-2 text-sm text-ui-gold-text">
            {trackerStatus.paused_reason}
          </div>
        )}
        {/* Collapsible Left Layers Trigger + Active Floor Chip */}
        <div
          ref={filterBarRef}
          className="pointer-events-none flex flex-col items-start gap-2 self-start"
        >
          <div className="pointer-events-auto flex items-center gap-1.5">
            <button
              type="button"
              aria-expanded={layersDrawerOpen}
              onClick={() => setLayersDrawerOpen((prev) => !prev)}
              className={`inline-flex h-9 items-center gap-1.5 rounded-xl border px-3 text-sm font-semibold shadow-glass transition-colors duration-150 ${
                layersDrawerOpen || activeLayerCount > 0
                  ? "bg-ui-gold text-ui-gold-ink border-transparent"
                  : "ui-glass-bar text-ui-primary hover:bg-ui-hover/80"
              }`}
            >
              <Layers className="w-4 h-4" />
              <span>Layers &amp; Filters</span>
              {activeLayerCount > 0 && (
                <span className="rounded-full bg-ui-gold px-1.5 py-0.5 text-xs font-bold text-ui-gold-ink tabular-nums">
                  {activeLayerCount}
                </span>
              )}
              <ChevronDown
                className={`w-4 h-4 transition-transform duration-150 ${
                  layersDrawerOpen ? "rotate-180" : ""
                }`}
              />
            </button>

            {activeMapKey === "teyvat" && effectiveFloorMode === "underground" && (
              <button
                type="button"
                onClick={() =>
                  activeFloorObj
                    ? handleFocusUndergroundFloor(activeFloorObj)
                    : setLayersDrawerOpen(true)
                }
                className="ui-badge-info inline-flex min-h-9 items-center gap-1.5 rounded-xl border px-2.5 text-sm font-semibold backdrop-blur-md shadow-glass"
              >
                <Layers className="w-4 h-4" />
                <span className="max-w-sm break-words">
                  {activeFloorObj?.short_name ||
                    activeFloorObj?.name ||
                    "Underground"}
                </span>
              </button>
            )}
          </div>

          {/* Collapsible Left Frosted-Glass Layers Drawer */}
          {layersDrawerOpen && (
            <div className="pointer-events-auto ui-glass-panel w-80 max-h-[calc(100dvh-13rem)] overflow-y-auto teyvat-scroll rounded-2xl p-3 space-y-3">
              {/* Search + Hide Collected */}
              <div className="space-y-2">
                <div className="relative flex items-center">
                  <Search className="pointer-events-none absolute left-2.5 w-4 h-4 text-ui-muted" />
                  <input
                    type="text"
                    value={searchQuery}
                    onChange={(e) => onSearchQueryChange(e.target.value)}
                    placeholder="Filter pins..."
                    aria-label="Filter map pins"
                    className="w-full rounded-lg bg-ui-inset border border-ui-subtle focus:border-ui-gold pl-8 pr-7 py-1.5 text-sm text-ui-primary placeholder:text-ui-muted outline-none"
                  />
                  {searchQuery.length > 0 && (
                    <button
                      type="button"
                      onClick={() => onSearchQueryChange("")}
                      aria-label="Clear pin filter"
                      className="absolute right-2 text-ui-muted hover:text-ui-primary"
                    >
                      <X className="w-4 h-4" />
                    </button>
                  )}
                </div>

                <button
                  type="button"
                  onClick={() => onHideCollectedChange(!hideCollected)}
                  aria-pressed={hideCollected}
                  className={`flex w-full items-center justify-between rounded-lg border px-2.5 py-1.5 text-sm font-medium transition-colors duration-150 ${
                    hideCollected
                      ? "ui-badge-ok"
                      : "bg-ui-inset border-ui-subtle text-ui-secondary hover:text-ui-primary"
                  }`}
                >
                  <span className="inline-flex items-center gap-1.5">
                    {hideCollected ? (
                      <EyeOff className="w-4 h-4" />
                    ) : (
                      <Eye className="w-4 h-4" />
                    )}
                    <span>Hide Collected</span>
                  </span>
                  <span className="text-xs font-bold uppercase">
                    {hideCollected ? "ON" : "OFF"}
                  </span>
                </button>
              </div>

              {/* Floor View Switcher (Teyvat-only) */}
              {activeMapKey === "teyvat" && (
                <div className="space-y-1.5 pt-2 border-t border-ui-subtle">
                  <div className="text-xs font-semibold uppercase tracking-wider text-ui-muted">
                    Floor View
                  </div>
                  <fieldset
                    disabled={lockedId !== null}
                    role="group"
                    aria-label="Floor View Switcher"
                    className="grid grid-cols-3 gap-1 rounded-lg bg-ui-inset border border-ui-subtle p-1"
                  >
                    <button
                      type="button"
                      aria-pressed={effectiveFloorMode === "surface"}
                      onClick={() => onManualFloorOverrideChange?.("surface")}
                      className={`rounded-md px-2 py-1 text-sm font-semibold transition-colors duration-150 ${
                        effectiveFloorMode === "surface"
                          ? "bg-ui-card text-ui-gold-text border border-ui-gold-border"
                          : "text-ui-secondary hover:text-ui-primary border border-transparent"
                      }`}
                    >
                      Surface
                    </button>
                    <button
                      type="button"
                      aria-pressed={effectiveFloorMode === "underground"}
                      onClick={() =>
                        onManualFloorOverrideChange?.("underground")
                      }
                      className={`rounded-md px-2 py-1 text-sm font-semibold transition-colors duration-150 ${
                        effectiveFloorMode === "underground"
                          ? "ui-badge-info border"
                          : "text-ui-secondary hover:text-ui-primary border border-transparent"
                      }`}
                    >
                      Caves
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
                      className={`rounded-md px-2 py-1 text-sm font-semibold transition-colors duration-150 ${
                        manualFloorOverride === null
                          ? "ui-badge-ok border"
                          : "text-ui-secondary hover:text-ui-primary border border-transparent"
                      }`}
                    >
                      Auto
                    </button>
                  </fieldset>

                  {effectiveFloorMode === "underground" &&
                    cachedFloorOptions.length > 0 && (
                      <select
                        disabled={lockedId !== null}
                        aria-label="Underground floor overlay"
                        value={
                          selectedFloorId !== null ? String(selectedFloorId) : ""
                        }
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
                        className="w-full rounded-lg bg-ui-inset border border-ui-subtle focus:border-ui-gold px-2 py-1.5 text-sm text-ui-primary outline-none"
                      >
                        <option value="">
                          {activeFloorName
                            ? `Tracked: ${activeFloorName}`
                            : `Nearby Caves (${nearbyCachedFloors.length})`}
                        </option>
                        {cachedFloorOptions.map((floor) => (
                          <option
                            key={floor.floor_id}
                            value={String(floor.floor_id)}
                          >
                            {floor.short_name
                              ? `${floor.name} (${floor.short_name})`
                              : floor.name}
                            {floor.region ? ` · ${floor.region}` : ""}
                          </option>
                        ))}
                      </select>
                    )}
                  {effectiveFloorMode === "underground" && onTrackerAction && (
                    <button
                      type="button"
                      aria-pressed={lockedId !== null}
                      disabled={trackerBusy || (lockedId ?? selectedFloorId ?? activeFloorId) === null}
                      onClick={() => void onTrackerAction(lockedId !== null ? null : selectedFloorId ?? activeFloorId)}
                      className="ui-glass-bar inline-flex items-center gap-2 rounded-lg px-3 py-2 text-sm font-semibold text-ui-gold-text disabled:opacity-60"
                    >
                      {lockedId !== null ? <Lock size={16} /> : <Unlock size={16} />}
                      {lockedId !== null ? "Unlock floor" : "Lock selected floor"}
                    </button>
                  )}
                </div>
              )}

              {/* Official Exploration Layers (Inline Accordions) */}
              {layerSummaries.some((s) => s.total_count > 0) && (
                <div className="space-y-1 pt-2 border-t border-ui-subtle">
                  <div className="text-xs font-semibold uppercase tracking-wider text-ui-muted mb-1">
                    Exploration Layers
                  </div>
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
                            return combined.length > 0
                              ? combined
                              : style.subtypes;
                          })()
                        : style.subtypes;

                    return (
                      <div
                        key={summary.layer_key}
                        className="rounded-lg bg-ui-inset/70 border border-ui-subtle overflow-hidden"
                      >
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
                              setOpenDropdown(
                                isOpen ? null : summary.layer_key
                              );
                              if (!loaded) {
                                void ensureExplorationLayerLoaded(
                                  summary.layer_key
                                );
                              }
                            }
                          }}
                          className={`flex w-full items-center justify-between gap-2 px-2.5 py-1.5 text-sm font-medium transition-colors duration-150 tabular-nums ${
                            activeCount > 0
                              ? "text-ui-gold-text bg-ui-gold-soft"
                              : "text-ui-primary hover:bg-ui-hover/60"
                          }`}
                        >
                          <span className="flex items-center gap-2 truncate">
                            <span
                              className="h-2 w-2 rounded-full shrink-0"
                              style={{ backgroundColor: style.color }}
                            />
                            <span className="truncate">{style.shortLabel}</span>
                          </span>

                          <span className="flex items-center gap-1.5 shrink-0">
                            {loading ? (
                              <span className="text-xs text-ui-muted">
                                ...
                              </span>
                            ) : activeCount > 0 && !isSingleSubtype ? (
                              <span className="rounded bg-ui-gold-soft border border-ui-gold-border px-1.5 text-xs font-semibold text-ui-gold-text">
                                {activeCount === style.subtypes.length
                                  ? "All"
                                  : activeCount}
                              </span>
                            ) : (
                              <span className="text-xs text-ui-muted">
                                {(loaded
                                  ? loaded.collected_count
                                  : summary.collected_count) > 0
                                  ? `${loaded ? loaded.collected_count : summary.collected_count}/${summary.total_count}`
                                  : summary.total_count}
                              </span>
                            )}
                            {!isSingleSubtype && (
                              <ChevronDown
                                className={`w-4 h-4 text-ui-muted transition-transform duration-150 ${
                                  isOpen ? "rotate-180 text-ui-gold-text" : ""
                                }`}
                              />
                            )}
                          </span>
                        </button>

                        {(loaded
                          ? loaded.collected_count
                          : summary.collected_count) > 0 && (
                          <div className="h-[2px] w-full bg-ui-subtle">
                            <div
                              className="h-full bg-ui-gold transition-all duration-300"
                              style={{
                                width: `${Math.min(
                                  100,
                                  Math.round(
                                    ((loaded
                                      ? loaded.collected_count
                                      : summary.collected_count) /
                                      Math.max(1, summary.total_count)) *
                                      100
                                  )
                                )}%`,
                              }}
                            />
                          </div>
                        )}

                        {!isSingleSubtype && isOpen && (
                          <div className="border-t border-ui-subtle p-1.5 space-y-1 bg-ui-card/60">
                            <div className="flex items-center justify-end gap-1 px-1 pb-1 border-b border-ui-subtle">
                              <button
                                type="button"
                                onClick={() =>
                                  void handleSetAllLayerSubtypes(
                                    summary.layer_key,
                                    true
                                  )
                                }
                                className="rounded px-1.5 py-0.5 text-xs font-semibold text-ui-gold-text hover:bg-ui-gold-soft"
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
                                className="rounded px-1.5 py-0.5 text-xs font-semibold text-ui-muted hover:text-ui-primary hover:bg-ui-hover"
                              >
                                None
                              </button>
                            </div>
                            <div className="max-h-44 overflow-y-auto teyvat-scroll space-y-0.5">
                              {visibleSubtypes.map((sub) => {
                                const checked = selected.includes(sub.value);
                                const subNodes = loaded
                                  ? loaded.nodes.filter(
                                      (n) => n.subtype === sub.value
                                    )
                                  : null;
                                const subCount = subNodes ? subNodes.length : null;
                                const subCollected = subNodes
                                  ? subNodes.filter((n) => n.collected).length
                                  : 0;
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
                                    className={`flex w-full items-center justify-between gap-2 rounded-md px-2 py-1 text-sm transition-colors ${
                                      checked
                                        ? "bg-ui-gold-soft text-ui-gold-text font-semibold"
                                        : "text-ui-secondary hover:bg-ui-hover hover:text-ui-primary"
                                    }`}
                                  >
                                    <span className="flex items-center gap-2 min-w-0 text-left">
                                      <span
                                        className={`flex h-4 w-4 shrink-0 items-center justify-center rounded border text-xs ${
                                          checked
                                            ? "bg-ui-gold border-ui-gold text-ui-gold-ink font-bold"
                                            : "border-ui-strong bg-ui-card"
                                        }`}
                                      >
                                        {checked ? "✓" : ""}
                                      </span>
                                      <span className="min-w-0 break-words">
                                        {sub.label}
                                      </span>
                                    </span>
                                    {subCount !== null && (
                                      <span className="text-xs text-ui-muted tabular-nums">
                                        {subCollected > 0
                                          ? `${subCollected}/${subCount}`
                                          : subCount}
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
                </div>
              )}

              {/* Personal / Custom Pins (Teyvat-only) */}
              {activeMapKey === "teyvat" && (
                <div className="space-y-1.5 pt-2 border-t border-ui-subtle">
                  <div className="flex items-center justify-between gap-1.5">
                    <span className="text-xs font-semibold uppercase tracking-wider text-ui-muted">
                      My Pins
                    </span>
                    <div className="flex items-center gap-1">
                      {orderedPinRoute.length >= 2 && (
                        <button
                          type="button"
                          aria-pressed={showRouteLine}
                          onClick={() => setShowRouteLine((prev) => !prev)}
                          className={`inline-flex items-center gap-1 rounded-md border px-2 py-0.5 text-xs font-semibold transition-colors ${
                            showRouteLine
                              ? "bg-ui-gold-soft border-ui-gold-border text-ui-gold-text"
                              : "bg-ui-inset border-ui-subtle text-ui-muted"
                          }`}
                        >
                          <Route className="w-4 h-4" />
                          <span>Route</span>
                        </button>
                      )}
                      <button
                        type="button"
                        onClick={() => setShowMyPins((prev) => !prev)}
                        className={`rounded-md border px-2 py-0.5 text-xs font-bold transition-colors ${
                          showMyPins
                            ? "ui-badge-ok"
                            : "bg-ui-inset border-ui-subtle text-ui-muted"
                        }`}
                      >
                        {showMyPins ? "Visible" : "Hidden"}
                      </button>
                    </div>
                  </div>

                  {showMyPins && (
                    <div className="flex flex-wrap gap-1">
                      {CATEGORY_FILTER_ORDER.map((category) => {
                        const active = categoryFilter === category;
                        const label =
                          category === "all"
                            ? "All"
                            : PIN_CATEGORY_STYLES[category].shortLabel;
                        const dotColor =
                          category === "all"
                            ? "#D4AF37"
                            : PIN_CATEGORY_STYLES[category].color;
                        return (
                          <button
                            key={category}
                            type="button"
                            onClick={() => onCategoryFilterChange(category)}
                            className={`inline-flex items-center gap-1.5 rounded-md border px-2 py-1 text-sm font-medium transition-colors ${
                              active
                                ? "bg-ui-gold-soft border-ui-gold-border text-ui-gold-text font-semibold"
                                : "bg-ui-inset border-ui-subtle text-ui-secondary hover:text-ui-primary"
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

        {/* Active Material Overlay Banner */}
        {(activeMaterialOverlay || materialOverlayLoading) && (
          <div className="pointer-events-auto flex flex-wrap items-center justify-between gap-2 self-start rounded-xl ui-glass-panel border border-ui-gold-border px-3.5 py-2 text-sm shadow-xl backdrop-blur-md">
            {materialOverlayLoading && !activeMaterialOverlay ? (
              <span className="text-ui-gold-text font-medium">
                Loading material spawn nodes...
              </span>
            ) : activeMaterialOverlay ? (
              <>
                <div className="flex items-center gap-2">
                  {activeMaterialOverlay.category === "world_boss" ? (
                    <Skull className="w-4 h-4 text-ui-secondary shrink-0" />
                  ) : (
                    <Flower2 className="w-4 h-4 text-ui-secondary shrink-0" />
                  )}
                  <span className="font-semibold text-ui-primary tabular-nums">
                    {getOverlayRemainingSummary(activeMaterialOverlay)}
                  </span>
                </div>
                <div className="flex items-center gap-1.5">
                  {nearestMaterialNode && (
                    <button
                      type="button"
                      onClick={() => {
                        const target = nearestMaterialNode.node;
                        if (autoFollow) onAutoFollowChange(false);
                        mapRef.current?.setView(
                          worldToLatLng(target.x, target.y),
                          Math.max(mapRef.current.getZoom(), 4),
                          { animate: true }
                        );
                        setSelectedPinId(null);
                        setSelectedExplorationRef(null);
                        setSelectedMaterialNodeId(target.node_id);
                        if (mapRef.current && popupRef.current) {
                          popupRef.current.setLatLng(
                            worldToLatLng(target.x, target.y)
                          );
                          popupRef.current.openOn(mapRef.current);
                        }
                      }}
                      title="Focus nearest uncollected node"
                      className="inline-flex items-center gap-1 rounded-lg bg-ui-gold hover:bg-ui-gold-hover px-2 py-0.5 text-sm font-semibold text-ui-gold-ink transition-colors duration-150 tabular-nums"
                    >
                      <Navigation className="w-4 h-4" />
                      <span>
                        {visiblePlayerPosition
                          ? `Next: ${nearestMaterialNode.distance}u ${nearestMaterialNode.direction}`
                          : "Next Node"}
                      </span>
                    </button>
                  )}
                  <button
                    type="button"
                    aria-pressed={showRouteLine}
                    onClick={() => setShowRouteLine((prev) => !prev)}
                    title="Toggle dashed farming route line"
                    className={`inline-flex items-center gap-1 rounded-lg border px-2 py-0.5 text-sm font-semibold transition-colors duration-150 ${
                      showRouteLine
                        ? "bg-ui-gold-soft border-ui-gold-border text-ui-gold-text"
                        : "bg-ui-card border-ui-strong text-ui-secondary hover:text-ui-primary"
                    }`}
                  >
                    <Route className="w-4 h-4" />
                    <span>Route</span>
                  </button>
                  {onClearMaterialOverlay && (
                    <button
                      type="button"
                      onClick={() => {
                        mapRef.current?.closePopup();
                        setSelectedMaterialNodeId(null);
                        onClearMaterialOverlay();
                      }}
                      className="rounded-lg bg-ui-card hover:bg-ui-hover border border-ui-strong px-2 py-0.5 text-sm font-semibold text-ui-primary transition-colors duration-150"
                    >
                      Clear
                    </button>
                  )}
                </div>
              </>
            ) : null}
          </div>
        )}

        {/* Dismissible Error Banner */}
        {error && (
          <div
            role="alert"
            className="pointer-events-auto flex items-center justify-between gap-3 rounded-xl bg-rose-950/90 border border-rose-500/45 px-3.5 py-2 text-sm text-rose-100 shadow-xl backdrop-blur-md max-w-2xl"
          >
            <div className="flex items-center gap-2 min-w-0">
              <AlertTriangle className="w-4 h-4 text-rose-400 shrink-0" />
              <span className="truncate">{error}</span>
            </div>
            <button
              type="button"
              onClick={onDismissError}
              aria-label="Dismiss map error"
              className="shrink-0 rounded-md px-2 py-0.5 text-xs font-semibold text-rose-200 hover:bg-rose-500/20"
            >
              Dismiss
            </button>
          </div>
        )}

        {/* Armed Add Pin Instruction Pill */}
        {addPinMode && !pendingPinDraft && (
          <div className="pointer-events-none inline-flex items-center gap-2 self-start rounded-xl ui-glass-panel border border-ui-gold-border px-3 py-1.5 text-sm text-ui-gold-text shadow-xl backdrop-blur-md">
            <Crosshair className="w-4 h-4" />
            <span>Click anywhere on the map to place a pin (Esc to cancel)</span>
          </div>
        )}
      </div>

      {/* Inline Pin Creation Popover */}
      {pendingPinDraft && (
        <div className="absolute top-28 right-4 z-30 w-80 rounded-2xl ui-glass-panel border border-ui-gold-border p-4 shadow-2xl backdrop-blur-md">
          <div className="flex items-center justify-between mb-3">
            <div>
              <h3 className="text-sm font-bold uppercase tracking-wider text-ui-gold-text">
                New Map Pin
              </h3>
              <p className="text-xs text-ui-secondary tabular-nums mt-0.5">
                World ({pendingPinDraft.x.toFixed(1)},{" "}
                {pendingPinDraft.y.toFixed(1)})
              </p>
            </div>
            <button
              type="button"
              onClick={() => setPendingPinDraft(null)}
              aria-label="Close new pin form"
              className="rounded-lg p-1 text-ui-secondary hover:text-ui-primary hover:bg-ui-card"
            >
              <X className="w-4 h-4" />
            </button>
          </div>

          <form onSubmit={(e) => void handleSubmitPendingPin(e)} className="space-y-2.5">
            <div>
              <label className="block text-sm font-medium text-ui-secondary mb-1">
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
                className="w-full rounded-lg bg-ui-inset border border-ui-subtle focus:border-ui-gold-border px-2.5 py-1.5 text-sm text-ui-primary outline-none"
              />
            </div>

            <div className="grid grid-cols-2 gap-2">
              <div>
                <label className="block text-sm font-medium text-ui-secondary mb-1">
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
                  className="w-full rounded-lg bg-ui-inset border border-ui-subtle focus:border-ui-gold-border px-2 py-1.5 text-sm text-ui-primary outline-none"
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
                <label className="block text-sm font-medium text-ui-secondary mb-1">
                  Region
                </label>
                <select
                  value={pendingPinDraft.region}
                  onChange={(e) =>
                    setPendingPinDraft((prev) =>
                      prev ? { ...prev, region: e.target.value } : null
                    )
                  }
                  className="w-full rounded-lg bg-ui-inset border border-ui-subtle focus:border-ui-gold-border px-2 py-1.5 text-sm text-ui-primary outline-none"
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
              <label className="block text-sm font-medium text-ui-secondary mb-1">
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
                className="w-full rounded-lg bg-ui-inset border border-ui-subtle focus:border-ui-gold-border px-2.5 py-1.5 text-sm text-ui-primary outline-none tabular-nums"
              />
            </div>

            <div>
              <label className="block text-sm font-medium text-ui-secondary mb-1">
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
                className="w-full rounded-lg bg-ui-inset border border-ui-subtle focus:border-ui-gold-border px-2.5 py-1.5 text-sm text-ui-primary outline-none resize-none"
              />
            </div>

            <div className="flex items-center justify-end gap-2 pt-1">
              <button
                type="button"
                onClick={() => setPendingPinDraft(null)}
                className="rounded-lg px-3 py-1.5 text-sm font-medium text-ui-secondary hover:bg-ui-card"
              >
                Cancel
              </button>
              <button
                type="submit"
                disabled={creatingPin || !pendingPinDraft.title.trim()}
                className="rounded-lg bg-ui-gold hover:bg-ui-gold-hover px-3 py-1.5 text-sm font-bold text-ui-gold-ink disabled:opacity-50 transition-colors duration-150"
              >
                {creatingPin ? "Saving..." : "Save Pin"}
              </button>
            </div>
          </form>
        </div>
      )}

      {/* Bottom Status & Zoom Controls */}
      <div className="pointer-events-none absolute bottom-4 left-4 right-4 z-20 flex items-center justify-between gap-3">
        <div className="pointer-events-auto flex items-center gap-2 rounded-xl ui-glass-bar border border-ui-subtle px-3 py-1.5 text-sm text-ui-secondary shadow-lg backdrop-blur-md">
          <span className="tabular-nums text-ui-secondary">
            {activeMapKey === "teyvat"
              ? pinsLoading
                ? "Loading pins..."
                : `Pins: ${filteredPins.length} / ${pins.length}`
              : `${activeMeta.shortLabel} Sub-Map`}
          </span>
          <span className="text-ui-muted">·</span>
          <span className="inline-flex items-center gap-1">
            <ShieldCheck className="w-4 h-4 text-emerald-400" />
            <span>Passive Read-Only</span>
          </span>
          <span className="hidden sm:inline text-ui-muted">·</span>
          <span className="hidden sm:inline text-ui-secondary">
            WS: {wsState === "live" ? "Live" : wsState === "reconnecting" ? "Syncing" : "Offline"}
          </span>
        </div>

        <div className="ui-glass-bar pointer-events-auto flex items-center gap-1 rounded-xl p-1">
          <button
            type="button"
            onClick={() => mapRef.current?.zoomIn()}
            aria-label="Zoom in"
            title="Zoom in"
            className="rounded-lg p-1.5 text-ui-secondary hover:bg-ui-hover hover:text-ui-gold-text transition-colors duration-150"
          >
            <Plus className="w-4 h-4" />
          </button>
          <button
            type="button"
            onClick={() => mapRef.current?.zoomOut()}
            aria-label="Zoom out"
            title="Zoom out"
            className="rounded-lg p-1.5 text-ui-secondary hover:bg-ui-hover hover:text-ui-gold-text transition-colors duration-150"
          >
            <Minus className="w-4 h-4" />
          </button>
          <button
            type="button"
            onClick={handleCenterOnPlayerOrOrigin}
            aria-label="Center map"
            title="Center on player"
            className="rounded-lg p-1.5 text-ui-secondary hover:bg-ui-hover hover:text-[#0284C7] dark:hover:text-[#4CC2F1] transition-colors duration-150"
          >
            <LocateFixed className="w-4 h-4" />
          </button>
        </div>
      </div>

      {/* React Portal inside Leaflet Popup for Safe Interactive Pin Actions */}
      {selectedPin &&
        popupDomRef.current &&
        createPortal(
          <div className="p-3.5 text-ui-primary space-y-2.5">
            <div className="flex items-start justify-between gap-2 pr-4">
              <div className="min-w-0">
                <span
                  className={`inline-flex items-center rounded-md border px-1.5 py-0.5 text-xs font-semibold uppercase tracking-wider ${
                    PIN_CATEGORY_STYLES[selectedPin.category].badgeClass
                  }`}
                >
                  {PIN_CATEGORY_STYLES[selectedPin.category].shortLabel}
                </span>
                <h4 className="mt-1.5 text-sm font-bold text-ui-primary leading-snug">
                  {selectedPin.title}
                </h4>
              </div>
            </div>

            <div className="text-xs text-ui-secondary tabular-nums flex items-center gap-2">
              <span>{selectedPin.region}</span>
              <span className="text-ui-muted">·</span>
              <span>
                ({selectedPin.x.toFixed(1)}, {selectedPin.y.toFixed(1)})
              </span>
            </div>

            {selectedPin.notes && (
              <p className="text-sm leading-relaxed text-ui-secondary bg-ui-inset/70 border border-ui-subtle rounded-lg px-2.5 py-1.5">
                {selectedPin.notes}
              </p>
            )}

            {onUpdatePin && (
              <div className="flex flex-wrap items-center gap-1.5 pt-0.5">
                <label className="text-xs font-semibold uppercase tracking-wider text-ui-secondary shrink-0">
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
                  className="w-20 rounded-md bg-ui-inset border border-ui-subtle focus:border-ui-gold-border px-2 py-1 text-xs text-ui-primary outline-none tabular-nums"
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
                  className="rounded-md bg-[#D4AF37]/15 hover:bg-[#D4AF37]/25 border border-[#D4AF37]/40 px-2 py-1 text-xs font-semibold text-ui-gold-text disabled:opacity-50"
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
                    className="rounded-md bg-ui-inset hover:bg-ui-hover border border-ui-subtle px-2 py-1 text-xs font-semibold text-ui-secondary disabled:opacity-50"
                  >
                    Clear
                  </button>
                )}
              </div>
            )}

            <div className="flex flex-wrap items-center gap-2 pt-1">
              <button
                type="button"
                disabled={pinActionBusyId === selectedPin.id}
                onClick={() => void handleToggleCollected(selectedPin)}
                className={`flex-1 inline-flex items-center justify-center gap-1.5 rounded-lg border px-2.5 py-1.5 text-sm font-semibold transition-colors duration-150 disabled:opacity-50 ${
                  selectedPin.collected
                    ? "bg-ui-inset border-ui-strong text-ui-primary hover:bg-ui-hover"
                    : "bg-ui-gold hover:bg-ui-gold-hover border-transparent text-ui-gold-ink"
                }`}
              >
                <CheckCircle2 className="w-4 h-4" />
                <span>
                  {selectedPin.collected ? "Unmark" : "Mark Collected"}
                </span>
              </button>

              <button
                type="button"
                disabled={pinActionBusyId === selectedPin.id}
                onClick={() => void handleDeletePin(selectedPin)}
                aria-label="Delete pin"
                title="Delete pin"
                className="inline-flex items-center justify-center gap-1 rounded-lg bg-rose-500/15 hover:bg-rose-500/25 border border-rose-500/40 px-2.5 py-1.5 text-sm font-semibold text-rose-500 dark:text-rose-300 disabled:opacity-50 transition-colors duration-150"
              >
                <Trash2 className="w-4 h-4" />
                <span>Delete</span>
              </button>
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
          <div className="p-3.5 text-ui-primary space-y-2.5">
            <div className="flex items-start justify-between gap-2 pr-4">
              <div className="min-w-0">
                <span
                  className={`inline-flex items-center rounded-md border px-1.5 py-0.5 text-xs font-semibold uppercase tracking-wider ${
                    activeMaterialOverlay.category === "world_boss"
                      ? "bg-[#EF7938]/15 border-[#EF7938]/40 text-[#EF7938]"
                      : "bg-[#A5C83B]/15 border-[#A5C83B]/40 text-[#A5C83B]"
                  }`}
                >
                  {activeMaterialOverlay.category === "world_boss"
                    ? "World Boss"
                    : "Local Specialty"}
                </span>
                <h4 className="mt-1.5 text-sm font-bold text-ui-primary leading-snug">
                  {activeMaterialOverlay.material_name}
                </h4>
              </div>
            </div>

            <div className="text-xs text-ui-secondary tabular-nums flex items-center gap-2">
              <span>{selectedMaterialNode.region}</span>
              <span className="text-ui-muted">·</span>
              <span>
                ({selectedMaterialNode.x.toFixed(1)},{" "}
                {selectedMaterialNode.y.toFixed(1)})
              </span>
            </div>

            {selectedMaterialNode.description && (
              <p className="text-sm leading-relaxed text-ui-secondary bg-ui-inset/70 border border-ui-subtle rounded-lg px-2.5 py-1.5">
                {selectedMaterialNode.description}
              </p>
            )}

            {selectedMaterialNode.collected &&
              selectedMaterialNode.respawn_at && (
                <div className="flex items-center gap-1.5 rounded-lg bg-emerald-500/10 border border-emerald-500/30 px-2.5 py-1.5 text-xs text-emerald-300 tabular-nums">
                  <Clock className="w-4 h-4 shrink-0" />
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
                className={`flex-1 inline-flex items-center justify-center gap-1.5 rounded-lg border px-2.5 py-1.5 text-sm font-semibold transition-colors duration-150 disabled:opacity-50 ${
                  selectedMaterialNode.collected
                    ? "bg-ui-inset border-ui-strong text-ui-primary hover:bg-ui-hover"
                    : "bg-ui-gold hover:bg-ui-gold-hover border-transparent text-ui-gold-ink"
                }`}
              >
                <CheckCircle2 className="w-4 h-4" />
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
              <div className="pt-2 border-t border-ui-subtle space-y-1.5">
                <div className="flex items-center justify-between gap-2">
                  <span className="text-xs font-semibold uppercase tracking-wider text-ui-secondary">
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
                      className="rounded bg-[#D4AF37]/20 hover:bg-[#D4AF37]/30 border border-[#D4AF37]/40 px-1.5 py-0.5 text-xs font-semibold text-ui-gold-text disabled:opacity-50"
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
                        className={`flex items-center justify-between gap-1.5 rounded-md border px-2 py-1 text-xs ${
                          isSelected
                            ? "bg-[#151D2E] border-[#D4AF37]/40 text-ui-primary"
                            : "bg-ui-inset/70 border-ui-subtle text-ui-secondary"
                        }`}
                      >
                        <button
                          type="button"
                          onClick={() =>
                            setSelectedMaterialNodeId(stackNode.node_id)
                          }
                          className="truncate text-left hover:text-ui-gold-text transition-colors flex-1 min-w-0"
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
                              ? "bg-slate-800 border-slate-600 text-ui-secondary hover:bg-slate-700"
                              : "bg-[#D4AF37]/20 border-[#D4AF37]/40 text-ui-gold-text hover:bg-[#D4AF37]/30"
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
          <div className="p-3.5 text-ui-primary space-y-2.5">
            <div className="pr-4">
              <span
                className="inline-flex items-center rounded-md border px-1.5 py-0.5 text-xs font-semibold uppercase tracking-wider"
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
              <h4 className="mt-1.5 text-sm font-bold text-ui-primary leading-snug">
                {selectedExplorationNode.subtype}
              </h4>
            </div>

            <div className="text-xs text-ui-secondary tabular-nums">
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
              className={`w-full inline-flex items-center justify-center gap-1.5 rounded-lg border px-2.5 py-1.5 text-sm font-semibold transition-colors duration-150 disabled:opacity-50 ${
                selectedExplorationNode.collected
                  ? "bg-ui-inset border-ui-strong text-ui-primary hover:bg-ui-hover"
                  : "bg-ui-gold hover:bg-ui-gold-hover border-transparent text-ui-gold-ink"
              }`}
            >
              <CheckCircle2 className="w-4 h-4" />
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
