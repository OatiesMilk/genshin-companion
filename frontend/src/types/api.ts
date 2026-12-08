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

export type ArtifactSlot = "flower" | "plume" | "sands" | "goblet" | "circlet";

export type RollTier = "low" | "mid" | "high" | "max";

export type ArtifactSourceMode = "ocr" | "mock" | "fixture";

export interface ArtifactSubstat {
  key: string;
  label: string;
  value: number;
  is_percent: boolean;
  rv_percent: number;
  estimated_rolls: number;
  roll_tier: RollTier;
}

export interface CharacterBuildMatch {
  name: string;
  element: string;
  score: number;
  reasons: string[];
}

export interface ArtifactScanRequest {
  image_base64?: string | null;
  fixture_name?: string | null;
}

export interface ScannedArtifact {
  id: number;
  set: string;
  set_key: string;
  slot: ArtifactSlot;
  slot_label: string;
  rarity: number;
  level: number;
  main_stat: string;
  main_stat_key: string;
  main_stat_value: number;
  main_stat_is_percent: boolean;
  substats: ArtifactSubstat[];
  cv: number;
  rv_percent: number;
  projected_min_cv: number;
  projected_max_cv: number;
  projected_avg_cv: number;
  projected_min_rv: number;
  projected_max_rv: number;
  top_characters: CharacterBuildMatch[];
  source_mode: ArtifactSourceMode;
  scanned_at: string;
}

export interface ArtifactHistoryResponse {
  items: ScannedArtifact[];
  total: number;
  limit: number;
  offset: number;
}

export interface GoodSubstat {
  key: string;
  value: number;
}

export interface GoodArtifact {
  setKey: string;
  slotKey: ArtifactSlot;
  level: number;
  rarity: number;
  mainStatKey: string;
  location: string;
  lock: boolean;
  substats: GoodSubstat[];
}

export interface GoodExportResponse {
  format: "GOOD";
  version: 2;
  source: "Genshin Companion";
  artifacts: GoodArtifact[];
}

export interface ArtifactConfigInfo {
  hotkey: string;
  hotkey_enabled: boolean;
  monitor_index: number;
}

export type PinCategory =
  | "waypoint"
  | "oculus"
  | "chest"
  | "specialty"
  | "boss"
  | "domain"
  | "custom";

export interface MapPinResponse {
  id: number;
  title: string;
  category: PinCategory;
  region: string;
  x: number;
  y: number;
  notes: string;
  collected: boolean;
  is_custom: boolean;
  route_order: number | null;
  created_at: string;
  updated_at: string;
}

export interface MapPinCreate {
  title: string;
  category?: PinCategory;
  region?: string;
  x: number;
  y: number;
  notes?: string;
  collected?: boolean;
  is_custom?: boolean;
  route_order?: number | null;
}

export interface MapPinUpdate {
  title?: string;
  category?: PinCategory;
  region?: string;
  x?: number;
  y?: number;
  notes?: string;
  collected?: boolean;
  route_order?: number | null;
}

export type TrackerMode = "mock" | "live";

export interface PlayerPosition {
  x: number;
  y: number;
  angle: number;
  confidence: number;
  region: string;
  stale?: boolean;
}

export interface TrackerStatusResponse {
  running: boolean;
  mode: TrackerMode;
  hz: number;
  confidence_threshold: number;
  monitor_index: number;
  last_position: PlayerPosition | null;
  fix_lost?: boolean;
  last_error: string | null;
  started_at: string | null;
}

export interface MapConfigResponse {
  has_reference_map: boolean;
  reference_url: string | null;
  world_min: number;
  world_max: number;
  map_scale: number;
}

export interface TrackerStartRequest {
  region?: string;
}

export type WsEnvelope =
  | {
      type: "notes_update";
      payload: NotesResponse;
    }
  | {
      type: "artifact_scanned";
      payload: ScannedArtifact;
    }
  | {
      type: "artifact_error";
      payload: { detail: string };
    }
  | {
      type: "player_position";
      payload: PlayerPosition;
    }
  | {
      type: "tracker_status";
      payload: TrackerStatusResponse;
    }
  | {
      type: "error";
      payload: { detail: string };
    }
  | {
      type: "pong";
    };
