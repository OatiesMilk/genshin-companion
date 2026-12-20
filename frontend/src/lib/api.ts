import type {
  AppSettingsResponse,
  AppSettingsUpdate,
  ArtifactConfigInfo,
  ArtifactHistoryResponse,
  ArtifactScanRequest,
  AscensionCalculateRequest,
  AscensionCalculateResponse,
  BackupExportPayload,
  BackupImportResponse,
  BrowserCookieImportRequest,
  BuildMaterialProgressUpdate,
  CharacterBuildCreate,
  CharacterBuildResponse,
  CharacterBuildUpdate,
  ExplorationLayerKey,
  ExplorationLayerResponse,
  ExplorationLayerSummary,
  ExplorationNodeToggleResponse,
  FarmingGoalCreate,
  FarmingGoalResponse,
  FarmingGoalUpdate,
  GoodExportResponse,
  HealthResponse,
  MapAssetsStatusResponse,
  MapConfigResponse,
  MapPinCreate,
  MapPinResponse,
  MapPinUpdate,
  MaterialNodeActionResponse,
  MaterialOverlayResponse,
  NotesResponse,
  PinCategory,
  PlannerCatalogResponse,
  PlannerRosterResponse,
  PlannerTodayResponse,
  ScannedArtifact,
  SubMapInfo,
  SubMapKey,
  TimerCreate,
  TimerPreset,
  TimerResponse,
  TrackerStartRequest,
  TrackerStatusResponse,
  TrackerSwitchRequest,
  UndergroundFloorsResponse,
  UpdateCheckResponse,
  UpdateInstallStatusResponse,
  WeaponBuildCreate,
  WeaponBuildResponse,
  WeaponBuildUpdate,
  WeaponCalculateRequest,
  WeaponCalculateResponse,
  WeaponRosterResponse,
} from "../types/api";

const API_BASE = (import.meta.env.VITE_API_BASE as string | undefined)?.replace(
  /\/+$/,
  ""
) ?? "";

export class ApiError extends Error {
  readonly status: number;
  readonly detail: string;

  constructor(status: number, detail: string) {
    super(detail);
    this.name = "ApiError";
    this.status = status;
    this.detail = detail;
  }
}

export class SignInCancellationError extends Error {}

async function requestResponse(path: string, init?: RequestInit): Promise<Response> {
  const url = `${API_BASE}${path}`;
  const method = (init?.method ?? "GET").toUpperCase();
  const isMutation = !["GET", "HEAD", "OPTIONS"].includes(method);
  const response = await fetch(url, {
    ...init,
    headers: {
      "Content-Type": "application/json",
      ...(isMutation ? { "X-Genshin-Companion-Action": "api" } : {}),
      ...init?.headers,
    },
  });

  if (!response.ok) {
    let detail = `${response.status} ${response.statusText}`;
    try {
      const body = (await response.json()) as { detail?: unknown };
      if (typeof body.detail === "string" && body.detail.trim().length > 0) {
        detail = body.detail;
      }
    } catch {
      // keep fallback HTTP error status text
    }
    throw new ApiError(response.status, detail);
  }
  return response;
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await requestResponse(path, init);
  if (response.status === 204) {
    return undefined as T;
  }

  return (await response.json()) as T;
}

export const api = {
  getHealth(): Promise<HealthResponse> {
    return request<HealthResponse>("/api/health");
  },

  getNotes(refresh = false): Promise<NotesResponse> {
    const query = refresh ? "?refresh=true" : "";
    return request<NotesResponse>(`/api/notes${query}`);
  },

  getPlannerToday(): Promise<PlannerTodayResponse> {
    return request<PlannerTodayResponse>("/api/planner/today");
  },

  getPlannerCatalog(): Promise<PlannerCatalogResponse> {
    return request<PlannerCatalogResponse>("/api/planner/catalog");
  },

  getGoals(completed?: boolean): Promise<FarmingGoalResponse[]> {
    const query =
      typeof completed === "boolean" ? `?completed=${String(completed)}` : "";
    return request<FarmingGoalResponse[]>(`/api/planner/goals${query}`);
  },

  createGoal(payload: FarmingGoalCreate): Promise<FarmingGoalResponse> {
    return request<FarmingGoalResponse>("/api/planner/goals", {
      method: "POST",
      body: JSON.stringify(payload),
    });
  },

  updateGoal(
    goalId: number,
    payload: FarmingGoalUpdate
  ): Promise<FarmingGoalResponse> {
    return request<FarmingGoalResponse>(`/api/planner/goals/${goalId}`, {
      method: "PATCH",
      body: JSON.stringify(payload),
    });
  },

  deleteGoal(goalId: number): Promise<void> {
    return request<void>(`/api/planner/goals/${goalId}`, {
      method: "DELETE",
    });
  },

  getRoster(refresh = false): Promise<PlannerRosterResponse> {
    const query = refresh ? "?refresh=true" : "";
    return request<PlannerRosterResponse>(`/api/planner/roster${query}`);
  },

  calculateAscension(
    payload: AscensionCalculateRequest
  ): Promise<AscensionCalculateResponse> {
    return request<AscensionCalculateResponse>("/api/planner/calculate", {
      method: "POST",
      body: JSON.stringify(payload),
    });
  },

  getBuilds(completed?: boolean): Promise<CharacterBuildResponse[]> {
    const query =
      typeof completed === "boolean" ? `?completed=${String(completed)}` : "";
    return request<CharacterBuildResponse[]>(`/api/planner/builds${query}`);
  },

  createBuild(payload: CharacterBuildCreate): Promise<CharacterBuildResponse> {
    return request<CharacterBuildResponse>("/api/planner/builds", {
      method: "POST",
      body: JSON.stringify(payload),
    });
  },

  updateBuild(
    buildId: number,
    payload: CharacterBuildUpdate
  ): Promise<CharacterBuildResponse> {
    return request<CharacterBuildResponse>(`/api/planner/builds/${buildId}`, {
      method: "PATCH",
      body: JSON.stringify(payload),
    });
  },

  updateBuildMaterial(
    buildId: number,
    materialKey: string,
    ownedCount: number
  ): Promise<CharacterBuildResponse> {
    const body: BuildMaterialProgressUpdate = { owned_count: ownedCount };
    return request<CharacterBuildResponse>(
      `/api/planner/builds/${buildId}/materials/${encodeURIComponent(materialKey)}`,
      {
        method: "PATCH",
        body: JSON.stringify(body),
      }
    );
  },

  deleteBuild(buildId: number): Promise<void> {
    return request<void>(`/api/planner/builds/${buildId}`, {
      method: "DELETE",
    });
  },

  getWeaponRoster(refresh = false): Promise<WeaponRosterResponse> {
    const query = refresh ? "?refresh=true" : "";
    return request<WeaponRosterResponse>(`/api/planner/weapons/roster${query}`);
  },

  calculateWeaponAscension(
    payload: WeaponCalculateRequest
  ): Promise<WeaponCalculateResponse> {
    return request<WeaponCalculateResponse>("/api/planner/weapons/calculate", {
      method: "POST",
      body: JSON.stringify(payload),
    });
  },

  getWeaponBuilds(completed?: boolean): Promise<WeaponBuildResponse[]> {
    const query =
      typeof completed === "boolean" ? `?completed=${String(completed)}` : "";
    return request<WeaponBuildResponse[]>(`/api/planner/weapons/builds${query}`);
  },

  createWeaponBuild(payload: WeaponBuildCreate): Promise<WeaponBuildResponse> {
    return request<WeaponBuildResponse>("/api/planner/weapons/builds", {
      method: "POST",
      body: JSON.stringify(payload),
    });
  },

  updateWeaponBuild(
    buildId: number,
    payload: WeaponBuildUpdate
  ): Promise<WeaponBuildResponse> {
    return request<WeaponBuildResponse>(`/api/planner/weapons/builds/${buildId}`, {
      method: "PATCH",
      body: JSON.stringify(payload),
    });
  },

  updateWeaponBuildMaterial(
    buildId: number,
    materialKey: string,
    ownedCount: number
  ): Promise<WeaponBuildResponse> {
    const body: BuildMaterialProgressUpdate = { owned_count: ownedCount };
    return request<WeaponBuildResponse>(
      `/api/planner/weapons/builds/${buildId}/materials/${encodeURIComponent(materialKey)}`,
      {
        method: "PATCH",
        body: JSON.stringify(body),
      }
    );
  },

  deleteWeaponBuild(buildId: number): Promise<void> {
    return request<void>(`/api/planner/weapons/builds/${buildId}`, {
      method: "DELETE",
    });
  },

  getTimers(): Promise<TimerResponse[]> {
    return request<TimerResponse[]>("/api/timers");
  },

  getTimerPresets(): Promise<TimerPreset[]> {
    return request<TimerPreset[]>("/api/timers/presets");
  },

  createTimer(payload: TimerCreate): Promise<TimerResponse> {
    return request<TimerResponse>("/api/timers", {
      method: "POST",
      body: JSON.stringify(payload),
    });
  },

  deleteTimer(timerId: number): Promise<void> {
    return request<void>(`/api/timers/${timerId}`, {
      method: "DELETE",
    });
  },

  scanArtifact(payload?: ArtifactScanRequest): Promise<ScannedArtifact> {
    return request<ScannedArtifact>("/api/artifacts/scan", {
      method: "POST",
      body: JSON.stringify(payload ?? {}),
    });
  },

  getArtifactHistory(limit = 50, offset = 0): Promise<ArtifactHistoryResponse> {
    const params = new URLSearchParams({
      limit: String(limit),
      offset: String(offset),
    });
    return request<ArtifactHistoryResponse>(
      `/api/artifacts/history?${params.toString()}`
    );
  },

  deleteArtifact(artifactId: number): Promise<void> {
    return request<void>(`/api/artifacts/history/${artifactId}`, {
      method: "DELETE",
    });
  },

  async clearArtifactHistory(): Promise<number | undefined> {
    const response = await requestResponse("/api/artifacts/history", {
      method: "DELETE",
    });
    const raw = response.headers.get("X-Artifact-Cleared-Through");
    const through = Number(raw);
    return raw !== null && Number.isSafeInteger(through) && through >= 0 ? through : undefined;
  },

  exportArtifactsGood(): Promise<GoodExportResponse> {
    return request<GoodExportResponse>("/api/artifacts/export/good");
  },

  getArtifactConfig(): Promise<ArtifactConfigInfo> {
    return request<ArtifactConfigInfo>("/api/artifacts/config");
  },

  getMapConfig(mapKey?: SubMapKey): Promise<MapConfigResponse> {
    const query = mapKey ? `?map_key=${encodeURIComponent(mapKey)}` : "";
    return request<MapConfigResponse>(`/api/map/config${query}`);
  },

  getSubmaps(): Promise<SubMapInfo[]> {
    return request<SubMapInfo[]>("/api/map/submaps");
  },

  getSubmapConfig(mapKey: SubMapKey): Promise<MapConfigResponse> {
    return request<MapConfigResponse>(
      `/api/map/submaps/${encodeURIComponent(mapKey)}/config`
    );
  },

  getUndergroundFloors(
    mapKey?: SubMapKey
  ): Promise<UndergroundFloorsResponse> {
    const query = mapKey ? `?map_key=${encodeURIComponent(mapKey)}` : "";
    return request<UndergroundFloorsResponse>(
      `/api/map/underground/floors${query}`
    );
  },

  getMapPins(filters?: {
    category?: PinCategory;
    collected?: boolean;
    region?: string;
  }): Promise<MapPinResponse[]> {
    const params = new URLSearchParams();
    if (filters?.category) {
      params.set("category", filters.category);
    }
    if (typeof filters?.collected === "boolean") {
      params.set("collected", String(filters.collected));
    }
    if (filters?.region) {
      params.set("region", filters.region);
    }
    const qs = params.toString();
    return request<MapPinResponse[]>(`/api/map/pins${qs ? `?${qs}` : ""}`);
  },

  createMapPin(payload: MapPinCreate): Promise<MapPinResponse> {
    return request<MapPinResponse>("/api/map/pins", {
      method: "POST",
      body: JSON.stringify(payload),
    });
  },

  updateMapPin(
    pinId: number,
    payload: MapPinUpdate
  ): Promise<MapPinResponse> {
    return request<MapPinResponse>(`/api/map/pins/${pinId}`, {
      method: "PATCH",
      body: JSON.stringify(payload),
    });
  },

  deleteMapPin(pinId: number): Promise<void> {
    return request<void>(`/api/map/pins/${pinId}`, {
      method: "DELETE",
    });
  },

  getTrackerStatus(): Promise<TrackerStatusResponse> {
    return request<TrackerStatusResponse>("/api/map/tracker/status");
  },

  startTracker(payload?: TrackerStartRequest): Promise<TrackerStatusResponse> {
    return request<TrackerStatusResponse>("/api/map/tracker/start", {
      method: "POST",
      body: JSON.stringify(payload ?? {}),
    });
  },

  stopTracker(): Promise<TrackerStatusResponse> {
    return request<TrackerStatusResponse>("/api/map/tracker/stop", {
      method: "POST",
    });
  },

  setFloorLock(floorId: number | null): Promise<TrackerStatusResponse> {
    return request<TrackerStatusResponse>("/api/map/tracker/floor-lock", {
      method: "POST",
      body: JSON.stringify({ floor_id: floorId }),
    });
  },

  quickSync(): Promise<TrackerStatusResponse> {
    return request<TrackerStatusResponse>("/api/map/tracker/quick-sync", { method: "POST" });
  },

  resyncTracker(): Promise<TrackerStatusResponse> {
    return request<TrackerStatusResponse>("/api/map/tracker/resync", {
      method: "POST",
    });
  },

  switchTrackerMap(mapKey: SubMapKey): Promise<TrackerStatusResponse> {
    const body: TrackerSwitchRequest = { map_key: mapKey };
    return request<TrackerStatusResponse>("/api/map/tracker/switch", {
      method: "POST",
      body: JSON.stringify(body),
    });
  },

  getMaterialOverlay(materialKey: string): Promise<MaterialOverlayResponse> {
    return request<MaterialOverlayResponse>(
      `/api/map/materials/${encodeURIComponent(materialKey)}`
    );
  },

  collectMaterialNode(
    materialKey: string,
    nodeId: string
  ): Promise<MaterialNodeActionResponse> {
    return request<MaterialNodeActionResponse>(
      `/api/map/materials/${encodeURIComponent(materialKey)}/nodes/${encodeURIComponent(nodeId)}/collect`,
      { method: "POST" }
    );
  },

  uncollectMaterialNode(
    materialKey: string,
    nodeId: string
  ): Promise<MaterialNodeActionResponse> {
    return request<MaterialNodeActionResponse>(
      `/api/map/materials/${encodeURIComponent(materialKey)}/nodes/${encodeURIComponent(nodeId)}/uncollect`,
      { method: "POST" }
    );
  },

  getExplorationLayers(): Promise<ExplorationLayerSummary[]> {
    return request<ExplorationLayerSummary[]>("/api/map/layers");
  },

  getExplorationLayer(
    layerKey: ExplorationLayerKey
  ): Promise<ExplorationLayerResponse> {
    return request<ExplorationLayerResponse>(
      `/api/map/layers/${encodeURIComponent(layerKey)}`
    );
  },

  collectExplorationNode(
    layerKey: ExplorationLayerKey,
    nodeId: string
  ): Promise<ExplorationNodeToggleResponse> {
    return request<ExplorationNodeToggleResponse>(
      `/api/map/layers/${encodeURIComponent(layerKey)}/nodes/${encodeURIComponent(nodeId)}/collect`,
      { method: "POST" }
    );
  },

  uncollectExplorationNode(
    layerKey: ExplorationLayerKey,
    nodeId: string
  ): Promise<ExplorationNodeToggleResponse> {
    return request<ExplorationNodeToggleResponse>(
      `/api/map/layers/${encodeURIComponent(layerKey)}/nodes/${encodeURIComponent(nodeId)}/uncollect`,
      { method: "POST" }
    );
  },

  getSubmapExplorationLayers(
    mapKey: SubMapKey
  ): Promise<ExplorationLayerSummary[]> {
    return request<ExplorationLayerSummary[]>(
      `/api/map/submaps/${encodeURIComponent(mapKey)}/layers`
    );
  },

  getSubmapExplorationLayer(
    mapKey: SubMapKey,
    layerKey: ExplorationLayerKey
  ): Promise<ExplorationLayerResponse> {
    return request<ExplorationLayerResponse>(
      `/api/map/submaps/${encodeURIComponent(mapKey)}/layers/${encodeURIComponent(layerKey)}`
    );
  },

  collectSubmapExplorationNode(
    mapKey: SubMapKey,
    layerKey: ExplorationLayerKey,
    nodeId: string
  ): Promise<ExplorationNodeToggleResponse> {
    return request<ExplorationNodeToggleResponse>(
      `/api/map/submaps/${encodeURIComponent(mapKey)}/layers/${encodeURIComponent(layerKey)}/nodes/${encodeURIComponent(nodeId)}/collect`,
      { method: "POST" }
    );
  },

  uncollectSubmapExplorationNode(
    mapKey: SubMapKey,
    layerKey: ExplorationLayerKey,
    nodeId: string
  ): Promise<ExplorationNodeToggleResponse> {
    return request<ExplorationNodeToggleResponse>(
      `/api/map/submaps/${encodeURIComponent(mapKey)}/layers/${encodeURIComponent(layerKey)}/nodes/${encodeURIComponent(nodeId)}/uncollect`,
      { method: "POST" }
    );
  },

  getOverlayStatus(): Promise<{ active: boolean; error: string | null }> {
    return request("/api/overlay/status");
  },

  getSettings(): Promise<AppSettingsResponse> {
    return request<AppSettingsResponse>("/api/settings");
  },

  updateSettings(payload: AppSettingsUpdate): Promise<AppSettingsResponse> {
    return request<AppSettingsResponse>("/api/settings", {
      method: "PUT",
      body: JSON.stringify(payload),
    });
  },

  async signInHoYoLab(remember: boolean, signal: AbortSignal): Promise<AppSettingsResponse> {
    signal.throwIfAborted();
    const query = new URLSearchParams({ attempt_id: crypto.randomUUID() });
    let cleanup: Promise<boolean> | undefined;
    // A development proxy may keep the upstream request open after fetch aborts.
    const cancel = () => {
      cleanup = request<void>(`/api/settings/sign-in/cancel?${query}`, {
        method: "POST",
        keepalive: true,
        signal: AbortSignal.timeout(8000),
      }).then(() => true, () => false);
    };
    signal.addEventListener("abort", cancel, { once: true });
    try {
      return await request<AppSettingsResponse>(`/api/settings/sign-in?${query}`, {
        method: "POST",
        body: JSON.stringify({ persist_cookies: remember }),
        signal,
      });
    } catch (error) {
      if (cleanup && !(await cleanup)) throw new SignInCancellationError();
      throw error;
    } finally {
      signal.removeEventListener("abort", cancel);
    }
  },

  importBrowserCookies(
    payload: BrowserCookieImportRequest
  ): Promise<AppSettingsResponse> {
    return request<AppSettingsResponse>("/api/settings/import-browser-cookies", {
      method: "POST",
      body: JSON.stringify(payload),
    });
  },

  exportBackup(): Promise<BackupExportPayload> {
    return request<BackupExportPayload>("/api/backup/export");
  },

  importBackup(payload: BackupExportPayload): Promise<BackupImportResponse> {
    return request<BackupImportResponse>("/api/backup/import", {
      method: "POST",
      body: JSON.stringify(payload),
    });
  },

  checkAppUpdate(force = false): Promise<UpdateCheckResponse> {
    const query = force ? "?force=true" : "";
    return request<UpdateCheckResponse>(`/api/app/update-check${query}`);
  },

  getAppUpdateStatus(): Promise<UpdateInstallStatusResponse> {
    return request<UpdateInstallStatusResponse>("/api/app/update-status");
  },

  startAppUpdateDownload(): Promise<UpdateInstallStatusResponse> {
    return request<UpdateInstallStatusResponse>("/api/app/update-download", {
      method: "POST",
      headers: {
        "X-Genshin-Companion-Action": "updater",
      },
    });
  },

  applyAppUpdate(): Promise<UpdateInstallStatusResponse> {
    return request<UpdateInstallStatusResponse>("/api/app/update-apply", {
      method: "POST",
      headers: {
        "X-Genshin-Companion-Action": "updater",
      },
    });
  },

  getMapAssetsStatus(force = false): Promise<MapAssetsStatusResponse> {
    const query = force ? "?force=true" : "";
    return request<MapAssetsStatusResponse>(`/api/map/assets/status${query}`);
  },

  syncMapAssets(): Promise<MapAssetsStatusResponse> {
    return request<MapAssetsStatusResponse>("/api/map/assets/sync", {
      method: "POST",
    });
  },
};
