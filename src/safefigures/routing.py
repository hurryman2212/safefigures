"""Orthogonal edge routing with validation against rectangular obstacles."""

from __future__ import annotations

from dataclasses import dataclass
from math import isclose
from typing import Iterable

from safefigures.errors import RoutingError
from safefigures.geometry import BBox, Point, segment_intersects_bbox
from safefigures.model import ANCHOR_FRACTIONS, Node


@dataclass(frozen=True)
class PortChoice:
    source_side: str
    target_side: str
    source_fraction: float
    target_fraction: float
    start: Point
    end: Point


PORT_FRACTIONS = ANCHOR_FRACTIONS


def choose_ports(source: Node, target: Node) -> PortChoice:
    source_side, target_side = choose_sides(source, target)
    return _port_choice(source, target, source_side, target_side, 0.5, 0.5)


def choose_sides(source: Node, target: Node) -> tuple[str, str]:
    dx = target.center.x - source.center.x
    dy = target.center.y - source.center.y

    if abs(dx) >= abs(dy):
        if dx >= 0:
            return "right", "left"
        else:
            return "left", "right"
    if dy >= 0:
        return "top", "bottom"
    return "bottom", "top"


def _port_choice(
    source: Node,
    target: Node,
    source_side: str,
    target_side: str,
    source_fraction: float,
    target_fraction: float,
) -> PortChoice:
    return PortChoice(
        source_side=source_side,
        target_side=target_side,
        source_fraction=source_fraction,
        target_fraction=target_fraction,
        start=source.boundary_point_at(source_side, source_fraction),
        end=target.boundary_point_at(target_side, target_fraction),
    )


def route_edge(
    source: Node,
    target: Node,
    obstacles: Iterable[Node],
    *,
    clearance: float,
    page: BBox,
    protected_obstacles: Iterable[BBox] = (),
) -> tuple[Point, ...]:
    preferred_side_pair = choose_sides(source, target)
    obstacle_boxes = [
        node.bbox.inflated(clearance)
        for node in obstacles
        if node.id not in {source.id, target.id}
    ]
    protected_boxes = tuple(protected_obstacles)

    valid_routes: list[tuple[float, tuple[Point, ...]]] = []
    for side_pair_index, side_pair in enumerate(_side_pairs(preferred_side_pair)):
        side_penalty = 0.0 if side_pair_index == 0 else 10_000.0
        for ports in _port_choices(source, target, side_pair):
            for route in _route_candidates(ports, clearance=clearance, page=page):
                simplified = _simplify_route(route)
                if not (
                    route_respects_ports(simplified, ports)
                    and _route_in_page(simplified, page)
                    and _route_clear(simplified, obstacle_boxes)
                    and _route_clear(simplified, protected_boxes)
                ):
                    continue
                valid_routes.append(
                    (_route_cost(simplified, ports) + side_penalty, tuple(simplified))
                )

    if valid_routes:
        valid_routes.sort(key=lambda item: item[0])
        return valid_routes[0][1]

    raise RoutingError(
        f"could not route edge {source.id!r} -> {target.id!r} without crossing a node"
    )


def _port_choices(
    source: Node,
    target: Node,
    side_pair: tuple[str, str],
) -> list[PortChoice]:
    source_side, target_side = side_pair
    choices = [
        _port_choice(
            source, target, source_side, target_side, source_fraction, target_fraction
        )
        for source_fraction in PORT_FRACTIONS
        for target_fraction in PORT_FRACTIONS
    ]
    return sorted(
        choices,
        key=lambda ports: (
            abs(ports.source_fraction - 0.5) + abs(ports.target_fraction - 0.5),
            abs(ports.start.x - ports.end.x) + abs(ports.start.y - ports.end.y),
        ),
    )


def _side_pairs(preferred: tuple[str, str]) -> list[tuple[str, str]]:
    sides = ("left", "right", "bottom", "top")
    pairs = [preferred]
    pairs.extend(
        (source_side, target_side) for source_side in sides for target_side in sides
    )
    unique: list[tuple[str, str]] = []
    for pair in pairs:
        if pair not in unique:
            unique.append(pair)
    return unique


def _route_cost(route: tuple[Point, ...] | list[Point], ports: PortChoice) -> float:
    length = sum(abs(a.x - b.x) + abs(a.y - b.y) for a, b in zip(route, route[1:]))
    bends = max(0, len(route) - 2)
    center_penalty = 12.0 * (
        abs(ports.source_fraction - 0.5) + abs(ports.target_fraction - 0.5)
    )
    return length + bends * 4.0 + center_penalty


def route_respects_ports(
    route: Iterable[Point],
    ports: PortChoice,
    *,
    tolerance: float = 1e-6,
) -> bool:
    route = tuple(route)
    if len(route) < 2:
        return False
    return _segment_leaves_side(
        route[0], route[1], ports.source_side, tolerance=tolerance
    ) and _segment_enters_side(
        route[-2], route[-1], ports.target_side, tolerance=tolerance
    )


def route_respects_any_valid_ports(
    route: Iterable[Point],
    source: Node,
    target: Node,
    *,
    tolerance: float = 1e-6,
) -> bool:
    preferred_side_pair = choose_sides(source, target)
    return any(
        route_respects_ports(route, ports, tolerance=tolerance)
        and _point_matches(route, 0, ports.start, tolerance=tolerance)
        and _point_matches(route, -1, ports.end, tolerance=tolerance)
        for side_pair in _side_pairs(preferred_side_pair)
        for ports in _port_choices(source, target, side_pair)
    )


def _point_matches(
    route: Iterable[Point],
    index: int,
    point: Point,
    *,
    tolerance: float,
) -> bool:
    route = tuple(route)
    if not route:
        return False
    actual = route[index]
    return abs(actual.x - point.x) <= tolerance and abs(actual.y - point.y) <= tolerance


def _route_candidates(
    ports: PortChoice, *, clearance: float, page: BBox
) -> list[list[Point]]:
    start = ports.start
    end = ports.end
    stub = _stub_length(clearance)
    out_start = _offset_from_side(start, ports.source_side, stub)
    out_end = _offset_from_side(end, ports.target_side, stub)

    mid_x = (out_start.x + out_end.x) / 2.0
    mid_y = (out_start.y + out_end.y) / 2.0

    candidates: list[list[Point]] = []

    if isclose(start.x, end.x, abs_tol=1e-6) or isclose(start.y, end.y, abs_tol=1e-6):
        candidates.append([start, end])

    candidates.extend(
        [
            [start, Point(end.x, start.y), end],
            [start, Point(start.x, end.y), end],
            [start, out_start, Point(out_start.x, out_end.y), out_end, end],
            [start, out_start, Point(out_end.x, out_start.y), out_end, end],
            [
                start,
                out_start,
                Point(mid_x, out_start.y),
                Point(mid_x, out_end.y),
                out_end,
                end,
            ],
            [
                start,
                out_start,
                Point(out_start.x, mid_y),
                Point(out_end.x, mid_y),
                out_end,
                end,
            ],
        ]
    )

    for x in _x_lanes(start, end, clearance, page):
        candidates.append(
            [start, out_start, Point(x, out_start.y), Point(x, out_end.y), out_end, end]
        )

    for y in _y_lanes(start, end, clearance, page):
        candidates.append(
            [start, out_start, Point(out_start.x, y), Point(out_end.x, y), out_end, end]
        )

    return candidates


def _stub_length(clearance: float) -> float:
    return max(2.0, clearance / 2.0)


def _segment_leaves_side(
    start: Point, next_point: Point, side: str, *, tolerance: float
) -> bool:
    if side == "left":
        return (
            abs(start.y - next_point.y) <= tolerance
            and next_point.x < start.x - tolerance
        )
    if side == "right":
        return (
            abs(start.y - next_point.y) <= tolerance
            and next_point.x > start.x + tolerance
        )
    if side == "bottom":
        return (
            abs(start.x - next_point.x) <= tolerance
            and next_point.y < start.y - tolerance
        )
    if side == "top":
        return (
            abs(start.x - next_point.x) <= tolerance
            and next_point.y > start.y + tolerance
        )
    raise ValueError(f"unknown side: {side!r}")


def _segment_enters_side(
    previous: Point, end: Point, side: str, *, tolerance: float
) -> bool:
    if side == "left":
        return abs(previous.y - end.y) <= tolerance and previous.x < end.x - tolerance
    if side == "right":
        return abs(previous.y - end.y) <= tolerance and previous.x > end.x + tolerance
    if side == "bottom":
        return abs(previous.x - end.x) <= tolerance and previous.y < end.y - tolerance
    if side == "top":
        return abs(previous.x - end.x) <= tolerance and previous.y > end.y + tolerance
    raise ValueError(f"unknown side: {side!r}")


def _offset_from_side(point: Point, side: str, amount: float) -> Point:
    if side == "left":
        return point.moved(dx=-amount)
    if side == "right":
        return point.moved(dx=amount)
    if side == "bottom":
        return point.moved(dy=-amount)
    if side == "top":
        return point.moved(dy=amount)
    raise ValueError(f"unknown side: {side!r}")


def _x_lanes(start: Point, end: Point, clearance: float, page: BBox) -> list[float]:
    left = page.left + clearance
    right = page.right - clearance
    values = [
        min(start.x, end.x) - clearance,
        max(start.x, end.x) + clearance,
        left,
        right,
        (left + right) / 2.0,
    ]
    return [x for x in values if left <= x <= right]


def _y_lanes(start: Point, end: Point, clearance: float, page: BBox) -> list[float]:
    bottom = page.bottom + clearance
    top = page.top - clearance
    values = [
        min(start.y, end.y) - clearance,
        max(start.y, end.y) + clearance,
        bottom,
        top,
        (bottom + top) / 2.0,
    ]
    return [y for y in values if bottom <= y <= top]


def _simplify_route(route: list[Point]) -> list[Point]:
    deduped: list[Point] = []
    for point in route:
        if not deduped or not (
            isclose(deduped[-1].x, point.x, abs_tol=1e-6)
            and isclose(deduped[-1].y, point.y, abs_tol=1e-6)
        ):
            deduped.append(point)

    simplified: list[Point] = []
    for point in deduped:
        simplified.append(point)
        while len(simplified) >= 3:
            a, b, c = simplified[-3:]
            same_x = isclose(a.x, b.x, abs_tol=1e-6) and isclose(b.x, c.x, abs_tol=1e-6)
            same_y = isclose(a.y, b.y, abs_tol=1e-6) and isclose(b.y, c.y, abs_tol=1e-6)
            if not same_x and not same_y:
                break
            simplified.pop(-2)
    return simplified


def _route_clear(route: list[Point], obstacles: Iterable[BBox]) -> bool:
    for a, b in zip(route, route[1:]):
        for obstacle in obstacles:
            if segment_intersects_bbox(a, b, obstacle):
                return False
    return True


def _route_in_page(route: list[Point], page: BBox) -> bool:
    return all(page.contains_point(point) for point in route)
