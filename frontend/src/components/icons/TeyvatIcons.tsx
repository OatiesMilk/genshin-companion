import type { SVGProps } from "react";

type IconProps = SVGProps<SVGSVGElement>;

/** Original Resin — Genshin crescent moon with central star */
export function ResinIcon({ className = "w-4 h-4", ...props }: IconProps) {
  return (
    <svg
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth={1.75}
      strokeLinecap="round"
      strokeLinejoin="round"
      className={className}
      aria-hidden="true"
      {...props}
    >
      <path d="M18.5 14.5A7.5 7.5 0 0 1 9.5 5.5a7.5 7.5 0 1 0 9 9Z" />
      <path d="M15.5 5.5l.8 2.2 2.2.8-2.2.8-.8 2.2-.8-2.2-2.2-.8 2.2-.8.8-2.2Z" fill="currentColor" stroke="none" />
    </svg>
  );
}

/** Daily Commission — classic 4-point Genshin commission diamond */
export function CommissionIcon({ className = "w-4 h-4", ...props }: IconProps) {
  return (
    <svg
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth={1.75}
      strokeLinecap="round"
      strokeLinejoin="round"
      className={className}
      aria-hidden="true"
      {...props}
    >
      <path d="M12 2.5L15.2 8.8L21.5 12L15.2 15.2L12 21.5L8.8 15.2L2.5 12L8.8 8.8L12 2.5Z" />
      <circle cx="12" cy="12" r="2.2" fill="currentColor" stroke="none" />
    </svg>
  );
}

/** Serenitea Pot — teapot silhouette */
export function TeapotIcon({ className = "w-4 h-4", ...props }: IconProps) {
  return (
    <svg
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth={1.75}
      strokeLinecap="round"
      strokeLinejoin="round"
      className={className}
      aria-hidden="true"
      {...props}
    >
      <path d="M9 5h6" />
      <path d="M12 3v2" />
      <path d="M7 9.5c0-2 2.2-3.5 5-3.5s5 1.5 5 3.5v4.5a5 5 0 0 1-10 0V9.5Z" />
      <path d="M17 10h2.2a2.3 2.3 0 0 1 0 4.6H17" />
      <path d="M7 11.5L3.5 9.5" />
      <path d="M8 19.5h8" />
    </svg>
  );
}

/** Parametric Transformer — faceted crystal gadget */
export function TransformerIcon({ className = "w-4 h-4", ...props }: IconProps) {
  return (
    <svg
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth={1.75}
      strokeLinecap="round"
      strokeLinejoin="round"
      className={className}
      aria-hidden="true"
      {...props}
    >
      <polygon points="12 2.5 20 7.2 20 16.8 12 21.5 4 16.8 4 7.2 12 2.5" />
      <path d="M12 7.5l1.5 3 3 1.5-3 1.5-1.5 3-1.5-3-3-1.5 3-1.5 1.5-3Z" fill="currentColor" stroke="none" />
    </svg>
  );
}

/** 7 Teyvat Elemental Emblems */
export function ElementIcon({
  element,
  className = "w-3.5 h-3.5",
}: {
  element: string;
  className?: string;
}) {
  const key = element.trim().toLowerCase();
  const baseProps = {
    viewBox: "0 0 24 24",
    fill: "none",
    stroke: "currentColor",
    strokeWidth: 1.8,
    strokeLinecap: "round" as const,
    strokeLinejoin: "round" as const,
    className,
    "aria-hidden": true,
  };

  switch (key) {
    case "pyro":
      return (
        <svg {...baseProps}>
          <path d="M12 3c2.5 3.2 6 5.8 6 10a6 6 0 1 1-12 0c0-2.5 1.4-4.7 3-6.4.1 1.6 1 2.7 2.2 2.9-.5-2.2-.2-4.6.8-6.5Z" />
        </svg>
      );
    case "hydro":
      return (
        <svg {...baseProps}>
          <path d="M12 3.2C8.8 7.8 6 11 6 14.5a6 6 0 1 0 12 0C18 11 15.2 7.8 12 3.2Z" />
          <path d="M9.5 15a2.5 2.5 0 0 0 2.5 2.5" />
        </svg>
      );
    case "electro":
      return (
        <svg {...baseProps}>
          <path d="M13.5 2.5L6.5 13h5l-1 8.5 7-10.5h-5l1-8.5Z" />
        </svg>
      );
    case "cryo":
      return (
        <svg {...baseProps}>
          <path d="M12 3v18M4.2 7.5l15.6 9M19.8 7.5l-15.6 9" />
          <circle cx="12" cy="12" r="2.2" />
        </svg>
      );
    case "dendro":
      return (
        <svg {...baseProps}>
          <path d="M12 20c5-1.5 7.5-5.5 7.5-11.5C14 8.5 9.5 10 6.5 14c-1.5 2-2 4-2 6 2.5 0 5.2-.2 7.5 0Z" />
          <path d="M7 18.5c2-3 5-5.5 9-7.5" />
        </svg>
      );
    case "anemo":
      return (
        <svg {...baseProps}>
          <path d="M4 9h10.5a2.5 2.5 0 1 0-2.5-2.5" />
          <path d="M3 13h14a3 3 0 1 1-3 3" />
          <path d="M6 17h5.5" />
        </svg>
      );
    case "geo":
      return (
        <svg {...baseProps}>
          <polygon points="12 3 20 12 12 21 4 12 12 3" />
          <polygon points="12 8 16 12 12 16 8 12 12 8" fill="currentColor" stroke="none" />
        </svg>
      );
    default:
      return (
        <svg {...baseProps}>
          <circle cx="12" cy="12" r="6" />
        </svg>
      );
  }
}

/** 5 Genshin Weapon Type Silhouettes */
export function WeaponTypeIcon({
  type,
  className = "w-3.5 h-3.5",
}: {
  type: string;
  className?: string;
}) {
  const key = type.trim().toLowerCase();
  const baseProps = {
    viewBox: "0 0 24 24",
    fill: "none",
    stroke: "currentColor",
    strokeWidth: 1.8,
    strokeLinecap: "round" as const,
    strokeLinejoin: "round" as const,
    className,
    "aria-hidden": true,
  };

  switch (key) {
    case "sword":
      return (
        <svg {...baseProps}>
          <path d="M19 5L9.5 14.5" />
          <path d="M19 5l-3 .5-6.5 6.5" />
          <path d="M7 12l5 5" />
          <path d="M5 19l3.5-3.5" />
        </svg>
      );
    case "claymore":
      return (
        <svg {...baseProps}>
          <path d="M19.5 4.5l-4 .5L7 13.5l3.5 3.5L19 8.5l.5-4Z" />
          <path d="M6 12.5l5.5 5.5" />
          <path d="M4.5 19.5l3.5-3.5" />
        </svg>
      );
    case "polearm":
      return (
        <svg {...baseProps}>
          <path d="M4.5 19.5L16 8" />
          <path d="M14.5 5.5L20 4l-1.5 5.5-4-4Z" fill="currentColor" stroke="none" />
        </svg>
      );
    case "catalyst":
      return (
        <svg {...baseProps}>
          <path d="M4 6.5A2.5 2.5 0 0 1 6.5 4H12v16H6.5A2.5 2.5 0 0 1 4 17.5v-11Z" />
          <path d="M20 6.5A2.5 2.5 0 0 0 17.5 4H12v16h5.5a2.5 2.5 0 0 0 2.5-2.5v-11Z" />
        </svg>
      );
    case "bow":
      return (
        <svg {...baseProps}>
          <path d="M7 4c6 2.5 10 6.5 10 13" />
          <path d="M7 4l10 13" />
          <path d="M5 19L18 6" />
          <path d="M15 6h3v3" />
        </svg>
      );
    default:
      return (
        <svg {...baseProps}>
          <path d="M19 5L9.5 14.5M7 12l5 5M5 19l3.5-3.5" />
        </svg>
      );
  }
}
