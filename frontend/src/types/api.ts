export type HealthStatus = "ok" | "degraded";

export interface HealthResponse {
  status: HealthStatus;
  mock_mode: boolean;
  active_modules: string[];
}

export type ExpeditionStatus = "Ongoing" | "Finished";

export interface ExpeditionInfo {
  character_name: string;
  icon: string | null;
  status: ExpeditionStatus;
  remaining_seconds: number;
}

export interface NotesResponse {
  current_resin: number;
  max_resin: number;
  resin_recovery_seconds: number;
  completed_commissions: number;
  max_commissions: number;
  claimed_commission_reward: boolean;
  realm_currency: number;
  max_realm_currency: number;
  parametric_transformer_ready: boolean;
  parametric_transformer_recovery_seconds: number;
  expeditions: ExpeditionInfo[];
  fetched_at: string;
  is_mock: boolean;
  stale: boolean;
}

export type DayOfWeek =
  | "Monday"
  | "Tuesday"
  | "Wednesday"
  | "Thursday"
  | "Friday"
  | "Saturday"
  | "Sunday";

export type DomainCategory = "talent" | "weapon";

export interface DomainScheduleItem {
  id: string;
  domain_name: string;
  region: string;
  category: DomainCategory;
  series_name: string;
  materials: string[];
  schedule_days: DayOfWeek[];
}

export interface CatalogCharacter {
  name: string;
  element: string;
  region: string;
  talent_series: string;
  material_name: string;
  domain_name: string;
  open_days: DayOfWeek[];
}

export interface CatalogWeapon {
  name: string;
  weapon_type: string;
  rarity: number;
  material_series: string;
  material_name: string;
  domain_name: string;
  open_days: DayOfWeek[];
}

export interface PlannerCatalogResponse {
  characters: CatalogCharacter[];
  weapons: CatalogWeapon[];
  domains: DomainScheduleItem[];
}

export type GoalType = "character" | "weapon";

export interface FarmingGoalCreate {
  goal_type: GoalType;
  target_name: string;
  material_name: string;
  domain_name: string;
  open_days: DayOfWeek[];
  current_count?: number;
  target_count?: number;
  priority?: number;
  notes?: string;
}

export interface FarmingGoalUpdate {
  target_name?: string;
  material_name?: string;
  domain_name?: string;
  open_days?: DayOfWeek[];
  current_count?: number;
  target_count?: number;
  completed?: boolean;
  priority?: number;
  notes?: string;
}

export interface FarmingGoalResponse {
  id: number;
  goal_type: GoalType;
  target_name: string;
  material_name: string;
  domain_name: string;
  open_days: DayOfWeek[];
  current_count: number;
  target_count: number;
  completed: boolean;
  priority: number;
  notes: string;
  created_at: string;
  updated_at: string;
}

export interface PlannerTodayResponse {
  server_timezone: string;
  server_time: string;
  server_day: DayOfWeek;
  is_sunday_all_open: boolean;
  next_daily_reset_at: string;
  next_weekly_reset_at: string;
  daily_reset_in_seconds: number;
  weekly_reset_in_seconds: number;
  open_domains: DomainScheduleItem[];
  active_goals: FarmingGoalResponse[];
}

export type TimerCategory = "local_specialty" | "world_boss" | "custom";

export interface TimerCreate {
  label: string;
  category: TimerCategory;
  duration_seconds?: number;
}

export interface TimerResponse {
  id: number;
  label: string;
  category: TimerCategory;
  duration_seconds: number;
  started_at: string;
  expires_at: string;
}

export interface TimerPreset {
  id: string;
  label: string;
  category: "local_specialty" | "world_boss";
  duration_seconds: number;
  region: string;
}

export type WsEnvelope =
  | {
      type: "notes_update";
      payload: NotesResponse;
    }
  | {
      type: "error";
      payload: { detail: string };
    }
  | {
      type: "pong";
    };
