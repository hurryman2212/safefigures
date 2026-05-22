"""Geometry primitives used by layout, routing, and validation."""

from __future__ import annotations

from dataclasses import dataclass
from math import isclose
from typing import Iterable

EPSILON = 1e-6


@dataclass(frozen=True)
class Point:
    x: float
    y: float

    def __eq__(self, other) -> bool:
        point = getattr(other, "point", other)
        if not isinstance(point, Point):
            return NotImplemented
        return self.x == point.x and self.y == point.y

    def moved(self, dx: float = 0.0, dy: float = 0.0) -> "Point":
        return Point(self.x + dx, self.y + dy)


@dataclass(frozen=True)
class BBox:
    x: float
    y: float
    width: float
    height: float

    def __post_init__(self) -> None:
        if self.width < 0 or self.height < 0:
            raise ValueError("BBox width and height must be non-negative")

    @property
    def left(self) -> float:
        return self.x

    @property
    def right(self) -> float:
        return self.x + self.width

    @property
    def bottom(self) -> float:
        return self.y

    @property
    def top(self) -> float:
        return self.y + self.height

    @property
    def center(self) -> Point:
        return Point(self.x + self.width / 2.0, self.y + self.height / 2.0)

    def inflated(self, amount: float) -> "BBox":
        return BBox(
            self.x - amount,
            self.y - amount,
            self.width + 2.0 * amount,
            self.height + 2.0 * amount,
        )

    def contains_point(self, point: Point, *, tolerance: float = EPSILON) -> bool:
        return (
            self.left - tolerance <= point.x <= self.right + tolerance
            and self.bottom - tolerance <= point.y <= self.top + tolerance
        )

    def contains_bbox(self, other: "BBox", *, tolerance: float = EPSILON) -> bool:
        return (
            self.left - tolerance <= other.left
            and self.right + tolerance >= other.right
            and self.bottom - tolerance <= other.bottom
            and self.top + tolerance >= other.top
        )

    def intersects(self, other: "BBox", *, tolerance: float = EPSILON) -> bool:
        return not (
            self.right <= other.left + tolerance
            or self.left >= other.right - tolerance
            or self.top <= other.bottom + tolerance
            or self.bottom >= other.top - tolerance
        )

    def touches_or_intersects(
        self, other: "BBox", *, tolerance: float = EPSILON
    ) -> bool:
        return not (
            self.right < other.left - tolerance
            or self.left > other.right + tolerance
            or self.top < other.bottom - tolerance
            or self.bottom > other.top + tolerance
        )

    def boundary_point(self, side: str) -> Point:
        return self.boundary_point_at(side, 0.5)

    def boundary_point_at(self, side: str, fraction: float) -> Point:
        if not 0.0 <= fraction <= 1.0:
            raise ValueError("boundary point fraction must be in the 0..1 range")
        if side == "left":
            return Point(self.left, self.bottom + self.height * fraction)
        if side == "right":
            return Point(self.right, self.bottom + self.height * fraction)
        if side == "bottom":
            return Point(self.left + self.width * fraction, self.bottom)
        if side == "top":
            return Point(self.left + self.width * fraction, self.top)
        raise ValueError(f"unknown side: {side!r}")


def bbox_around_points(points: Iterable[Point]) -> BBox:
    points = list(points)
    if not points:
        raise ValueError("at least one point is required")
    min_x = min(point.x for point in points)
    max_x = max(point.x for point in points)
    min_y = min(point.y for point in points)
    max_y = max(point.y for point in points)
    return BBox(min_x, min_y, max_x - min_x, max_y - min_y)


def segment_bbox(a: Point, b: Point) -> BBox:
    min_x = min(a.x, b.x)
    min_y = min(a.y, b.y)
    return BBox(min_x, min_y, abs(a.x - b.x), abs(a.y - b.y))


def segment_intersects_bbox(
    a: Point, b: Point, box: BBox, *, tolerance: float = EPSILON
) -> bool:
    """Return true when a horizontal, vertical, or diagonal segment crosses a box."""

    if not segment_bbox(a, b).touches_or_intersects(box, tolerance=tolerance):
        return False

    if isclose(a.x, b.x, abs_tol=tolerance):
        x = a.x
        return (
            box.left - tolerance <= x <= box.right + tolerance
            and max(min(a.y, b.y), box.bottom)
            <= min(max(a.y, b.y), box.top) + tolerance
        )

    if isclose(a.y, b.y, abs_tol=tolerance):
        y = a.y
        return (
            box.bottom - tolerance <= y <= box.top + tolerance
            and max(min(a.x, b.x), box.left)
            <= min(max(a.x, b.x), box.right) + tolerance
        )

    # General segment-box test. This is mostly used by validation and arrowheads;
    # routing produces orthogonal segments.
    corners = [
        Point(box.left, box.bottom),
        Point(box.right, box.bottom),
        Point(box.right, box.top),
        Point(box.left, box.top),
    ]
    edges = list(zip(corners, corners[1:] + corners[:1]))
    return (
        box.contains_point(a)
        or box.contains_point(b)
        or any(segments_intersect(a, b, c, d, tolerance=tolerance) for c, d in edges)
    )


def segments_intersect(
    a: Point,
    b: Point,
    c: Point,
    d: Point,
    *,
    tolerance: float = EPSILON,
    allow_touching: bool = True,
) -> bool:
    """Return true if two closed line segments intersect."""

    def orientation(p: Point, q: Point, r: Point) -> float:
        return (q.y - p.y) * (r.x - q.x) - (q.x - p.x) * (r.y - q.y)

    def on_segment(p: Point, q: Point, r: Point) -> bool:
        return (
            min(p.x, r.x) - tolerance <= q.x <= max(p.x, r.x) + tolerance
            and min(p.y, r.y) - tolerance <= q.y <= max(p.y, r.y) + tolerance
        )

    o1 = orientation(a, b, c)
    o2 = orientation(a, b, d)
    o3 = orientation(c, d, a)
    o4 = orientation(c, d, b)

    if o1 * o2 < -tolerance and o3 * o4 < -tolerance:
        return True

    touches = (
        abs(o1) <= tolerance
        and on_segment(a, c, b)
        or abs(o2) <= tolerance
        and on_segment(a, d, b)
        or abs(o3) <= tolerance
        and on_segment(c, a, d)
        or abs(o4) <= tolerance
        and on_segment(c, b, d)
    )
    return touches if allow_touching else False


def same_point(a: Point, b: Point, *, tolerance: float = EPSILON) -> bool:
    return abs(a.x - b.x) <= tolerance and abs(a.y - b.y) <= tolerance
