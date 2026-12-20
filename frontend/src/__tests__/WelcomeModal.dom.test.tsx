// @vitest-environment jsdom
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { WelcomeModal } from "../components/WelcomeModal";
import { SettingsModal } from "../components/SettingsModal";
import { api, ApiError } from "../lib/api";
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

describe("HoYoLAB onboarding and settings", () => {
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
    delete document.documentElement.dataset.uiScale;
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

  const renderSettings = async (settings = makeSettings()) => {
    vi.spyOn(api, "getSettings").mockResolvedValue(settings);
    vi.spyOn(api, "checkAppUpdate").mockRejectedValue(new Error("unavailable"));
    vi.spyOn(api, "getAppUpdateStatus").mockRejectedValue(new Error("unavailable"));
    root = createRoot(container);
    await act(async () => {
      root?.render(<SettingsModal open onClose={vi.fn()} />);
    });
  };

  const button = (text: string) => getButtonByText(container, text);
  const click = async (text: string) => {
    await act(async () => button(text).click());
  };
  const paste = (text: string) => {
    const input = container.querySelector<HTMLInputElement>('input[type="password"]')!;
    const event = new Event("paste", { bubbles: true, cancelable: true });
    Object.defineProperty(event, "clipboardData", {
      value: { getData: (type: string) => type === "text/plain" ? text : "" },
    });
    act(() => { input.dispatchEvent(event); });
    expect(event.defaultPrevented).toBe(true);
    expect(input.value).toBe("");
  };
  const manualLabel = "Paste sign-in info manually";

  it.each(["Welcome", "Settings"])("%s connects privately and discards abandoned manual input", async (modal) => {
    const welcome = modal === "Welcome";
    const connected = makeSettings({
      has_hoyolab_cookies: true, cookie_storage: welcome ? "session" : "env",
    });
    const save = vi.spyOn(api, "updateSettings").mockResolvedValue(connected);
    const login = vi.spyOn(api, "signInHoYoLab").mockResolvedValue(connected);
    if (welcome) renderModal();
    else await renderSettings();
    await click(manualLabel);
    paste("ltuid_v2=123456; ltoken_v2=abandoned-test-session");
    const remember = container.querySelector<HTMLInputElement>('input[type="checkbox"]')!;
    expect(remember.checked).toBe(false);
    if (!welcome) act(() => remember.click());
    await click("Connect HoYoLAB");
    expect(login).toHaveBeenCalledWith(!welcome, expect.any(AbortSignal));
    expect(container.textContent).toContain(welcome ? "RAM only" : "saved locally");
    expect(container.textContent).not.toContain("Sign-in info ready");
    await click(welcome ? "Start Using Companion" : "Save Preferences");
    expect(save.mock.calls[0][0]).not.toHaveProperty("cookie_header");
  });

  it.each(["Welcome", "Settings"])("%s cancels an in-flight sign-in and allows retry", async (modal) => {
    const login = vi.spyOn(api, "signInHoYoLab").mockImplementationOnce((_remember, signal) =>
      new Promise((_resolve, reject) => signal.addEventListener("abort", () => reject(signal.reason)))
    ).mockRejectedValueOnce(new ApiError(503, "private failure"));
    if (modal === "Welcome") renderModal();
    else await renderSettings();
    await click("Connect HoYoLAB");
    expect(button("1-Click Import").disabled).toBe(true);
    expect(button(manualLabel).disabled).toBe(true);
    expect(container.querySelector<HTMLInputElement>('input[type="checkbox"]')!.disabled).toBe(true);
    await click("Cancel sign-in");
    expect(login.mock.calls[0][1].aborted).toBe(true);
    expect(container.textContent).toContain("Sign-in cancelled");
    await click("Connect HoYoLAB");
    expect(container.textContent).toContain("WebView2");
    expect(container.textContent).not.toContain("private failure");
    expect(button("1-Click Import").disabled).toBe(false);
    expect(button(manualLabel).disabled).toBe(false);
  });

  it.each(["button", "close", "pagehide"])("cancels the matching backend attempt on %s", async (action) => {
    let finish!: () => void;
    const cleanup = new Promise<Response>((resolve) => {
      finish = () => resolve(new Response(null, { status: 204 }));
    });
    const request = vi.spyOn(globalThis, "fetch")
      .mockImplementationOnce((_url, init) => new Promise((_resolve, reject) => {
        init!.signal!.addEventListener("abort", () => reject(init!.signal!.reason));
      }))
      .mockReturnValueOnce(cleanup)
      .mockResolvedValueOnce(new Response(JSON.stringify(makeSettings({
        has_hoyolab_cookies: true, cookie_storage: "session",
      }))));
    renderModal();
    await click("Connect HoYoLAB");
    if (action === "button") await click("Cancel sign-in");
    if (action === "close") {
      await act(async () => root!.render(
        <WelcomeModal open={false} settings={makeSettings()} onClose={vi.fn()} />
      ));
    }
    if (action === "pagehide") {
      await act(async () => { window.dispatchEvent(new Event("pagehide")); });
    }
    const start = String(request.mock.calls[0][0]);
    expect(request.mock.calls[1]).toEqual([
      start.replace("/sign-in?", "/sign-in/cancel?"),
      expect.objectContaining({
        method: "POST", keepalive: true,
        headers: expect.objectContaining({ "X-Genshin-Companion-Action": "api" }),
      }),
    ]);
    expect(request.mock.calls[1][1]?.signal?.aborted).toBe(false);
    if (action === "button") expect(button("1-Click Import").disabled).toBe(true);
    await act(async () => finish());
    if (action === "button") {
      await click("Connect HoYoLAB");
      expect(request.mock.calls[2][0]).not.toBe(start);
      expect(container.textContent).toContain("RAM only");
    }
  });

  it("asks for native close when cancellation cannot be confirmed", async () => {
    vi.spyOn(globalThis, "fetch")
      .mockImplementationOnce((_url, init) => new Promise((_resolve, reject) => {
        init!.signal!.addEventListener("abort", () => reject(init!.signal!.reason));
      }))
      .mockRejectedValueOnce(new Error("private failure"));
    renderModal();
    await click("Connect HoYoLAB");
    await click("Cancel sign-in");
    expect(container.textContent).toContain("Close the sign-in window before retrying");
    expect(container.textContent).not.toContain("private failure");
  });

  it("posts only the storage choice and handles a timeout without advancing", async () => {
    const request = vi.spyOn(globalThis, "fetch").mockResolvedValue(new Response(
      JSON.stringify({ detail: "sensitive upstream detail" }), { status: 408 }
    ));
    renderModal();
    await click("Connect HoYoLAB");
    expect(request).toHaveBeenCalledWith(expect.stringMatching(
      /^\/api\/settings\/sign-in\?attempt_id=[a-f0-9-]{36}$/
    ), expect.objectContaining({
      method: "POST", body: JSON.stringify({persist_cookies: false}),
      headers: expect.objectContaining({"X-Genshin-Companion-Action": "api"}),
      signal: expect.any(AbortSignal),
    }));
    expect(container.textContent).toContain("timed out");
    expect(container.textContent).not.toContain("sensitive upstream detail");
    expect(button("Next").disabled).toBe(false);
  });

  it("applies UI scale immediately and restores it before Settings opens", async () => {
    const key = "genshin-companion-ui-scale";
    localStorage.setItem(key, "unknown");
    const update = vi.spyOn(api, "updateSettings");
    await renderSettings();
    const html = document.documentElement;
    expect(html.dataset.uiScale).toBe("Comfortable");
    expect(container.querySelector<HTMLInputElement>('input[name="ui-scale"]:checked')?.value)
      .toBe("Comfortable");

    for (const scale of ["Compact", "Comfortable", "Large"]) {
      const radio = container.querySelector<HTMLInputElement>(`input[value="${scale}"]`)!;
      act(() => radio.click());
      expect(html.dataset.uiScale).toBe(scale);
      expect(localStorage.getItem(key)).toBe(scale);
    }
    expect(update).not.toHaveBeenCalled();

    act(() => root?.unmount());
    delete html.dataset.uiScale;
    root = createRoot(container);
    act(() => root?.render(<SettingsModal open={false} onClose={vi.fn()} />));
    expect(html.dataset.uiScale).toBe("Large");
  });

  it("keeps UI scale usable when browser storage is blocked", async () => {
    vi.spyOn(Storage.prototype, "getItem").mockImplementation(() => {
      throw new DOMException("Blocked", "SecurityError");
    });
    vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => {
      throw new DOMException("Blocked", "SecurityError");
    });
    await renderSettings();
    expect(document.documentElement.dataset.uiScale).toBe("Comfortable");
    act(() => container.querySelector<HTMLInputElement>('input[value="Compact"]')!.click());
    expect(document.documentElement.dataset.uiScale).toBe("Compact");
  });

  it.each(["Welcome", "Settings"])("%s puts private sign-in before Firefox and manual paste", async (modal) => {
    const update = vi.spyOn(api, "updateSettings").mockResolvedValue(makeSettings());
    vi.spyOn(api, "importBrowserCookies").mockRejectedValue(new Error("internal detail"));
    if (modal === "Welcome") renderModal();
    else await renderSettings();
    const next = modal === "Welcome" ? "Next" : "Save Preferences";
    const toggle = button(manualLabel);
    expect(button("Connect HoYoLAB").compareDocumentPosition(button("Firefox 1-Click Import")) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(container.textContent).toContain("private window");
    expect(container.querySelector('[aria-label="Browser signed in to HoYoLAB"]')).toBeNull();
    expect(button("1-Click Import").compareDocumentPosition(toggle) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(toggle.getAttribute("aria-expanded")).toBe("false");
    expect(container.querySelector('input[type="password"]')).toBeNull();
    await click("1-Click Import");
    expect(api.importBrowserCookies).toHaveBeenCalledWith({browser: "firefox", persist_cookies: false});
    expect(container.querySelector('[role="alert"]')?.textContent).toContain(manualLabel);
    expect(container.textContent).not.toContain("internal detail");
    await click(manualLabel);
    expect(toggle.getAttribute("aria-expanded")).toBe("true");
    const guide = document.getElementById(toggle.getAttribute("aria-controls")!)!;
    expect(guide.querySelectorAll("ol li")).toHaveLength(5);
    const link = guide.querySelector("a")!;
    expect(link.getAttribute("href")).toBe("https://www.hoyolab.com");
    expect(link.target).toBe("_blank");
    expect(link.rel).toBe("noopener noreferrer");
    expect(guide.textContent).toMatch(/Network.*Request Headers.*Copy value.*Ctrl \+ V/);
    expect(guide.innerHTML).not.toMatch(/ltuid|ltoken|ltmid|<script/i);
    const input = guide.querySelector("input")!;
    expect(input.type).toBe("password");
    expect(input.autocomplete).toBe("off");
    expect(input.placeholder).toContain("sign-in info");
    for (const text of [
      "unrelated",
      "ltuid_v2=123456",
      "ltuid=123456; ltoken_v2=mismatched-token",
      'ltuid=123456; ltoken=""',
      "ltuid=123456; ltoken=test-only-token==\nOther: header",
    ]) {
      paste(text);
      expect(input.value).toBe("");
      expect(input.getAttribute("aria-invalid")).toBe("true");
      expect(guide.textContent).toContain("copy the whole Cookie value");
      expect(button(next).disabled).toBe(true);
      await click(next);
    }
    expect(update).not.toHaveBeenCalled();
    paste("Cookie: other=omit; ltuid=123456; ltoken=test-only-token==");
    expect(container.innerHTML).not.toContain("test-only");
    expect(guide.textContent).toContain("Sign-in info ready");
    expect(button(next).disabled).toBe(false);
    await click(next);
    if (modal === "Welcome") await click("Start Using Companion");
    expect(update).toHaveBeenCalledTimes(1);
    expect(update.mock.calls[0][0]).toMatchObject({
      cookie_header: "ltuid=123456; ltoken=test-only-token==",
      persist_cookies: false,
    });
  });

  it.each(["Welcome", "Settings"])("%s blocks a truncated replacement and offers a retry", async (modal) => {
    const saved = makeSettings({ has_hoyolab_cookies: true, cookie_storage: "env" });
    const update = vi.spyOn(api, "updateSettings").mockResolvedValue(saved);
    if (modal === "Welcome") renderModal(saved);
    else await renderSettings(saved);
    await click(manualLabel);
    const next = modal === "Welcome" ? "Next" : "Save Preferences";
    const prefix = "ltuid_v2=123456789; ltmid_v2=synthetic-middle-id; ltoken_v2=";
    for (const text of [
      prefix + "v",
      prefix + "x".repeat(15),
      "ltuid=123456; ltoken=" + "x".repeat(15),
      "ltuid=12345; ltoken=" + "x".repeat(16),
      "ltuid_v2=123a56; ltoken_v2=" + "x".repeat(16),
      prefix + "v; ltuid=123456; ltoken=" + "x".repeat(16),
    ]) {
      paste(text);
      expect(container.textContent).toContain("copy the whole Cookie value again");
      expect(container.textContent).not.toContain("Sign-in info ready");
      expect(button(next).disabled).toBe(true);
      await click(next);
      expect(container.textContent).not.toContain("Start Using Companion");
    }
    if (modal === "Settings") {
      await act(async () => { button(next).form!.requestSubmit(); });
    }
    expect(update).not.toHaveBeenCalled();
    const corrected = prefix + "x".repeat(16);
    paste(corrected);
    expect(container.textContent).toContain("Sign-in info ready");
    expect(button(next).disabled).toBe(false);
    await click(next);
    if (modal === "Welcome") await click("Start Using Companion");
    expect(update).toHaveBeenCalledTimes(1);
    expect(update.mock.calls[0][0]).toMatchObject({
      cookie_header: corrected,
      persist_cookies: modal === "Settings",
    });
  });

  it.each(["collapse", "import"])("Settings discards a manual draft on %s before saving", async (action) => {
    vi.spyOn(api, "importBrowserCookies").mockResolvedValue(
      makeSettings({ has_hoyolab_cookies: true, cookie_storage: "session" })
    );
    const update = vi.spyOn(api, "updateSettings").mockResolvedValue(makeSettings());
    await renderSettings();
    await click(manualLabel);
    paste("ltuid_v2=123456; ltoken_v2=abandoned-draft-token");
    await click(action === "collapse" ? manualLabel : "1-Click Import");
    expect(button(manualLabel).getAttribute("aria-expanded")).toBe("false");
    await click("Save Preferences");
    expect(update).toHaveBeenCalledTimes(1);
    expect(update.mock.calls[0][0]).not.toHaveProperty("cookie_header");
  });

  it("Settings keeps Remember on retry and never reflects a rejected paste", async () => {
    const update = vi.spyOn(api, "updateSettings")
      .mockRejectedValueOnce(new Error("sensitive-detail"))
      .mockResolvedValue(makeSettings({ has_hoyolab_cookies: true, cookie_storage: "env" }));
    await renderSettings();
    act(() => container.querySelector<HTMLInputElement>('input[type="checkbox"]')!.click());
    await click(manualLabel);
    paste("ltuid_v2=123456; ltoken_v2=sensitive-detail");
    await click("Save Preferences");
    expect(container.innerHTML).not.toContain("sensitive-detail");
    expect(container.querySelector('[role="alert"]')?.textContent).toContain("Try again");
    await click("Clear");
    const replacement = "ltuid_v2=234567; ltoken_v2=test-replacement; ltmid_v2=mid";
    paste(replacement);
    await click("Save Preferences");
    expect(update.mock.calls[1][0]).toMatchObject({
      cookie_header: replacement,
      persist_cookies: true,
    });
    expect(button(manualLabel).getAttribute("aria-expanded")).toBe("false");
    expect(container.textContent).toContain("Saved Locally");
  });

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
      getButtonByText(container, "Paste sign-in info manually").click();
    });
    const passwordInput = container.querySelector(
      'input[type="password"]'
    ) as HTMLInputElement;
    await act(async () => {
      setControlledInputValue(passwordInput, accountAToken);
    });
    expect(container.textContent).toContain("Sign-in info ready");
    expect(passwordInput.value).toBe("");
    expect(container.innerHTML).not.toContain("account_a_draft_secret");

    // Collapse manual paste and enable Remember before 1-Click Import of account B
    await act(async () => {
      getButtonByText(container, "Paste sign-in info manually").click();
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
      getButtonByText(container, "Paste sign-in info manually").click();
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
