"""High-level layout helpers."""

from __future__ import annotations

from dataclasses import dataclass

from safefigures.errors import LayoutError
from safefigures.geometry import BBox


@dataclass(frozen=True)
class GridLayout:
    figure: object
    rows: int
    cols: int
    bounds: BBox
    gap_x: float
    gap_y: float

    def __post_init__(self) -> None:
        if self.rows <= 0 or self.cols <= 0:
            raise LayoutError("grid rows and columns must be positive")
        available_width = self.bounds.width - self.gap_x * (self.cols - 1)
        available_height = self.bounds.height - self.gap_y * (self.rows - 1)
        if available_width <= 0 or available_height <= 0:
            raise LayoutError("grid gaps leave no usable cell area")

    @property
    def cell_width(self) -> float:
        return (self.bounds.width - self.gap_x * (self.cols - 1)) / self.cols

    @property
    def cell_height(self) -> float:
        return (self.bounds.height - self.gap_y * (self.rows - 1)) / self.rows

    def cell(self, row: int, col: int) -> BBox:
        if row < 0 or row >= self.rows or col < 0 or col >= self.cols:
            raise LayoutError(
                f"grid cell ({row}, {col}) is outside {self.rows}x{self.cols}"
            )
        x = self.bounds.left + col * (self.cell_width + self.gap_x)
        top = self.bounds.top - row * (self.cell_height + self.gap_y)
        return BBox(x, top - self.cell_height, self.cell_width, self.cell_height)

    def node(self, row: int, col: int, text: str, **kwargs):
        cell = self.cell(row, col)
        return self.figure.node_in(cell, text, **kwargs)
