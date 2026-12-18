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
  material_key: string | null;
  harvested_count: number;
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

export type SubMapKey =
  | "teyvat"
  | "enkanomiya"
  | "chasm_underground"
  | "sea_of_bygone_eras"
  | "ancient_sacred_mountain";

export interface SubMapInfo {
  map_key: SubMapKey;
  map_id: number;
  name: string;
  short_label: string;
  has_reference_map: boolean;
  has_hd_tiles: boolean;
  has_layers: boolean;
  has_underground_floors: boolean;
  reference_url: string | null;
  tiles_url: string | null;
  max_zoom: number;
  max_native_zoom?: number;
  world_min: number;
  world_max: number;
  map_scale: number;
}

export interface UndergroundFloorOverlay {
  floor_id: number;
  group_id: number;
  name: string;
  short_name: string;
  region: string;
  world_bounds: [number, number, number, number];
  lat_lng_bounds: [[number, number], [number, number]];
  width: number;
  height: number;
  entrance_x: number | null;
  entrance_y: number | null;
  image_url: string;
  has_local_image: boolean;
}

export interface UndergroundFloorsResponse {
  map_key: SubMapKey;
  total_count: number;
  cached_image_count: number;
  floors: UndergroundFloorOverlay[];
}

export interface PlayerPosition {
  x: number;
  y: number;
  angle: number;
  confidence: number;
  region: string;
  stale?: boolean;
  is_underground?: boolean;
  active_floor_id?: number | null;
  active_floor_name?: string | null;
}

export interface TrackerStatusResponse {
  paused_reason?: string | null;
  locked_floor_id?: number | null;
  running: boolean;
  mode: TrackerMode;
  hz: number;
  confidence_threshold: number;
  monitor_index: number;
  active_map_key?: SubMapKey;
  is_underground?: boolean;
  active_floor_id?: number | null;
  active_floor_name?: string | null;
  last_position: PlayerPosition | null;
  fix_lost?: boolean;
  last_error: string | null;
  started_at: string | null;
}

export interface MapConfigResponse {
  map_key?: SubMapKey;
  name?: string;
  has_reference_map: boolean;
  reference_url: string | null;
  tiles_url?: string | null;
  max_zoom?: number;
  max_native_zoom?: number;
  world_min: number;
  world_max: number;
  map_scale: number;
  underground_floors_count?: number;
}

export interface TrackerStartRequest {
  region?: SubMapKey | string;
}

export interface TrackerSwitchRequest {
  map_key: SubMapKey;
}

export type MaterialTier = "core" | "extra";

export type MaterialCategory =
  | "local_specialty"
  | "world_boss"
  | "talent_book_t2"
  | "talent_book_t3"
  | "talent_book_t4"
  | "weekly_boss"
  | "crown"
  | "gem_sliver"
  | "gem_fragment"
  | "gem_chunk"
  | "gem_gemstone"
  | "mob_t1"
  | "mob_t2"
  | "mob_t3"
  | "mora"
  | "exp_wit"
  | "weapon_domain_t2"
  | "weapon_domain_t3"
  | "weapon_domain_t4"
  | "weapon_domain_t5"
  | "elite_t2"
  | "elite_t3"
  | "elite_t4"
  | "weapon_exp_ore";

export interface MaterialRequirementItem {
  key: string;
  name: string;
  category: MaterialCategory;
  tier: MaterialTier;
  required: number;
  owned: number;
  map_material_key: string | null;
}

export type RosterSource = "mock" | "hoyolab" | "cache" | "catalog_fallback";

export interface RosterCharacter {
  key: string;
  name: string;
  element: string;
  rarity: number;
  weapon_type: string;
  region: string;
  owned: boolean;
  current_level: number;
  talent_series: string;
  talent_domain: string;
  open_days: DayOfWeek[];
  open_today: boolean;
  specialty_key: string;
  specialty_name: string;
  boss_drop_key: string | null;
  boss_drop_name: string | null;
  boss_key: string | null;
  boss_name: string | null;
  weekly_boss_key: string;
  weekly_boss_name: string;
  weekly_boss_domain: string;
  gem_prefix: string;
  talent_books: string[];
  mob_drop_series: string[];
}

export interface PlannerRosterResponse {
  characters: RosterCharacter[];
  owned_count: number;
  total_count: number;
  is_mock: boolean;
  stale: boolean;
  roster_source: RosterSource;
  fetched_at: string;
  error: string | null;
}

export interface AscensionCalculateRequest {
  character_key: string;
  current_level?: number;
  current_ascended?: boolean;
  target_level?: number;
  normal_current?: number;
  normal_target?: number;
  skill_current?: number;
  skill_target?: number;
  burst_current?: number;
  burst_target?: number;
}

export interface AscensionCalculateResponse {
  character_key: string;
  character_name: string;
  element: string;
  rarity: number;
  region: string;
  talent_series: string;
  talent_domain: string;
  open_days: DayOfWeek[];
  open_today: boolean;
  current_level: number;
  current_ascended: boolean;
  target_level: number;
  normal_current: number;
  normal_target: number;
  skill_current: number;
  skill_target: number;
  burst_current: number;
  burst_target: number;
  core_materials: MaterialRequirementItem[];
  extra_materials: MaterialRequirementItem[];
  estimated_resin: number;
  total_mora: number;
  total_exp: number;
}

export interface CharacterBuildCreate {
  character_key: string;
  is_prefarm?: boolean;
  current_level?: number;
  current_ascended?: boolean;
  target_level?: number;
  normal_current?: number;
  normal_target?: number;
  skill_current?: number;
  skill_target?: number;
  burst_current?: number;
  burst_target?: number;
  progress?: Record<string, number>;
}

export interface CharacterBuildUpdate {
  is_prefarm?: boolean;
  current_level?: number;
  current_ascended?: boolean;
  target_level?: number;
  normal_current?: number;
  normal_target?: number;
  skill_current?: number;
  skill_target?: number;
  burst_current?: number;
  burst_target?: number;
  completed?: boolean;
}

export interface BuildMaterialProgressUpdate {
  owned_count: number;
}

export interface CharacterBuildResponse {
  id: number;
  character_key: string;
  character_name: string;
  element: string;
  rarity: number;
  region: string;
  is_prefarm: boolean;
  current_level: number;
  current_ascended: boolean;
  target_level: number;
  normal_current: number;
  normal_target: number;
  skill_current: number;
  skill_target: number;
  burst_current: number;
  burst_target: number;
  talent_series: string;
  talent_domain: string;
  open_days: DayOfWeek[];
  open_today: boolean;
  core_materials: MaterialRequirementItem[];
  extra_materials: MaterialRequirementItem[];
  estimated_resin: number;
  completed: boolean;
  created_at: string;
  updated_at: string;
}

export type WeaponType = "Sword" | "Claymore" | "Polearm" | "Catalyst" | "Bow";

export interface RosterWeapon {
  key: string;
  name: string;
  rarity: 4 | 5;
  weapon_type: WeaponType;
  owned: boolean;
  current_level: number;
  refinement: number;
  equipped_by: string | null;
  material_series: string;
  domain_name: string;
  domain_region: string;
  open_days: DayOfWeek[];
  open_today: boolean;
  domain_materials: string[];
  elite_materials: string[];
  common_materials: string[];
  substat?: string | null;
}

export interface WeaponRosterResponse {
  weapons: RosterWeapon[];
  equipped_count: number;
  catalog_total_count: number;
  total_count: number;
  is_mock: boolean;
  stale: boolean;
  roster_source: RosterSource;
  fetched_at: string;
  error: string | null;
}

export interface WeaponCalculateRequest {
  weapon_key: string;
  current_level?: number;
  current_ascended?: boolean;
  target_level?: number;
  target_ascended?: boolean;
}

export interface WeaponCalculateResponse {
  weapon_key: string;
  weapon_name: string;
  weapon_type: WeaponType;
  rarity: 4 | 5;
  material_series: string;
  domain_name: string;
  domain_region: string;
  open_days: DayOfWeek[];
  open_today: boolean;
  current_level: number;
  current_ascended: boolean;
  target_level: number;
  target_ascended: boolean;
  core_materials: MaterialRequirementItem[];
  extra_materials: MaterialRequirementItem[];
  estimated_resin: number;
  total_mora: number;
  total_exp: number;
  mystic_ores_required: number;
}

export interface WeaponBuildCreate {
  weapon_key: string;
  is_prefarm?: boolean;
  equipped_by?: string | null;
  refinement?: number;
  current_level?: number;
  current_ascended?: boolean;
  target_level?: number;
  target_ascended?: boolean;
  progress?: Record<string, number>;
}

export interface WeaponBuildUpdate {
  is_prefarm?: boolean;
  equipped_by?: string | null;
  refinement?: number;
  current_level?: number;
  current_ascended?: boolean;
  target_level?: number;
  target_ascended?: boolean;
  completed?: boolean;
}

export interface WeaponBuildResponse {
  id: number;
  weapon_key: string;
  weapon_name: string;
  weapon_type: WeaponType;
  rarity: 4 | 5;
  is_prefarm: boolean;
  equipped_by: string | null;
  refinement: number;
  current_level: number;
  current_ascended: boolean;
  target_level: number;
  target_ascended: boolean;
  material_series: string;
  domain_name: string;
  domain_region: string;
  open_days: DayOfWeek[];
  open_today: boolean;
  core_materials: MaterialRequirementItem[];
  extra_materials: MaterialRequirementItem[];
  estimated_resin: number;
  total_mora: number;
  total_exp: number;
  completed: boolean;
  created_at: string;
  updated_at: string;
}

export type MaterialCategoryType = "local_specialty" | "world_boss";

export interface MaterialSpawnNode {
  node_id: string;
  material_key: string;
  x: number;
  y: number;
  region: string;
  description: string;
  collected: boolean;
  collected_at: string | null;
  respawn_at: string | null;
}

export interface MaterialOverlayResponse {
  material_key: string;
  material_name: string;
  category: MaterialCategoryType;
  respawn_seconds: number;
  total_count: number;
  remaining_count: number;
  collected_count: number;
  active_timer: TimerResponse | null;
  nodes: MaterialSpawnNode[];
}

export interface MaterialNodeActionResponse {
  node: MaterialSpawnNode;
  overlay: MaterialOverlayResponse;
  timer: TimerResponse | null;
  updated_build_ids: number[];
  already_collected: boolean;
}

export type ExplorationLayerKey =
  | "waypoints"
  | "domains"
  | "oculi"
  | "shrines"
  | "chests"
  | "collectibles";

export interface ExplorationLayerSummary {
  layer_key: ExplorationLayerKey;
  label: string;
  total_count: number;
  collected_count: number;
}

export interface ExplorationLayerNode {
  node_id: string;
  layer_key: ExplorationLayerKey;
  subtype: string;
  x: number;
  y: number;
  collected: boolean;
}

export interface ExplorationLayerResponse {
  layer_key: ExplorationLayerKey;
  label: string;
  total_count: number;
  collected_count: number;
  nodes: ExplorationLayerNode[];
}

export interface ExplorationNodeToggleResponse {
  layer_key: ExplorationLayerKey;
  node_id: string;
  collected: boolean;
  collected_count: number;
  total_count: number;
}

export type CookieStorageMode = "none" | "session" | "env";
export type BrowserChoice = "auto" | "edge" | "chrome" | "brave" | "firefox";

export type HdrMode = "auto" | "on" | "off";

export interface OverlayPreferences {
  overlay_enabled?: boolean;
  overlay_hotkey?: string;
  overlay_opacity?: number;
}

export interface AppSettingsResponse extends OverlayPreferences {
  overlay_available?: boolean;
  overlay_error?: string | null;
  hdr_mode?: HdrMode;
  mock_mode: boolean;
  server_region: string;
  artifact_hotkey: string;
  monitor_index: number;
  genshin_uid: number | null;
  has_hoyolab_cookies: boolean;
  cookie_storage: CookieStorageMode;
}

export interface AppSettingsUpdate extends OverlayPreferences {
  hdr_mode?: HdrMode;
  mock_mode?: boolean;
  server_region?: string;
  artifact_hotkey?: string;
  monitor_index?: number;
  genshin_uid?: number | null;
  clear_genshin_uid?: boolean;
  ltuid?: string;
  ltoken?: string;
  ltuid_v2?: string;
  ltoken_v2?: string;
  ltmid_v2?: string;
  cookie_header?: string;
  persist_cookies?: boolean;
  clear_hoyolab_cookies?: boolean;
}

export interface BrowserCookieImportRequest {
  browser: BrowserChoice;
  persist_cookies?: boolean;
}

export interface BackupExportPayload {
  schema_version: number;
  exported_at?: string;
  tables: Record<string, Record<string, unknown>[]>;
}

export interface BackupImportResponse {
  status: string;
  restored_counts: Record<string, number>;
  total_rows: number;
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

export type UpdateCheckStatus =
  | "up_to_date"
  | "update_available"
  | "unconfigured"
  | "offline_mock"
  | "error";

export type InstallMode = "installed" | "portable" | "dev";

export type UpdateInstallState =
  | "idle"
  | "downloading"
  | "verifying"
  | "ready"
  | "installing"
  | "error";

export interface UpdateCheckResponse {
  current_version: string;
  latest_version: string | null;
  update_available: boolean;
  status: UpdateCheckStatus;
  release_url: string | null;
  download_url: string | null;
  asset_name: string | null;
  published_at: string | null;
  checked_at: string;
  repo: string;
  message: string | null;
  can_auto_update?: boolean;
  install_mode?: InstallMode;
  checksum_available?: boolean;
}

export interface UpdateInstallStatusResponse {
  state: UpdateInstallState;
  target_version: string | null;
  asset_name: string | null;
  downloaded_bytes: number;
  total_bytes: number | null;
  progress_percent: number | null;
  message: string | null;
  can_auto_update: boolean;
  install_mode: InstallMode;
  server_instance_id?: string;
}

export type MapAssetSyncState =
  | "idle"
  | "checking"
  | "syncing"
  | "completed"
  | "error";

export interface MapAssetsStatusResponse {
  state: MapAssetSyncState;
  local_version: string | null;
  latest_version: string | null;
  update_available: boolean;
  progress_percent: number | null;
  stage: string;
  last_checked_at: string | null;
  last_synced_at: string | null;
  error: string | null;
}
