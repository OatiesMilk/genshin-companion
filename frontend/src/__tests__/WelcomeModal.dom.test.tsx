// @vitest-environment jsdom
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { WelcomeModal } from "../components/WelcomeModal";
import { api } from "../lib/api";
import { resetSettingsCoordinatorForTests } from "../lib/welcomeState";
import type { AppSettingsResponse, AppSettingsUpdate } from "../types/api";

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

function getButtonByText(rootEl: HTMLElement, text: string): HTMLButtonElement {
  const buttons = Array.from(rootEl.querySelectorAll("button"));
  const found = buttons.find((btn) =>
    btn.textContent?.replace(/\s+/g, " ").includes(text)
  );
  if (!found) {
    throw new Error(`Button containing "${text}" not found.`);
  }
  return found;
}

function setControlledInputValue(input: HTMLInputElement, value: string): void {
  const descriptor = Object.getOwnPropertyDescriptor(
    HTMLInputElement.prototype,
    "value"
  );
  descriptor?.set?.call(input, value);
  input.dispatchEvent(new Event("input", { bubbles: true }));
}

describe("WelcomeModal DOM regression tests", () => {
  let container: HTMLDivElement;
  let root: Root | null = null;

  beforeEach(() => {
    (
      globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }
    ).IS_REACT_ACT_ENVIRONMENT = true;
    resetSettingsCoordinatorForTests();
    window.localStorage.clear();
    container = document.createElement("div");
    document.body.appendChild(container);
  });

  afterEach(() => {
    vi.restoreAllMocks();
    if (root) {
      act(() => {
        root?.unmount();
      });
      root = null;
    }
    container.remove();
  });

  const renderModal = (
    settings: AppSettingsResponse = makeSettings(),
    onClose = vi.fn()
  ) => {
    root = createRoot(container);
    act(() => {
      root?.render(
        <WelcomeModal open={true} settings={settings} onClose={onClose} />
      );
    });
    return { onClose };
  };

  it("P1 #1: honors turning off Remember on this PC across Import -> Back -> Next -> Start", async () => {
    const importSpy = vi
      .spyOn(api, "importBrowserCookies")
      .mockResolvedValue(
        makeSettings({
          has_hoyolab_cookies: true,
          cookie_storage: "env",
        })
      );
    const sentUpdates: AppSettingsUpdate[] = [];
    const updateSpy = vi
      .spyOn(api, "updateSettings")
      .mockImplementation(async (payload) => {
        sentUpdates.push(payload);
        return makeSettings({
          has_hoyolab_cookies: true,
          cookie_storage: payload.persist_cookies ? "env" : "session",
        });
      });

    const { onClose } = renderModal();

    const rememberCheckbox = container.querySelector(
      'input[type="checkbox"]'
    ) as HTMLInputElement;
    expect(rememberCheckbox.checked).toBe(false);

    await act(async () => {
      rememberCheckbox.click();
    });
    expect(rememberCheckbox.checked).toBe(true);

    await act(async () => {
      getButtonByText(container, "1-Click Import").click();
    });
    expect(importSpy).toHaveBeenCalledWith({
      browser: "firefox",
      persist_cookies: true,
    });

    await act(async () => {
      getButtonByText(container, "Back").click();
    });

    const checkboxAfterBack = container.querySelector(
      'input[type="checkbox"]'
    ) as HTMLInputElement;
    expect(checkboxAfterBack.checked).toBe(true);

    await act(async () => {
      checkboxAfterBack.click();
    });
    expect(checkboxAfterBack.checked).toBe(false);

    await act(async () => {
      getButtonByText(container, "Next").click();
    });
    await act(async () => {
      getButtonByText(container, "Start Using Companion").click();
    });

    expect(updateSpy).toHaveBeenCalledTimes(1);
    expect(sentUpdates[0]).toMatchObject({ persist_cookies: false });
    expect("cookie_header" in sentUpdates[0]).toBe(false);
    expect(onClose).toHaveBeenCalledTimes(1);
  });

  it("P1 #2: clears abandoned manual draft on browser import so Finish never overwrites account B with account A", async () => {
    const accountAToken = "ltuid_v2=111111; ltoken_v2=account_a_draft_secret";
    vi.spyOn(api, "importBrowserCookies").mockResolvedValue(
      makeSettings({
        has_hoyolab_cookies: true,
        cookie_storage: "env",
      })
    );
    const sentUpdates: AppSettingsUpdate[] = [];
    vi.spyOn(api, "updateSettings").mockImplementation(async (payload) => {
      sentUpdates.push(payload);
      return makeSettings({
        has_hoyolab_cookies: true,
        cookie_storage: "env",
      });
    });

    const { onClose } = renderModal();

    await act(async () => {
      getButtonByText(container, "Manual cookie paste").click();
    });
    const passwordInput = container.querySelector(
      'input[type="password"]'
    ) as HTMLInputElement;
    await act(async () => {
      setControlledInputValue(passwordInput, accountAToken);
    });
    expect(passwordInput.value).toBe(accountAToken);

    // Collapse manual paste and enable Remember before 1-Click Import of account B
    await act(async () => {
      getButtonByText(container, "Manual cookie paste").click();
    });
    await act(async () => {
      (container.querySelector('input[type="checkbox"]') as HTMLInputElement).click();
    });
    await act(async () => {
      getButtonByText(container, "1-Click Import").click();
    });
    await act(async () => {
      getButtonByText(container, "Start Using Companion").click();
    });

    expect(sentUpdates).toHaveLength(1);
    expect(sentUpdates[0].cookie_header).toBeUndefined();
    expect("cookie_header" in sentUpdates[0]).toBe(false);
    expect(onClose).toHaveBeenCalledTimes(1);
  });

  it("manual-only setup sends pasted cookie_header and persist_cookies when expanded and finished", async () => {
    const manualCookie = "ltuid_v2=222222; ltoken_v2=manual_setup_secret";
    const sentUpdates: AppSettingsUpdate[] = [];
    vi.spyOn(api, "updateSettings").mockImplementation(async (payload) => {
      sentUpdates.push(payload);
      return makeSettings({
        has_hoyolab_cookies: true,
        cookie_storage: "env",
      });
    });

    renderModal();

    await act(async () => {
      getButtonByText(container, "Manual cookie paste").click();
    });
    const passwordInput = container.querySelector(
      'input[type="password"]'
    ) as HTMLInputElement;
    await act(async () => {
      setControlledInputValue(passwordInput, manualCookie);
    });
    await act(async () => {
      (container.querySelector('input[type="checkbox"]') as HTMLInputElement).click();
    });
    await act(async () => {
      getButtonByText(container, "Next").click();
    });
    await act(async () => {
      getButtonByText(container, "Start Using Companion").click();
    });

    expect(sentUpdates).toHaveLength(1);
    expect(sentUpdates[0]).toMatchObject({
      cookie_header: manualCookie,
      persist_cookies: true,
    });
  });

  it("Step 2 monitor update omits persist_cookies and cookie_header when credentials were not touched", async () => {
    const sentUpdates: AppSettingsUpdate[] = [];
    vi.spyOn(api, "updateSettings").mockImplementation(async (payload) => {
      sentUpdates.push(payload);
      return makeSettings({ monitor_index: 2 });
    });

    renderModal();

    await act(async () => {
      getButtonByText(container, "Next").click();
    });
    await act(async () => {
      getButtonByText(container, "Monitor 2").click();
    });
    await act(async () => {
      getButtonByText(container, "Start Using Companion").click();
    });

    expect(sentUpdates).toHaveLength(1);
    expect(sentUpdates[0]).toMatchObject({ monitor_index: 2 });
    expect("persist_cookies" in sentUpdates[0]).toBe(false);
    expect("cookie_header" in sentUpdates[0]).toBe(false);
  });

  it("P1 #1: disables Remember checkbox during in-flight import and allows opt-out after completion", async () => {
    let resolveImport!: (value: AppSettingsResponse) => void;
    const deferredImport = new Promise<AppSettingsResponse>((resolve) => {
      resolveImport = resolve;
    });
    vi.spyOn(api, "importBrowserCookies").mockReturnValue(deferredImport);

    const sentUpdates: AppSettingsUpdate[] = [];
    vi.spyOn(api, "updateSettings").mockImplementation(async (payload) => {
      sentUpdates.push(payload);
      return makeSettings({
        has_hoyolab_cookies: true,
        cookie_storage: payload.persist_cookies ? "env" : "session",
      });
    });

    renderModal();

    const checkbox = container.querySelector(
      'input[type="checkbox"]'
    ) as HTMLInputElement;
    await act(async () => {
      checkbox.click();
    });
    expect(checkbox.checked).toBe(true);

    // Start import without resolving yet
    await act(async () => {
      getButtonByText(container, "1-Click Import").click();
      await Promise.resolve();
    });

    // Checkbox must be disabled while "Importing..." is active so it cannot race completion
    expect(getButtonByText(container, "Importing...")).toBeTruthy();
    expect(checkbox.disabled).toBe(true);
    await act(async () => {
      checkbox.click();
    });
    expect(checkbox.checked).toBe(true);

    // Resolve deferred import -> moves to Step 2
    await act(async () => {
      resolveImport(
        makeSettings({
          has_hoyolab_cookies: true,
          cookie_storage: "env",
        })
      );
      await deferredImport;
    });

    // Go Back, opt out of Remember now that import completed, go Next, and finish
    await act(async () => {
      getButtonByText(container, "Back").click();
    });
    const checkboxAfterBack = container.querySelector(
      'input[type="checkbox"]'
    ) as HTMLInputElement;
    expect(checkboxAfterBack.disabled).toBe(false);
    expect(checkboxAfterBack.checked).toBe(true);

    await act(async () => {
      checkboxAfterBack.click();
    });
    expect(checkboxAfterBack.checked).toBe(false);

    await act(async () => {
      getButtonByText(container, "Next").click();
    });
    await act(async () => {
      getButtonByText(container, "Start Using Companion").click();
    });

    expect(sentUpdates).toHaveLength(1);
    expect(sentUpdates[0]).toMatchObject({ persist_cookies: false });
  });
});
