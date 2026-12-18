import { useEffect, useState } from "react";

export const browserImportHelp =
  "Couldn’t import your sign-in. Check that you’re signed in to HoYoLAB in the selected browser. Try Firefox or choose “Paste sign-in info manually” below.";

// Keep the minimum lengths in sync with the settings API for manual updates.
function sessionHeader(text: string): string {
  const line = text.trim().replace(/^cookie:\s*/i, "");
  if (/[\r\n]/.test(line)) return "";
  const parts = new Map<string, string>();
  for (const part of line.split(";")) {
    const separator = part.indexOf("=");
    if (separator < 0) continue;
    const name = part.slice(0, separator).trim();
    const value = part.slice(separator + 1).trim().replace(/^["']+|["']+$/g, "").trim();
    if (name === "ltuid" || name === "ltuid_v2") {
      if (!/^[0-9]{6,}$/.test(value)) return "";
    } else if (name === "ltoken" || name === "ltoken_v2") {
      if (!/^[^\s;]{16,}$/u.test(value)) return "";
    } else if (name !== "ltmid_v2" || !value) continue;
    parts.set(name, value);
  }
  const complete =
    (parts.has("ltuid_v2") && parts.has("ltoken_v2")) ||
    (parts.has("ltuid") && parts.has("ltoken"));
  if (!complete) return "";
  return Array.from(parts, ([name, value]) => `${name}=${value}`).join("; ");
}

export function useManualSession(open: boolean) {
  const [expanded, setExpanded] = useState(false);
  const [header, setHeader] = useState("");
  const [incomplete, setIncomplete] = useState(false);

  function reset() {
    setHeader("");
    setIncomplete(false);
    setExpanded(false);
  }

  useEffect(() => {
    if (!open) reset();
  }, [open]);

  return {
    header,
    reset,
    field: {
      expanded,
      incomplete,
      ready: Boolean(header),
      onToggle: () => (expanded ? reset() : setExpanded(true)),
      onPaste: (text: string) => {
        const next = sessionHeader(text);
        setHeader(next);
        setIncomplete(Boolean(text.trim()) && !next);
      },
    },
  };
}
