import type {
  FarmingGoalCreate,
  FarmingGoalResponse,
  FarmingGoalUpdate,
  HealthResponse,
  NotesResponse,
  PlannerCatalogResponse,
  PlannerTodayResponse,
  TimerCreate,
  TimerPreset,
  TimerResponse,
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
};
