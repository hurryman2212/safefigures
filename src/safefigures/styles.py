"""Styling primitives."""

from __future__ import annotations

import re

from dataclasses import dataclass


@dataclass(frozen=True)
class Color:
    """RGB color with values in the 0..1 range."""

    r: float
    g: float
    b: float

    @classmethod
    def from_hex(cls, value: str) -> "Color":
        value = value.strip()
        if value.startswith("#"):
            value = value[1:]
        if len(value) == 3:
            value = "".join(channel * 2 for channel in value)
        if len(value) != 6:
            raise ValueError("hex colors must have three or six digits")
        return cls(
            int(value[0:2], 16) / 255.0,
            int(value[2:4], 16) / 255.0,
            int(value[4:6], 16) / 255.0,
        )


def color(value: Color | str) -> Color:
    if isinstance(value, Color):
        return value
    value = value.strip()
    named = {
        "black": "#000000",
        "white": "#ffffff",
        "red": "#ff0000",
        "green": "#008000",
        "blue": "#0000ff",
        "teal": "#008080",
        "cyan": "#00ffff",
        "magenta": "#ff00ff",
        "yellow": "#ffff00",
        "orange": "#ffa500",
        "purple": "#800080",
        "gray": "#808080",
        "grey": "#808080",
    }
    if value.lower() in named:
        return Color.from_hex(named[value.lower()])
    rgb_match = re.fullmatch(
        r"rgba?\(\s*([0-9]{1,3})\s*,\s*([0-9]{1,3})\s*,\s*([0-9]{1,3})(?:\s*,\s*[^)]+)?\s*\)",
        value,
        flags=re.IGNORECASE,
    )
    if rgb_match:
        channels = [
            max(0, min(255, int(channel))) / 255.0 for channel in rgb_match.groups()
        ]
        return Color(*channels)
    return Color.from_hex(value)


@dataclass(frozen=True)
class TextStyle:
    font: str = "Helvetica"
    size: float = 9.0
    leading: float | None = None
    color: Color | str = "#111827"

    @property
    def line_height(self) -> float:
        return self.leading if self.leading is not None else self.size * 1.2


@dataclass(frozen=True)
class BoxStyle:
    fill: Color | str | None = "#ffffff"
    stroke: Color | str | None = "#111827"
    background: bool = True
    outline: bool = True
    stroke_width: float = 1.0
    radius: float = 3.0
    shape: str = "rectangle"
    shape_inset: float = 14.0
    burst_points: int = 12
    burst_inner_ratio: float = 0.68
    padding_x: float = 8.0
    padding_y: float = 6.0
    min_width: float = 64.0
    min_height: float = 30.0


@dataclass(frozen=True)
class ArrowStyle:
    stroke: Color | str = "#111827"
    stroke_width: float = 1.1
    head_length: float = 7.0
    head_width: float = 5.0
    dash: tuple[float, ...] | None = None
    label_fill: Color | str = "#ffffff"
    label_padding_x: float = 3.5
    label_padding_y: float = 2.0
