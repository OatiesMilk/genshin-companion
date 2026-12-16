from __future__ import annotations

import re

from app.schemas.artifacts import (
    ArtifactScanResponse,
    ArtifactSlot,
    GoodArtifact,
    GoodExportResponse,
    GoodSubstat,
)

SLOT_LABELS: dict[ArtifactSlot, str] = {
    "flower": "Flower of Life",
    "plume": "Plume of Death",
    "sands": "Sands of Eon",
    "goblet": "Goblet of Eonothem",
    "circlet": "Circlet of Logos",
}

STAT_KEY_TO_MAIN_LABEL: dict[str, str] = {
    "hp": "HP",
    "hp_": "HP%",
    "atk": "ATK",
    "atk_": "ATK%",
    "def": "DEF",
    "def_": "DEF%",
    "eleMas": "Elemental Mastery",
    "enerRech_": "Energy Recharge%",
    "critRate_": "CRIT Rate%",
    "critDMG_": "CRIT DMG%",
    "heal_": "Healing Bonus%",
    "pyro_dmg_": "Pyro DMG Bonus%",
    "hydro_dmg_": "Hydro DMG Bonus%",
    "electro_dmg_": "Electro DMG Bonus%",
    "cryo_dmg_": "Cryo DMG Bonus%",
    "dendro_dmg_": "Dendro DMG Bonus%",
    "anemo_dmg_": "Anemo DMG Bonus%",
    "geo_dmg_": "Geo DMG Bonus%",
    "physical_dmg_": "Physical DMG Bonus%",
}

STAT_KEY_TO_SUBSTAT_LABEL: dict[str, str] = {
    "hp": "HP",
    "hp_": "HP%",
    "atk": "ATK",
    "atk_": "ATK%",
    "def": "DEF",
    "def_": "DEF%",
    "eleMas": "Elemental Mastery",
    "enerRech_": "Energy Recharge",
    "critRate_": "CRIT Rate",
    "critDMG_": "CRIT DMG",
}

PERCENT_STAT_KEYS: frozenset[str] = frozenset(
    {
        "hp_",
        "atk_",
        "def_",
        "enerRech_",
        "critRate_",
        "critDMG_",
        "heal_",
        "pyro_dmg_",
        "hydro_dmg_",
        "electro_dmg_",
        "cryo_dmg_",
        "dendro_dmg_",
        "anemo_dmg_",
        "geo_dmg_",
        "physical_dmg_",
    }
)

# Canonical GOOD v2 setKey mapping for 5★ and common 4★ Genshin Impact artifact sets
ARTIFACT_SET_KEY_MAP: dict[str, str] = {
    # 5-Star Sets
    "Gladiator's Finale": "GladiatorsFinale",
    "Wanderer's Troupe": "WanderersTroupe",
    "Noblesse Oblige": "NoblesseOblige",
    "Bloodstained Chivalry": "BloodstainedChivalry",
    "Maiden Beloved": "MaidenBeloved",
    "Viridescent Venerer": "ViridescentVenerer",
    "Archaic Petra": "ArchaicPetra",
    "Retracing Bolide": "RetracingBolide",
    "Thundering Fury": "ThunderingFury",
    "Thundersoother": "Thundersoother",
    "Crimson Witch of Flames": "CrimsonWitchOfFlames",
    "Lavawalker": "Lavawalker",
    "Blizzard Strayer": "BlizzardStrayer",
    "Heart of Depth": "HeartOfDepth",
    "Tenacity of the Millelith": "TenacityOfTheMillelith",
    "Pale Flame": "PaleFlame",
    "Shimenawa's Reminiscence": "ShimenawasReminiscence",
    "Emblem of Severed Fate": "EmblemOfSeveredFate",
    "Husk of Opulent Dreams": "HuskOfOpulentDreams",
    "Ocean-Hued Clam": "OceanHuedClam",
    "Vermillion Hereafter": "VermillionHereafter",
    "Echoes of an Offering": "EchoesOfAnOffering",
    "Deepwood Memories": "DeepwoodMemories",
    "Gilded Dreams": "GildedDreams",
    "Desert Pavilion Chronicle": "DesertPavilionChronicle",
    "Flower of Paradise Lost": "FlowerOfParadiseLost",
    "Nymph's Dream": "NymphsDream",
    "Vourukasha's Glow": "VourukashasGlow",
    "Marechaussee Hunter": "MarechausseeHunter",
    "Golden Troupe": "GoldenTroupe",
    "Song of Days Past": "SongOfDaysPast",
    "Nighttime Whispers in the Echoing Woods": "NighttimeWhispersInTheEchoingWoods",
    "Fragment of Harmonic Whimsy": "FragmentOfHarmonicWhimsy",
    "Unfinished Reverie": "UnfinishedReverie",
    "Scroll of the Hero of Cinder City": "ScrollOfTheHeroOfCinderCity",
    "Obsidian Codex": "ObsidianCodex",
    "Long Night's Oath": "LongNightsOath",
    "Finale of the Deep Galleries": "FinaleOfTheDeepGalleries",
    "Night of the Sky's Unveiling": "NightOfTheSkysUnveiling",
    "Silken Moon's Serenade": "SilkenMoonsSerenade",
    "Aubade of Morningstar and Moon": "AubadeOfMorningstarAndMoon",
    "A Day Carved From Rising Winds": "ADayCarvedFromRisingWinds",
    "Disenchantment in Deep Shadow": "DisenchantmentInDeepShadow",
    "Celestial Gift": "CelestialGift",
    "Heart of the Furnace": "HeartOfTheFurnace",
    "Scarlet Proof": "ScarletProof",
    "Empyrean Sojourn": "EmpyreanSojourn",
    "Epochal Advent": "EpochalAdvent",
    # Common 4-Star Sets
    "Instructor": "Instructor",
    "The Exile": "TheExile",
    "Berserker": "Berserker",
    "Brave Heart": "BraveHeart",
    "Resolution of Sojourner": "ResolutionOfSojourner",
    "Defender's Will": "DefendersWill",
    "Martial Artist": "MartialArtist",
    "Gambler": "Gambler",
    "Scholar": "Scholar",
    "Tiny Miracle": "TinyMiracle",
    "Prayers for Illumination": "PrayersForIllumination",
    "Prayers for Destiny": "PrayersForDestiny",
    "Prayers for Wisdom": "PrayersForWisdom",
    "Prayers to Springtime": "PrayersToSpringtime",
    # 1-Star to 3-Star Sets
    "Adventurer": "Adventurer",
    "Lucky Dog": "LuckyDog",
    "Traveling Doctor": "TravelingDoctor",
    "Initiate": "Initiate",
}

_SET_NAME_BY_FOLDED: dict[str, str] = {
    re.sub(r"[^a-z0-9]", "", name.lower()): name for name in ARTIFACT_SET_KEY_MAP
}


def canonicalize_set_name(raw_name: str) -> str | None:
    """Resolve exact/punctuation-insensitive match against known artifact set names."""
    folded = re.sub(r"[^a-z0-9]", "", raw_name.lower())
    return _SET_NAME_BY_FOLDED.get(folded)


def to_good_set_key(set_name: str) -> str:
    """Convert an English Genshin artifact set name to its canonical GOOD v2 setKey."""
    cleaned = set_name.strip()
    if cleaned in ARTIFACT_SET_KEY_MAP:
        return ARTIFACT_SET_KEY_MAP[cleaned]

    matched = canonicalize_set_name(cleaned)
    if matched is not None:
        return ARTIFACT_SET_KEY_MAP[matched]

    # Deterministic PascalCase fallback (strips apostrophes, hyphens, and punctuation)
    no_apos = cleaned.replace("'", "").replace("’", "")
    tokens = re.findall(r"[A-Za-z0-9]+", no_apos)
    if not tokens:
        return "UnknownArtifactSet"
    return "".join(token[0].upper() + token[1:] for token in tokens)


def is_percent_stat(stat_key: str) -> bool:
    return stat_key in PERCENT_STAT_KEYS


def artifact_to_good(artifact: ArtifactScanResponse) -> GoodArtifact:
    return GoodArtifact(
        setKey=artifact.set_key or to_good_set_key(artifact.set),
        slotKey=artifact.slot,
        level=artifact.level,
        rarity=artifact.rarity,
        mainStatKey=artifact.main_stat_key,
        location="",
        lock=False,
        substats=[GoodSubstat(key=sub.key, value=sub.value) for sub in artifact.substats],
    )


def build_good_export(artifacts: list[ArtifactScanResponse]) -> GoodExportResponse:
    return GoodExportResponse(
        artifacts=[artifact_to_good(item) for item in artifacts],
    )
