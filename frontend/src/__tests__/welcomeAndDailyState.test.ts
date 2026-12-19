import { beforeEach, describe, expect, it } from "vitest";
import { ApiError } from "../lib/api";
import {
  buildReconciledSettingsUpdatePayload,
  classifyDailyNotesState,
  clearUnchangedDirtyFields,
  createInitialFieldEditVersions,
  enqueueSettingsMutation,
  getCommittedSettingsRevision,
  getLatestCommittedSettings,
  isAuthExpiryError,
  isUnconfiguredCookiesError,
  normalizeServerRegionForSettings,
  normalizeServerRegionForWelcome,
  publishCommittedSettings,
  reconcileSettingsFormWithCommitted,
  reconcileWelcomeStep2WithCommitted,
  resetSettingsCoordinatorForTests,
  shouldShowWelcomeModal,
  subscribeCommittedSettings,
  WELCOME_DISMISSED_STORAGE_KEY,
  WELCOME_SERVER_REGIONS,
  type SettingsFormField,
  type SettingsFormSnapshot,
  type WelcomeStep2Field,
  type WelcomeStep2Snapshot,
} from "../lib/welcomeState";
import type {
  AppSettingsResponse,
  AppSettingsUpdate,
  NotesResponse,
} from "../types/api";

function makeSettings(
  overrides: Partial<AppSettingsResponse> = {}
): AppSettingsResponse {
  return {
    mock_mode: false,
    server_region: "",
    artifact_hotkey: "F9",
    monitor_index: 1,
    genshin_uid: null,
    has_hoyolab_cookies: false,
    cookie_storage: "none",
    ...overrides,
  };
}

const sampleNotes: NotesResponse = {
  current_resin: 120,
  max_resin: 200,
  resin_recovery_seconds: 38400,
  completed_commissions: 4,
  max_commissions: 4,
  claimed_commission_reward: true,
  realm_currency: 1200,
  max_realm_currency: 2400,
  parametric_transformer_ready: true,
  parametric_transformer_recovery_seconds: 0,
  expeditions: [],
  fetched_at: "2026-12-16T10:00:00Z",
  is_mock: false,
  stale: false,
};

async function readSourceFile(relativePathFromTests: string): Promise<string> {
  const fsSpecifier = "node:fs";
  const fs = (await import(/* @vite-ignore */ fsSpecifier)) as {
    readFileSync: (fileUrl: URL, encoding: "utf-8") => string;
  };
  return fs.readFileSync(new URL(relativePathFromTests, import.meta.url), "utf-8");
}

describe("Track A: welcome wizard trigger rules", () => {
  it("shows welcome modal only in live mode without cookies and when not dismissed", () => {
    expect(WELCOME_DISMISSED_STORAGE_KEY).toBe("gc-welcome-dismissed");
    expect(shouldShowWelcomeModal(null, null)).toBe(false);
    expect(
      shouldShowWelcomeModal(
        { mock_mode: true, has_hoyolab_cookies: false },
        null
      )
    ).toBe(false);
    expect(
      shouldShowWelcomeModal(
        { mock_mode: false, has_hoyolab_cookies: true },
        null
      )
    ).toBe(false);
    expect(
      shouldShowWelcomeModal(
        { mock_mode: false, has_hoyolab_cookies: false },
        "1"
      )
    ).toBe(false);
    expect(
      shouldShowWelcomeModal(
        { mock_mode: false, has_hoyolab_cookies: false },
        null
      )
    ).toBe(true);
    expect(
      shouldShowWelcomeModal(
        { mock_mode: false, has_hoyolab_cookies: false },
        "0"
      )
    ).toBe(true);
  });
});

describe("Track A: daily notes state classification", () => {
  it("prioritizes notes, prevents initial error flash while loading, and separates unconnected vs real error", () => {
    expect(
      classifyDailyNotesState({
        notes: sampleNotes,
        loading: true,
        error: "stale warning",
        hasHoyolabCookies: false,
        settingsLoading: true,
      })
    ).toBe("notes");

    expect(
      classifyDailyNotesState({
        notes: null,
        loading: true,
        error: null,
        hasHoyolabCookies: false,
        settingsLoading: false,
      })
    ).toBe("loading");

    // Prevents flashing red error card before settings resolve
    expect(
      classifyDailyNotesState({
        notes: null,
        loading: false,
        error: "HoYoLAB cookies are not configured.",
        hasHoyolabCookies: undefined,
        settingsLoading: true,
      })
    ).toBe("loading");

    expect(
      classifyDailyNotesState({
        notes: null,
        loading: false,
        error: "HoYoLAB cookies are not configured.",
        hasHoyolabCookies: undefined,
        settingsLoading: false,
      })
    ).toBe("loading");

    // Unconnected live mode -> calm Connect HoYoLAB card
    expect(
      classifyDailyNotesState({
        notes: null,
        loading: false,
        error: "HoYoLAB cookies are not configured.",
        hasHoyolabCookies: false,
        settingsLoading: false,
      })
    ).toBe("unconnected");

    // Configured cookies or settings fetch failure -> real error card
    expect(
      classifyDailyNotesState({
        notes: null,
        loading: false,
        error: "Expired HoYoLAB session.",
        hasHoyolabCookies: true,
        settingsLoading: false,
      })
    ).toBe("error");

    expect(
      classifyDailyNotesState({
        notes: null,
        loading: false,
        error: "Backend unreachable.",
        hasHoyolabCookies: null,
        settingsLoading: false,
      })
    ).toBe("error");

    // Round 2 P1 regressions: auth expiry overrides stale notes, transient 503 preserves notes,
    // and unconfigured cookies with hasHoyolabCookies=false switches to unconnected even with stale notes
    expect(
      classifyDailyNotesState({
        notes: sampleNotes,
        loading: false,
        error: "HTTP 401: HoYoLAB session expired. Please re-login.",
        hasHoyolabCookies: true,
        settingsLoading: false,
      })
    ).toBe("error");

    expect(
      classifyDailyNotesState({
        notes: sampleNotes,
        loading: false,
        error: "Invalid cookie credentials",
        hasHoyolabCookies: true,
        settingsLoading: false,
      })
    ).toBe("error");

    expect(
      classifyDailyNotesState({
        notes: sampleNotes,
        loading: false,
        error: "HTTP 503: cooling down",
        hasHoyolabCookies: true,
        settingsLoading: false,
      })
    ).toBe("notes");

    expect(
      classifyDailyNotesState({
        notes: sampleNotes,
        loading: false,
        error: "HoYoLAB cookies are not configured. Set MOCK_MODE=true or configure .env.",
        hasHoyolabCookies: false,
        settingsLoading: false,
      })
    ).toBe("unconnected");
  });
});

describe("Track A: bidirectional server_region normalization & cookie error detection", () => {
  it.each([
    ["", "", ""],
    ["   ", "", ""],
    ["asia", "os_asia", "asia"],
    ["os_asia", "os_asia", "asia"],
    ["america", "os_usa", "america"],
    ["na", "os_usa", "america"],
    ["os_usa", "os_usa", "america"],
    ["europe", "os_euro", "europe"],
    ["eu", "os_euro", "europe"],
    ["os_euro", "os_euro", "europe"],
    ["sar", "os_cht", "sar"],
    ["tw", "os_cht", "sar"],
    ["hk", "os_cht", "sar"],
    ["mo", "os_cht", "sar"],
    ["os_cht", "os_cht", "sar"],
    ["  OS_ASIA  ", "os_asia", "asia"],
    ["unknown_region", "", ""],
  ])(
    "normalizes %j -> welcome:%j / settings:%j",
    (raw, expectedWelcome, expectedSettings) => {
      expect(normalizeServerRegionForWelcome(raw)).toBe(expectedWelcome);
      expect(normalizeServerRegionForSettings(raw)).toBe(expectedSettings);
    }
  );

  it("exposes all four Welcome server region choices", () => {
    expect(WELCOME_SERVER_REGIONS.map((r) => r.value)).toEqual([
      "os_asia",
      "os_usa",
      "os_euro",
      "os_cht",
    ]);
  });

  it("identifies unconfigured-cookie 503 errors without masking real API/expiry failures", () => {
    expect(
      isUnconfiguredCookiesError(
        new ApiError(
          503,
          "HoYoLAB cookies are not configured. Set MOCK_MODE=true or configure .env."
        )
      )
    ).toBe(true);
    expect(
      isUnconfiguredCookiesError(new ApiError(503, "Please configure .env"))
    ).toBe(true);
    expect(
      isUnconfiguredCookiesError(
        new Error("HoYoLAB cookies are not configured.")
      )
    ).toBe(true);

    expect(
      isUnconfiguredCookiesError(
        new ApiError(401, "HoYoLAB cookies expired or invalid.")
      )
    ).toBe(false);
    expect(
      isUnconfiguredCookiesError(new ApiError(503, "Upstream timeout"))
    ).toBe(false);
    expect(isUnconfiguredCookiesError(new Error("Network error"))).toBe(false);
    expect(
      isUnconfiguredCookiesError("HoYoLAB cookies are not configured.")
    ).toBe(false);
    expect(isUnconfiguredCookiesError(null)).toBe(false);
  });

  it("identifies 401/403 and expired-session/invalid-cookie errors without misclassifying transient 503/network errors", () => {
    expect(isAuthExpiryError(new ApiError(401, "Unauthorized"))).toBe(true);
    expect(isAuthExpiryError(new ApiError(403, "Forbidden"))).toBe(true);
    expect(
      isAuthExpiryError(new Error("Your HoYoLAB session expired."))
    ).toBe(true);
    expect(
      isAuthExpiryError(new Error("Invalid cookie token provided"))
    ).toBe(true);
    expect(isAuthExpiryError("HTTP 401: login required")).toBe(true);
    expect(isAuthExpiryError({ detail: "Session expired" })).toBe(true);

    expect(
      isAuthExpiryError(new ApiError(503, "HTTP 503: cooling down"))
    ).toBe(false);
    expect(
      isAuthExpiryError(
        new ApiError(
          503,
          "HoYoLAB cookies are not configured. Set MOCK_MODE=true or configure .env."
        )
      )
    ).toBe(false);
    expect(
      isAuthExpiryError(new ApiError(500, "Internal error: expired cache"))
    ).toBe(false);
    expect(isAuthExpiryError("HTTP 503: cooling down")).toBe(false);
    expect(isAuthExpiryError(new Error("Failed to fetch"))).toBe(false);
    expect(isAuthExpiryError("")).toBe(false);
    expect(isAuthExpiryError(null)).toBe(false);
    expect(isAuthExpiryError(undefined)).toBe(false);
  });
});

describe("Track A: no-offline-wording guarantee & required UI copy", () => {
  it("contains zero mentions of offline mode / continue offline and preserves required copy", async () => {
    const [welcomeStateSrc, welcomeModalSrc, resinPanelSrc, sidebarSrc] =
      await Promise.all([
        readSourceFile("../lib/welcomeState.ts"),
        readSourceFile("../components/WelcomeModal.tsx"),
        readSourceFile("../components/ResinPanel.tsx"),
        readSourceFile("../components/Sidebar.tsx"),
      ]);

    for (const src of [
      welcomeStateSrc,
      welcomeModalSrc,
      resinPanelSrc,
      sidebarSrc,
    ]) {
      expect(src).not.toMatch(/offline\s+mode|continue\s+offline/i);
    }

    expect(welcomeStateSrc).toContain("gc-welcome-dismissed");
    expect(welcomeStateSrc).toContain("os_asia");
    expect(welcomeStateSrc).toContain("os_usa");
    expect(welcomeStateSrc).toContain("os_euro");
    expect(welcomeStateSrc).toContain("os_cht");

    expect(welcomeModalSrc).toContain("Skip for now");
    expect(welcomeModalSrc).toContain("WELCOME_SERVER_REGIONS");
    expect(resinPanelSrc).toContain("Connect HoYoLAB for Real-Time Notes");
    expect(sidebarSrc).toContain("WelcomeModal");
  });

  it("enforces Round 2 P1 structural guards in WelcomeModal.tsx, Sidebar.tsx, and App.tsx", async () => {
    const [welcomeModalSrc, sidebarSrc, appSrc] = await Promise.all([
      readSourceFile("../components/WelcomeModal.tsx"),
      readSourceFile("../components/Sidebar.tsx"),
      readSourceFile("../App.tsx"),
    ]);

    expect(welcomeModalSrc).toContain("wasOpenRef");
    expect(welcomeModalSrc).toMatch(/if\s*\(wasOpenRef\.current\)\s*\{/);

    expect(sidebarSrc).toContain("settingsEpochRef");
    expect(sidebarSrc).toContain("subscribeCommittedSettings");
    expect(sidebarSrc).toContain("getCommittedSettingsRevision");
    expect(sidebarSrc).toContain("getLatestCommittedSettings");
    expect(sidebarSrc).toMatch(
      /getCommittedSettingsRevision\(\)\s*!==\s*startRevision/
    );
    expect(sidebarSrc).toMatch(
      /getCommittedSettingsRevision\(\)[\s\S]*?api\s*\.\s*getSettings\(\)/
    );
    expect(sidebarSrc).toMatch(
      /subscribeCommittedSettings\(\(updated\)\s*=>\s*\{[\s\S]*?setAppSettings\(updated\)/
    );

    expect(appSrc).toContain("notesRequestEpochRef");
    expect(appSrc).toContain("liveDisconnectedRef");
    expect(appSrc).toContain("isAuthExpiryError");
    expect(appSrc).toContain("isUnconfiguredCookiesError");
    expect(appSrc).toContain("onSettingsLoaded");
    expect(appSrc).toContain("onSettingsChanged");
    // Decoupled bootstrap notes fetch settles independently of rosterRes
    expect(appSrc).toMatch(/api\s*\.\s*getNotes\(false\)\s*\.\s*then\(/);
    expect(appSrc).not.toMatch(/async function bootstrap\(\)[\s\S]*?api\.getNotes\(false\)/);
    // handleRefreshNotes and handleSettingsChanged both settle setNotesLoading(false)
    expect(appSrc).toMatch(/handleRefreshNotes[\s\S]*?setNotesLoading\(false\)/);
    expect(appSrc).toMatch(/handleSettingsChanged[\s\S]*?setNotesLoading\(false\)/);
  });

  it("serializes overlapping connection mutations via FIFO coordinator in SettingsModal.tsx and WelcomeModal.tsx", async () => {
    const [settingsModalSrc, welcomeModalSrc, connectionSrc] = await Promise.all([
      readSourceFile("../components/SettingsModal.tsx"),
      readSourceFile("../components/WelcomeModal.tsx"),
      readSourceFile("../hooks/useHoYoLabConnection.ts"),
    ]);
    expect(connectionSrc).toMatch(
      /enqueueSettingsMutation\([\s\S]*?api\.signInHoYoLab\([\s\S]*?api\.importBrowserCookies\([\s\S]*?publishCommittedSettings\(next\)/
    );

    expect(settingsModalSrc).toContain("settingsMutationBusy");
    expect(settingsModalSrc).toContain("enqueueSettingsMutation");
    expect(settingsModalSrc).toContain("publishCommittedSettings");
    expect(settingsModalSrc).toContain("subscribeCommittedSettings");
    expect(settingsModalSrc).toContain("reconcileSettingsFormWithCommitted");
    expect(settingsModalSrc).toContain("buildReconciledSettingsUpdatePayload");
    expect(settingsModalSrc).toContain("clearUnchangedDirtyFields");
    expect(settingsModalSrc).toContain("fieldEditVersionRef");
    expect(settingsModalSrc).toContain("nextEditSeqRef");
    expect(settingsModalSrc).toContain("formSessionRef");
    expect(settingsModalSrc).toContain("baseRevisionRef");
    expect(settingsModalSrc).toContain("dirtyFieldsRef");
    expect(settingsModalSrc).toContain("mountedRef");
    expect(settingsModalSrc).toMatch(
      /subscribeCommittedSettings\(\(committed\)\s*=>\s*\{[\s\S]*?applyCommittedSnapshot\(committed\)/
    );
    expect(settingsModalSrc).toMatch(
      /handleSave[\s\S]*?enqueueSettingsMutation\(async\s*\(\)\s*=>\s*\{[\s\S]*?buildReconciledSettingsUpdatePayload\([\s\S]*?getCommittedSettingsRevision\(\)\s*>\s*submittedBaseRevision[\s\S]*?\?\s*getLatestCommittedSettings\(\)\s*:\s*null/
    );
    expect(settingsModalSrc).toMatch(
      /handleSave[\s\S]*?clearUnchangedDirtyFields\(/
    );
    expect(settingsModalSrc).toMatch(
      /handleConnect[\s\S]*?if\s*\(settingsMutationBusy\)\s*return;[\s\S]*?connection\.connect\(method, rememberCookies\)/
    );
    expect(settingsModalSrc).toMatch(
      /handleDisconnectHoyolab[\s\S]*?if\s*\(settingsMutationBusy\)\s*return;[\s\S]*?enqueueSettingsMutation\(/
    );
    expect(settingsModalSrc).toMatch(
      /handleSave[\s\S]*?if\s*\(settingsMutationBusy\)\s*return;[\s\S]*?enqueueSettingsMutation\(/
    );
    expect(settingsModalSrc).toContain("disabled={settingsMutationBusy}");

    expect(welcomeModalSrc).toContain("welcomeMutationBusy");
    expect(welcomeModalSrc).toContain("enqueueSettingsMutation");
    expect(welcomeModalSrc).toContain("publishCommittedSettings");
    expect(welcomeModalSrc).toContain("subscribeCommittedSettings");
    expect(welcomeModalSrc).toContain("reconcileWelcomeStep2WithCommitted");
    expect(welcomeModalSrc).toContain("applyCommittedStep2Fields");
    expect(welcomeModalSrc).toContain("mountedRef");
    expect(welcomeModalSrc).toMatch(
      /subscribeCommittedSettings\(\(committed\)\s*=>\s*\{[\s\S]*?applyCommittedStep2Fields\(committed\)/
    );
    expect(welcomeModalSrc).toMatch(
      /handleConnect[\s\S]*?if\s*\(welcomeMutationBusy\)\s*return;[\s\S]*?connection\.connect\(method, rememberCookies\)[\s\S]*?applyCommittedStep2Fields\(updated\)/
    );
    expect(welcomeModalSrc).toMatch(
      /handleStartUsingCompanion[\s\S]*?if\s*\(welcomeMutationBusy\)\s*return;[\s\S]*?enqueueSettingsMutation\([\s\S]*?reconcileWelcomeStep2WithCommitted\(/
    );
    expect(welcomeModalSrc).toContain("disabled={welcomeMutationBusy}");
  });
});

function createDeferred<T>() {
  let resolve!: (value: T) => void;
  let reject!: (reason?: unknown) => void;
  const promise = new Promise<T>((res, rej) => {
    resolve = res;
    reject = rej;
  });
  return { promise, resolve, reject };
}

describe("Track A: shared module-level FIFO settings-mutation coordinator", () => {
  beforeEach(() => {
    resetSettingsCoordinatorForTests();
  });

  it("Sequence A: Disconnect -> remount -> Import executes FIFO so Import commits last", async () => {
    const executionOrder: string[] = [];
    const seenBySubscriber: boolean[] = [];
    const unsubscribe = subscribeCommittedSettings((s) => {
      seenBySubscriber.push(s.has_hoyolab_cookies);
    });

    const disconnectDeferred = createDeferred<AppSettingsResponse>();
    const importStarted = createDeferred<void>();
    const importDeferred = createDeferred<AppSettingsResponse>();

    const disconnectTask = enqueueSettingsMutation(async () => {
      executionOrder.push("disconnect:start");
      const next = await disconnectDeferred.promise;
      publishCommittedSettings(next);
      executionOrder.push("disconnect:done");
      return next;
    });

    // Remounted modal queues Import immediately; must wait behind Disconnect in FIFO order
    const importTask = enqueueSettingsMutation(async () => {
      executionOrder.push("import:start");
      importStarted.resolve();
      const next = await importDeferred.promise;
      publishCommittedSettings(next);
      executionOrder.push("import:done");
      return next;
    });

    await Promise.resolve();
    expect(executionOrder).toEqual(["disconnect:start"]);

    disconnectDeferred.resolve(
      makeSettings({ has_hoyolab_cookies: false, cookie_storage: "none" })
    );
    await disconnectTask;
    await importStarted.promise;
    expect(executionOrder).toEqual([
      "disconnect:start",
      "disconnect:done",
      "import:start",
    ]);

    importDeferred.resolve(
      makeSettings({ has_hoyolab_cookies: true, cookie_storage: "session" })
    );
    await importTask;

    expect(executionOrder).toEqual([
      "disconnect:start",
      "disconnect:done",
      "import:start",
      "import:done",
    ]);
    expect(getLatestCommittedSettings()?.has_hoyolab_cookies).toBe(true);
    expect(seenBySubscriber).toEqual([false, true]);
    expect(getCommittedSettingsRevision()).toBe(2);
    unsubscribe();
  });

  it("Sequence B: Welcome save -> unmount -> Settings Import still publishes Welcome then commits Import last", async () => {
    let welcomeMounted = true;
    const publishedRegions: string[] = [];
    const unsubscribe = subscribeCommittedSettings((s) => {
      publishedRegions.push(`${s.has_hoyolab_cookies}:${s.server_region}`);
    });

    const welcomeSaveDeferred = createDeferred<AppSettingsResponse>();
    const settingsImportDeferred = createDeferred<AppSettingsResponse>();

    const welcomePromise = enqueueSettingsMutation(async () => {
      const next = await welcomeSaveDeferred.promise;
      // Publishes to module coordinator even after WelcomeModal unmounted
      publishCommittedSettings(next);
      return next;
    }).then((res) => {
      if (!welcomeMounted) return "unmounted-local-skip";
      return res;
    });

    // WelcomeModal closes/unmounts before save resolves; user imports in SettingsModal
    welcomeMounted = false;
    const settingsImportPromise = enqueueSettingsMutation(async () => {
      const next = await settingsImportDeferred.promise;
      publishCommittedSettings(next);
      return next;
    });

    welcomeSaveDeferred.resolve(
      makeSettings({ has_hoyolab_cookies: false, server_region: "os_usa" })
    );
    expect(await welcomePromise).toBe("unmounted-local-skip");

    settingsImportDeferred.resolve(
      makeSettings({
        has_hoyolab_cookies: true,
        cookie_storage: "session",
        server_region: "asia",
      })
    );
    await settingsImportPromise;

    expect(publishedRegions).toEqual(["false:os_usa", "true:asia"]);
    expect(getLatestCommittedSettings()?.has_hoyolab_cookies).toBe(true);
    expect(getLatestCommittedSettings()?.server_region).toBe("asia");
    unsubscribe();
  });

  it("Repro A: failed newer mutation does not poison queue or overwrite committed connected state", async () => {
    const initialConnected = makeSettings({
      has_hoyolab_cookies: true,
      cookie_storage: "session",
      server_region: "os_asia",
    });

    await enqueueSettingsMutation(async () => {
      publishCommittedSettings(initialConnected);
      return initialConnected;
    });
    expect(getCommittedSettingsRevision()).toBe(1);
    expect(getLatestCommittedSettings()?.has_hoyolab_cookies).toBe(true);

    // Newer Chrome Import fails before publishing
    await expect(
      enqueueSettingsMutation(async () => {
        throw new ApiError(422, "Chrome App-Bound Encryption locked.");
      })
    ).rejects.toThrow("Chrome App-Bound Encryption locked.");

    expect(getCommittedSettingsRevision()).toBe(1);
    expect(getLatestCommittedSettings()?.has_hoyolab_cookies).toBe(true);
    expect(getLatestCommittedSettings()?.server_region).toBe("os_asia");

    // Subsequent mutation still runs cleanly without queue poisoning
    const updatedAfterFailure = await enqueueSettingsMutation(async () => {
      const next = makeSettings({
        has_hoyolab_cookies: true,
        cookie_storage: "env",
        server_region: "os_euro",
      });
      publishCommittedSettings(next);
      return next;
    });
    expect(updatedAfterFailure.server_region).toBe("os_euro");
    expect(getCommittedSettingsRevision()).toBe(2);
    expect(getLatestCommittedSettings()?.cookie_storage).toBe("env");
  });

  it("Repro B: delayed initial getSettings() applies when failed import leaves revision unchanged, and defers to newer committed state on success", async () => {
    const startRevision = getCommittedSettingsRevision();
    expect(startRevision).toBe(0);

    // Case 1: In-flight import fails -> revision stays 0, initial getSettings() applies normally
    const delayedInitialGet = createDeferred<AppSettingsResponse>();
    await expect(
      enqueueSettingsMutation(async () => {
        throw new ApiError(422, "No active cookies found.");
      })
    ).rejects.toThrow("No active cookies found.");

    expect(getCommittedSettingsRevision()).toBe(startRevision);
    delayedInitialGet.resolve(
      makeSettings({ has_hoyolab_cookies: false, server_region: "america" })
    );
    const initialRes = await delayedInitialGet.promise;
    const effectiveAfterFailedImport =
      getCommittedSettingsRevision() !== startRevision
        ? (getLatestCommittedSettings() ?? initialRes)
        : initialRes;
    expect(effectiveAfterFailedImport).toEqual(initialRes);

    // Case 2: In-flight mutation succeeds during delayed getSettings() -> newer committed state wins
    const revBeforeSuccess = getCommittedSettingsRevision();
    const delayedSecondGet = createDeferred<AppSettingsResponse>();
    await enqueueSettingsMutation(async () => {
      const committed = makeSettings({
        has_hoyolab_cookies: true,
        cookie_storage: "session",
        server_region: "os_asia",
      });
      publishCommittedSettings(committed);
      return committed;
    });

    delayedSecondGet.resolve(
      makeSettings({ has_hoyolab_cookies: false, cookie_storage: "none" })
    );
    const staleGetRes = await delayedSecondGet.promise;
    expect(getCommittedSettingsRevision()).not.toBe(revBeforeSuccess);
    const effectiveAfterSuccess =
      getCommittedSettingsRevision() !== revBeforeSuccess
        ? (getLatestCommittedSettings() ?? staleGetRes)
        : staleGetRes;
    expect(effectiveAfterSuccess.has_hoyolab_cookies).toBe(true);
    expect(effectiveAfterSuccess.server_region).toBe("os_asia");
  });

  it("reconcileSettingsFormWithCommitted preserves dirty fields while updating clean fields from committed settings", () => {
    const currentForm: SettingsFormSnapshot = {
      serverRegion: "asia",
      artifactHotkey: "F9",
      monitorIndex: 2,
      genshinUid: "",
      rememberCookies: false,
    };
    const dirtyFields = new Set<SettingsFormField>(["monitorIndex"]);
    const committed = makeSettings({
      server_region: "os_usa",
      artifact_hotkey: "F8",
      monitor_index: 1,
      genshin_uid: 600123456,
      has_hoyolab_cookies: true,
      cookie_storage: "env",
    });

    const reconciled = reconcileSettingsFormWithCommitted(
      currentForm,
      committed,
      dirtyFields
    );

    expect(reconciled).toEqual({
      serverRegion: "america",
      artifactHotkey: "F8",
      monitorIndex: 2,
      genshinUid: "600123456",
      rememberCookies: true,
    });
  });

  it("end-to-end subscriber flow reconciles an already-open Settings form on Welcome commit without overwriting clean updates", () => {
    let settingsSnapshot: SettingsFormSnapshot = {
      serverRegion: "asia",
      artifactHotkey: "F9",
      monitorIndex: 1,
      genshinUid: "",
      rememberCookies: false,
    };
    let latestSettingsRecord: AppSettingsResponse | null = makeSettings({
      server_region: "asia",
      artifact_hotkey: "F9",
      monitor_index: 1,
      has_hoyolab_cookies: false,
      cookie_storage: "none",
    });
    const dirtyFields = new Set<SettingsFormField>();

    // User edits only monitorIndex in the already-open Settings modal
    settingsSnapshot = { ...settingsSnapshot, monitorIndex: 2 };
    dirtyFields.add("monitorIndex");

    const unsubscribe = subscribeCommittedSettings((committed) => {
      latestSettingsRecord = committed;
      settingsSnapshot = reconcileSettingsFormWithCommitted(
        settingsSnapshot,
        committed,
        dirtyFields
      );
    });

    // WelcomeModal completes in parallel with os_usa, F8, and connected cookies
    const welcomeCommitted = makeSettings({
      server_region: "os_usa",
      artifact_hotkey: "F8",
      monitor_index: 3,
      genshin_uid: 601234567,
      has_hoyolab_cookies: true,
      cookie_storage: "session",
    });
    publishCommittedSettings(welcomeCommitted);

    expect(latestSettingsRecord?.has_hoyolab_cookies).toBe(true);
    expect(settingsSnapshot).toEqual({
      serverRegion: "america",
      artifactHotkey: "F8",
      monitorIndex: 2,
      genshinUid: "601234567",
      rememberCookies: false,
    });
    expect(settingsSnapshot.serverRegion).not.toBe("asia");
    expect(settingsSnapshot.artifactHotkey).not.toBe("F9");
    unsubscribe();
  });

  it("queued Settings save after pending Welcome commit reconciles against Welcome's committed values instead of stale initial values", async () => {
    const welcomeDeferred = createDeferred<AppSettingsResponse>();
    const settingsDeferred = createDeferred<AppSettingsResponse>();
    const sentSettingsPayloads: AppSettingsUpdate[] = [];

    const welcomeTask = enqueueSettingsMutation(async () => {
      const committed = await welcomeDeferred.promise;
      publishCommittedSettings(committed);
      return committed;
    });

    // SettingsModal was already open with stale initial asia/F9 and user only edited monitorIndex=2
    const submittedSnapshot: SettingsFormSnapshot = {
      serverRegion: "asia",
      artifactHotkey: "F9",
      monitorIndex: 2,
      genshinUid: "",
      rememberCookies: false,
    };
    const submittedDirty = new Set<SettingsFormField>(["monitorIndex"]);

    const settingsTask = enqueueSettingsMutation(async () => {
      const payload = buildReconciledSettingsUpdatePayload(
        submittedSnapshot,
        submittedDirty,
        getLatestCommittedSettings()
      );
      sentSettingsPayloads.push(payload);
      const next = await settingsDeferred.promise;
      publishCommittedSettings(next);
      return next;
    });

    // Welcome commits os_usa + F8 first
    welcomeDeferred.resolve(
      makeSettings({
        server_region: "os_usa",
        artifact_hotkey: "F8",
        monitor_index: 1,
        has_hoyolab_cookies: true,
        cookie_storage: "session",
      })
    );
    await welcomeTask;

    // Settings' queued task runs next, reading Welcome's commit and sending america/F8/monitor_index=2
    settingsDeferred.resolve(
      makeSettings({
        server_region: "america",
        artifact_hotkey: "F8",
        monitor_index: 2,
        has_hoyolab_cookies: true,
        cookie_storage: "session",
      })
    );
    await settingsTask;

    expect(sentSettingsPayloads).toHaveLength(1);
    expect(sentSettingsPayloads[0]).toMatchObject({
      server_region: "america",
      artifact_hotkey: "F8",
      monitor_index: 2,
    });
    expect(getLatestCommittedSettings()?.server_region).toBe("america");
    expect(getLatestCommittedSettings()?.artifact_hotkey).toBe("F8");
    expect(getLatestCommittedSettings()?.monitor_index).toBe(2);
  });

  it("preserves mid-save user edits via fieldEditVersionRef + clearUnchangedDirtyFields when save resolves", async () => {
    const saveDeferred = createDeferred<AppSettingsResponse>();
    const dirtyFields = new Set<SettingsFormField>(["monitorIndex"]);
    const currentVersions = createInitialFieldEditVersions();
    currentVersions.monitorIndex = 1;

    let currentForm: SettingsFormSnapshot = {
      serverRegion: "asia",
      artifactHotkey: "F9",
      monitorIndex: 2,
      genshinUid: "",
      rememberCookies: false,
    };

    // User submits monitorIndex=2 (version 1)
    const submittedSnapshot = { ...currentForm };
    const submittedDirty = new Set(dirtyFields);
    const submittedVersions = { ...currentVersions };

    const saveTask = enqueueSettingsMutation(async () => {
      buildReconciledSettingsUpdatePayload(
        submittedSnapshot,
        submittedDirty,
        getLatestCommittedSettings()
      );
      const next = await saveDeferred.promise;
      publishCommittedSettings(next);
      return next;
    });

    // While save is still in flight, user changes monitorIndex to 3 (version 2)
    currentForm = { ...currentForm, monitorIndex: 3 };
    dirtyFields.add("monitorIndex");
    currentVersions.monitorIndex += 1;

    const updatedWithMonitor2 = makeSettings({
      server_region: "asia",
      artifact_hotkey: "F9",
      monitor_index: 2,
    });
    saveDeferred.resolve(updatedWithMonitor2);
    const committed = await saveTask;

    clearUnchangedDirtyFields(dirtyFields, submittedVersions, currentVersions);
    currentForm = reconcileSettingsFormWithCommitted(
      currentForm,
      committed,
      dirtyFields
    );

    expect(dirtyFields.has("monitorIndex")).toBe(true);
    expect(currentForm.monitorIndex).toBe(3);
  });

  it("monotonic nextEditSeqRef prevents close/reopen from colliding with an in-flight submitted edit version", async () => {
    const saveDeferred = createDeferred<AppSettingsResponse>();
    let nextEditSeq = 0;
    const dirtyFields = new Set<SettingsFormField>(["monitorIndex"]);
    let currentVersions = {
      serverRegion: ++nextEditSeq,
      artifactHotkey: ++nextEditSeq,
      monitorIndex: ++nextEditSeq,
      genshinUid: ++nextEditSeq,
      rememberCookies: ++nextEditSeq,
    };

    // Session 1: user edits monitorIndex=2 and submits while save stays in flight
    dirtyFields.add("monitorIndex");
    currentVersions.monitorIndex = ++nextEditSeq;
    const submittedVersions = { ...currentVersions };
    const submittedSnapshot: SettingsFormSnapshot = {
      serverRegion: "asia",
      artifactHotkey: "F9",
      monitorIndex: 2,
      genshinUid: "",
      rememberCookies: false,
    };

    const saveTask = enqueueSettingsMutation(async () => {
      buildReconciledSettingsUpdatePayload(
        submittedSnapshot,
        new Set<SettingsFormField>(["monitorIndex"]),
        null
      );
      const next = await saveDeferred.promise;
      publishCommittedSettings(next);
      return next;
    });

    // User closes & reopens Settings (nextEditSeq keeps advancing monotonically, never resetting to 0)
    dirtyFields.clear();
    currentVersions = {
      serverRegion: ++nextEditSeq,
      artifactHotkey: ++nextEditSeq,
      monitorIndex: ++nextEditSeq,
      genshinUid: ++nextEditSeq,
      rememberCookies: ++nextEditSeq,
    };
    let currentForm: SettingsFormSnapshot = {
      serverRegion: "asia",
      artifactHotkey: "F9",
      monitorIndex: 1,
      genshinUid: "",
      rememberCookies: false,
    };

    // Session 2: user edits monitorIndex=3 before Session 1's save resolves
    currentForm = { ...currentForm, monitorIndex: 3 };
    dirtyFields.add("monitorIndex");
    currentVersions.monitorIndex = ++nextEditSeq;
    expect(currentVersions.monitorIndex).toBeGreaterThan(
      submittedVersions.monitorIndex
    );

    saveDeferred.resolve(
      makeSettings({
        server_region: "asia",
        artifact_hotkey: "F9",
        monitor_index: 2,
      })
    );
    const committed = await saveTask;

    clearUnchangedDirtyFields(dirtyFields, submittedVersions, currentVersions);
    currentForm = reconcileSettingsFormWithCommitted(
      currentForm,
      committed,
      dirtyFields
    );

    expect(dirtyFields.has("monitorIndex")).toBe(true);
    expect(currentForm.monitorIndex).toBe(3);
  });

  it("baseRevisionRef preserves newer server getSettings() baseline over older coordinator commit when only monitorIndex is edited", async () => {
    // Earlier coordinator commit at rev = 1
    const olderCommitted = makeSettings({
      server_region: "asia",
      artifact_hotkey: "F9",
      genshin_uid: null,
      monitor_index: 1,
    });
    publishCommittedSettings(olderCommitted);
    expect(getCommittedSettingsRevision()).toBe(1);

    // Reopen Settings: getSettings() returns newer external server state (america, F8, 123456)
    const submittedBaseRevision = getCommittedSettingsRevision();
    const serverLoadedSnapshot: SettingsFormSnapshot = {
      serverRegion: normalizeServerRegionForSettings("america"),
      artifactHotkey: "F8",
      monitorIndex: 1,
      genshinUid: "123456",
      rememberCookies: false,
    };

    // User changes only monitorIndex to 3 (serverRegion/artifactHotkey/genshinUid remain clean)
    const submittedSnapshot: SettingsFormSnapshot = {
      ...serverLoadedSnapshot,
      monitorIndex: 3,
    };
    const submittedDirty = new Set<SettingsFormField>(["monitorIndex"]);

    // No newer commit happened since open -> getCommittedSettingsRevision() > submittedBaseRevision is false
    expect(getCommittedSettingsRevision() > submittedBaseRevision).toBe(false);
    const latestIfNewer =
      getCommittedSettingsRevision() > submittedBaseRevision
        ? getLatestCommittedSettings()
        : null;
    expect(latestIfNewer).toBeNull();

    const payload = buildReconciledSettingsUpdatePayload(
      submittedSnapshot,
      submittedDirty,
      latestIfNewer
    );

    expect(payload).toMatchObject({
      server_region: "america",
      artifact_hotkey: "F8",
      genshin_uid: 123456,
      clear_genshin_uid: false,
      monitor_index: 3,
    });
  });

  it("reconcileWelcomeStep2WithCommitted updates clean Step 2 fields after browser import so finishing Step 2 preserves america/F8", async () => {
    let step2: WelcomeStep2Snapshot = {
      serverRegion: "os_asia",
      artifactHotkey: "F9",
      monitorIndex: 1,
    };
    const dirtyStep2Fields = new Set<WelcomeStep2Field>();
    const unsubscribe = subscribeCommittedSettings((committed) => {
      step2 = reconcileWelcomeStep2WithCommitted(
        step2,
        committed,
        dirtyStep2Fields
      );
    });

    // Step 1 browser import returns latest backend preferences (america, F8, monitor 2)
    const importedSettings = makeSettings({
      server_region: "america",
      artifact_hotkey: "F8",
      monitor_index: 2,
      has_hoyolab_cookies: true,
      cookie_storage: "session",
    });
    const updated = await enqueueSettingsMutation(async () => {
      publishCommittedSettings(importedSettings);
      return importedSettings;
    });
    step2 = reconcileWelcomeStep2WithCommitted(step2, updated, dirtyStep2Fields);

    expect(step2).toEqual({
      serverRegion: "os_usa",
      artifactHotkey: "F8",
      monitorIndex: 2,
    });

    // User then changes only monitorIndex to 3 on Step 2 and clicks Start Using Companion
    step2 = { ...step2, monitorIndex: 3 };
    dirtyStep2Fields.add("monitorIndex");

    const submittedPayload = {
      monitor_index: step2.monitorIndex,
      artifact_hotkey: step2.artifactHotkey,
      server_region: step2.serverRegion,
    };
    expect(submittedPayload).toEqual({
      server_region: "os_usa",
      artifact_hotkey: "F8",
      monitor_index: 3,
    });
    expect(submittedPayload.server_region).not.toBe("os_asia");
    expect(submittedPayload.artifact_hotkey).not.toBe("F9");
    unsubscribe();
  });

  it("reconcileWelcomeStep2WithCommitted preserves Step 2 fields dirtied before an external commit", () => {
    const step2: WelcomeStep2Snapshot = {
      serverRegion: "os_euro",
      artifactHotkey: "F7",
      monitorIndex: 1,
    };
    const dirtyStep2Fields = new Set<WelcomeStep2Field>([
      "serverRegion",
      "artifactHotkey",
    ]);
    const externalCommit = makeSettings({
      server_region: "america",
      artifact_hotkey: "F8",
      monitor_index: 2,
      has_hoyolab_cookies: true,
    });

    const reconciled = reconcileWelcomeStep2WithCommitted(
      step2,
      externalCommit,
      dirtyStep2Fields
    );

    expect(reconciled).toEqual({
      serverRegion: "os_euro",
      artifactHotkey: "F7",
      monitorIndex: 2,
    });
  });
});
