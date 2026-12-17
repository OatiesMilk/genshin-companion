import { afterEach, describe, expect, it, vi } from "vitest";
import { api } from "../lib/api";

describe("api CSRF action header injection", () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("attaches X-Genshin-Companion-Action on mutations and omits it on GET", async () => {
    const fetchMock = vi.fn().mockImplementation(() =>
      Promise.resolve(
        new Response(JSON.stringify({ ok: true }), {
          status: 200,
          headers: { "Content-Type": "application/json" },
        })
      )
    );
    vi.stubGlobal("fetch", fetchMock);

    await api.getHealth();
    const getHeaders = fetchMock.mock.calls[0]?.[1]?.headers as Record<
      string,
      string
    >;
    expect(getHeaders["X-Genshin-Companion-Action"]).toBeUndefined();

    await api.createTimer({
      label: "Test",
      category: "custom",
      duration_seconds: 60,
    });
    const postHeaders = fetchMock.mock.calls[1]?.[1]?.headers as Record<
      string,
      string
    >;
    expect(postHeaders["X-Genshin-Companion-Action"]).toBe("api");

    await api.updateSettings({ monitor_index: 1 });
    const putHeaders = fetchMock.mock.calls[2]?.[1]?.headers as Record<
      string,
      string
    >;
    expect(putHeaders["X-Genshin-Companion-Action"]).toBe("api");

    await api.updateMapPin(1, { collected: true });
    const patchHeaders = fetchMock.mock.calls[3]?.[1]?.headers as Record<
      string,
      string
    >;
    expect(patchHeaders["X-Genshin-Companion-Action"]).toBe("api");

    await api.deleteTimer(1);
    const deleteHeaders = fetchMock.mock.calls[4]?.[1]?.headers as Record<
      string,
      string
    >;
    expect(deleteHeaders["X-Genshin-Companion-Action"]).toBe("api");

    await api.startAppUpdateDownload();
    const updaterDlHeaders = fetchMock.mock.calls[5]?.[1]?.headers as Record<
      string,
      string
    >;
    expect(updaterDlHeaders["X-Genshin-Companion-Action"]).toBe("updater");

    await api.applyAppUpdate();
    const updaterApplyHeaders = fetchMock.mock.calls[6]?.[1]
      ?.headers as Record<string, string>;
    expect(updaterApplyHeaders["X-Genshin-Companion-Action"]).toBe("updater");
  });
});
