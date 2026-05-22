"""Public model objects returned by the API."""

from __future__ import annotations

from dataclasses import dataclass, field
from math import sqrt

from safefigures.geometry import BBox, Point
from safefigures.styles import ArrowStyle, BoxStyle, TextStyle
from safefigures.text import TextBlock, text_block_bbox

ANCHOR_FRACTIONS = (0.0, 0.25, 0.5, 0.75, 1.0)
INTERIOR_ANCHOR_FRACTIONS = (0.25, 0.5, 0.75)


@dataclass
class Panel:
    id: str
    bbox: BBox
    style: BoxStyle


@dataclass
class Label:
    id: str
    text: str
    bbox: BBox
    text_block: TextBlock
    text_style: TextStyle
    align: str = "center"
    valign: str = "middle"

    @property
    def text_bbox(self) -> BBox:
        return text_block_bbox(
            self.text_block,
            self.text_style,
            self.bbox,
            align=self.align,
            valign=self.valign,
        )


@dataclass(frozen=True)
class CompartmentSpec:
    text: str
    height: float | None = None
    style: BoxStyle | None = None
    text_style: TextStyle | None = None
    text_align: str = "center"
    text_valign: str = "middle"
    rich_text: bool = False


@dataclass
class Compartment:
    text: str
    bbox: BBox
    text_block: TextBlock
    style: BoxStyle
    text_style: TextStyle
    text_align: str = "center"
    text_valign: str = "middle"

    @property
    def text_bbox(self) -> BBox:
        return text_block_bbox(
            self.text_block,
            self.text_style,
            self.bbox,
            align=self.text_align,
            valign=self.text_valign,
            padding_x=self.style.padding_x,
            padding_y=self.style.padding_y,
        )


@dataclass
class RouteAnchor:
    segment_index: int
    fraction: float
    point: Point

    @property
    def x(self) -> float:
        return self.point.x

    @property
    def y(self) -> float:
        return self.point.y


@dataclass(frozen=True)
class NodePort:
    node: "Node"
    side: str
    fraction: float = 0.5

    @property
    def point(self) -> Point:
        return self.node.boundary_point_at(self.side, self.fraction)

    @property
    def x(self) -> float:
        return self.point.x

    @property
    def y(self) -> float:
        return self.point.y

    def __eq__(self, other) -> bool:
        point = getattr(other, "point", other)
        return self.point == point


class RoutedShape:
    route: tuple[Point, ...]

    def point_at(self, fraction: float) -> Point:
        """Return a point at a fraction of the full routed polyline length."""

        return route_point_at(self.route, fraction)

    def segment_point(self, segment_index: int, fraction: float) -> Point:
        """Return a point at a fraction of one route segment.

        Segment indexes are zero-based. For a bent arrow, each straight portion
        is one segment.
        """

        return route_segment_point(self.route, segment_index, fraction)

    def segment_anchor(self, segment_index: int, fraction: float) -> RouteAnchor:
        """Return a named anchor at a fraction of one route segment."""

        return RouteAnchor(
            segment_index=segment_index,
            fraction=fraction,
            point=self.segment_point(segment_index, fraction),
        )

    def segment_anchors(
        self,
        fractions: tuple[float, ...] = ANCHOR_FRACTIONS,
    ) -> tuple[RouteAnchor, ...]:
        """Return 0/25/50/75/100% anchors for each straight route segment."""

        anchors: list[RouteAnchor] = []
        for segment_index, _segment in enumerate(zip(self.route, self.route[1:])):
            for fraction in fractions:
                anchors.append(
                    RouteAnchor(
                        segment_index=segment_index,
                        fraction=fraction,
                        point=self.segment_point(segment_index, fraction),
                    )
                )
        return tuple(anchors)

    def horizontal_segment_anchor(
        self, horizontal_segment_index: int, fraction: float
    ) -> RouteAnchor:
        """Return an anchor on a horizontal segment by horizontal-segment index.

        The index is counted only over non-zero horizontal route portions, not
        over every polyline segment. This keeps callers independent from
        vertical bends in an orthogonal arrow.
        """

        horizontal_segments = _horizontal_segment_indexes(self.route)
        if not 0 <= horizontal_segment_index < len(horizontal_segments):
            raise IndexError(
                f"horizontal_segment_index must be in 0..{len(horizontal_segments) - 1}"
            )
        return self.segment_anchor(
            horizontal_segments[horizontal_segment_index], fraction
        )

    def horizontal_segment_anchors(
        self,
        fractions: tuple[float, ...] = INTERIOR_ANCHOR_FRACTIONS,
    ) -> tuple[RouteAnchor, ...]:
        """Return 25/50/75% anchors for each non-zero horizontal route segment."""

        anchors: list[RouteAnchor] = []
        for segment_index in _horizontal_segment_indexes(self.route):
            for fraction in fractions:
                anchors.append(self.segment_anchor(segment_index, fraction))
        return tuple(anchors)


@dataclass
class Node:
    id: str
    text: str
    bbox: BBox
    text_block: TextBlock
    style: BoxStyle
    text_style: TextStyle
    text_align: str = "center"
    text_valign: str = "middle"

    @property
    def center(self) -> Point:
        return self.bbox.center

    def port(self, side: str, fraction: float = 0.5) -> NodePort:
        """Return a boundary attachment point on one side of the node.

        Fractions are measured left-to-right on top/bottom sides and
        bottom-to-top on left/right sides. Common safe attachment points are
        0.0, 0.25, 0.5, 0.75, and 1.0.
        """

        self.boundary_point_at(side, fraction)
        return NodePort(self, side, fraction)

    def boundary_point_at(self, side: str, fraction: float = 0.5) -> Point:
        return _node_boundary_point_at(self.bbox, self.style, side, fraction)

    def ports(
        self,
        side: str | None = None,
        fractions: tuple[float, ...] = ANCHOR_FRACTIONS,
    ) -> tuple[NodePort, ...]:
        """Return standard boundary attachment points.

        If ``side`` is omitted, ports are returned for left, right, bottom, and
        top sides in that order.
        """

        sides = (side,) if side is not None else ("left", "right", "bottom", "top")
        return tuple(
            self.port(current_side, fraction)
            for current_side in sides
            for fraction in fractions
        )

    @property
    def text_bbox(self) -> BBox:
        return text_block_bbox(
            self.text_block,
            self.text_style,
            self.bbox,
            align=self.text_align,
            valign=self.text_valign,
            padding_x=self.style.padding_x,
            padding_y=self.style.padding_y,
        )


@dataclass
class TextBox(Node):
    """A visible box whose primary purpose is to contain aligned text."""

    attached_arrow_id: str | None = None


@dataclass
class CompartmentNode(Node):
    """A node divided into stacked UML-style compartments."""

    compartments: tuple[Compartment, ...] = ()


@dataclass
class FreeArrow(RoutedShape):
    id: str
    route: tuple[Point, ...]
    style: ArrowStyle = field(default_factory=ArrowStyle)
    avoid_nodes: bool = True


@dataclass
class Edge(RoutedShape):
    id: str
    source: Node
    target: Node
    label: str | None = None
    style: ArrowStyle = field(default_factory=ArrowStyle)
    text_style: TextStyle = field(default_factory=lambda: TextStyle(size=8.0))
    route: tuple[Point, ...] = ()
    label_bbox: BBox | None = None
    label_block: TextBlock | None = None


def route_point_at(route: tuple[Point, ...], fraction: float) -> Point:
    _validate_route(route)
    _validate_fraction(fraction)
    if fraction == 0.0:
        return route[0]
    if fraction == 1.0:
        return route[-1]

    total = _route_length(route)
    if total == 0.0:
        return route[0]
    remaining = total * fraction
    for start, end in zip(route, route[1:]):
        length = _segment_length(start, end)
        if remaining <= length:
            return _interpolate(start, end, remaining / length if length else 0.0)
        remaining -= length
    return route[-1]


def route_segment_point(
    route: tuple[Point, ...], segment_index: int, fraction: float
) -> Point:
    _validate_route(route)
    _validate_fraction(fraction)
    segment_count = len(route) - 1
    if not 0 <= segment_index < segment_count:
        raise IndexError(f"segment_index must be in 0..{segment_count - 1}")
    return _interpolate(route[segment_index], route[segment_index + 1], fraction)


def _validate_route(route: tuple[Point, ...]) -> None:
    if len(route) < 2:
        raise ValueError("route must contain at least two points")


def _validate_fraction(fraction: float) -> None:
    if not 0.0 <= fraction <= 1.0:
        raise ValueError("fraction must be in the 0..1 range")


def _route_length(route: tuple[Point, ...]) -> float:
    return sum(_segment_length(start, end) for start, end in zip(route, route[1:]))


def _segment_length(start: Point, end: Point) -> float:
    return abs(end.x - start.x) + abs(end.y - start.y)


def _horizontal_segment_indexes(route: tuple[Point, ...]) -> tuple[int, ...]:
    _validate_route(route)
    indexes: list[int] = []
    for segment_index, (start, end) in enumerate(zip(route, route[1:])):
        if abs(start.y - end.y) <= 1e-6 and abs(start.x - end.x) > 1e-6:
            indexes.append(segment_index)
    return tuple(indexes)


def _node_boundary_point_at(
    bbox: BBox, style: BoxStyle, side: str, fraction: float
) -> Point:
    shape = style.shape.lower()
    if shape == "hexagon":
        return _hexagon_boundary_point_at(bbox, style, side, fraction)
    if shape == "diamond":
        return _diamond_boundary_point_at(bbox, side, fraction)
    if shape == "ellipse":
        return _ellipse_boundary_point_at(bbox, side, fraction)
    return bbox.boundary_point_at(side, fraction)


def _hexagon_boundary_point_at(
    bbox: BBox, style: BoxStyle, side: str, fraction: float
) -> Point:
    if not 0.0 <= fraction <= 1.0:
        raise ValueError("boundary point fraction must be in the 0..1 range")
    inset = min(max(style.shape_inset, 0.0), bbox.width / 2.0)
    if side == "top":
        return Point(
            bbox.left + inset + (bbox.width - 2.0 * inset) * fraction, bbox.top
        )
    if side == "bottom":
        return Point(
            bbox.left + inset + (bbox.width - 2.0 * inset) * fraction, bbox.bottom
        )
    y = bbox.bottom + bbox.height * fraction
    taper = abs(fraction - 0.5) * 2.0
    if side == "left":
        return Point(bbox.left + inset * taper, y)
    if side == "right":
        return Point(bbox.right - inset * taper, y)
    raise ValueError(f"unknown side: {side!r}")


def _diamond_boundary_point_at(bbox: BBox, side: str, fraction: float) -> Point:
    if not 0.0 <= fraction <= 1.0:
        raise ValueError("boundary point fraction must be in the 0..1 range")
    cx = bbox.center.x
    cy = bbox.center.y
    if side == "top":
        x = bbox.left + bbox.width * fraction
        y = cy + bbox.height * (0.5 - abs(fraction - 0.5))
        return Point(x, y)
    if side == "bottom":
        x = bbox.left + bbox.width * fraction
        y = cy - bbox.height * (0.5 - abs(fraction - 0.5))
        return Point(x, y)
    y = bbox.bottom + bbox.height * fraction
    offset = bbox.width * (0.5 - abs(fraction - 0.5))
    if side == "left":
        return Point(cx - offset, y)
    if side == "right":
        return Point(cx + offset, y)
    raise ValueError(f"unknown side: {side!r}")


def _ellipse_boundary_point_at(bbox: BBox, side: str, fraction: float) -> Point:
    if not 0.0 <= fraction <= 1.0:
        raise ValueError("boundary point fraction must be in the 0..1 range")
    cx = bbox.center.x
    cy = bbox.center.y
    rx = bbox.width / 2.0
    ry = bbox.height / 2.0
    if side in {"top", "bottom"}:
        x = bbox.left + bbox.width * fraction
        normalized = 0.0 if rx == 0.0 else (x - cx) / rx
        y_offset = ry * sqrt(max(0.0, 1.0 - normalized * normalized))
        return Point(x, cy + y_offset if side == "top" else cy - y_offset)
    if side in {"left", "right"}:
        y = bbox.bottom + bbox.height * fraction
        normalized = 0.0 if ry == 0.0 else (y - cy) / ry
        x_offset = rx * sqrt(max(0.0, 1.0 - normalized * normalized))
        return Point(cx - x_offset if side == "left" else cx + x_offset, y)
    raise ValueError(f"unknown side: {side!r}")


def _interpolate(start: Point, end: Point, fraction: float) -> Point:
    return Point(
        start.x + (end.x - start.x) * fraction,
        start.y + (end.y - start.y) * fraction,
    )
