import type {
  AppSettingsResponse,
  AppSettingsUpdate,
  NotesResponse,
} from "../types/api";

export const WELCOME_DISMISSED_STORAGE_KEY = "gc-welcome-dismissed";

export interface WelcomeServerRegionOption {
  value: "os_asia" | "os_usa" | "os_euro" | "os_cht";
  label: string;
}

export const WELCOME_SERVER_REGIONS: readonly WelcomeServerRegionOption[] = [
  { value: "os_asia", label: "Asia (os_asia · UTC+8)" },
  { value: "os_usa", label: "America (os_usa · UTC-5)" },
  { value: "os_euro", label: "Europe (os_euro · UTC+1)" },
  { value: "os_cht", label: "TW / HK / MO (os_cht · UTC+8)" },
] as const;

export type DailyNotesDisplayState = "loading" | "notes" | "unconnected" | "error";

export interface DailyNotesStateInput {
  notes: NotesResponse | null;
  loading: boolean;
  error: string | null;
  hasHoyolabCookies?: boolean | null;
  settingsLoading?: boolean;
}

export function shouldShowWelcomeModal(
  settings: Pick<AppSettingsResponse, "mock_mode" | "has_hoyolab_cookies"> | null,
  dismissedValue: string | null
): boolean {
  return Boolean(
    settings &&
      !settings.mock_mode &&
      !settings.has_hoyolab_cookies &&
      dismissedValue !== "1"
  );
}

const AUTH_EXPIRY_MESSAGE_RE =
  /\b(401|403)\b|expired|invalid.*cookie|unauthoriz|session.*expired|login/i;
const TRANSIENT_OR_CONFIG_ERROR_RE =
  /\b(503|502|504|429)\b|cooling down|cookies are not configured|configure \.env/i;

function extractErrorMessage(err: unknown): string {
  if (typeof err === "string") {
    return err;
  }
  if (err instanceof Error) {
    return err.message;
  }
  if (
    err &&
    typeof err === "object" &&
    "detail" in err &&
    typeof (err as { detail?: unknown }).detail === "string"
  ) {
    return (err as { detail: string }).detail;
  }
  return "";
}

export function isAuthExpiryError(err: unknown): boolean {
  if (err == null) {
    return false;
  }
  const status =
    typeof err === "object" ? (err as { status?: unknown }).status : undefined;
  if (status === 401 || status === 403) {
    return true;
  }
  if (typeof status === "number" && status >= 500) {
    return false;
  }
  const message = extractErrorMessage(err);
  if (!message || TRANSIENT_OR_CONFIG_ERROR_RE.test(message)) {
    return false;
  }
  return AUTH_EXPIRY_MESSAGE_RE.test(message);
}

export function isUnconfiguredCookiesError(err: unknown): boolean {
  if (!(err instanceof Error)) {
    return false;
  }
  const status = (err as { status?: unknown }).status;
  if (
    status === 503 &&
    /cookies are not configured|configure \.env/i.test(err.message)
  ) {
    return true;
  }
  return /HoYoLAB cookies are not configured/i.test(err.message);
}

export function classifyDailyNotesState({
  notes,
  loading,
  error,
  hasHoyolabCookies,
  settingsLoading,
}: DailyNotesStateInput): DailyNotesDisplayState {
  if (
    error &&
    isUnconfiguredCookiesError(new Error(error)) &&
    hasHoyolabCookies === false &&
    !loading &&
    !settingsLoading
  ) {
    return "unconnected";
  }
  if (
    isAuthExpiryError(error) &&
    hasHoyolabCookies !== false &&
    hasHoyolabCookies !== undefined &&
    !loading &&
    !settingsLoading
  ) {
    return "error";
  }
  if (notes) {
    return "notes";
  }
  if (loading || settingsLoading || hasHoyolabCookies === undefined) {
    return "loading";
  }
  if (hasHoyolabCookies === false) {
    return "unconnected";
  }
  return "error";
}

export function normalizeServerRegionForWelcome(region: string): string {
  const cleaned = region.trim().toLowerCase();
  if (!cleaned) {
    return "";
  }
  switch (cleaned) {
    case "asia":
    case "os_asia":
      return "os_asia";
    case "america":
    case "na":
    case "os_usa":
      return "os_usa";
    case "europe":
    case "eu":
    case "os_euro":
      return "os_euro";
    case "sar":
    case "tw":
    case "hk":
    case "mo":
    case "os_cht":
      return "os_cht";
    default:
      return "";
  }
}

export function normalizeServerRegionForSettings(region: string): string {
  const cleaned = region.trim().toLowerCase();
  if (!cleaned) {
    return "";
  }
  switch (cleaned) {
    case "asia":
    case "os_asia":
      return "asia";
    case "america":
    case "na":
    case "os_usa":
      return "america";
    case "europe":
    case "eu":
    case "os_euro":
      return "europe";
    case "sar":
    case "tw":
    case "hk":
    case "mo":
    case "os_cht":
      return "sar";
    default:
      return "";
  }
}

export function readWelcomeDismissed(): string | null {
  try {
    return window.localStorage.getItem(WELCOME_DISMISSED_STORAGE_KEY);
  } catch {
    return null;
  }
}

export function markWelcomeDismissed(): void {
  try {
    window.localStorage.setItem(WELCOME_DISMISSED_STORAGE_KEY, "1");
  } catch {
    // Ignore storage errors in restricted browser contexts
  }
}

let settingsMutationQueue: Promise<unknown> = Promise.resolve();
let committedSettingsRevision = 0;
let latestCommittedSettings: AppSettingsResponse | null = null;
const settingsListeners = new Set<(settings: AppSettingsResponse) => void>();

export function enqueueSettingsMutation<T>(task: () => Promise<T>): Promise<T> {
  const run = settingsMutationQueue.then(task, task);
  settingsMutationQueue = run.catch(() => undefined);
  return run;
}

export function getCommittedSettingsRevision(): number {
  return committedSettingsRevision;
}

export function getLatestCommittedSettings(): AppSettingsResponse | null {
  return latestCommittedSettings;
}

export function publishCommittedSettings(settings: AppSettingsResponse): number {
  committedSettingsRevision += 1;
  latestCommittedSettings = settings;
  for (const listener of settingsListeners) {
    listener(settings);
  }
  return committedSettingsRevision;
}

export function subscribeCommittedSettings(
  listener: (settings: AppSettingsResponse) => void
): () => void {
  settingsListeners.add(listener);
  return () => {
    settingsListeners.delete(listener);
  };
}

export function resetSettingsCoordinatorForTests(): void {
  settingsMutationQueue = Promise.resolve();
  committedSettingsRevision = 0;
  latestCommittedSettings = null;
  settingsListeners.clear();
}

export type SettingsFormField =
  | "serverRegion"
  | "artifactHotkey"
  | "monitorIndex"
  | "genshinUid"
  | "rememberCookies";

export interface SettingsFormSnapshot {
  serverRegion: string;
  artifactHotkey: string;
  monitorIndex: number;
  genshinUid: string;
  rememberCookies: boolean;
}

export function reconcileSettingsFormWithCommitted(
  current: SettingsFormSnapshot,
  committed: AppSettingsResponse,
  dirtyFields: ReadonlySet<SettingsFormField>
): SettingsFormSnapshot {
  return {
    serverRegion: dirtyFields.has("serverRegion")
      ? current.serverRegion
      : normalizeServerRegionForSettings(committed.server_region),
    artifactHotkey: dirtyFields.has("artifactHotkey")
      ? current.artifactHotkey
      : committed.artifact_hotkey,
    monitorIndex: dirtyFields.has("monitorIndex")
      ? current.monitorIndex
      : committed.monitor_index,
    genshinUid: dirtyFields.has("genshinUid")
      ? current.genshinUid
      : committed.genshin_uid !== null
        ? String(committed.genshin_uid)
        : "",
    rememberCookies: dirtyFields.has("rememberCookies")
      ? current.rememberCookies
      : committed.cookie_storage === "env",
  };
}

export function createInitialFieldEditVersions(): Record<
  SettingsFormField,
  number
> {
  return {
    serverRegion: 0,
    artifactHotkey: 0,
    monitorIndex: 0,
    genshinUid: 0,
    rememberCookies: 0,
  };
}

export function clearUnchangedDirtyFields(
  dirtyFields: Set<SettingsFormField>,
  submittedVersions: Readonly<Record<SettingsFormField, number>>,
  currentVersions: Readonly<Record<SettingsFormField, number>>
): void {
  for (const field of Array.from(dirtyFields)) {
    if (currentVersions[field] === submittedVersions[field]) {
      dirtyFields.delete(field);
    }
  }
}

export interface BuildSettingsUpdateExtra {
  cookieHeader?: string;
}

export function buildReconciledSettingsUpdatePayload(
  submittedSnapshot: SettingsFormSnapshot,
  submittedDirty: ReadonlySet<SettingsFormField>,
  latestCommitted: AppSettingsResponse | null,
  extra?: BuildSettingsUpdateExtra
): AppSettingsUpdate {
  const effective = latestCommitted
    ? reconcileSettingsFormWithCommitted(
        submittedSnapshot,
        latestCommitted,
        submittedDirty
      )
    : submittedSnapshot;
  const trimmedUid = effective.genshinUid.trim();
  const parsedUid = trimmedUid ? Number.parseInt(trimmedUid, 10) : null;
  const trimmedCookie = extra?.cookieHeader?.trim() ?? "";

  return {
    server_region: effective.serverRegion,
    artifact_hotkey: effective.artifactHotkey,
    monitor_index: effective.monitorIndex,
    genshin_uid: parsedUid,
    clear_genshin_uid: trimmedUid === "",
    ...(submittedDirty.has("rememberCookies") || trimmedCookie
      ? { persist_cookies: effective.rememberCookies }
      : {}),
    ...(trimmedCookie ? { cookie_header: trimmedCookie } : {}),
  };
}

export type WelcomeStep2Field =
  | "monitorIndex"
  | "artifactHotkey"
  | "serverRegion";

export interface WelcomeStep2Snapshot {
  monitorIndex: number;
  artifactHotkey: string;
  serverRegion: string;
}

export function reconcileWelcomeStep2WithCommitted(
  current: WelcomeStep2Snapshot,
  committed: AppSettingsResponse,
  dirtyFields: ReadonlySet<WelcomeStep2Field>
): WelcomeStep2Snapshot {
  return {
    monitorIndex: dirtyFields.has("monitorIndex")
      ? current.monitorIndex
      : committed.monitor_index,
    artifactHotkey: dirtyFields.has("artifactHotkey")
      ? current.artifactHotkey
      : committed.artifact_hotkey || "F9",
    serverRegion: dirtyFields.has("serverRegion")
      ? current.serverRegion
      : normalizeServerRegionForWelcome(committed.server_region),
  };
}
