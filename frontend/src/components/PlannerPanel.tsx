import { useEffect, useMemo, useRef, useState, type FormEvent } from "react";
import {
  BookOpen,
  CalendarDays,
  Check,
  ChevronDown,
  ChevronRight,
  Layers,
  MapPin,
  Minus,
  Plus,
  RefreshCw,
  Search,
  Sparkles,
  Sword,
  Target,
  Trash2,
  UserPlus,
} from "lucide-react";
import {
  buildPlannerTargetsByDomainId,
  createBuildDraftFromCharacter,
  ELEMENT_FILTERS,
  filterRosterCharacters,
  formatLevelWithAscension,
  isAscensionBoundary,
  toCalculateRequest,
  type BuildDraft,
  type ElementFilter,
  type RosterPickerMode,
} from "../lib/m4Helpers";
import {
  createWeaponBuildDraft,
  filterRosterWeapons,
  getScopedBuildKey,
  getScopedMaterialKey,
  getWeaponInstanceId,
  getWeaponMaterialStepSize,
  resolveFilterOnOpenForm,
  setWeaponDraftCurrentLevel,
  setWeaponDraftTargetLevel,
  toggleWeaponDraftCurrentAscended,
  toggleWeaponDraftTargetAscended,
  toWeaponBuildCreateRequest,
  toWeaponCalculateRequest,
  WEAPON_RARITY_FILTERS,
  WEAPON_TYPE_FILTERS,
  type BuildHubFilter,
  type BuildKind,
  type WeaponBuildDraft,
  type WeaponPickerMode,
  type WeaponRarityFilter,
  type WeaponTypeFilter,
} from "../lib/m5Helpers";
import {
  estimateCharacterBuildResin,
  estimateWeaponBuildResin,
  formatResinEta,
  type ResinEstimateBreakdown,
} from "../lib/resinPlanner";
import type {
  AscensionCalculateRequest,
  AscensionCalculateResponse,
  CharacterBuildCreate,
  CharacterBuildResponse,
  CharacterBuildUpdate,
  DayOfWeek,
  DomainCategory,
  FarmingGoalCreate,
  FarmingGoalResponse,
  FarmingGoalUpdate,
  GoalType,
  MaterialOverlayResponse,
  MaterialRequirementItem,
  PlannerCatalogResponse,
  PlannerRosterResponse,
  PlannerTodayResponse,
  RosterCharacter,
  RosterWeapon,
  WeaponBuildCreate,
  WeaponBuildResponse,
  WeaponBuildUpdate,
  WeaponCalculateRequest,
  WeaponCalculateResponse,
  WeaponRosterResponse,
} from "../types/api";

interface PlannerPanelProps {
  today: PlannerTodayResponse | null;
  catalog: PlannerCatalogResponse | null;
  goals: FarmingGoalResponse[];
  loading: boolean;
  onCreateGoal: (payload: FarmingGoalCreate) => Promise<void>;
  onUpdateGoal: (goalId: number, payload: FarmingGoalUpdate) => Promise<void>;
  onDeleteGoal: (goalId: number) => Promise<void>;
  roster?: PlannerRosterResponse | null;
  rosterLoading?: boolean;
  onRefreshRoster?: () => Promise<void>;
  builds?: CharacterBuildResponse[];
  onCalculateAscension?: (
    payload: AscensionCalculateRequest
  ) => Promise<AscensionCalculateResponse>;
  onCreateBuild?: (payload: CharacterBuildCreate) => Promise<void>;
  onUpdateBuild?: (
    buildId: number,
    payload: CharacterBuildUpdate
  ) => Promise<void>;
  onUpdateBuildMaterial?: (
    buildId: number,
    materialKey: string,
    ownedCount: number
  ) => Promise<void>;
  onDeleteBuild?: (buildId: number) => Promise<void>;
  activeMaterialOverlay?: MaterialOverlayResponse | null;
  onShowMaterialOnMap?: (materialKey: string) => Promise<unknown>;
  weaponRoster?: WeaponRosterResponse | null;
  weaponRosterLoading?: boolean;
  onRefreshWeaponRoster?: () => Promise<void>;
  weaponBuilds?: WeaponBuildResponse[];
  onCalculateWeaponAscension?: (
    payload: WeaponCalculateRequest
  ) => Promise<WeaponCalculateResponse>;
  onCreateWeaponBuild?: (payload: WeaponBuildCreate) => Promise<void>;
  onUpdateWeaponBuild?: (
    buildId: number,
    payload: WeaponBuildUpdate
  ) => Promise<void>;
  onUpdateWeaponBuildMaterial?: (
    buildId: number,
    materialKey: string,
    ownedCount: number
  ) => Promise<void>;
  onDeleteWeaponBuild?: (buildId: number) => Promise<void>;
}

type DomainFilter = "all" | DomainCategory;

const ALL_DAYS: DayOfWeek[] = [
  "Monday",
  "Tuesday",
  "Wednesday",
  "Thursday",
  "Friday",
  "Saturday",
  "Sunday",
];

const SHORT_DAY: Record<DayOfWeek, string> = {
  Monday: "Mon",
  Tuesday: "Tue",
  Wednesday: "Wed",
  Thursday: "Thu",
  Friday: "Fri",
  Saturday: "Sat",
  Sunday: "Sun",
};

const SCHEDULE_PRESETS: { label: string; days: DayOfWeek[] }[] = [
  { label: "Mon / Thu", days: ["Monday", "Thursday", "Sunday"] },
  { label: "Tue / Fri", days: ["Tuesday", "Friday", "Sunday"] },
  { label: "Wed / Sat", days: ["Wednesday", "Saturday", "Sunday"] },
];

const ELEMENT_BADGE_CLASSES: Record<string, string> = {
  Pyro: "bg-rose-500/15 border-rose-500/35 text-rose-700 dark:text-rose-300",
  Hydro: "bg-sky-500/15 border-sky-500/35 text-sky-300",
  Anemo: "bg-teal-500/15 border-teal-500/35 text-teal-300",
  Electro: "bg-violet-500/15 border-violet-500/35 text-violet-700 dark:text-violet-300",
  Dendro: "bg-lime-500/15 border-lime-500/35 text-lime-300",
  Cryo: "bg-cyan-500/15 border-cyan-500/35 text-cyan-200",
  Geo: "bg-amber-500/15 border-amber-500/35 text-amber-700 dark:text-amber-300",
};

function getElementBadgeClass(element: string): string {
  return (
    ELEMENT_BADGE_CLASSES[element] ??
    "bg-ui-card border-ui-subtle text-ui-secondary"
  );
}

function getWeaponRarityBadgeClass(rarity: 4 | 5): string {
  return rarity === 5
    ? "bg-ui-gold-soft border-ui-gold-border text-ui-gold-text"
    : "bg-violet-500/15 border-violet-500/35 text-violet-700 dark:text-violet-300";
}

function clampInt(val: number, min: number, max: number): number {
  if (!Number.isFinite(val)) return min;
  return Math.min(max, Math.max(min, Math.floor(val)));
}

function getBuildOwnedOverrides(
  kind: BuildKind,
  buildId: number,
  coreMaterials: readonly MaterialRequirementItem[],
  extraMaterials: readonly MaterialRequirementItem[],
  sliderDrafts: Readonly<Record<string, number>>
): Record<string, number> | undefined {
  let overrides: Record<string, number> | undefined;
  for (const item of coreMaterials) {
    const key = getScopedMaterialKey(kind, buildId, item.key);
    if (key in sliderDrafts) {
      overrides ??= {};
      overrides[item.key] = sliderDrafts[key];
    }
  }
  for (const item of extraMaterials) {
    const key = getScopedMaterialKey(kind, buildId, item.key);
    if (key in sliderDrafts) {
      overrides ??= {};
      overrides[item.key] = sliderDrafts[key];
    }
  }
  return overrides;
}

export function PlannerPanel({
  today,
  catalog,
  goals,
  loading,
  onCreateGoal,
  onUpdateGoal,
  onDeleteGoal,
  roster = null,
  rosterLoading = false,
  onRefreshRoster,
  builds = [],
  onCalculateAscension,
  onCreateBuild,
  onUpdateBuild,
  onUpdateBuildMaterial,
  onDeleteBuild,
  activeMaterialOverlay = null,
  onShowMaterialOnMap,
  weaponRoster = null,
  weaponRosterLoading = false,
  onRefreshWeaponRoster,
  weaponBuilds = [],
  onCalculateWeaponAscension,
  onCreateWeaponBuild,
  onUpdateWeaponBuild,
  onUpdateWeaponBuildMaterial,
  onDeleteWeaponBuild,
}: PlannerPanelProps) {
  const [domainFilter, setDomainFilter] = useState<DomainFilter>("all");
  const [domainsExpanded, setDomainsExpanded] = useState(false);
  const [addMenuOpen, setAddMenuOpen] = useState(false);
  const addMenuRef = useRef<HTMLDivElement | null>(null);
  const [buildHubFilter, setBuildHubFilter] = useState<BuildHubFilter>("all");

  // Smart Character Build Builder state
  const [showBuildBuilder, setShowBuildBuilder] = useState(false);
  const [pickerMode, setPickerMode] = useState<RosterPickerMode>("owned");
  const [rosterSearch, setRosterSearch] = useState("");
  const [elementFilter, setElementFilter] = useState<ElementFilter>("All");
  const [selectedCharacter, setSelectedCharacter] =
    useState<RosterCharacter | null>(null);
  const [buildDraft, setBuildDraft] = useState<BuildDraft | null>(null);
  const [preview, setPreview] = useState<AscensionCalculateResponse | null>(
    null
  );
  const [previewLoading, setPreviewLoading] = useState(false);
  const [previewError, setPreviewError] = useState<string | null>(null);
  const [savingBuild, setSavingBuild] = useState(false);
  const calcSeqRef = useRef(0);
  const onCalculateAscensionRef = useRef(onCalculateAscension);
  onCalculateAscensionRef.current = onCalculateAscension;

  // Smart Weapon Build Builder state (M5)
  const [showWeaponBuilder, setShowWeaponBuilder] = useState(false);
  const [weaponPickerMode, setWeaponPickerMode] =
    useState<WeaponPickerMode>("owned");
  const [weaponSearch, setWeaponSearch] = useState("");
  const [weaponTypeFilter, setWeaponTypeFilter] =
    useState<WeaponTypeFilter>("All");
  const [weaponRarityFilter, setWeaponRarityFilter] =
    useState<WeaponRarityFilter>("All");
  const [selectedWeapon, setSelectedWeapon] = useState<RosterWeapon | null>(
    null
  );
  const [selectedWeaponInstanceId, setSelectedWeaponInstanceId] = useState<
    string | null
  >(null);
  const [weaponDraft, setWeaponDraft] = useState<WeaponBuildDraft | null>(null);
  const [weaponPreview, setWeaponPreview] =
    useState<WeaponCalculateResponse | null>(null);
  const [weaponPreviewLoading, setWeaponPreviewLoading] = useState(false);
  const [weaponPreviewError, setWeaponPreviewError] = useState<string | null>(
    null
  );
  const [savingWeaponBuild, setSavingWeaponBuild] = useState(false);
  const weaponCalcSeqRef = useRef(0);
  const onCalculateWeaponAscensionRef = useRef(onCalculateWeaponAscension);
  onCalculateWeaponAscensionRef.current = onCalculateWeaponAscension;

  // Namespaced per-build UI state maps (char:<id> vs weapon:<id>) so IDs never collide
  const [busyBuildIds, setBusyBuildIds] = useState<Record<string, boolean>>({});
  const [busyMaterialKeys, setBusyMaterialKeys] = useState<
    Record<string, boolean>
  >({});
  const [expandedExtraDrawers, setExpandedExtraDrawers] = useState<
    Record<string, boolean>
  >({});
  const [sliderDrafts, setSliderDrafts] = useState<Record<string, number>>({});
  const sliderDraftsRef = useRef<Record<string, number>>({});
  sliderDraftsRef.current = sliderDrafts;
  const sliderCommitSeqRef = useRef<Record<string, number>>({});
  const activeDragKeysRef = useRef<Set<string>>(new Set());
  const [editingMaterialKey, setEditingMaterialKey] = useState<string | null>(
    null
  );
  const [editingMaterialText, setEditingMaterialText] = useState<string>("");

  // Custom Goals (/api/planner/goals) form state
  const [showForm, setShowForm] = useState(false);
  const [goalType, setGoalType] = useState<GoalType>("character");
  const [selectedCatalogKey, setSelectedCatalogKey] = useState<string>("custom");
  const [targetName, setTargetName] = useState("");
  const [materialName, setMaterialName] = useState("");
  const [domainName, setDomainName] = useState("");
  const [openDays, setOpenDays] = useState<DayOfWeek[]>([
    "Monday",
    "Thursday",
    "Sunday",
  ]);
  const [targetCount, setTargetCount] = useState<number>(18);
  const [priority, setPriority] = useState<number>(3);
  const [notes, setNotes] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [formError, setFormError] = useState<string | null>(null);
  const [busyGoalIds, setBusyGoalIds] = useState<Record<number, boolean>>({});

  // Default to Pre-Farm mode automatically if roster has 0 owned characters
  useEffect(() => {
    if (roster && roster.owned_count === 0 && pickerMode === "owned") {
      setPickerMode("prefarm");
    }
  }, [roster, pickerMode]);

  // Default to Pre-Farm mode automatically if weapon roster has 0 equipped weapons
  useEffect(() => {
    if (
      weaponRoster &&
      weaponRoster.equipped_count === 0 &&
      weaponPickerMode === "owned"
    ) {
      setWeaponPickerMode("prefarm");
    }
  }, [weaponRoster, weaponPickerMode]);

  const filteredRoster = useMemo(() => {
    if (!roster) return [];
    return filterRosterCharacters(roster.characters, {
      mode: pickerMode,
      search: rosterSearch,
      element: elementFilter,
    });
  }, [roster, pickerMode, rosterSearch, elementFilter]);

  const filteredWeaponRoster = useMemo(() => {
    if (!weaponRoster) return [];
    return filterRosterWeapons(weaponRoster.weapons, {
      mode: weaponPickerMode,
      search: weaponSearch,
      weaponType: weaponTypeFilter,
      rarity: weaponRarityFilter,
    });
  }, [
    weaponRoster,
    weaponPickerMode,
    weaponSearch,
    weaponTypeFilter,
    weaponRarityFilter,
  ]);

  // Live character ascension/talent calculation preview
  useEffect(() => {
    const calculateAscension = onCalculateAscensionRef.current;
    if (!showBuildBuilder || !buildDraft || !calculateAscension) {
      return;
    }

    const seq = ++calcSeqRef.current;
    setPreviewLoading(true);
    setPreviewError(null);

    const timer = window.setTimeout(() => {
      void calculateAscension(toCalculateRequest(buildDraft))
        .then((res) => {
          if (calcSeqRef.current === seq) {
            setPreview(res);
            setPreviewError(null);
          }
        })
        .catch((err) => {
          if (calcSeqRef.current === seq) {
            setPreviewError(
              err instanceof Error
                ? err.message
                : "Failed to calculate ascension materials."
            );
          }
        })
        .finally(() => {
          if (calcSeqRef.current === seq) {
            setPreviewLoading(false);
          }
        });
    }, 80);

    return () => {
      window.clearTimeout(timer);
    };
  }, [showBuildBuilder, buildDraft]);

  // Live weapon ascension calculation preview
  useEffect(() => {
    const calculateWeapon = onCalculateWeaponAscensionRef.current;
    if (!showWeaponBuilder || !weaponDraft || !calculateWeapon) {
      return;
    }

    const seq = ++weaponCalcSeqRef.current;
    setWeaponPreviewLoading(true);
    setWeaponPreviewError(null);

    const timer = window.setTimeout(() => {
      void calculateWeapon(toWeaponCalculateRequest(weaponDraft))
        .then((res) => {
          if (weaponCalcSeqRef.current === seq) {
            setWeaponPreview(res);
            setWeaponPreviewError(null);
          }
        })
        .catch((err) => {
          if (weaponCalcSeqRef.current === seq) {
            setWeaponPreviewError(
              err instanceof Error
                ? err.message
                : "Failed to calculate weapon ascension materials."
            );
          }
        })
        .finally(() => {
          if (weaponCalcSeqRef.current === seq) {
            setWeaponPreviewLoading(false);
          }
        });
    }, 80);

    return () => {
      window.clearTimeout(timer);
    };
  }, [showWeaponBuilder, weaponDraft]);

  const activeTargetsByDomainId = useMemo(() => {
    return buildPlannerTargetsByDomainId(
      goals,
      builds,
      today?.open_domains ?? [],
      weaponBuilds
    );
  }, [goals, builds, weaponBuilds, today]);

  const filteredDomains = useMemo(() => {
    if (!today) return [];
    const items =
      domainFilter === "all"
        ? today.open_domains
        : today.open_domains.filter((d) => d.category === domainFilter);

    return [...items].sort((a, b) => {
      const aNeeded = activeTargetsByDomainId.has(a.id) ? 0 : 1;
      const bNeeded = activeTargetsByDomainId.has(b.id) ? 0 : 1;
      if (aNeeded !== bNeeded) return aNeeded - bNeeded;
      return a.domain_name.localeCompare(b.domain_name);
    });
  }, [today, domainFilter, activeTargetsByDomainId]);

  const totalActiveCount =
    builds.filter((b) => !b.completed).length +
    weaponBuilds.filter((b) => !b.completed).length +
    goals.filter((g) => !g.completed).length;

  const activeBuildCount =
    builds.filter((b) => !b.completed).length +
    weaponBuilds.filter((b) => !b.completed).length;

  const characterEstimatesById = useMemo(() => {
    const map = new Map<number, ResinEstimateBreakdown>();
    for (const build of builds) {
      const overrides = getBuildOwnedOverrides(
        "char",
        build.id,
        build.core_materials,
        build.extra_materials,
        sliderDrafts
      );
      map.set(build.id, estimateCharacterBuildResin(build, overrides));
    }
    return map;
  }, [builds, sliderDrafts]);

  const weaponEstimatesById = useMemo(() => {
    const map = new Map<number, ResinEstimateBreakdown>();
    for (const build of weaponBuilds) {
      const overrides = getBuildOwnedOverrides(
        "weapon",
        build.id,
        build.core_materials,
        build.extra_materials,
        sliderDrafts
      );
      map.set(build.id, estimateWeaponBuildResin(build, overrides));
    }
    return map;
  }, [weaponBuilds, sliderDrafts]);

  const totalActiveBuildResin = useMemo(() => {
    let total = 0;
    for (const build of builds) {
      if (!build.completed) {
        total += characterEstimatesById.get(build.id)?.totalResin ?? 0;
      }
    }
    for (const build of weaponBuilds) {
      if (!build.completed) {
        total += weaponEstimatesById.get(build.id)?.totalResin ?? 0;
      }
    }
    return total;
  }, [builds, weaponBuilds, characterEstimatesById, weaponEstimatesById]);

  const showCharactersSection =
    buildHubFilter === "all" || buildHubFilter === "characters";
  const showWeaponsSection =
    buildHubFilter === "all" || buildHubFilter === "weapons";
  const showCustomSection =
    buildHubFilter === "all" || buildHubFilter === "custom";

  const handleToggleCharacterBuilder = () => {
    setShowBuildBuilder((prev) => {
      const next = !prev;
      if (next) {
        setBuildHubFilter((f) => resolveFilterOnOpenForm(f, "characters"));
        setPreviewError(null);
      }
      return next;
    });
  };

  const handleToggleWeaponBuilder = () => {
    setShowWeaponBuilder((prev) => {
      const next = !prev;
      if (next) {
        setBuildHubFilter((f) => resolveFilterOnOpenForm(f, "weapons"));
        setWeaponPreviewError(null);
      }
      return next;
    });
  };

  const handleToggleCustomForm = () => {
    setShowForm((prev) => {
      const next = !prev;
      if (next) {
        setBuildHubFilter((f) => resolveFilterOnOpenForm(f, "custom"));
        setFormError(null);
      }
      return next;
    });
  };

  const handleSelectRosterCharacter = (
    char: RosterCharacter,
    mode: RosterPickerMode = pickerMode
  ) => {
    setSelectedCharacter(char);
    setBuildDraft(createBuildDraftFromCharacter(char, mode));
    setPreviewError(null);
  };

  const handlePickerModeChange = (nextMode: RosterPickerMode) => {
    setPickerMode(nextMode);
    if (selectedCharacter) {
      if (nextMode === "owned" && !selectedCharacter.owned) {
        setSelectedCharacter(null);
        setBuildDraft(null);
        setPreview(null);
      } else {
        setBuildDraft(createBuildDraftFromCharacter(selectedCharacter, nextMode));
      }
    }
  };

  const updateDraft = (updater: (prev: BuildDraft) => BuildDraft) => {
    setBuildDraft((prev) => (prev ? updater(prev) : null));
  };

  const handleSaveBuild = async (e: FormEvent) => {
    e.preventDefault();
    if (!buildDraft || !onCreateBuild) return;
    setSavingBuild(true);
    setPreviewError(null);
    try {
      await onCreateBuild({
        ...toCalculateRequest(buildDraft),
        is_prefarm: buildDraft.is_prefarm,
      });
      setShowBuildBuilder(false);
      setSelectedCharacter(null);
      setBuildDraft(null);
      setPreview(null);
    } catch (err) {
      setPreviewError(
        err instanceof Error ? err.message : "Failed to save character build."
      );
    } finally {
      setSavingBuild(false);
    }
  };

  const handleSelectRosterWeapon = (
    weapon: RosterWeapon,
    mode: WeaponPickerMode = weaponPickerMode
  ) => {
    setSelectedWeapon(weapon);
    setSelectedWeaponInstanceId(getWeaponInstanceId(weapon));
    setWeaponDraft(createWeaponBuildDraft(weapon, mode));
    setWeaponPreviewError(null);
  };

  const handleWeaponPickerModeChange = (nextMode: WeaponPickerMode) => {
    setWeaponPickerMode(nextMode);
    if (selectedWeapon) {
      if (nextMode === "owned" && !selectedWeapon.owned) {
        setSelectedWeapon(null);
        setSelectedWeaponInstanceId(null);
        setWeaponDraft(null);
        setWeaponPreview(null);
      } else {
        setWeaponDraft(createWeaponBuildDraft(selectedWeapon, nextMode));
      }
    }
  };

  const updateWeaponDraft = (
    updater: (prev: WeaponBuildDraft) => WeaponBuildDraft
  ) => {
    setWeaponDraft((prev) => (prev ? updater(prev) : null));
  };

  const handleSaveWeaponBuild = async (e: FormEvent) => {
    e.preventDefault();
    if (!weaponDraft || !onCreateWeaponBuild) return;
    setSavingWeaponBuild(true);
    setWeaponPreviewError(null);
    try {
      await onCreateWeaponBuild(toWeaponBuildCreateRequest(weaponDraft));
      setShowWeaponBuilder(false);
      setSelectedWeapon(null);
      setSelectedWeaponInstanceId(null);
      setWeaponDraft(null);
      setWeaponPreview(null);
    } catch (err) {
      setWeaponPreviewError(
        err instanceof Error ? err.message : "Failed to save weapon build."
      );
    } finally {
      setSavingWeaponBuild(false);
    }
  };

  const runBuildAction = async (
    kind: BuildKind,
    buildId: number,
    action: () => Promise<void>
  ) => {
    const scopedKey = getScopedBuildKey(kind, buildId);
    setBusyBuildIds((prev) => ({ ...prev, [scopedKey]: true }));
    try {
      await action();
    } finally {
      setBusyBuildIds((prev) => ({ ...prev, [scopedKey]: false }));
    }
  };

  const handleUpdateMaterial = async (
    kind: BuildKind,
    buildId: number,
    materialKey: string,
    nextOwned: number,
    updater?: (
      buildId: number,
      materialKey: string,
      ownedCount: number
    ) => Promise<void>
  ) => {
    if (!updater) return;
    const busyKey = getScopedMaterialKey(kind, buildId, materialKey);
    setBusyMaterialKeys((prev) => ({ ...prev, [busyKey]: true }));
    try {
      await updater(buildId, materialKey, Math.max(0, nextOwned));
    } finally {
      setBusyMaterialKeys((prev) => ({ ...prev, [busyKey]: false }));
    }
  };

  // Custom Goal handlers (/api/planner/goals)
  const handleGoalTypeChange = (nextType: GoalType) => {
    setGoalType(nextType);
    setSelectedCatalogKey("custom");
    setTargetName("");
    setMaterialName("");
    setDomainName("");
    setFormError(null);
  };

  const handleCatalogSelect = (key: string) => {
    setSelectedCatalogKey(key);
    setFormError(null);

    if (key === "custom") {
      setTargetName("");
      setMaterialName("");
      setDomainName("");
      return;
    }

    if (goalType === "character" && catalog) {
      const found = catalog.characters.find((c) => c.name === key);
      if (found) {
        setTargetName(found.name);
        setMaterialName(found.material_name);
        setDomainName(found.domain_name);
        setOpenDays(found.open_days);
      }
    } else if (goalType === "weapon" && catalog) {
      const found = catalog.weapons.find((w) => w.name === key);
      if (found) {
        setTargetName(found.name);
        setMaterialName(found.material_name);
        setDomainName(found.domain_name);
        setOpenDays(found.open_days);
      }
    }
  };

  const toggleDay = (day: DayOfWeek) => {
    setOpenDays((prev) =>
      prev.includes(day) ? prev.filter((d) => d !== day) : [...prev, day]
    );
  };

  const handleSubmitCustomGoal = async (e: FormEvent) => {
    e.preventDefault();
    setFormError(null);

    const trimmedTarget = targetName.trim();
    const trimmedMaterial = materialName.trim();
    const trimmedDomain = domainName.trim();

    if (!trimmedTarget || !trimmedMaterial || !trimmedDomain) {
      setFormError("Target, material, and domain names are required.");
      return;
    }
    if (openDays.length === 0) {
      setFormError("Select at least one open day.");
      return;
    }

    setSubmitting(true);
    try {
      await onCreateGoal({
        goal_type: goalType,
        target_name: trimmedTarget,
        material_name: trimmedMaterial,
        domain_name: trimmedDomain,
        open_days: openDays,
        current_count: 0,
        target_count: Math.max(1, targetCount),
        priority,
        notes: notes.trim(),
      });
      setSelectedCatalogKey("custom");
      setTargetName("");
      setMaterialName("");
      setDomainName("");
      setNotes("");
      setShowForm(false);
    } catch (err) {
      setFormError(
        err instanceof Error ? err.message : "Failed to create farming goal."
      );
    } finally {
      setSubmitting(false);
    }
  };

  const runGoalAction = async (goalId: number, action: () => Promise<void>) => {
    setBusyGoalIds((prev) => ({ ...prev, [goalId]: true }));
    try {
      await action();
    } finally {
      setBusyGoalIds((prev) => ({ ...prev, [goalId]: false }));
    }
  };

  useEffect(() => {
    if (!addMenuOpen) return;
    const onPointerDown = (ev: MouseEvent) => {
      if (addMenuRef.current && !addMenuRef.current.contains(ev.target as Node)) {
        setAddMenuOpen(false);
      }
    };
    const onKeyDown = (ev: KeyboardEvent) => {
      if (ev.key === "Escape") setAddMenuOpen(false);
    };
    document.addEventListener("mousedown", onPointerDown);
    window.addEventListener("keydown", onKeyDown);
    return () => {
      document.removeEventListener("mousedown", onPointerDown);
      window.removeEventListener("keydown", onKeyDown);
    };
  }, [addMenuOpen]);

  const isGoalOpenToday = (goal: FarmingGoalResponse): boolean => {
    if (!today) return false;
    if (today.is_sunday_all_open) return true;
    return goal.open_days.includes(today.server_day);
  };

  const renderMaterialRow = (
    kind: BuildKind,
    buildId: number,
    item: MaterialRequirementItem,
    updater?: (
      buildId: number,
      materialKey: string,
      ownedCount: number
    ) => Promise<void>,
    options: { alwaysShowSlider?: boolean; stepSize?: number } = {}
  ) => {
    const busyKey = getScopedMaterialKey(kind, buildId, item.key);
    const itemBusy = Boolean(busyMaterialKeys[busyKey]);
    const displayOwned =
      sliderDrafts[busyKey] !== undefined ? sliderDrafts[busyKey] : item.owned;
    const done = displayOwned >= item.required;
    const isActiveOverlay =
      item.map_material_key !== null &&
      activeMaterialOverlay?.material_key === item.map_material_key;
    const showSlider = options.alwaysShowSlider
      ? item.required > 0
      : item.required >= 15;
    const stepSize =
      options.stepSize ??
      (item.required >= 100_000 ? 10_000 : item.required >= 500 ? 10 : 1);
    const sliderMax =
      stepSize > 1
        ? Math.ceil(item.required / stepSize) * stepSize
        : item.required;
    const isEditing = editingMaterialKey === busyKey;

    const commitSliderValue = (nextVal: number) => {
      if (!activeDragKeysRef.current.has(busyKey)) {
        return;
      }
      activeDragKeysRef.current.delete(busyKey);

      const clamped = Math.min(item.required, Math.max(0, Math.round(nextVal)));
      const seq = (sliderCommitSeqRef.current[busyKey] ?? 0) + 1;
      sliderCommitSeqRef.current[busyKey] = seq;

      const clearDraftIfCurrent = () => {
        if (sliderCommitSeqRef.current[busyKey] !== seq) return;
        setSliderDrafts((prev) => {
          if (!(busyKey in prev)) return prev;
          const copy = { ...prev };
          delete copy[busyKey];
          return copy;
        });
      };

      if (clamped === item.owned) {
        clearDraftIfCurrent();
        return;
      }

      // Keep draft visible until the async update resolves to prevent thumb snap-back flicker
      setSliderDrafts((prev) => ({ ...prev, [busyKey]: clamped }));
      void handleUpdateMaterial(
        kind,
        buildId,
        item.key,
        clamped,
        updater
      ).finally(clearDraftIfCurrent);
    };

    const commitInlineEdit = () => {
      const parsed = Number.parseInt(
        editingMaterialText.replace(/,/g, "").trim(),
        10
      );
      setEditingMaterialKey(null);
      if (!Number.isNaN(parsed) && parsed >= 0 && parsed !== item.owned) {
        void handleUpdateMaterial(kind, buildId, item.key, parsed, updater);
      }
    };

    return (
      <div
        key={item.key}
        className="py-2 first:pt-1 last:pb-1 text-[11px] space-y-1.5 border-b border-ui-subtle last:border-b-0"
      >
        <div className="flex items-center justify-between gap-2">
          <div className="min-w-0 flex-1">
            <div className="flex items-center gap-1.5">
              {done && (
                <span className="h-1.5 w-1.5 rounded-full bg-emerald-500 shrink-0" />
              )}
              <span
                className={`truncate font-medium ${
                  done ? "text-ui-secondary line-through" : "text-ui-primary"
                }`}
              >
                {item.name}
              </span>
            </div>
          </div>

          <div className="flex items-center gap-1.5 shrink-0 tabular-nums">
            {item.map_material_key !== null && onShowMaterialOnMap && (
              <button
                type="button"
                onClick={() => void onShowMaterialOnMap(item.map_material_key!)}
                title={`Show ${item.name} spawn nodes on map`}
                className={`inline-flex items-center gap-1 rounded-md border px-1.5 py-0.5 text-[10px] font-semibold transition-colors duration-150 ${
                  isActiveOverlay
                    ? "bg-ui-gold text-ui-gold-ink border-transparent"
                    : "bg-ui-inset hover:bg-ui-hover border-ui-subtle text-ui-secondary hover:text-ui-primary"
                }`}
              >
                <MapPin className="w-2.5 h-2.5" />
                <span>Map</span>
              </button>
            )}

            <button
              type="button"
              disabled={itemBusy || displayOwned <= 0}
              onClick={() =>
                void handleUpdateMaterial(
                  kind,
                  buildId,
                  item.key,
                  Math.max(0, item.owned - stepSize),
                  updater
                )
              }
              aria-label={`Decrement ${item.name}`}
              title={stepSize > 1 ? `-${stepSize.toLocaleString()}` : "-1"}
              className="flex h-5 w-5 items-center justify-center rounded bg-ui-card border border-ui-subtle text-ui-secondary hover:border-[#D4AF37] disabled:opacity-40"
            >
              <Minus className="w-2.5 h-2.5" />
            </button>

            {isEditing ? (
              <input
                type="number"
                min={0}
                max={99_999_999}
                autoFocus
                value={editingMaterialText}
                onChange={(e) => setEditingMaterialText(e.target.value)}
                onBlur={commitInlineEdit}
                onKeyDown={(e) => {
                  if (e.key === "Enter") {
                    e.preventDefault();
                    commitInlineEdit();
                  } else if (e.key === "Escape") {
                    setEditingMaterialKey(null);
                  }
                }}
                aria-label={`Set owned ${item.name}`}
                className="w-20 rounded bg-ui-card border border-ui-gold-border px-1.5 py-0.5 text-center text-[11px] font-semibold text-ui-primary outline-none tabular-nums"
              />
            ) : (
              <button
                type="button"
                disabled={itemBusy}
                onClick={() => {
                  setEditingMaterialKey(busyKey);
                  setEditingMaterialText(String(item.owned));
                }}
                title="Click to type exact amount"
                className={`min-w-[56px] rounded px-1 py-0.5 text-center font-semibold hover:bg-ui-card transition-colors ${
                  done ? "text-emerald-700 dark:text-emerald-300" : "text-ui-primary"
                }`}
              >
                {displayOwned.toLocaleString()}/{item.required.toLocaleString()}
              </button>
            )}

            <button
              type="button"
              disabled={itemBusy}
              onClick={() =>
                void handleUpdateMaterial(
                  kind,
                  buildId,
                  item.key,
                  item.owned + stepSize,
                  updater
                )
              }
              aria-label={`Increment ${item.name}`}
              title={stepSize > 1 ? `+${stepSize.toLocaleString()}` : "+1"}
              className="flex h-5 w-5 items-center justify-center rounded bg-ui-card border border-ui-subtle text-ui-secondary hover:border-[#D4AF37] disabled:opacity-40"
            >
              <Plus className="w-2.5 h-2.5" />
            </button>
          </div>
        </div>

        {showSlider && (
          <div className="flex items-center gap-2">
            <input
              type="range"
              min={0}
              max={sliderMax}
              step={stepSize}
              disabled={itemBusy}
              value={displayOwned >= item.required ? sliderMax : displayOwned}
              aria-label={`${item.name} progress slider`}
              onChange={(e) => {
                const raw = Number(e.target.value);
                const val = Math.min(item.required, Math.max(0, raw));
                activeDragKeysRef.current.add(busyKey);
                sliderCommitSeqRef.current[busyKey] =
                  (sliderCommitSeqRef.current[busyKey] ?? 0) + 1;
                setSliderDrafts((prev) => ({ ...prev, [busyKey]: val }));
              }}
              onPointerUp={(e) =>
                commitSliderValue(Number((e.target as HTMLInputElement).value))
              }
              onMouseUp={(e) =>
                commitSliderValue(Number((e.target as HTMLInputElement).value))
              }
              onTouchEnd={(e) =>
                commitSliderValue(Number((e.target as HTMLInputElement).value))
              }
              onKeyUp={(e) =>
                commitSliderValue(Number((e.target as HTMLInputElement).value))
              }
              onBlur={() => {
                const draft = sliderDraftsRef.current[busyKey];
                if (draft !== undefined) {
                  commitSliderValue(draft);
                }
              }}
              className={`h-1.5 flex-1 cursor-pointer appearance-none rounded-full bg-ui-card ${
                done ? "accent-emerald-500" : "ui-slider"
              }`}
            />
            <button
              type="button"
              disabled={itemBusy || done}
              tabIndex={done ? -1 : 0}
              aria-hidden={done}
              onClick={() =>
                void handleUpdateMaterial(
                  kind,
                  buildId,
                  item.key,
                  item.required,
                  updater
                )
              }
              title={`Set ${item.name} to ${item.required.toLocaleString()}`}
              className={`shrink-0 min-w-[34px] rounded border border-ui-strong bg-ui-card hover:border-ui-gold-border px-1.5 py-0.5 text-[9px] font-semibold uppercase tracking-wider text-ui-secondary hover:text-ui-gold-text transition-colors disabled:opacity-40 ${
                done ? "invisible pointer-events-none" : ""
              }`}
            >
              Max
            </button>
          </div>
        )}
      </div>
    );
  };

  return (
    <div className="space-y-3">
      {/* Today's Open Domains (Collapsible) */}
      <section className="rounded-xl bg-ui-card border border-ui-subtle shadow-card overflow-hidden">
        <button
          type="button"
          onClick={() => setDomainsExpanded((prev) => !prev)}
          aria-expanded={domainsExpanded}
          className="flex w-full items-center justify-between gap-2 px-3.5 py-2.5 text-left hover:bg-ui-hover/50 transition-colors duration-150"
        >
          <div className="flex items-center gap-2 min-w-0">
            <CalendarDays className="w-4 h-4 shrink-0 text-ui-gold-text" />
            <div className="min-w-0">
              <h3 className="text-xs font-semibold uppercase tracking-wider text-ui-primary">
                Today&apos;s Open Domains
              </h3>
              <p className="text-[11px] text-ui-secondary truncate">
                {today?.server_timezone ?? "UTC+8"} ·{" "}
                <span className="text-ui-gold-text font-medium">
                  {today?.server_day ?? "Loading..."}
                </span>
                {today && (
                  <span className="text-ui-muted">
                    {" "}
                    · {filteredDomains.length} open
                  </span>
                )}
              </p>
            </div>
          </div>

          <div className="flex items-center gap-2 shrink-0">
            {today?.is_sunday_all_open && (
              <span className="inline-flex items-center gap-1 rounded-full bg-ui-gold-soft border border-ui-gold-border px-2 py-0.5 text-[10px] font-semibold text-ui-gold-text">
                <Sparkles className="w-3 h-3" />
                All Open
              </span>
            )}
            <ChevronDown
              className={`w-4 h-4 text-ui-muted transition-transform duration-150 ${
                domainsExpanded ? "rotate-180" : ""
              }`}
            />
          </div>
        </button>

        {domainsExpanded && (
          <div className="border-t border-ui-subtle">
            {/* Category filter */}
            <div className="flex items-center gap-1.5 px-3.5 py-2 border-b border-ui-subtle bg-ui-inset/40">
              {(["all", "talent", "weapon"] as const).map((cat) => (
                <button
                  key={cat}
                  type="button"
                  onClick={() => setDomainFilter(cat)}
                  className={`px-2.5 py-1 rounded-md text-[11px] font-medium capitalize transition-colors duration-150 ${
                    domainFilter === cat
                      ? "bg-ui-gold-soft text-ui-gold-text border border-ui-gold-border"
                      : "bg-ui-card text-ui-secondary border border-ui-subtle hover:text-ui-primary"
                  }`}
                >
                  {cat === "all" ? "All" : cat}
                </button>
              ))}
            </div>

            {loading && !today ? (
              <div className="p-3.5">
                <div className="h-20 rounded-lg bg-ui-inset animate-pulse" />
              </div>
            ) : filteredDomains.length === 0 ? (
              <p className="px-3.5 py-4 text-xs text-ui-muted">
                No matching domains available.
              </p>
            ) : (
              <div className="max-h-48 overflow-y-auto teyvat-scroll divide-y divide-ui-subtle">
                {filteredDomains.map((dom) => {
                  const neededFor = activeTargetsByDomainId.get(dom.id);
                  const isHighlighted = Boolean(neededFor && neededFor.length > 0);
                  return (
                    <div
                      key={dom.id}
                      className={`px-3.5 py-2 transition-colors duration-150 ${
                        isHighlighted
                          ? "bg-ui-gold-soft"
                          : "hover:bg-ui-hover/50"
                      }`}
                    >
                      <div className="flex items-center justify-between gap-2">
                        <div className="flex items-center gap-1.5 min-w-0">
                          {dom.category === "talent" ? (
                            <BookOpen className="w-3.5 h-3.5 shrink-0 text-ui-secondary" />
                          ) : (
                            <Sword className="w-3.5 h-3.5 shrink-0 text-ui-secondary" />
                          )}
                          <span className="truncate text-xs font-semibold text-ui-primary">
                            {dom.series_name}
                          </span>
                        </div>
                        <span className="shrink-0 text-[10px] text-ui-muted">
                          {dom.region}
                        </span>
                      </div>

                      <div className="mt-0.5 flex flex-wrap items-center justify-between gap-1 text-[11px]">
                        <span className="text-ui-secondary truncate">
                          {dom.domain_name}
                        </span>
                        {isHighlighted && neededFor && (
                          <span className="rounded bg-ui-gold-soft border border-ui-gold-border px-1.5 py-0.5 text-[10px] font-medium text-ui-gold-text">
                            Goal: {neededFor.join(", ")}
                          </span>
                        )}
                      </div>
                    </div>
                  );
                })}
              </div>
            )}
          </div>
        )}
      </section>

      {/* Unified Build Planner Hub (M4 Characters + M5 Weapons + M1 Custom Goals) */}
      <div className="rounded-xl bg-ui-card border border-ui-subtle p-3.5 shadow-card">
        <div className="flex items-center justify-between gap-2 mb-2.5">
          <div className="flex items-center gap-2 min-w-0">
            <Layers className="w-4 h-4 text-ui-muted shrink-0" />
            <h3 className="text-xs font-semibold uppercase tracking-wider text-ui-primary truncate">
              Build Planner
            </h3>
            <span className="rounded-full bg-ui-inset border border-ui-subtle px-2 py-0.5 text-[10px] text-ui-secondary tabular-nums shrink-0">
              {totalActiveCount}
            </span>
            {activeBuildCount >= 2 && (
              <span
                className="rounded-full bg-ui-gold-soft border border-ui-gold-border px-2 py-0.5 text-[10px] font-semibold text-ui-gold-text tabular-nums shrink-0"
                title="Estimated remaining Resin across all active character & weapon builds"
              >
                {formatResinEta(totalActiveBuildResin)}
              </span>
            )}
          </div>

          {/* Unified + Add Menu (replaces 3 separate buttons) */}
          <div ref={addMenuRef} className="relative shrink-0">
            {showBuildBuilder || showWeaponBuilder || showForm ? (
              <button
                type="button"
                onClick={() => {
                  setShowBuildBuilder(false);
                  setShowWeaponBuilder(false);
                  setShowForm(false);
                  setAddMenuOpen(false);
                }}
                className="inline-flex items-center gap-1 rounded-lg bg-ui-inset hover:bg-ui-hover border border-ui-subtle px-2.5 py-1 text-[11px] font-semibold text-ui-secondary hover:text-ui-primary transition-colors duration-150"
              >
                <span>Close Form</span>
              </button>
            ) : (
              <button
                type="button"
                aria-expanded={addMenuOpen}
                onClick={() => setAddMenuOpen((prev) => !prev)}
                className="inline-flex items-center gap-1 rounded-lg bg-ui-gold hover:bg-ui-gold-hover px-2.5 py-1 text-[11px] font-semibold text-ui-gold-ink transition-colors duration-150"
              >
                <Plus className="w-3.5 h-3.5" />
                <span>Add</span>
                <ChevronDown
                  className={`w-3 h-3 transition-transform duration-150 ${
                    addMenuOpen ? "rotate-180" : ""
                  }`}
                />
              </button>
            )}

            {addMenuOpen && (
              <div
                role="menu"
                aria-label="Add to Build Planner"
                className="ui-glass-panel absolute right-0 top-full mt-1.5 z-30 w-44 rounded-xl p-1 space-y-0.5"
              >
                <button
                  type="button"
                  role="menuitem"
                  onClick={() => {
                    setAddMenuOpen(false);
                    handleToggleCharacterBuilder();
                  }}
                  className="flex w-full items-center gap-2 rounded-lg px-2.5 py-1.5 text-xs font-medium text-ui-primary hover:bg-ui-hover transition-colors"
                >
                  <UserPlus className="w-3.5 h-3.5 text-ui-secondary" />
                  <span>Character Build</span>
                </button>
                <button
                  type="button"
                  role="menuitem"
                  onClick={() => {
                    setAddMenuOpen(false);
                    handleToggleWeaponBuilder();
                  }}
                  className="flex w-full items-center gap-2 rounded-lg px-2.5 py-1.5 text-xs font-medium text-ui-primary hover:bg-ui-hover transition-colors"
                >
                  <Sword className="w-3.5 h-3.5 text-ui-secondary" />
                  <span>Weapon Build</span>
                </button>
                <button
                  type="button"
                  role="menuitem"
                  onClick={() => {
                    setAddMenuOpen(false);
                    handleToggleCustomForm();
                  }}
                  className="flex w-full items-center gap-2 rounded-lg px-2.5 py-1.5 text-xs font-medium text-ui-primary hover:bg-ui-hover transition-colors"
                >
                  <Target className="w-3.5 h-3.5 text-ui-secondary" />
                  <span>Custom Goal</span>
                </button>
              </div>
            )}
          </div>
        </div>

        {/* Unified Hub Segmented Filter Bar */}
        <div
          role="tablist"
          aria-label="Build Planner Filter"
          className="grid grid-cols-4 gap-1 rounded-lg bg-ui-inset border border-ui-subtle p-1 mb-3"
        >
          {(
            [
              { id: "all", label: "All", count: totalActiveCount },
              {
                id: "characters",
                label: "Chars",
                count: builds.filter((b) => !b.completed).length,
              },
              {
                id: "weapons",
                label: "Weapons",
                count: weaponBuilds.filter((b) => !b.completed).length,
              },
              {
                id: "custom",
                label: "Custom",
                count: goals.filter((g) => !g.completed).length,
              },
            ] as const
          ).map((pill) => {
            const active = buildHubFilter === pill.id;
            return (
              <button
                key={pill.id}
                type="button"
                role="tab"
                aria-selected={active}
                onClick={() => setBuildHubFilter(pill.id)}
                className={`inline-flex items-center justify-center gap-1 rounded-md px-2 py-1 text-[11px] font-semibold transition-colors duration-150 ${
                  active
                    ? "bg-ui-card text-ui-primary border border-ui-subtle shadow-card"
                    : "text-ui-secondary hover:text-ui-primary border border-transparent"
                }`}
              >
                <span>{pill.label}</span>
                <span className="text-[10px] opacity-75 tabular-nums">
                  {pill.count}
                </span>
              </button>
            );
          })}
        </div>

        {/* Character Build Builder Form */}
        {showBuildBuilder && showCharactersSection && (
          <form
            onSubmit={handleSaveBuild}
            className="mb-3 rounded-xl bg-ui-inset border border-ui-strong p-3 space-y-3"
          >
            {/* Owned vs Pre-Farm Toggle + Refresh */}
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="inline-flex rounded-lg bg-ui-inset border border-ui-subtle p-0.5">
                <button
                  type="button"
                  onClick={() => handlePickerModeChange("owned")}
                  className={`rounded-md px-2.5 py-1 text-[11px] font-semibold transition-colors ${
                    pickerMode === "owned"
                      ? "bg-ui-gold-soft text-ui-gold-text border border-ui-gold-border"
                      : "text-ui-secondary hover:text-ui-primary border border-transparent"
                  }`}
                >
                  My Roster ({roster?.owned_count ?? 0})
                </button>
                <button
                  type="button"
                  onClick={() => handlePickerModeChange("prefarm")}
                  className={`rounded-md px-2.5 py-1 text-[11px] font-semibold transition-colors ${
                    pickerMode === "prefarm"
                      ? "bg-[#4CC2F1]/20 text-[#0284C7] dark:text-[#4CC2F1] border border-[#4CC2F1]/40"
                      : "text-ui-secondary hover:text-ui-primary border border-transparent"
                  }`}
                >
                  All / Pre-Farm ({roster?.total_count ?? 0})
                </button>
              </div>

              <div className="flex items-center gap-1.5">
                {roster &&
                  (roster.stale ||
                    roster.roster_source === "catalog_fallback") && (
                    <span
                      title={roster.error ?? "Using offline character catalog"}
                      className="rounded bg-amber-500/15 border border-amber-500/35 px-1.5 py-0.5 text-[10px] font-medium text-amber-700 dark:text-amber-300"
                    >
                      {roster.roster_source === "catalog_fallback"
                        ? "Catalog Fallback"
                        : "Stale Roster"}
                    </span>
                  )}

                {onRefreshRoster && (
                  <button
                    type="button"
                    disabled={rosterLoading}
                    onClick={() => void onRefreshRoster()}
                    title="Refresh HoYoLAB Character Roster"
                    aria-label="Refresh Roster"
                    className="inline-flex items-center gap-1 rounded-lg bg-ui-card hover:bg-ui-hover border border-ui-subtle px-2 py-1 text-[10px] font-medium text-ui-secondary disabled:opacity-50"
                  >
                    <RefreshCw
                      className={`w-3 h-3 ${rosterLoading ? "animate-spin text-ui-gold-text" : ""}`}
                    />
                    <span>Refresh</span>
                  </button>
                )}
              </div>
            </div>

            {/* Search & Element Filters */}
            <div className="space-y-2">
              <div className="relative flex items-center">
                <Search className="pointer-events-none absolute left-2.5 w-3.5 h-3.5 text-ui-muted" />
                <input
                  type="text"
                  value={rosterSearch}
                  onChange={(e) => setRosterSearch(e.target.value)}
                  placeholder="Search character, talent, specialty..."
                  aria-label="Search characters"
                  className="w-full rounded-lg bg-ui-card border border-ui-subtle pl-8 pr-3 py-1.5 text-xs text-ui-primary placeholder:text-ui-muted focus:outline-none focus:border-ui-gold"
                />
              </div>

              <div className="flex flex-wrap gap-1">
                {ELEMENT_FILTERS.map((el) => (
                  <button
                    key={el}
                    type="button"
                    onClick={() => setElementFilter(el)}
                    className={`rounded-md px-2 py-0.5 text-[10px] font-semibold border transition-colors ${
                      elementFilter === el
                        ? "bg-ui-gold-soft border-ui-gold-border text-ui-gold-text"
                        : "bg-ui-card border-ui-subtle text-ui-secondary hover:text-ui-primary"
                    }`}
                  >
                    {el}
                  </button>
                ))}
              </div>
            </div>

            {/* Character Selection List */}
            {!roster ? (
              <div className="rounded-lg bg-ui-card border border-ui-subtle p-3 text-center text-xs text-ui-secondary">
                {rosterLoading
                  ? "Loading character roster..."
                  : "Roster unavailable."}
              </div>
            ) : filteredRoster.length === 0 ? (
              <div className="rounded-lg bg-ui-card border border-dashed border-ui-subtle p-3 text-center text-xs text-ui-secondary">
                {pickerMode === "owned" && roster.owned_count === 0
                  ? "No owned characters synced. Switch to All / Pre-Farm to plan any character."
                  : "No matching characters found."}
              </div>
            ) : (
              <div className="max-h-40 overflow-y-auto teyvat-scroll grid grid-cols-2 gap-1.5 pr-1">
                {filteredRoster.map((char) => {
                  const selected = selectedCharacter?.key === char.key;
                  return (
                    <button
                      key={char.key}
                      type="button"
                      onClick={() => handleSelectRosterCharacter(char)}
                      className={`flex items-center justify-between gap-1.5 rounded-lg border px-2.5 py-1.5 text-left transition-colors ${
                        selected
                          ? "bg-ui-hover border-ui-gold"
                          : "bg-ui-card border-ui-subtle hover:border-ui-strong"
                      }`}
                    >
                      <div className="min-w-0">
                        <div className="truncate text-xs font-semibold text-ui-primary">
                          {char.name}
                        </div>
                        <div className="mt-0.5 flex items-center gap-1">
                          <span
                            className={`rounded border px-1 py-0 text-[9px] font-semibold ${getElementBadgeClass(
                              char.element
                            )}`}
                          >
                            {char.element}
                          </span>
                          <span className="text-[10px] text-ui-secondary">
                            {char.rarity}★
                          </span>
                        </div>
                      </div>
                      <span
                        className={`shrink-0 text-[10px] font-semibold tabular-nums ${
                          char.owned ? "text-ui-gold-text" : "text-ui-muted"
                        }`}
                      >
                        {char.owned ? `Lv ${char.current_level}` : "Pre-Farm"}
                      </span>
                    </button>
                  );
                })}
              </div>
            )}

            {/* Selected Character Level / Ascension / Talents + Live Preview */}
            {selectedCharacter && buildDraft && (
              <div className="rounded-lg bg-ui-inset/90 border border-ui-subtle p-2.5 space-y-2.5">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="flex items-center gap-2">
                    <span className="text-xs font-bold text-ui-primary">
                      {selectedCharacter.name}
                    </span>
                    <span
                      className={`rounded border px-1.5 py-0.5 text-[10px] font-semibold ${getElementBadgeClass(
                        selectedCharacter.element
                      )}`}
                    >
                      {selectedCharacter.element}
                    </span>
                    {buildDraft.is_prefarm && (
                      <span className="rounded bg-[#4CC2F1]/15 border border-[#4CC2F1]/35 px-1.5 py-0.5 text-[10px] font-semibold text-[#0284C7] dark:text-[#4CC2F1]">
                        Pre-Farm
                      </span>
                    )}
                  </div>
                  <span className="text-[10px] text-ui-secondary">
                    {selectedCharacter.talent_series} ·{" "}
                    {selectedCharacter.specialty_name}
                  </span>
                </div>

                {/* Level Controls + Ascension 80/80+ Toggle */}
                <div className="grid grid-cols-2 gap-2">
                  <div>
                    <label className="block text-[10px] text-ui-secondary mb-0.5">
                      Current Level (1–90)
                    </label>
                    <div className="flex items-center gap-1.5">
                      <input
                        type="number"
                        min={1}
                        max={90}
                        aria-label="Current Level"
                        value={buildDraft.current_level}
                        onChange={(e) => {
                          const nextCur = clampInt(
                            Number(e.target.value),
                            1,
                            90
                          );
                          updateDraft((prev) => ({
                            ...prev,
                            current_level: nextCur,
                            current_ascended: isAscensionBoundary(nextCur)
                              ? prev.current_ascended
                              : false,
                            target_level: Math.max(prev.target_level, nextCur),
                          }));
                        }}
                        className="w-full rounded-lg bg-ui-card border border-ui-subtle px-2 py-1 text-xs text-ui-primary tabular-nums focus:outline-none focus:border-ui-gold"
                      />
                      {isAscensionBoundary(buildDraft.current_level) && (
                        <button
                          type="button"
                          aria-pressed={buildDraft.current_ascended}
                          onClick={() =>
                            updateDraft((prev) => ({
                              ...prev,
                              current_ascended: !prev.current_ascended,
                            }))
                          }
                          title="Toggle whether character has already ascended past this level cap"
                          className={`shrink-0 rounded-lg border px-2 py-1 text-[10px] font-bold tabular-nums transition-colors ${
                            buildDraft.current_ascended
                              ? "bg-emerald-500/20 border-emerald-400/60 text-emerald-700 dark:text-emerald-300"
                              : "bg-ui-gold-soft border-ui-gold-border text-ui-gold-text"
                          }`}
                        >
                          {buildDraft.current_level === 80
                            ? buildDraft.current_ascended
                              ? "80+ (Ascended)"
                              : "80 / 80+"
                            : buildDraft.current_ascended
                              ? `${buildDraft.current_level}+`
                              : `${buildDraft.current_level} / ${buildDraft.current_level}+`}
                        </button>
                      )}
                    </div>
                  </div>

                  <div>
                    <label className="block text-[10px] text-ui-secondary mb-0.5">
                      Target Level (1–90)
                    </label>
                    <input
                      type="number"
                      min={buildDraft.current_level}
                      max={90}
                      aria-label="Target Level"
                      value={buildDraft.target_level}
                      onChange={(e) => {
                        const nextTarget = clampInt(
                          Number(e.target.value),
                          buildDraft.current_level,
                          90
                        );
                        updateDraft((prev) => ({
                          ...prev,
                          target_level: nextTarget,
                        }));
                      }}
                      className="w-full rounded-lg bg-ui-card border border-ui-subtle px-2 py-1 text-xs text-ui-primary tabular-nums focus:outline-none focus:border-ui-gold"
                    />
                  </div>
                </div>

                {/* Talent Levels: Normal / Skill / Burst */}
                <div className="grid grid-cols-3 gap-2">
                  {(
                    [
                      {
                        label: "Normal",
                        curKey: "normal_current",
                        tgtKey: "normal_target",
                      },
                      {
                        label: "Skill",
                        curKey: "skill_current",
                        tgtKey: "skill_target",
                      },
                      {
                        label: "Burst",
                        curKey: "burst_current",
                        tgtKey: "burst_target",
                      },
                    ] as const
                  ).map((talent) => (
                    <div
                      key={talent.label}
                      className="rounded-lg bg-ui-card border border-ui-subtle p-1.5"
                    >
                      <div className="text-[10px] font-semibold text-ui-secondary mb-1">
                        {talent.label}
                      </div>
                      <div className="flex items-center gap-1">
                        <input
                          type="number"
                          min={1}
                          max={10}
                          aria-label={`${talent.label} current level`}
                          value={buildDraft[talent.curKey]}
                          onChange={(e) => {
                            const val = clampInt(Number(e.target.value), 1, 10);
                            updateDraft((prev) => ({
                              ...prev,
                              [talent.curKey]: val,
                              [talent.tgtKey]: Math.max(prev[talent.tgtKey], val),
                            }));
                          }}
                          className="w-full rounded bg-ui-inset border border-ui-subtle px-1.5 py-0.5 text-[11px] text-ui-primary tabular-nums text-center focus:outline-none focus:border-ui-gold"
                        />
                        <span className="text-[10px] text-ui-muted">→</span>
                        <input
                          type="number"
                          min={buildDraft[talent.curKey]}
                          max={10}
                          aria-label={`${talent.label} target level`}
                          value={buildDraft[talent.tgtKey]}
                          onChange={(e) => {
                            const val = clampInt(
                              Number(e.target.value),
                              buildDraft[talent.curKey],
                              10
                            );
                            updateDraft((prev) => ({
                              ...prev,
                              [talent.tgtKey]: val,
                            }));
                          }}
                          className="w-full rounded bg-ui-inset border border-ui-subtle px-1.5 py-0.5 text-[11px] text-ui-primary tabular-nums text-center focus:outline-none focus:border-ui-gold"
                        />
                      </div>
                    </div>
                  ))}
                </div>

                {/* Live Calculation Preview */}
                {previewLoading && !preview ? (
                  <div className="h-12 rounded-lg bg-ui-card animate-pulse" />
                ) : preview ? (
                  <div className="rounded-lg bg-ui-card border border-ui-subtle p-2 space-y-1.5">
                    <div className="flex flex-wrap items-center justify-between gap-1.5">
                      <span className="text-[10px] font-semibold uppercase tracking-wider text-ui-secondary">
                        Required Materials Preview
                      </span>
                      <div className="flex items-center gap-1.5">
                        {preview.open_today && (
                          <span className="rounded px-1.5 py-0.5 text-[10px] font-semibold bg-emerald-500/15 border border-emerald-500/30 text-emerald-700 dark:text-emerald-300">
                            Open Today
                          </span>
                        )}
                        <span className="rounded px-1.5 py-0.5 text-[10px] font-semibold bg-ui-gold-soft border border-ui-gold-border text-ui-gold-text tabular-nums">
                          ~{preview.estimated_resin.toLocaleString()} Resin
                        </span>
                      </div>
                    </div>

                    {preview.core_materials.length === 0 ? (
                      <p className="text-[11px] text-ui-secondary">
                        No core ascension/talent materials needed for this range.
                      </p>
                    ) : (
                      <div className="flex flex-wrap gap-1">
                        {preview.core_materials.map((mat) => (
                          <span
                            key={mat.key}
                            className="rounded bg-ui-inset border border-ui-subtle px-1.5 py-0.5 text-[10px] text-ui-primary tabular-nums"
                          >
                            {mat.name}:{" "}
                            <strong className="text-ui-gold-text">
                              {mat.required}
                            </strong>
                          </span>
                        ))}
                      </div>
                    )}

                    <div className="text-[10px] text-ui-secondary tabular-nums">
                      +{preview.extra_materials.length} extras (Gems, Mob Drops,{" "}
                      {preview.total_mora.toLocaleString()} Mora,{" "}
                      {preview.total_exp.toLocaleString()} EXP)
                    </div>
                  </div>
                ) : null}

                {previewError && (
                  <p className="text-[11px] text-rose-700 dark:text-rose-300">{previewError}</p>
                )}

                <button
                  type="submit"
                  disabled={savingBuild}
                  className="w-full rounded-lg bg-ui-gold hover:bg-ui-gold-hover disabled:opacity-50 py-1.5 text-xs font-bold text-ui-gold-ink transition-colors"
                >
                  {savingBuild ? "Saving Build..." : "Save Build"}
                </button>
              </div>
            )}
          </form>
        )}

        {/* Weapon Build Builder Form (M5) */}
        {showWeaponBuilder && showWeaponsSection && (
          <form
            onSubmit={handleSaveWeaponBuild}
            className="mb-3 rounded-xl bg-ui-inset border border-ui-strong p-3 space-y-3"
          >
            {/* My Weapons (Equipped) vs All / Pre-Farm Toggle + Refresh */}
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="inline-flex rounded-lg bg-ui-inset border border-ui-subtle p-0.5">
                <button
                  type="button"
                  onClick={() => handleWeaponPickerModeChange("owned")}
                  className={`rounded-md px-2.5 py-1 text-[11px] font-semibold transition-colors ${
                    weaponPickerMode === "owned"
                      ? "bg-ui-gold-soft text-ui-gold-text border border-ui-gold-border"
                      : "text-ui-secondary hover:text-ui-primary border border-transparent"
                  }`}
                >
                  My Weapons (Equipped) ({weaponRoster?.equipped_count ?? 0})
                </button>
                <button
                  type="button"
                  onClick={() => handleWeaponPickerModeChange("prefarm")}
                  className={`rounded-md px-2.5 py-1 text-[11px] font-semibold transition-colors ${
                    weaponPickerMode === "prefarm"
                      ? "bg-[#4CC2F1]/20 text-[#0284C7] dark:text-[#4CC2F1] border border-[#4CC2F1]/40"
                      : "text-ui-secondary hover:text-ui-primary border border-transparent"
                  }`}
                >
                  All / Pre-Farm (
                  {weaponRoster?.catalog_total_count ??
                    weaponRoster?.total_count ??
                    0}
                  )
                </button>
              </div>

              <div className="flex items-center gap-1.5">
                {weaponRoster &&
                  (weaponRoster.stale ||
                    weaponRoster.roster_source === "catalog_fallback") && (
                    <span
                      title={
                        weaponRoster.error ?? "Using offline weapon catalog"
                      }
                      className="rounded bg-amber-500/15 border border-amber-500/35 px-1.5 py-0.5 text-[10px] font-medium text-amber-700 dark:text-amber-300"
                    >
                      {weaponRoster.roster_source === "catalog_fallback"
                        ? "Catalog Fallback"
                        : "Stale Roster"}
                    </span>
                  )}

                {onRefreshWeaponRoster && (
                  <button
                    type="button"
                    disabled={weaponRosterLoading}
                    onClick={() => void onRefreshWeaponRoster()}
                    title="Refresh HoYoLAB Equipped Weapons"
                    aria-label="Refresh Weapon Roster"
                    className="inline-flex items-center gap-1 rounded-lg bg-ui-card hover:bg-ui-hover border border-ui-subtle px-2 py-1 text-[10px] font-medium text-ui-secondary disabled:opacity-50"
                  >
                    <RefreshCw
                      className={`w-3 h-3 ${weaponRosterLoading ? "animate-spin text-ui-gold-text" : ""}`}
                    />
                    <span>Refresh</span>
                  </button>
                )}
              </div>
            </div>

            {/* Search, Weapon Type & Rarity Filters */}
            <div className="space-y-2">
              <div className="relative flex items-center">
                <Search className="pointer-events-none absolute left-2.5 w-3.5 h-3.5 text-ui-muted" />
                <input
                  type="text"
                  value={weaponSearch}
                  onChange={(e) => setWeaponSearch(e.target.value)}
                  placeholder="Search weapon, character, series, domain..."
                  aria-label="Search weapons"
                  className="w-full rounded-lg bg-ui-card border border-ui-subtle pl-8 pr-3 py-1.5 text-xs text-ui-primary placeholder:text-ui-muted focus:outline-none focus:border-[#4CC2F1]"
                />
              </div>

              <div className="flex flex-wrap items-center justify-between gap-1.5">
                <div className="flex flex-wrap gap-1">
                  {WEAPON_TYPE_FILTERS.map((wt) => (
                    <button
                      key={wt}
                      type="button"
                      onClick={() => setWeaponTypeFilter(wt)}
                      className={`rounded-md px-2 py-0.5 text-[10px] font-semibold border transition-colors ${
                        weaponTypeFilter === wt
                          ? "bg-[#4CC2F1]/20 border-[#4CC2F1]/50 text-[#0284C7] dark:text-[#4CC2F1]"
                          : "bg-ui-card border-ui-subtle text-ui-secondary hover:text-ui-primary"
                      }`}
                    >
                      {wt}
                    </button>
                  ))}
                </div>

                <div className="flex items-center gap-1">
                  {WEAPON_RARITY_FILTERS.map((r) => (
                    <button
                      key={String(r)}
                      type="button"
                      onClick={() => setWeaponRarityFilter(r)}
                      className={`rounded-md px-2 py-0.5 text-[10px] font-semibold border transition-colors ${
                        weaponRarityFilter === r
                          ? "bg-ui-gold-soft border-ui-gold-border text-ui-gold-text"
                          : "bg-ui-card border-ui-subtle text-ui-secondary hover:text-ui-primary"
                      }`}
                    >
                      {r === "All" ? "All" : `${r}★`}
                    </button>
                  ))}
                </div>
              </div>
            </div>

            {/* Weapon Selection List */}
            {!weaponRoster ? (
              <div className="rounded-lg bg-ui-card border border-ui-subtle p-3 text-center text-xs text-ui-secondary">
                {weaponRosterLoading
                  ? "Loading weapon roster..."
                  : "Weapon roster unavailable."}
              </div>
            ) : filteredWeaponRoster.length === 0 ? (
              <div className="rounded-lg bg-ui-card border border-dashed border-ui-subtle p-3 text-center text-xs text-ui-secondary">
                {weaponPickerMode === "owned" &&
                weaponRoster.equipped_count === 0
                  ? "No equipped weapons synced. Switch to All / Pre-Farm to plan any 4★ or 5★ weapon."
                  : "No matching weapons found."}
              </div>
            ) : (
              <div className="max-h-44 overflow-y-auto teyvat-scroll grid grid-cols-2 gap-1.5 pr-1">
                {filteredWeaponRoster.map((weapon) => {
                  const instanceId = getWeaponInstanceId(weapon);
                  const selected = selectedWeaponInstanceId === instanceId;
                  return (
                    <button
                      key={instanceId}
                      type="button"
                      onClick={() => handleSelectRosterWeapon(weapon)}
                      className={`flex items-center justify-between gap-1.5 rounded-lg border px-2.5 py-1.5 text-left transition-colors ${
                        selected
                          ? "bg-ui-hover border-[#4CC2F1]"
                          : "bg-ui-card border-ui-subtle hover:border-ui-strong"
                      }`}
                    >
                      <div className="min-w-0">
                        <div className="truncate text-xs font-semibold text-ui-primary">
                          {weapon.name}
                        </div>
                        <div className="mt-0.5 flex flex-wrap items-center gap-1">
                          <span
                            className={`rounded border px-1 py-0 text-[9px] font-semibold ${getWeaponRarityBadgeClass(
                              weapon.rarity
                            )}`}
                          >
                            {weapon.rarity}★
                          </span>
                          <span className="text-[10px] text-ui-secondary">
                            {weapon.weapon_type}
                          </span>
                        </div>
                      </div>

                      <div className="shrink-0 text-right tabular-nums">
                        {weaponPickerMode === "owned" && weapon.owned ? (
                          <>
                            <div className="text-[10px] font-semibold text-ui-gold-text">
                              Lv {weapon.current_level} · R{weapon.refinement}
                            </div>
                            {weapon.equipped_by && (
                              <div className="text-[9px] text-ui-secondary truncate max-w-[74px]">
                                On {weapon.equipped_by}
                              </div>
                            )}
                          </>
                        ) : (
                          <span className="text-[10px] font-semibold text-[#0284C7] dark:text-[#4CC2F1]">
                            Pre-Farm
                          </span>
                        )}
                      </div>
                    </button>
                  );
                })}
              </div>
            )}

            {/* Selected Weapon Level / Boundary / Refinement + Live Preview */}
            {selectedWeapon && weaponDraft && (
              <div className="rounded-lg bg-ui-inset/90 border border-ui-subtle p-2.5 space-y-2.5">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="flex flex-wrap items-center gap-1.5">
                    <span className="text-xs font-bold text-ui-primary">
                      {selectedWeapon.name}
                    </span>
                    <span
                      className={`rounded border px-1.5 py-0.5 text-[10px] font-semibold ${getWeaponRarityBadgeClass(
                        selectedWeapon.rarity
                      )}`}
                    >
                      {selectedWeapon.rarity}★
                    </span>
                    <span className="rounded border border-ui-subtle bg-ui-card px-1.5 py-0.5 text-[10px] font-medium text-ui-secondary">
                      {selectedWeapon.weapon_type}
                    </span>
                    {weaponDraft.is_prefarm ? (
                      <span className="rounded bg-[#4CC2F1]/15 border border-[#4CC2F1]/35 px-1.5 py-0.5 text-[10px] font-semibold text-[#0284C7] dark:text-[#4CC2F1]">
                        Pre-Farm
                      </span>
                    ) : (
                      weaponDraft.equipped_by && (
                        <span className="rounded bg-ui-gold-soft border border-ui-gold-border px-1.5 py-0.5 text-[10px] font-semibold text-ui-gold-text">
                          On {weaponDraft.equipped_by}
                        </span>
                      )
                    )}
                  </div>
                  <span className="text-[10px] text-ui-secondary">
                    {selectedWeapon.material_series} ·{" "}
                    {selectedWeapon.domain_name}
                  </span>
                </div>

                {/* Current Level + Boundary, Target Level + Boundary, Refinement */}
                <div className="grid grid-cols-3 gap-2">
                  <div>
                    <label className="block text-[10px] text-ui-secondary mb-0.5">
                      Current Level (1–90)
                    </label>
                    <div className="flex items-center gap-1">
                      <input
                        type="number"
                        min={1}
                        max={90}
                        aria-label="Weapon Current Level"
                        value={weaponDraft.current_level}
                        onChange={(e) => {
                          const nextCur = clampInt(
                            Number(e.target.value),
                            1,
                            90
                          );
                          updateWeaponDraft((prev) =>
                            setWeaponDraftCurrentLevel(prev, nextCur)
                          );
                        }}
                        className="w-full rounded-lg bg-ui-card border border-ui-subtle px-2 py-1 text-xs text-ui-primary tabular-nums focus:outline-none focus:border-[#4CC2F1]"
                      />
                      {isAscensionBoundary(weaponDraft.current_level) && (
                        <button
                          type="button"
                          aria-pressed={weaponDraft.current_ascended}
                          onClick={() =>
                            updateWeaponDraft((prev) =>
                              toggleWeaponDraftCurrentAscended(prev)
                            )
                          }
                          title="Toggle whether weapon has already ascended past this level cap"
                          className={`shrink-0 rounded-lg border px-1.5 py-1 text-[10px] font-bold tabular-nums transition-colors ${
                            weaponDraft.current_ascended
                              ? "bg-emerald-500/20 border-emerald-400/60 text-emerald-700 dark:text-emerald-300"
                              : "bg-ui-gold-soft border-ui-gold-border text-ui-gold-text"
                          }`}
                        >
                          {weaponDraft.current_ascended
                            ? `${weaponDraft.current_level}+`
                            : `${weaponDraft.current_level} / ${weaponDraft.current_level}+`}
                        </button>
                      )}
                    </div>
                  </div>

                  <div>
                    <label className="block text-[10px] text-ui-secondary mb-0.5">
                      Target Level (1–90)
                    </label>
                    <div className="flex items-center gap-1">
                      <input
                        type="number"
                        min={weaponDraft.current_level}
                        max={90}
                        aria-label="Weapon Target Level"
                        value={weaponDraft.target_level}
                        onChange={(e) => {
                          const nextTarget = clampInt(
                            Number(e.target.value),
                            weaponDraft.current_level,
                            90
                          );
                          updateWeaponDraft((prev) =>
                            setWeaponDraftTargetLevel(prev, nextTarget)
                          );
                        }}
                        className="w-full rounded-lg bg-ui-card border border-ui-subtle px-2 py-1 text-xs text-ui-primary tabular-nums focus:outline-none focus:border-[#4CC2F1]"
                      />
                      {isAscensionBoundary(weaponDraft.target_level) && (
                        <button
                          type="button"
                          aria-pressed={weaponDraft.target_ascended}
                          onClick={() =>
                            updateWeaponDraft((prev) =>
                              toggleWeaponDraftTargetAscended(prev)
                            )
                          }
                          title="Toggle whether target level includes ascending past cap"
                          className={`shrink-0 rounded-lg border px-1.5 py-1 text-[10px] font-bold tabular-nums transition-colors ${
                            weaponDraft.target_ascended
                              ? "bg-emerald-500/20 border-emerald-400/60 text-emerald-700 dark:text-emerald-300"
                              : "bg-ui-gold-soft border-ui-gold-border text-ui-gold-text"
                          }`}
                        >
                          {weaponDraft.target_ascended
                            ? `${weaponDraft.target_level}+`
                            : `${weaponDraft.target_level} / ${weaponDraft.target_level}+`}
                        </button>
                      )}
                    </div>
                  </div>

                  <div>
                    <label className="block text-[10px] text-ui-secondary mb-0.5">
                      Refinement
                    </label>
                    <select
                      aria-label="Weapon Refinement"
                      value={weaponDraft.refinement}
                      onChange={(e) => {
                        const nextRef = clampInt(Number(e.target.value), 1, 5);
                        updateWeaponDraft((prev) => ({
                          ...prev,
                          refinement: nextRef,
                        }));
                      }}
                      className="w-full rounded-lg bg-ui-card border border-ui-subtle px-2 py-1 text-xs text-ui-primary tabular-nums focus:outline-none focus:border-[#4CC2F1]"
                    >
                      {[1, 2, 3, 4, 5].map((r) => (
                        <option key={r} value={r}>
                          R{r}
                        </option>
                      ))}
                    </select>
                  </div>
                </div>

                {/* Live Weapon Calculation Preview */}
                {weaponPreviewLoading && !weaponPreview ? (
                  <div className="h-12 rounded-lg bg-ui-card animate-pulse" />
                ) : weaponPreview ? (
                  <div className="rounded-lg bg-ui-card border border-ui-subtle p-2 space-y-1.5">
                    <div className="flex flex-wrap items-center justify-between gap-1.5">
                      <span className="text-[10px] font-semibold uppercase tracking-wider text-ui-secondary">
                        Required Materials Preview
                      </span>
                      <div className="flex items-center gap-1.5">
                        {weaponPreview.open_today && (
                          <span className="rounded px-1.5 py-0.5 text-[10px] font-semibold bg-emerald-500/15 border border-emerald-500/30 text-emerald-700 dark:text-emerald-300">
                            Open Today
                          </span>
                        )}
                        <span className="rounded px-1.5 py-0.5 text-[10px] font-semibold bg-ui-gold-soft border border-ui-gold-border text-ui-gold-text tabular-nums">
                          ~{weaponPreview.estimated_resin.toLocaleString()} Resin
                        </span>
                      </div>
                    </div>

                    {weaponPreview.core_materials.length === 0 ? (
                      <p className="text-[11px] text-ui-secondary">
                        No weapon domain ascension materials needed for this
                        range.
                      </p>
                    ) : (
                      <div className="flex flex-wrap gap-1">
                        {weaponPreview.core_materials.map((mat) => (
                          <span
                            key={mat.key}
                            className="rounded bg-ui-inset border border-ui-subtle px-1.5 py-0.5 text-[10px] text-ui-primary tabular-nums"
                          >
                            {mat.name}:{" "}
                            <strong className="text-ui-gold-text">
                              {mat.required}
                            </strong>
                          </span>
                        ))}
                      </div>
                    )}

                    <div className="text-[10px] text-ui-secondary tabular-nums">
                      Elite Drops, Common Drops,{" "}
                      {weaponPreview.mystic_ores_required.toLocaleString()}{" "}
                      Mystic Ore, {weaponPreview.total_mora.toLocaleString()}{" "}
                      Mora
                    </div>
                  </div>
                ) : null}

                {weaponPreviewError && (
                  <p className="text-[11px] text-rose-700 dark:text-rose-300">
                    {weaponPreviewError}
                  </p>
                )}

                <button
                  type="submit"
                  disabled={savingWeaponBuild}
                  className="w-full rounded-lg bg-ui-gold hover:bg-ui-gold-hover disabled:opacity-50 py-1.5 text-xs font-bold text-ui-gold-ink transition-colors duration-150"
                >
                  {savingWeaponBuild
                    ? "Saving Weapon Build..."
                    : "Save Weapon Build"}
                </button>
              </div>
            )}
          </form>
        )}

        {/* Preserved Custom Goal Form (/api/planner/goals) */}
        {showForm && showCustomSection && (
          <form
            onSubmit={handleSubmitCustomGoal}
            className="mb-3 rounded-xl bg-ui-inset border border-ui-strong p-3 space-y-2.5"
          >
            {/* Goal type toggle */}
            <div className="grid grid-cols-2 gap-1.5">
              {(["character", "weapon"] as const).map((type) => (
                <button
                  key={type}
                  type="button"
                  onClick={() => handleGoalTypeChange(type)}
                  className={`py-1.5 rounded-lg text-xs font-semibold capitalize border transition-colors ${
                    goalType === type
                      ? "bg-ui-gold-soft border-ui-gold-border text-ui-gold-text"
                      : "bg-ui-card border-ui-subtle text-ui-secondary hover:text-ui-primary"
                  }`}
                >
                  {type}
                </button>
              ))}
            </div>

            {/* Catalog Picker */}
            <div>
              <label className="block text-[10px] font-semibold uppercase tracking-wider text-ui-secondary mb-1">
                Catalog Preset (or Custom)
              </label>
              <select
                value={selectedCatalogKey}
                onChange={(e) => handleCatalogSelect(e.target.value)}
                className="w-full rounded-lg bg-ui-card border border-ui-subtle px-2.5 py-1.5 text-xs text-ui-primary focus:outline-none focus:border-ui-gold"
              >
                <option value="custom">Custom Entry...</option>
                {goalType === "character"
                  ? catalog?.characters.map((c) => (
                      <option key={c.name} value={c.name}>
                        {c.name} ({c.element}) — {c.material_name}
                      </option>
                    ))
                  : catalog?.weapons.map((w) => (
                      <option key={w.name} value={w.name}>
                        {w.name} ({w.rarity}★) — {w.material_name}
                      </option>
                    ))}
              </select>
            </div>

            {/* Target / Material / Domain */}
            <div className="grid grid-cols-1 gap-2">
              <input
                type="text"
                placeholder={
                  goalType === "character"
                    ? "Character name (e.g., Furina)"
                    : "Weapon name (e.g., Mistsplitter Reforged)"
                }
                value={targetName}
                onChange={(e) => setTargetName(e.target.value)}
                maxLength={120}
                className="w-full rounded-lg bg-ui-card border border-ui-subtle px-2.5 py-1.5 text-xs text-ui-primary placeholder:text-ui-muted focus:outline-none focus:border-ui-gold"
              />
              <div className="grid grid-cols-2 gap-2">
                <input
                  type="text"
                  placeholder="Material (e.g., Justice)"
                  value={materialName}
                  onChange={(e) => setMaterialName(e.target.value)}
                  maxLength={120}
                  className="w-full rounded-lg bg-ui-card border border-ui-subtle px-2.5 py-1.5 text-xs text-ui-primary placeholder:text-ui-muted focus:outline-none focus:border-ui-gold"
                />
                <input
                  type="text"
                  placeholder="Domain name"
                  value={domainName}
                  onChange={(e) => setDomainName(e.target.value)}
                  maxLength={120}
                  className="w-full rounded-lg bg-ui-card border border-ui-subtle px-2.5 py-1.5 text-xs text-ui-primary placeholder:text-ui-muted focus:outline-none focus:border-ui-gold"
                />
              </div>
            </div>

            {/* Open Days */}
            <div>
              <div className="flex items-center justify-between mb-1">
                <span className="text-[10px] font-semibold uppercase tracking-wider text-ui-secondary">
                  Open Days
                </span>
                <div className="flex gap-1">
                  {SCHEDULE_PRESETS.map((preset) => (
                    <button
                      key={preset.label}
                      type="button"
                      onClick={() => setOpenDays(preset.days)}
                      className="rounded bg-ui-card border border-ui-subtle px-1.5 py-0.5 text-[10px] text-ui-secondary hover:text-ui-gold-text"
                    >
                      {preset.label}
                    </button>
                  ))}
                </div>
              </div>
              <div className="grid grid-cols-7 gap-1">
                {ALL_DAYS.map((day) => {
                  const active = openDays.includes(day);
                  return (
                    <button
                      key={day}
                      type="button"
                      onClick={() => toggleDay(day)}
                      className={`py-1 rounded text-[10px] font-medium border transition-colors ${
                        active
                          ? "bg-ui-gold-soft border-ui-gold-border text-ui-gold-text"
                          : "bg-ui-card border-ui-subtle text-ui-muted"
                      }`}
                    >
                      {SHORT_DAY[day]}
                    </button>
                  );
                })}
              </div>
            </div>

            {/* Target count, priority, notes */}
            <div className="grid grid-cols-2 gap-2">
              <div>
                <label className="block text-[10px] text-ui-secondary mb-0.5">
                  Target Count
                </label>
                <input
                  type="number"
                  min={1}
                  max={999}
                  value={targetCount}
                  onChange={(e) =>
                    setTargetCount(Math.max(1, Number(e.target.value) || 1))
                  }
                  className="w-full rounded-lg bg-ui-card border border-ui-subtle px-2.5 py-1 text-xs text-ui-primary tabular-nums focus:outline-none focus:border-ui-gold"
                />
              </div>
              <div>
                <label className="block text-[10px] text-ui-secondary mb-0.5">
                  Priority (1–5)
                </label>
                <select
                  value={priority}
                  onChange={(e) => setPriority(Number(e.target.value))}
                  className="w-full rounded-lg bg-ui-card border border-ui-subtle px-2.5 py-1 text-xs text-ui-primary tabular-nums focus:outline-none focus:border-ui-gold"
                >
                  {[5, 4, 3, 2, 1].map((p) => (
                    <option key={p} value={p}>
                      P{p} {p === 5 ? "(Highest)" : p === 1 ? "(Low)" : ""}
                    </option>
                  ))}
                </select>
              </div>
            </div>

            <input
              type="text"
              placeholder="Optional notes (e.g., Crown Burst to 10)"
              value={notes}
              onChange={(e) => setNotes(e.target.value)}
              maxLength={500}
              className="w-full rounded-lg bg-ui-card border border-ui-subtle px-2.5 py-1.5 text-xs text-ui-primary placeholder:text-ui-muted focus:outline-none focus:border-ui-gold"
            />

            {formError && <p className="text-[11px] text-rose-700 dark:text-rose-300">{formError}</p>}

            <button
              type="submit"
              disabled={submitting}
              className="w-full rounded-lg bg-ui-gold hover:bg-ui-gold-hover disabled:opacity-50 py-1.5 text-xs font-bold text-ui-gold-ink transition-colors"
            >
              {submitting ? "Saving..." : "Save Farming Goal"}
            </button>
          </form>
        )}

        {/* Unified Builds & Goals Feed */}
        {(() => {
          const visibleCharCount = showCharactersSection ? builds.length : 0;
          const visibleWeaponCount = showWeaponsSection
            ? weaponBuilds.length
            : 0;
          const visibleGoalCount = showCustomSection ? goals.length : 0;
          const totalVisible =
            visibleCharCount + visibleWeaponCount + visibleGoalCount;

          if (totalVisible === 0) {
            return (
              <div className="rounded-lg bg-ui-inset border border-dashed border-ui-subtle py-5 text-center text-xs text-ui-muted">
                {buildHubFilter === "characters"
                  ? "No character builds yet. Click \u201c+ Add Character\u201d to plan ascension & talents."
                  : buildHubFilter === "weapons"
                    ? "No weapon builds yet. Click \u201c+ Add Weapon\u201d to plan 4\u2605/5\u2605 weapon ascension."
                    : buildHubFilter === "custom"
                      ? "No custom farming goals yet. Click \u201c+ Custom Goal\u201d to add one."
                      : "No builds or custom goals yet. Add a character, weapon, or custom goal above."}
              </div>
            );
          }

          return (
            <div className="space-y-2.5">
              {/* Character Build Cards */}
              {showCharactersSection &&
                builds.map((build) => {
                  const scopedBuildKey = getScopedBuildKey("char", build.id);
                  const busy = Boolean(busyBuildIds[scopedBuildKey]);
                  const openToday = build.open_today && !build.completed;
                  const extrasExpanded = Boolean(
                    expandedExtraDrawers[scopedBuildKey]
                  );
                  const estimate =
                    characterEstimatesById.get(build.id) ??
                    estimateCharacterBuildResin(build);
                  const levelLabel = `Lv ${formatLevelWithAscension(
                    build.current_level,
                    build.current_ascended
                  )} → ${build.target_level}`;
                  const talentLabel = `${build.normal_current}/${build.skill_current}/${build.burst_current} → ${build.normal_target}/${build.skill_target}/${build.burst_target}`;

                  return (
                    <div
                      key={scopedBuildKey}
                      data-build-card={scopedBuildKey}
                      className={`rounded-xl border p-3 transition-colors ${
                        build.completed
                          ? "bg-ui-inset/60 border-ui-subtle opacity-70"
                          : openToday
                            ? "bg-ui-inset border-ui-gold-border"
                            : "bg-ui-inset border-ui-subtle"
                      }`}
                    >
                      {/* Card Header */}
                      <div className="flex items-start justify-between gap-2">
                        <div className="flex items-start gap-2 min-w-0">
                          <button
                            type="button"
                            disabled={busy}
                            onClick={() =>
                              onUpdateBuild &&
                              void runBuildAction("char", build.id, () =>
                                onUpdateBuild(build.id, {
                                  completed: !build.completed,
                                })
                              )
                            }
                            title={
                              build.completed
                                ? "Mark incomplete"
                                : "Mark completed"
                            }
                            className={`mt-0.5 flex h-4 w-4 shrink-0 items-center justify-center rounded border transition-colors ${
                              build.completed
                                ? "bg-emerald-500 border-emerald-400 text-ui-gold-ink"
                                : "bg-ui-card border-ui-strong hover:border-[#D4AF37]"
                            }`}
                          >
                            {build.completed && (
                              <Check className="w-3 h-3 stroke-[3]" />
                            )}
                          </button>

                          <div className="min-w-0">
                            <div className="flex flex-wrap items-center gap-1.5">
                              <span
                                className={`text-xs font-bold ${
                                  build.completed
                                    ? "line-through text-ui-secondary"
                                    : "text-ui-primary"
                                }`}
                              >
                                {build.character_name}
                              </span>
                              <span
                                className={`rounded border px-1.5 py-0.5 text-[10px] font-semibold ${getElementBadgeClass(
                                  build.element
                                )}`}
                              >
                                {build.element}
                              </span>
                              {build.is_prefarm && (
                                <span className="rounded px-1.5 py-0.5 text-[10px] font-semibold bg-[#4CC2F1]/15 border border-[#4CC2F1]/35 text-[#0284C7] dark:text-[#4CC2F1]">
                                  Pre-Farm
                                </span>
                              )}
                              {openToday && (
                                <span className="rounded px-1.5 py-0.5 text-[10px] font-semibold bg-emerald-500/15 border border-emerald-500/30 text-emerald-700 dark:text-emerald-300">
                                  Open Today
                                </span>
                              )}
                              <span className="rounded px-1.5 py-0.5 text-[10px] font-semibold bg-ui-gold-soft border border-ui-gold-border text-ui-gold-text tabular-nums">
                                {formatResinEta(estimate.totalResin)}
                              </span>
                            </div>

                            <div className="mt-1 flex flex-wrap items-center gap-2 text-[11px] text-ui-secondary tabular-nums">
                              <span>{levelLabel}</span>
                              <span className="text-slate-600">·</span>
                              <span>Talents {talentLabel}</span>
                              <span className="text-slate-600">·</span>
                              <span className="truncate">
                                {build.talent_series}
                              </span>
                            </div>
                          </div>
                        </div>

                        {onDeleteBuild && (
                          <button
                            type="button"
                            disabled={busy}
                            onClick={() =>
                              void runBuildAction("char", build.id, () =>
                                onDeleteBuild(build.id)
                              )
                            }
                            aria-label={`Delete ${build.character_name} build`}
                            className="shrink-0 rounded p-1 text-ui-muted hover:text-rose-400 hover:bg-rose-500/10 transition-colors"
                          >
                            <Trash2 className="w-3.5 h-3.5" />
                          </button>
                        )}
                      </div>

                      {/* Core Farmables (Always Visible) */}
                      <div className="mt-2.5 space-y-1.5">
                        {build.core_materials.map((item) =>
                          renderMaterialRow(
                            "char",
                            build.id,
                            item,
                            onUpdateBuildMaterial
                          )
                        )}
                      </div>

                      {/* Collapsible Extras Drawer */}
                      {build.extra_materials.length > 0 && (
                        <div className="mt-2.5 pt-2 border-t border-ui-subtle">
                          <button
                            type="button"
                            aria-expanded={extrasExpanded}
                            onClick={() =>
                              setExpandedExtraDrawers((prev) => ({
                                ...prev,
                                [scopedBuildKey]: !prev[scopedBuildKey],
                              }))
                            }
                            className="flex w-full items-center justify-between rounded-lg bg-ui-card/70 hover:bg-ui-card px-2.5 py-1.5 text-[11px] font-semibold text-ui-secondary transition-colors"
                          >
                            <span className="flex items-center gap-1.5">
                              {extrasExpanded ? (
                                <ChevronDown className="w-3.5 h-3.5 text-ui-gold-text" />
                              ) : (
                                <ChevronRight className="w-3.5 h-3.5 text-ui-secondary" />
                              )}
                              <span>Gems, Mob Drops, Mora &amp; EXP</span>
                            </span>
                            <span className="text-[10px] text-ui-secondary tabular-nums">
                              {build.extra_materials.length} items
                            </span>
                          </button>

                          {extrasExpanded && (
                            <div className="mt-2 space-y-1.5">
                              {build.extra_materials.map((item) =>
                                renderMaterialRow(
                                  "char",
                                  build.id,
                                  item,
                                  onUpdateBuildMaterial
                                )
                              )}
                            </div>
                          )}
                        </div>
                      )}
                    </div>
                  );
                })}

              {/* Weapon Build Cards (M5) */}
              {showWeaponsSection &&
                weaponBuilds.map((build) => {
                  const scopedBuildKey = getScopedBuildKey("weapon", build.id);
                  const busy = Boolean(busyBuildIds[scopedBuildKey]);
                  const openToday = build.open_today && !build.completed;
                  const extrasExpanded = Boolean(
                    expandedExtraDrawers[scopedBuildKey]
                  );
                  const estimate =
                    weaponEstimatesById.get(build.id) ??
                    estimateWeaponBuildResin(build);
                  const levelLabel = `Lv ${formatLevelWithAscension(
                    build.current_level,
                    build.current_ascended
                  )} → ${formatLevelWithAscension(
                    build.target_level,
                    build.target_ascended
                  )}`;

                  return (
                    <div
                      key={scopedBuildKey}
                      data-build-card={scopedBuildKey}
                      className={`rounded-xl border p-3 transition-colors ${
                        build.completed
                          ? "bg-ui-inset/60 border-ui-subtle opacity-70"
                          : openToday
                            ? "bg-ui-inset border-ui-gold-border"
                            : "bg-ui-inset border-ui-subtle"
                      }`}
                    >
                      {/* Card Header */}
                      <div className="flex items-start justify-between gap-2">
                        <div className="flex items-start gap-2 min-w-0">
                          <button
                            type="button"
                            disabled={busy}
                            onClick={() =>
                              onUpdateWeaponBuild &&
                              void runBuildAction("weapon", build.id, () =>
                                onUpdateWeaponBuild(build.id, {
                                  completed: !build.completed,
                                })
                              )
                            }
                            title={
                              build.completed
                                ? "Mark incomplete"
                                : "Mark completed"
                            }
                            className={`mt-0.5 flex h-4 w-4 shrink-0 items-center justify-center rounded border transition-colors ${
                              build.completed
                                ? "bg-emerald-500 border-emerald-400 text-ui-gold-ink"
                                : "bg-ui-card border-ui-strong hover:border-[#D4AF37]"
                            }`}
                          >
                            {build.completed && (
                              <Check className="w-3 h-3 stroke-[3]" />
                            )}
                          </button>

                          <div className="min-w-0">
                            <div className="flex flex-wrap items-center gap-1.5">
                              <span
                                className={`text-xs font-bold ${
                                  build.completed
                                    ? "line-through text-ui-secondary"
                                    : "text-ui-primary"
                                }`}
                              >
                                {build.weapon_name}
                              </span>
                              <span
                                className={`rounded border px-1.5 py-0.5 text-[10px] font-semibold ${getWeaponRarityBadgeClass(
                                  build.rarity
                                )}`}
                              >
                                {build.rarity}★
                              </span>
                              <span className="rounded border border-ui-subtle bg-ui-card px-1.5 py-0.5 text-[10px] font-medium text-ui-secondary">
                                {build.weapon_type}
                              </span>
                              <span className="rounded border border-ui-subtle bg-ui-card px-1.5 py-0.5 text-[10px] font-semibold text-ui-primary tabular-nums">
                                R{build.refinement}
                              </span>
                              {build.is_prefarm ? (
                                <span className="rounded px-1.5 py-0.5 text-[10px] font-semibold bg-[#4CC2F1]/15 border border-[#4CC2F1]/35 text-[#0284C7] dark:text-[#4CC2F1]">
                                  Pre-Farm
                                </span>
                              ) : (
                                build.equipped_by && (
                                  <span className="rounded px-1.5 py-0.5 text-[10px] font-semibold bg-ui-gold-soft border border-ui-gold-border text-ui-gold-text">
                                    On {build.equipped_by}
                                  </span>
                                )
                              )}
                              {openToday && (
                                <span className="rounded px-1.5 py-0.5 text-[10px] font-semibold bg-emerald-500/15 border border-emerald-500/30 text-emerald-700 dark:text-emerald-300">
                                  Open Today
                                </span>
                              )}
                              <span className="rounded px-1.5 py-0.5 text-[10px] font-semibold bg-ui-gold-soft border border-ui-gold-border text-ui-gold-text tabular-nums">
                                {formatResinEta(estimate.totalResin)}
                              </span>
                            </div>

                            <div className="mt-1 flex flex-wrap items-center gap-2 text-[11px] text-ui-secondary tabular-nums">
                              <span>{levelLabel}</span>
                              <span className="text-slate-600">·</span>
                              <span className="truncate">
                                {build.material_series}
                              </span>
                              <span className="text-slate-600">·</span>
                              <span className="truncate">
                                {build.domain_name}
                              </span>
                            </div>
                          </div>
                        </div>

                        {onDeleteWeaponBuild && (
                          <button
                            type="button"
                            disabled={busy}
                            onClick={() =>
                              void runBuildAction("weapon", build.id, () =>
                                onDeleteWeaponBuild(build.id)
                              )
                            }
                            aria-label={`Delete ${build.weapon_name} build`}
                            className="shrink-0 rounded p-1 text-ui-muted hover:text-rose-400 hover:bg-rose-500/10 transition-colors"
                          >
                            <Trash2 className="w-3.5 h-3.5" />
                          </button>
                        )}
                      </div>

                      {/* Core Domain Materials T2–T5 (Always Visible with Slider + Max + Click-to-Type) */}
                      <div className="mt-2.5 space-y-1.5">
                        {build.core_materials.map((item) =>
                          renderMaterialRow(
                            "weapon",
                            build.id,
                            item,
                            onUpdateWeaponBuildMaterial,
                            { alwaysShowSlider: true, stepSize: 1 }
                          )
                        )}
                      </div>

                      {/* Collapsible Extras Drawer (Elite Drops, Common Drops, Ore & Mora) */}
                      {build.extra_materials.length > 0 && (
                        <div className="mt-2.5 pt-2 border-t border-ui-subtle">
                          <button
                            type="button"
                            aria-expanded={extrasExpanded}
                            onClick={() =>
                              setExpandedExtraDrawers((prev) => ({
                                ...prev,
                                [scopedBuildKey]: !prev[scopedBuildKey],
                              }))
                            }
                            className="flex w-full items-center justify-between rounded-lg bg-ui-card/70 hover:bg-ui-card px-2.5 py-1.5 text-[11px] font-semibold text-ui-secondary transition-colors"
                          >
                            <span className="flex items-center gap-1.5">
                              {extrasExpanded ? (
                                <ChevronDown className="w-3.5 h-3.5 text-ui-gold-text" />
                              ) : (
                                <ChevronRight className="w-3.5 h-3.5 text-ui-secondary" />
                              )}
                              <span>
                                Elite Drops, Common Drops, Ore &amp; Mora
                              </span>
                            </span>
                            <span className="text-[10px] text-ui-secondary tabular-nums">
                              {build.extra_materials.length} items
                            </span>
                          </button>

                          {extrasExpanded && (
                            <div className="mt-2 space-y-1.5">
                              {build.extra_materials.map((item) =>
                                renderMaterialRow(
                                  "weapon",
                                  build.id,
                                  item,
                                  onUpdateWeaponBuildMaterial,
                                  {
                                    alwaysShowSlider: true,
                                    stepSize: getWeaponMaterialStepSize(item),
                                  }
                                )
                              )}
                            </div>
                          )}
                        </div>
                      )}

                      {estimate.mysticOreRemaining > 0 && (
                        <p className="mt-1.5 px-1 text-[10px] text-ui-muted tabular-nums">
                          Mystic Ore forged daily, excluded from Resin (
                          {estimate.mysticOreRemaining.toLocaleString()} left)
                        </p>
                      )}
                    </div>
                  );
                })}

              {/* Custom Goals (/api/planner/goals) */}
              {showCustomSection &&
                goals.map((goal) => {
                  const openToday = !goal.completed && isGoalOpenToday(goal);
                  const busy = Boolean(busyGoalIds[goal.id]);
                  const pct = Math.min(
                    100,
                    Math.round(
                      (goal.current_count / Math.max(1, goal.target_count)) *
                        100
                    )
                  );

                  return (
                    <div
                      key={`goal:${goal.id}`}
                      className={`rounded-lg border p-3 transition-colors ${
                        goal.completed
                          ? "bg-ui-inset/60 border-ui-subtle opacity-70"
                          : openToday
                            ? "bg-ui-inset border-ui-gold-border"
                            : "bg-ui-inset border-ui-subtle"
                      }`}
                    >
                      <div className="flex items-start justify-between gap-2">
                        <div className="flex items-start gap-2 min-w-0">
                          <button
                            type="button"
                            disabled={busy}
                            onClick={() =>
                              void runGoalAction(goal.id, () =>
                                onUpdateGoal(goal.id, {
                                  completed: !goal.completed,
                                })
                              )
                            }
                            title={
                              goal.completed
                                ? "Mark incomplete"
                                : "Mark completed"
                            }
                            className={`mt-0.5 flex h-4 w-4 shrink-0 items-center justify-center rounded border transition-colors ${
                              goal.completed
                                ? "bg-emerald-500 border-emerald-400 text-ui-gold-ink"
                                : "bg-ui-card border-ui-strong hover:border-[#D4AF37]"
                            }`}
                          >
                            {goal.completed && (
                              <Check className="w-3 h-3 stroke-[3]" />
                            )}
                          </button>

                          <div className="min-w-0">
                            <div className="flex flex-wrap items-center gap-1.5">
                              <span
                                className={`text-xs font-semibold ${
                                  goal.completed
                                    ? "line-through text-ui-secondary"
                                    : "text-ui-primary"
                                }`}
                              >
                                {goal.target_name}
                              </span>
                              <span className="rounded px-1.5 py-0.5 text-[10px] font-medium uppercase bg-ui-card border border-ui-subtle text-ui-secondary">
                                {goal.goal_type}
                              </span>
                              <span className="rounded px-1.5 py-0.5 text-[10px] font-medium bg-ui-card border border-ui-subtle text-ui-secondary tabular-nums">
                                P{goal.priority}
                              </span>
                              {openToday && (
                                <span className="rounded px-1.5 py-0.5 text-[10px] font-semibold bg-emerald-500/15 border border-emerald-500/30 text-emerald-700 dark:text-emerald-300">
                                  Open Today
                                </span>
                              )}
                            </div>
                            <div className="mt-0.5 text-[11px] text-ui-secondary">
                              {goal.material_name} · {goal.domain_name}
                            </div>
                            <div className="mt-0.5 text-[10px] text-ui-muted">
                              Days:{" "}
                              {goal.open_days
                                .map((d) => SHORT_DAY[d])
                                .join(", ")}
                            </div>
                            {goal.notes && (
                              <p className="mt-1 text-[11px] italic text-ui-secondary">
                                {goal.notes}
                              </p>
                            )}
                          </div>
                        </div>

                        <button
                          type="button"
                          disabled={busy}
                          onClick={() =>
                            void runGoalAction(goal.id, () =>
                              onDeleteGoal(goal.id)
                            )
                          }
                          aria-label={`Delete ${goal.target_name} goal`}
                          className="shrink-0 rounded p-1 text-ui-muted hover:text-rose-400 hover:bg-rose-500/10 transition-colors"
                        >
                          <Trash2 className="w-3.5 h-3.5" />
                        </button>
                      </div>

                      {/* Progress & +/- controls */}
                      <div className="mt-2.5 flex items-center gap-2">
                        <div className="flex-1 h-1.5 overflow-hidden rounded-full bg-ui-inset">
                          <div
                            className={`h-full rounded-full transition-all ${
                              goal.completed ? "bg-emerald-400" : "bg-ui-gold"
                            }`}
                            style={{ width: `${pct}%` }}
                          />
                        </div>
                        <div className="flex items-center gap-1 shrink-0 tabular-nums">
                          <button
                            type="button"
                            disabled={busy || goal.current_count <= 0}
                            onClick={() =>
                              void runGoalAction(goal.id, () =>
                                onUpdateGoal(goal.id, {
                                  current_count: Math.max(
                                    0,
                                    goal.current_count - 1
                                  ),
                                })
                              )
                            }
                            aria-label="Decrement goal count"
                            className="flex h-5 w-5 items-center justify-center rounded bg-ui-card border border-ui-subtle text-ui-secondary hover:border-[#D4AF37] disabled:opacity-40"
                          >
                            <Minus className="w-3 h-3" />
                          </button>
                          <span className="min-w-[44px] text-center text-[11px] font-semibold text-ui-primary">
                            {goal.current_count}/{goal.target_count}
                          </span>
                          <button
                            type="button"
                            disabled={busy}
                            onClick={() =>
                              void runGoalAction(goal.id, () =>
                                onUpdateGoal(goal.id, {
                                  current_count: goal.current_count + 1,
                                })
                              )
                            }
                            aria-label="Increment goal count"
                            className="flex h-5 w-5 items-center justify-center rounded bg-ui-card border border-ui-subtle text-ui-secondary hover:border-[#D4AF37] disabled:opacity-40"
                          >
                            <Plus className="w-3 h-3" />
                          </button>
                        </div>
                      </div>
                    </div>
                  );
                })}
            </div>
          );
        })()}
      </div>
    </div>
  );
}
