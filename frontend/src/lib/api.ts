import type {
  ArtifactConfigInfo,
  ArtifactHistoryResponse,
  ArtifactScanRequest,
  FarmingGoalCreate,
  FarmingGoalResponse,
  FarmingGoalUpdate,
  GoodExportResponse,
  HealthResponse,
  MapConfigResponse,
  MapPinCreate,
  MapPinResponse,
  MapPinUpdate,
  NotesResponse,
  PinCategory,
  PlannerCatalogResponse,
  PlannerTodayResponse,
  ScannedArtifact,
  TimerCreate,
  TimerPreset,
  TimerResponse,
  TrackerStartRequest,
  TrackerStatusResponse,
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

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const url = `${API_BASE}${path}`;
  const response = await fetch(url, {
    ...init,
    headers: {
      "Content-Type": "application/json",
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

  clearArtifactHistory(): Promise<void> {
    return request<void>("/api/artifacts/history", {
      method: "DELETE",
    });
  },

  exportArtifactsGood(): Promise<GoodExportResponse> {
    return request<GoodExportResponse>("/api/artifacts/export/good");
  },

  getArtifactConfig(): Promise<ArtifactConfigInfo> {
    return request<ArtifactConfigInfo>("/api/artifacts/config");
  },

  getMapConfig(): Promise<MapConfigResponse> {
    return request<MapConfigResponse>("/api/map/config");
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
};
