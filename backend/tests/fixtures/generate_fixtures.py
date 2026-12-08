from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

FIXTURES_DIR = Path(__file__).resolve().parent

FONT_CANDIDATES_REGULAR = (
    r"C:\Windows\Fonts\segoeui.ttf",
    r"C:\Windows\Fonts\arial.ttf",
    r"C:\Windows\Fonts\tahoma.ttf",
)
FONT_CANDIDATES_BOLD = (
    r"C:\Windows\Fonts\segoeuib.ttf",
    r"C:\Windows\Fonts\arialbd.ttf",
    r"C:\Windows\Fonts\tahomabd.ttf",
)


@dataclass(frozen=True)
class ArtifactFixtureSpec:
    filename: str
    width: int
    height: int
    piece_name: str
    slot_label: str
    main_stat_label: str
    main_stat_value: str
    rarity: int
    level: int
    substats: tuple[str, ...]
    set_name: str
    two_piece_text: str
    four_piece_text: str = ""
    full_frame_16_9: bool = True


def _load_font(size: int, *, bold: bool = False) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    candidates = FONT_CANDIDATES_BOLD if bold else FONT_CANDIDATES_REGULAR
    for path_str in candidates:
        path = Path(path_str)
        if path.exists():
            return ImageFont.truetype(str(path), size=size)
    return ImageFont.load_default()


def _draw_star(
    draw: ImageDraw.ImageDraw,
    cx: float,
    cy: float,
    outer_r: float,
    inner_r: float,
    fill: tuple[int, int, int],
) -> None:
    points: list[tuple[float, float]] = []
    for idx in range(10):
        angle = -math.pi / 2 + idx * (math.pi / 5)
        radius = outer_r if idx % 2 == 0 else inner_r
        points.append((cx + math.cos(angle) * radius, cy + math.sin(angle) * radius))
    draw.polygon(points, fill=fill)


def render_artifact_card_image(
    *,
    width: int,
    height: int,
    piece_name: str,
    slot_label: str,
    main_stat_label: str,
    main_stat_value: str,
    rarity: int = 5,
    level: int = 20,
    substats: Sequence[str] = (),
    set_name: str = "Emblem of Severed Fate",
    two_piece_text: str = "2-Piece Set: Energy Recharge +20%.",
    four_piece_text: str = "",
    full_frame_16_9: bool = True,
) -> Image.Image:
    """Render a deterministic dark/slate English Genshin-style artifact card PNG."""
    img = Image.new("RGB", (width, height), (20, 26, 38))
    draw = ImageDraw.Draw(img)

    if full_frame_16_9:
        # Subtle non-text backdrop rectangles on the left inventory grid
        for row in range(4):
            for col in range(5):
                bx0 = int(width * 0.05) + col * int(width * 0.105)
                by0 = int(height * 0.10) + row * int(height * 0.19)
                bx1 = bx0 + int(width * 0.088)
                by1 = by0 + int(height * 0.16)
                draw.rounded_rectangle(
                    (bx0, by0, bx1, by1),
                    radius=max(6, int(width * 0.005)),
                    fill=(29, 38, 56),
                    outline=(48, 61, 88),
                    width=2,
                )

        crop_x0 = int(round(width * 0.63))
        crop_y0 = int(round(height * 0.08))
        crop_x1 = int(round(width * 0.97))
        crop_y1 = int(round(height * 0.86))
        card_x0 = crop_x0 + 8
        card_y0 = crop_y0 + 8
        card_x1 = crop_x1 - 8
        card_y1 = crop_y1 - 8
    else:
        card_x0 = 12
        card_y0 = 12
        card_x1 = width - 12
        card_y1 = height - 12

    card_h = card_y1 - card_y0
    scale = card_h / 820.0

    # Card container
    draw.rounded_rectangle(
        (card_x0, card_y0, card_x1, card_y1),
        radius=max(8, int(12 * scale)),
        fill=(32, 41, 59),
        outline=(84, 99, 128),
        width=max(2, int(2 * scale)),
    )

    # Top header band (amber/gold for 5*, purple for 4*, blue for 3*)
    header_h = int(card_h * 0.31)
    if rarity >= 5:
        header_bg = (128, 82, 39)
        title_bg = (158, 102, 46)
    elif rarity == 4:
        header_bg = (92, 68, 126)
        title_bg = (114, 84, 154)
    else:
        header_bg = (52, 88, 124)
        title_bg = (66, 110, 152)

    title_h = int(58 * scale)
    draw.rectangle(
        (card_x0 + 2, card_y0 + 2, card_x1 - 2, card_y0 + title_h),
        fill=title_bg,
    )
    draw.rectangle(
        (card_x0 + 2, card_y0 + title_h, card_x1 - 2, card_y0 + header_h),
        fill=header_bg,
    )

    pad_x = card_x0 + int(28 * scale)
    font_title = _load_font(max(18, int(30 * scale)), bold=True)
    font_slot = _load_font(max(14, int(22 * scale)), bold=False)
    font_main_label = _load_font(max(14, int(21 * scale)), bold=False)
    font_main_val = _load_font(max(24, int(42 * scale)), bold=True)
    font_level = _load_font(max(16, int(23 * scale)), bold=True)
    font_sub = _load_font(max(16, int(24 * scale)), bold=False)
    font_set = _load_font(max(15, int(23 * scale)), bold=True)
    font_bonus = _load_font(max(13, int(19 * scale)), bold=False)

    # Piece name
    draw.text((pad_x, card_y0 + int(12 * scale)), piece_name, font=font_title, fill=(248, 250, 252))

    # Slot label
    slot_y = card_y0 + title_h + int(16 * scale)
    draw.text((pad_x, slot_y), slot_label, font=font_slot, fill=(241, 245, 249))

    # Main stat label + value
    main_label_y = slot_y + int(48 * scale)
    draw.text((pad_x, main_label_y), main_stat_label, font=font_main_label, fill=(226, 214, 198))

    main_val_y = main_label_y + int(30 * scale)
    draw.text((pad_x, main_val_y), main_stat_value, font=font_main_val, fill=(255, 255, 255))

    # Stars row (drawn gold polygons so RapidOCR never sees missing tofu glyphs)
    star_y = card_y0 + header_h - int(22 * scale)
    star_r = 11.0 * scale
    for s_idx in range(max(1, min(5, rarity))):
        _draw_star(
            draw,
            pad_x + star_r + s_idx * (28.0 * scale),
            star_y,
            outer_r=star_r,
            inner_r=star_r * 0.45,
            fill=(255, 204, 50),
        )

    # Body section
    body_y = card_y0 + header_h + int(22 * scale)
    badge_w = int(76 * scale)
    badge_h = int(34 * scale)
    draw.rounded_rectangle(
        (pad_x, body_y, pad_x + badge_w, body_y + badge_h),
        radius=max(4, int(6 * scale)),
        fill=(15, 23, 42),
        outline=(71, 85, 105),
        width=1,
    )
    draw.text(
        (pad_x + int(14 * scale), body_y + int(4 * scale)),
        f"+{level}",
        font=font_level,
        fill=(248, 250, 252),
    )

    # Substats
    sub_y = body_y + badge_h + int(24 * scale)
    line_step = int(40 * scale)
    for idx, sub_line in enumerate(substats):
        draw.text(
            (pad_x + int(8 * scale), sub_y + idx * line_step),
            f"• {sub_line}",
            font=font_sub,
            fill=(241, 245, 249),
        )

    # Set name & bonus lines
    set_y = sub_y + max(len(substats), 1) * line_step + int(24 * scale)
    draw.text((pad_x, set_y), f"{set_name}:", font=font_set, fill=(110, 231, 183))

    bonus_y = set_y + int(36 * scale)
    if two_piece_text:
        draw.text(
            (pad_x + int(6 * scale), bonus_y),
            two_piece_text,
            font=font_bonus,
            fill=(165, 180, 200),
        )
        bonus_y += int(30 * scale)
    if four_piece_text:
        # Wrap gently onto 2 lines if needed
        max_chars = 42
        if len(four_piece_text) > max_chars:
            split_at = four_piece_text.rfind(" ", 0, max_chars)
            if split_at <= 0:
                split_at = max_chars
            line1 = four_piece_text[:split_at].strip()
            line2 = four_piece_text[split_at:].strip()
            draw.text(
                (pad_x + int(6 * scale), bonus_y),
                line1,
                font=font_bonus,
                fill=(165, 180, 200),
            )
            draw.text(
                (pad_x + int(6 * scale), bonus_y + int(26 * scale)),
                line2,
                font=font_bonus,
                fill=(165, 180, 200),
            )
        else:
            draw.text(
                (pad_x + int(6 * scale), bonus_y),
                four_piece_text,
                font=font_bonus,
                fill=(165, 180, 200),
            )

    return img


DEFAULT_FIXTURES: tuple[ArtifactFixtureSpec, ...] = (
    ArtifactFixtureSpec(
        filename="artifact_1080p_emblem_sands_20.png",
        width=1920,
        height=1080,
        piece_name="Storm Cage",
        slot_label="Sands of Eon",
        main_stat_label="Energy Recharge",
        main_stat_value="51.8%",
        rarity=5,
        level=20,
        substats=(
            "CRIT Rate+10.5%",
            "CRIT DMG+21.0%",
            "HP+1,046",
            "ATK+5.3%",
        ),
        set_name="Emblem of Severed Fate",
        two_piece_text="2-Piece Set: Energy Recharge +20%.",
        four_piece_text="4-Piece Set: Increases Elemental Burst DMG by 25% of Energy Recharge.",
        full_frame_16_9=True,
    ),
    ArtifactFixtureSpec(
        filename="artifact_1440p_crimson_goblet_20.png",
        width=2560,
        height=1440,
        piece_name="Witch's Heart Flames",
        slot_label="Goblet of Eonothem",
        main_stat_label="Pyro DMG Bonus",
        main_stat_value="46.6%",
        rarity=5,
        level=20,
        substats=(
            "CRIT Rate+7.0%",
            "CRIT DMG+20.2%",
            "Elemental Mastery+42",
            "ATK+19",
        ),
        set_name="Crimson Witch of Flames",
        two_piece_text="2-Piece Set: Pyro DMG Bonus +15%.",
        four_piece_text="4-Piece Set: Increases Overloaded and Burning DMG by 40%.",
        full_frame_16_9=True,
    ),
    ArtifactFixtureSpec(
        filename="artifact_1080p_flower_20.png",
        width=1920,
        height=1080,
        piece_name="Gladiator's Nostalgia",
        slot_label="Flower of Life",
        main_stat_label="HP",
        main_stat_value="4,780",
        rarity=5,
        level=20,
        substats=(
            "CRIT Rate+10.1%",
            "CRIT DMG+14.0%",
            "HP+5.8%",
            "DEF+21",
        ),
        set_name="Gladiator's Finale",
        two_piece_text="2-Piece Set: ATK +18%.",
        four_piece_text="4-Piece Set: Normal Attack DMG +35% for Sword, Claymore, Polearm.",
        full_frame_16_9=True,
    ),
    ArtifactFixtureSpec(
        filename="artifact_1080p_golden_sands_0.png",
        width=1920,
        height=1080,
        piece_name="Golden Era's Prelude",
        slot_label="Sands of Eon",
        main_stat_label="ATK",
        main_stat_value="7.0%",
        rarity=5,
        level=0,
        substats=(
            "CRIT Rate+3.9%",
            "CRIT DMG+7.0%",
            "Energy Recharge+5.8%",
        ),
        set_name="Golden Troupe",
        two_piece_text="2-Piece Set: Increases Elemental Skill DMG by 20%.",
        four_piece_text="4-Piece Set: Increases Elemental Skill DMG by 25%.",
        full_frame_16_9=True,
    ),
    ArtifactFixtureSpec(
        filename="artifact_cropped_circlet_4.png",
        width=650,
        height=840,
        piece_name="Veteran's Visage",
        slot_label="Circlet of Logos",
        main_stat_label="CRIT DMG",
        main_stat_value="21.6%",
        rarity=5,
        level=4,
        substats=(
            "CRIT Rate+3.5%",
            "HP+5.3%",
            "Energy Recharge+5.8%",
            "Elemental Mastery+21",
        ),
        set_name="Marechaussee Hunter",
        two_piece_text="2-Piece Set: Normal and Charged Attack DMG +15%.",
        four_piece_text="4-Piece Set: When current HP increases or decreases, CRIT Rate +12%.",
        full_frame_16_9=False,
    ),
    ArtifactFixtureSpec(
        filename="artifact_cropped_plume_12.png",
        width=650,
        height=840,
        piece_name="Sundered Feather",
        slot_label="Plume of Death",
        main_stat_label="ATK",
        main_stat_value="205",
        rarity=5,
        level=12,
        substats=(
            "CRIT Rate+6.6%",
            "CRIT DMG+13.2%",
            "Energy Recharge+11.0%",
            "HP+269",
        ),
        set_name="Emblem of Severed Fate",
        two_piece_text="2-Piece Set: Energy Recharge +20%.",
        four_piece_text="4-Piece Set: Increases Elemental Burst DMG by 25% of Energy Recharge.",
        full_frame_16_9=False,
    ),
)


def generate_all_fixtures(output_dir: Path = FIXTURES_DIR) -> list[Path]:
    output_dir.mkdir(parents=True, exist_ok=True)
    generated: list[Path] = []
    for spec in DEFAULT_FIXTURES:
        img = render_artifact_card_image(
            width=spec.width,
            height=spec.height,
            piece_name=spec.piece_name,
            slot_label=spec.slot_label,
            main_stat_label=spec.main_stat_label,
            main_stat_value=spec.main_stat_value,
            rarity=spec.rarity,
            level=spec.level,
            substats=spec.substats,
            set_name=spec.set_name,
            two_piece_text=spec.two_piece_text,
            four_piece_text=spec.four_piece_text,
            full_frame_16_9=spec.full_frame_16_9,
        )
        out_path = output_dir / spec.filename
        img.save(out_path, format="PNG")
        generated.append(out_path)
    return generated


if __name__ == "__main__":
    paths = generate_all_fixtures()
    for p in paths:
        print(f"Generated {p}")
