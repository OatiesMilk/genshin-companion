// @vitest-environment jsdom
import { act } from "react";
import { createRoot } from "react-dom/client";
import { afterEach, expect, it, vi } from "vitest";
import { useDesktopOverlay } from "../hooks/useDesktopOverlay";
import { api } from "../lib/api";

function Dashboard() {
  return <main>{useDesktopOverlay() ? "overlay" : "normal"}</main>;
}

afterEach(() => {
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
  window.history.replaceState(null, "", "/");
  document.title = "";
});

it.each([
  ["#desktop=0123456789abcdef", true],
  ["", false],
  ["#desktop=0123456789abcdef-extra", false],
] as const)("matches the tray session title for '%s'", async (fragment, managed) => {
  vi.stubGlobal("IS_REACT_ACT_ENVIRONMENT", true);
  const status = vi.spyOn(api, "getOverlayStatus").mockResolvedValue({ active: true, error: null });
  window.history.replaceState(null, "", "/" + fragment);
  document.title = "Genshin Companion";
  const container = document.createElement("div");
  const root = createRoot(container);
  try {
    await act(async () => root.render(<Dashboard />));
    expect(document.title).toBe(
      managed ? "Genshin Companion [0123456789abcdef]" : "Genshin Companion",
    );
    expect(status).toHaveBeenCalledTimes(managed ? 1 : 0);
    expect(container.textContent).toBe(managed ? "overlay" : "normal");
  } finally {
    act(() => root.unmount());
  }
});
