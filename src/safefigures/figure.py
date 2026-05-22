"""Main SafeFigures API."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Iterable

from safefigures.errors import LayoutError, SafefiguresError, ValidationError
from safefigures.geometry import BBox, Point, same_point
from safefigures.geometry import segment_intersects_bbox, segments_intersect
from safefigures.layout import GridLayout
from safefigures.model import Compartment, CompartmentNode, CompartmentSpec
from safefigures.model import Edge, FreeArrow, Label, Node, NodePort, Panel, TextBox
from safefigures.render import render_pdf
from safefigures.routing import route_edge, route_respects_any_valid_ports
from safefigures.styles import ArrowStyle, BoxStyle, TextStyle
from safefigures.text import wrap_rich_text, wrap_text
from safefigures.units import inch


@dataclass(frozen=True)
class ValidationIssue:
    message: str


@dataclass(frozen=True)
class ValidationReport:
    issues: tuple[ValidationIssue, ...]

    @property
    def ok(self) -> bool:
        return not self.issues

    def raise_if_failed(self) -> None:
        if self.issues:
            details = "\n".join(f"- {issue.message}" for issue in self.issues)
            raise ValidationError(f"SafeFigures validation failed:\n{details}")


class Figure:
    """A constraint-checked vector PDF figure.

    Coordinates are in PDF points and use a bottom-left origin.
    """

    def __init__(
        self,
        *,
        width: float = 6.0 * inch,
        height: float = 3.5 * inch,
        margin: float = 18.0,
        clearance: float = 8.0,
        default_box_style: BoxStyle | None = None,
        default_text_style: TextStyle | None = None,
        default_arrow_style: ArrowStyle | None = None,
    ) -> None:
        if width <= 0 or height <= 0:
            raise LayoutError("figure width and height must be positive")
        if margin < 0 or clearance < 0:
            raise LayoutError("margin and clearance must be non-negative")

        self.width = float(width)
        self.height = float(height)
        self.margin = float(margin)
        self.clearance = float(clearance)
        self.default_box_style = default_box_style or BoxStyle()
        self.default_text_style = default_text_style or TextStyle()
        self.default_arrow_style = default_arrow_style or ArrowStyle()
        _validate_box_style(self.default_box_style)
        self._nodes: list[Node] = []
        self._edges: list[Edge] = []
        self._panels: list[Panel] = []
        self._labels: list[Label] = []
        self._free_arrows: list[FreeArrow] = []
        self._next_node_number = 1
        self._next_edge_number = 1
        self._next_panel_number = 1
        self._next_label_number = 1
        self._next_free_arrow_number = 1

    @property
    def page_bbox(self) -> BBox:
        return BBox(0.0, 0.0, self.width, self.height)

    @property
    def content_bbox(self) -> BBox:
        return BBox(
            self.margin,
            self.margin,
            self.width - 2.0 * self.margin,
            self.height - 2.0 * self.margin,
        )

    @property
    def nodes(self) -> tuple[Node, ...]:
        return tuple(self._nodes)

    @property
    def edges(self) -> tuple[Edge, ...]:
        return tuple(self._edges)

    @property
    def panels(self) -> tuple[Panel, ...]:
        return tuple(self._panels)

    @property
    def labels(self) -> tuple[Label, ...]:
        return tuple(self._labels)

    @property
    def free_arrows(self) -> tuple[FreeArrow, ...]:
        return tuple(self._free_arrows)

    def grid(
        self,
        *,
        rows: int,
        cols: int,
        gap: float | tuple[float, float] = 18.0,
        bounds: BBox | None = None,
    ) -> GridLayout:
        if isinstance(gap, tuple):
            gap_x, gap_y = gap
        else:
            gap_x = gap_y = gap
        return GridLayout(
            figure=self,
            rows=rows,
            cols=cols,
            bounds=bounds or self.content_bbox,
            gap_x=float(gap_x),
            gap_y=float(gap_y),
        )

    def node(
        self,
        text: str,
        *,
        id: str | None = None,
        x: float | None = None,
        y: float | None = None,
        width: float | None = None,
        height: float | None = None,
        style: BoxStyle | None = None,
        text_style: TextStyle | None = None,
        max_text_width: float = 150.0,
        text_align: str = "center",
        text_valign: str = "middle",
        rich_text: bool = False,
    ) -> Node:
        style = style or self.default_box_style
        text_style = text_style or self.default_text_style
        _validate_box_style(style)
        _validate_text_alignment(text_align, text_valign)

        if x is None or y is None:
            raise LayoutError("manual node placement requires both x and y")

        content_width = None if width is None else width - 2.0 * style.padding_x
        if content_width is not None and content_width <= 0:
            raise LayoutError("node width is smaller than horizontal padding")

        block = _wrap_figure_text(
            text, text_style, content_width or max_text_width, rich_text
        )
        natural_width = max(block.width + 2.0 * style.padding_x, style.min_width)
        natural_height = max(block.height + 2.0 * style.padding_y, style.min_height)

        final_width = (
            natural_width if width is None else max(float(width), natural_width)
        )
        final_height = (
            natural_height if height is None else max(float(height), natural_height)
        )
        bbox = BBox(float(x), float(y), final_width, final_height)

        node = Node(
            id=id or self._new_node_id(),
            text=text,
            bbox=bbox,
            text_block=block,
            style=style,
            text_style=text_style,
            text_align=text_align,
            text_valign=text_valign,
        )
        self._add_node_checked(node)
        return node

    def node_in(
        self,
        bounds: BBox,
        text: str,
        *,
        id: str | None = None,
        width: float | None = None,
        height: float | None = None,
        style: BoxStyle | None = None,
        text_style: TextStyle | None = None,
        max_text_width: float | None = None,
        text_align: str = "center",
        text_valign: str = "middle",
        rich_text: bool = False,
    ) -> Node:
        style = style or self.default_box_style
        text_style = text_style or self.default_text_style
        _validate_box_style(style)
        _validate_text_alignment(text_align, text_valign)

        max_width = max_text_width or max(bounds.width - 2.0 * style.padding_x, 1.0)
        block = _wrap_figure_text(text, text_style, max_width, rich_text)
        natural_width = max(block.width + 2.0 * style.padding_x, style.min_width)
        natural_height = max(block.height + 2.0 * style.padding_y, style.min_height)
        final_width = (
            natural_width if width is None else max(float(width), natural_width)
        )
        final_height = (
            natural_height if height is None else max(float(height), natural_height)
        )

        if final_width > bounds.width + 1e-6 or final_height > bounds.height + 1e-6:
            raise LayoutError(
                f"node {id or text!r} needs {final_width:.2f}x{final_height:.2f}pt "
                f"but cell is {bounds.width:.2f}x{bounds.height:.2f}pt"
            )

        x = bounds.left + (bounds.width - final_width) / 2.0
        y = bounds.bottom + (bounds.height - final_height) / 2.0
        return self.node(
            text,
            id=id,
            x=x,
            y=y,
            width=final_width,
            height=final_height,
            style=style,
            text_style=text_style,
            max_text_width=max_width,
            text_align=text_align,
            text_valign=text_valign,
            rich_text=rich_text,
        )

    def box(self, *args, **kwargs) -> Node:
        return self.node(*args, **kwargs)

    def text_box(
        self,
        text: str,
        *,
        x: float,
        y: float,
        width: float,
        height: float,
        id: str | None = None,
        style: BoxStyle | None = None,
        text_style: TextStyle | None = None,
        text_align: str = "left",
        text_valign: str = "middle",
        rich_text: bool = False,
    ) -> TextBox:
        """Create an exact-size text-containing box.

        Unlike ``node()``, this API does not grow the box to fit text. If the
        wrapped text cannot fit inside the requested box and padding, creation
        fails instead of rendering overflowing text.
        """

        style = style or self.default_box_style
        text_style = text_style or self.default_text_style
        _validate_box_style(style)
        _validate_text_alignment(text_align, text_valign)
        bbox = BBox(float(x), float(y), float(width), float(height))
        if width <= 2.0 * style.padding_x or height <= 2.0 * style.padding_y:
            raise LayoutError("text box is smaller than its padding")
        content_width = width - 2.0 * style.padding_x
        content_height = height - 2.0 * style.padding_y
        block = _wrap_figure_text(text, text_style, content_width, rich_text)
        if block.height > content_height + 1e-6:
            raise LayoutError(
                f"text box {id or text!r} needs {block.height:.2f}pt text height "
                f"but content area is {content_height:.2f}pt"
            )
        text_box = TextBox(
            id=id or self._new_node_id(),
            text=text,
            bbox=bbox,
            text_block=block,
            style=style,
            text_style=text_style,
            text_align=text_align,
            text_valign=text_valign,
        )
        self._add_node_checked(text_box)
        return text_box

    def compartment_box(
        self,
        compartments: Iterable[CompartmentSpec],
        *,
        x: float,
        y: float,
        width: float,
        height: float,
        id: str | None = None,
        style: BoxStyle | None = None,
    ) -> CompartmentNode:
        """Create a fixed-size UML-style node with stacked compartments."""

        style = style or self.default_box_style
        _validate_box_style(style)
        specs = tuple(compartments)
        if not specs:
            raise LayoutError("compartment_box requires at least one compartment")
        if width <= 0.0 or height <= 0.0:
            raise LayoutError("compartment_box width and height must be positive")

        fixed_height = sum(spec.height or 0.0 for spec in specs)
        flexible_count = sum(1 for spec in specs if spec.height is None)
        if fixed_height > height + 1e-6:
            raise LayoutError("compartment heights exceed the box height")
        flexible_height = (
            (height - fixed_height) / flexible_count if flexible_count else 0.0
        )

        bbox = BBox(float(x), float(y), float(width), float(height))
        built_compartments: list[Compartment] = []
        top = bbox.top
        for index, spec in enumerate(specs):
            compartment_height = (
                spec.height if spec.height is not None else flexible_height
            )
            if compartment_height is None or compartment_height <= 0.0:
                raise LayoutError("compartment heights must be positive")

            compartment_style = spec.style or style
            compartment_text_style = spec.text_style or self.default_text_style
            _validate_box_style(compartment_style)
            _validate_text_alignment(spec.text_align, spec.text_valign)

            content_width = width - 2.0 * compartment_style.padding_x
            content_height = compartment_height - 2.0 * compartment_style.padding_y
            if content_width <= 0.0 or content_height <= 0.0:
                raise LayoutError("compartment is smaller than its padding")

            block = _wrap_figure_text(
                spec.text,
                compartment_text_style,
                content_width,
                spec.rich_text,
            )
            if block.height > content_height + 1e-6:
                raise LayoutError(
                    f"compartment {index} needs {block.height:.2f}pt text height "
                    f"but content area is {content_height:.2f}pt"
                )

            compartment_bbox = BBox(
                bbox.x, top - compartment_height, width, compartment_height
            )
            built_compartments.append(
                Compartment(
                    text=spec.text,
                    bbox=compartment_bbox,
                    text_block=block,
                    style=compartment_style,
                    text_style=compartment_text_style,
                    text_align=spec.text_align,
                    text_valign=spec.text_valign,
                )
            )
            top -= compartment_height

        text = "\n".join(spec.text for spec in specs)
        node = CompartmentNode(
            id=id or self._new_node_id(),
            text=text,
            bbox=bbox,
            text_block=wrap_text("", self.default_text_style, width),
            style=style,
            text_style=self.default_text_style,
            compartments=tuple(built_compartments),
        )
        self._add_node_checked(node)
        return node

    def text_box_at(
        self,
        text: str,
        anchor,
        *,
        width: float,
        height: float,
        id: str | None = None,
        style: BoxStyle | None = None,
        text_style: TextStyle | None = None,
        text_align: str = "center",
        text_valign: str = "middle",
        rich_text: bool = False,
        offset: Point | tuple[float, float] | None = None,
    ) -> TextBox:
        """Create a fixed-size text box centered on one anchor point."""

        bbox = self.bbox_at(anchor, width=width, height=height, offset=offset)
        return self.text_box(
            text,
            x=bbox.x,
            y=bbox.y,
            width=bbox.width,
            height=bbox.height,
            id=id,
            style=style,
            text_style=text_style,
            text_align=text_align,
            text_valign=text_valign,
            rich_text=rich_text,
        )

    def arrow_text_box(
        self,
        text: str,
        arrow: FreeArrow | Edge,
        *,
        width: float,
        height: float,
        anchor=None,
        segment_index: int | None = None,
        horizontal_segment_index: int | None = None,
        fraction: float = 0.5,
        id: str | None = None,
        style: BoxStyle | None = None,
        text_style: TextStyle | None = None,
        text_align: str = "center",
        text_valign: str = "middle",
        rich_text: bool = False,
        offset: Point | tuple[float, float] | None = None,
    ) -> TextBox:
        """Create a text box centered on a routed arrow.

        The default style is a white, outline-free box that covers the arrow
        segment underneath it. The owning arrow is allowed to pass under this
        box; other arrows and edges still treat it as an obstacle.
        """

        anchor_point = _arrow_text_box_anchor(
            arrow,
            anchor=anchor,
            segment_index=segment_index,
            horizontal_segment_index=horizontal_segment_index,
            fraction=fraction,
        )
        bbox = self.bbox_at(anchor_point, width=width, height=height, offset=offset)
        text_box = self.text_box(
            text,
            x=bbox.x,
            y=bbox.y,
            width=bbox.width,
            height=bbox.height,
            id=id,
            style=style or _default_arrow_text_box_style(),
            text_style=text_style,
            text_align=text_align,
            text_valign=text_valign,
            rich_text=rich_text,
        )
        text_box.attached_arrow_id = arrow.id
        return text_box

    def text_box_between(
        self,
        text: str,
        anchor_a,
        anchor_b,
        *,
        width: float,
        height: float,
        id: str | None = None,
        style: BoxStyle | None = None,
        text_style: TextStyle | None = None,
        text_align: str = "left",
        text_valign: str = "middle",
        rich_text: bool = False,
        offset: Point | tuple[float, float] | None = None,
    ) -> TextBox:
        """Create a text box centered between two anchor points."""

        bbox = self.bbox_between(
            anchor_a, anchor_b, width=width, height=height, offset=offset
        )
        return self.text_box(
            text,
            x=bbox.x,
            y=bbox.y,
            width=bbox.width,
            height=bbox.height,
            id=id,
            style=style,
            text_style=text_style,
            text_align=text_align,
            text_valign=text_valign,
            rich_text=rich_text,
        )

    def bbox_at(
        self,
        anchor,
        *,
        width: float,
        height: float,
        offset: Point | tuple[float, float] | None = None,
    ) -> BBox:
        """Return a box of fixed size centered on one anchor point."""

        if width <= 0 or height <= 0:
            raise LayoutError("anchor placement width and height must be positive")
        point = _coerce_anchor(anchor)
        delta = _coerce_point(offset) if offset is not None else Point(0.0, 0.0)
        center = Point(point.x + delta.x, point.y + delta.y)
        return BBox(center.x - width / 2.0, center.y - height / 2.0, width, height)

    def panel(
        self,
        *,
        x: float,
        y: float,
        width: float,
        height: float,
        id: str | None = None,
        style: BoxStyle | None = None,
    ) -> Panel:
        bbox = BBox(float(x), float(y), float(width), float(height))
        _validate_box_style(style or BoxStyle())
        panel = Panel(
            id=id or self._new_panel_id(), bbox=bbox, style=style or BoxStyle()
        )
        if any(existing.id == panel.id for existing in self._panels):
            raise LayoutError(f"duplicate panel id: {panel.id!r}")
        if not self.page_bbox.contains_bbox(panel.bbox):
            raise LayoutError(f"panel {panel.id!r} is outside the page")
        self._panels.append(panel)
        return panel

    def label(
        self,
        text: str,
        *,
        x: float,
        y: float,
        width: float,
        height: float,
        id: str | None = None,
        text_style: TextStyle | None = None,
        align: str = "center",
        valign: str = "middle",
        rich_text: bool = False,
    ) -> Label:
        _validate_text_alignment(align, valign)
        text_style = text_style or self.default_text_style
        bbox = BBox(float(x), float(y), float(width), float(height))
        if not self.page_bbox.contains_bbox(bbox):
            raise LayoutError(f"label {id or text!r} is outside the page")
        block = _wrap_figure_text(text, text_style, bbox.width, rich_text)
        if block.height > bbox.height + 1e-6:
            raise LayoutError(
                f"label {id or text!r} needs {block.height:.2f}pt height "
                f"but box is {bbox.height:.2f}pt"
            )
        label = Label(
            id=id or self._new_label_id(),
            text=text,
            bbox=bbox,
            text_block=block,
            text_style=text_style,
            align=align,
            valign=valign,
        )
        if any(existing.id == label.id for existing in self._labels):
            raise LayoutError(f"duplicate label id: {label.id!r}")
        self._labels.append(label)
        return label

    def label_between(
        self,
        text: str,
        anchor_a,
        anchor_b,
        *,
        width: float,
        height: float,
        id: str | None = None,
        text_style: TextStyle | None = None,
        align: str = "center",
        valign: str = "middle",
        rich_text: bool = False,
        offset: Point | tuple[float, float] | None = None,
    ) -> Label:
        """Create a label centered between two anchor points."""

        bbox = self.bbox_between(
            anchor_a, anchor_b, width=width, height=height, offset=offset
        )
        return self.label(
            text,
            x=bbox.x,
            y=bbox.y,
            width=bbox.width,
            height=bbox.height,
            id=id,
            text_style=text_style,
            align=align,
            valign=valign,
            rich_text=rich_text,
        )

    def bbox_between(
        self,
        anchor_a,
        anchor_b,
        *,
        width: float,
        height: float,
        offset: Point | tuple[float, float] | None = None,
    ) -> BBox:
        """Return a box of fixed size centered between two anchors."""

        if width <= 0 or height <= 0:
            raise LayoutError("between placement width and height must be positive")
        a = _coerce_anchor(anchor_a)
        b = _coerce_anchor(anchor_b)
        delta = _coerce_point(offset) if offset is not None else Point(0.0, 0.0)
        center = Point((a.x + b.x) / 2.0 + delta.x, (a.y + b.y) / 2.0 + delta.y)
        return BBox(center.x - width / 2.0, center.y - height / 2.0, width, height)

    def arrow(
        self,
        points: Iterable[NodePort | Point | tuple[float, float]],
        *,
        id: str | None = None,
        style: ArrowStyle | None = None,
        avoid_nodes: bool = True,
        override: bool = False,
        orthogonal: bool = False,
    ) -> FreeArrow:
        anchors = tuple(points)
        if not override:
            self._align_parallel_arrow_ports(anchors)
        route = tuple(_coerce_point(point) for point in anchors)
        if orthogonal:
            route = _orthogonal_route(route)
        if len(route) < 2:
            raise LayoutError("free arrows require at least two points")
        if not all(self.page_bbox.contains_point(point) for point in route):
            raise LayoutError(f"free arrow {id or route!r} is outside the page")
        arrow = FreeArrow(
            id=id or self._new_free_arrow_id(),
            route=route,
            style=style or self.default_arrow_style,
            avoid_nodes=avoid_nodes,
        )
        if any(existing.id == arrow.id for existing in self._free_arrows):
            raise LayoutError(f"duplicate free arrow id: {arrow.id!r}")
        self._free_arrows.append(arrow)
        return arrow

    def _align_parallel_arrow_ports(self, anchors: tuple) -> None:
        if len(anchors) != 2:
            return
        start = _coerce_port(anchors[0])
        end = _coerce_port(anchors[1])
        if start is None or end is None or start.node is end.node:
            return
        if _parallel_ports_aligned(start, end):
            return
        if start.side in {"left", "right"} and end.side in {"left", "right"}:
            self._move_node_for_parallel_arrow(start, end, axis="y")
        elif start.side in {"top", "bottom"} and end.side in {"top", "bottom"}:
            self._move_node_for_parallel_arrow(start, end, axis="x")

    def _move_node_for_parallel_arrow(
        self, start: NodePort, end: NodePort, *, axis: str
    ) -> None:
        first, second = self._parallel_arrow_movers(start, end)
        last_error: LayoutError | None = None
        for mover, fixed in ((first, second), (second, first)):
            delta = _parallel_arrow_delta(mover, fixed, axis=axis)
            if abs(delta) <= 1e-6:
                return
            try:
                self._move_node(
                    mover.node,
                    dx=delta if axis == "x" else 0.0,
                    dy=delta if axis == "y" else 0.0,
                )
                return
            except LayoutError as exc:
                last_error = exc
        if last_error is not None:
            raise last_error

    def _parallel_arrow_movers(
        self, start: NodePort, end: NodePort
    ) -> tuple[NodePort, NodePort]:
        start_weight = self._node_connection_weight(start.node)
        end_weight = self._node_connection_weight(end.node)
        if start_weight <= end_weight:
            return start, end
        return end, start

    def _node_connection_weight(self, node: Node) -> int:
        return sum(
            node is edge.source or node is edge.target for edge in self._edges
        ) + sum(_route_uses_node(arrow.route, node) for arrow in self._free_arrows)

    def _move_node(self, node: Node, *, dx: float = 0.0, dy: float = 0.0) -> None:
        moved = BBox(
            node.bbox.x + dx,
            node.bbox.y + dy,
            node.bbox.width,
            node.bbox.height,
        )
        if not self.page_bbox.contains_bbox(moved):
            raise LayoutError(
                f"node {node.id!r} cannot be moved to align a parallel arrow"
            )
        for existing in self._nodes:
            if existing is node:
                continue
            if moved.inflated(self.clearance).intersects(
                existing.bbox.inflated(self.clearance)
            ):
                raise LayoutError(
                    f"node {node.id!r} cannot be moved to align a parallel arrow without overlapping {existing.id!r}"
                )
        node.bbox = moved

    def connect(
        self,
        source: Node | str,
        target: Node | str,
        *,
        id: str | None = None,
        label: str | None = None,
        style: ArrowStyle | None = None,
        text_style: TextStyle | None = None,
    ) -> Edge:
        source_node = self._resolve_node(source)
        target_node = self._resolve_node(target)
        if source_node.id == target_node.id:
            raise LayoutError("self-edges are not supported")

        edge = Edge(
            id=id or self._new_edge_id(),
            source=source_node,
            target=target_node,
            label=label,
            style=style or self.default_arrow_style,
            text_style=text_style or TextStyle(size=8.0),
        )
        self._edges.append(edge)
        return edge

    def validate(self) -> ValidationReport:
        issues: list[ValidationIssue] = []
        page = self.page_bbox

        for node in self._nodes:
            if not page.contains_bbox(node.bbox):
                issues.append(ValidationIssue(f"node {node.id!r} is outside the page"))
            if isinstance(node, CompartmentNode):
                self._validate_compartment_node(node, issues)
                continue
            content_width = node.bbox.width - 2.0 * node.style.padding_x
            content_height = node.bbox.height - 2.0 * node.style.padding_y
            if node.text_block.width > content_width + 1e-6:
                issues.append(
                    ValidationIssue(f"text in node {node.id!r} exceeds box width")
                )
            if node.text_block.height > content_height + 1e-6:
                issues.append(
                    ValidationIssue(f"text in node {node.id!r} exceeds box height")
                )

        for panel in self._panels:
            if not page.contains_bbox(panel.bbox):
                issues.append(
                    ValidationIssue(f"panel {panel.id!r} is outside the page")
                )

        for label in self._labels:
            if not page.contains_bbox(label.bbox):
                issues.append(
                    ValidationIssue(f"label {label.id!r} is outside the page")
                )

        for arrow in self._free_arrows:
            if not all(page.contains_point(point) for point in arrow.route):
                issues.append(
                    ValidationIssue(f"free arrow {arrow.id!r} is outside the page")
                )
            self._validate_free_arrow_against_text(arrow, issues)
            if arrow.avoid_nodes:
                self._validate_free_arrow_against_nodes(arrow, issues)

        for index, node in enumerate(self._nodes):
            expanded = node.bbox.inflated(self.clearance)
            for other in self._nodes[index + 1 :]:
                if expanded.intersects(other.bbox.inflated(self.clearance)):
                    issues.append(
                        ValidationIssue(
                            f"nodes {node.id!r} and {other.id!r} overlap or violate clearance"
                        )
                    )

        try:
            self._prepare_edges()
        except SafefiguresError as exc:
            issues.append(ValidationIssue(str(exc)))
            return ValidationReport(tuple(issues))

        for edge in self._edges:
            if len(edge.route) < 2:
                issues.append(ValidationIssue(f"edge {edge.id!r} has no route"))
                continue

            if not edge.source.bbox.contains_point(edge.route[0]):
                issues.append(
                    ValidationIssue(
                        f"edge {edge.id!r} does not start on its source boundary"
                    )
                )
            if not edge.target.bbox.contains_point(edge.route[-1]):
                issues.append(
                    ValidationIssue(
                        f"edge {edge.id!r} does not end on its target boundary"
                    )
                )
            if not route_respects_any_valid_ports(edge.route, edge.source, edge.target):
                issues.append(
                    ValidationIssue(
                        f"edge {edge.id!r} approaches a node boundary from the wrong direction"
                    )
                )

            for node in self._nodes:
                if _is_attached_to_routed_shape(node, edge):
                    continue
                if node.id in {edge.source.id, edge.target.id}:
                    continue
                text_obstacle = self._protected_text_obstacle(node, edge.style)
                if text_obstacle is not None:
                    for a, b in zip(edge.route, edge.route[1:]):
                        if segment_intersects_bbox(a, b, text_obstacle):
                            issues.append(
                                ValidationIssue(
                                    f"edge {edge.id!r} crosses text in node {node.id!r}"
                                )
                            )
                    continue
                inflated = node.bbox.inflated(self.clearance)
                for a, b in zip(edge.route, edge.route[1:]):
                    if segment_intersects_bbox(a, b, inflated):
                        issues.append(
                            ValidationIssue(
                                f"edge {edge.id!r} crosses node {node.id!r} or its clearance"
                            )
                        )

            if edge.label_bbox is not None:
                if not page.contains_bbox(edge.label_bbox):
                    issues.append(
                        ValidationIssue(f"edge label {edge.id!r} is outside the page")
                    )
                for node in self._nodes:
                    if edge.label_bbox.intersects(
                        node.bbox.inflated(self.clearance / 2.0)
                    ):
                        issues.append(
                            ValidationIssue(
                                f"edge label {edge.id!r} overlaps node {node.id!r}"
                            )
                        )

        self._validate_edge_intersections(issues)
        return ValidationReport(tuple(issues))

    def _validate_compartment_node(
        self, node: CompartmentNode, issues: list[ValidationIssue]
    ) -> None:
        if not node.compartments:
            issues.append(ValidationIssue(f"compartment node {node.id!r} is empty"))
            return
        total_height = sum(compartment.bbox.height for compartment in node.compartments)
        if abs(total_height - node.bbox.height) > 1e-6:
            issues.append(
                ValidationIssue(
                    f"compartment node {node.id!r} compartments do not fill the node"
                )
            )
        for compartment in node.compartments:
            if not node.bbox.contains_bbox(compartment.bbox):
                issues.append(
                    ValidationIssue(
                        f"compartment in node {node.id!r} is outside the node"
                    )
                )
            content_width = compartment.bbox.width - 2.0 * compartment.style.padding_x
            content_height = compartment.bbox.height - 2.0 * compartment.style.padding_y
            if compartment.text_block.width > content_width + 1e-6:
                issues.append(
                    ValidationIssue(
                        f"text in compartment node {node.id!r} exceeds compartment width"
                    )
                )
            if compartment.text_block.height > content_height + 1e-6:
                issues.append(
                    ValidationIssue(
                        f"text in compartment node {node.id!r} exceeds compartment height"
                    )
                )

    def save_pdf(self, path: str | Path) -> None:
        report = self.validate()
        report.raise_if_failed()
        render_pdf(self, Path(path))

    def save(self, path: str | Path) -> None:
        self.save_pdf(path)

    def _prepare_edges(self) -> None:
        for edge in self._edges:
            edge.route = route_edge(
                edge.source,
                edge.target,
                self._nodes,
                clearance=self.clearance,
                page=self.page_bbox,
                protected_obstacles=self._edge_text_obstacles(edge),
            )
            self._place_label(edge)

    def _place_label(self, edge: Edge) -> None:
        edge.label_bbox = None
        edge.label_block = None
        if not edge.label:
            return

        block = wrap_text(edge.label, edge.text_style, max_width=90.0)
        width = block.width + 2.0 * edge.style.label_padding_x
        height = block.height + 2.0 * edge.style.label_padding_y
        candidates = _label_candidates(edge.route, width, height, self.clearance)
        obstacles = [node.bbox.inflated(self.clearance / 2.0) for node in self._nodes]
        existing = [
            other.label_bbox for other in self._edges if other.label_bbox is not None
        ]

        for bbox in candidates:
            if not self.page_bbox.contains_bbox(bbox):
                continue
            if any(bbox.intersects(obstacle) for obstacle in obstacles):
                continue
            if any(bbox.intersects(other) for other in existing if other is not None):
                continue
            edge.label_bbox = bbox
            edge.label_block = block
            return

        raise LayoutError(f"could not place label for edge {edge.id!r}: {edge.label!r}")

    def _validate_edge_intersections(self, issues: list[ValidationIssue]) -> None:
        edge_segments = []
        for edge in self._edges:
            for a, b in zip(edge.route, edge.route[1:]):
                edge_segments.append((edge, a, b))

        for index, (edge, a, b) in enumerate(edge_segments):
            for other, c, d in edge_segments[index + 1 :]:
                if edge.id == other.id:
                    continue
                shared_endpoint = any(same_point(p, q) for p in (a, b) for q in (c, d))
                if shared_endpoint:
                    continue
                if segments_intersect(a, b, c, d, allow_touching=True):
                    issues.append(
                        ValidationIssue(
                            f"edges {edge.id!r} and {other.id!r} intersect; "
                            "add spacing or route them separately"
                        )
                    )

    def _validate_free_arrow_against_nodes(
        self,
        arrow: FreeArrow,
        issues: list[ValidationIssue],
    ) -> None:
        for a, b in zip(arrow.route, arrow.route[1:]):
            for node in self._nodes:
                if _is_attached_to_routed_shape(node, arrow):
                    continue
                if _has_chromeless_text(node):
                    continue
                if not segment_intersects_bbox(
                    a, b, node.bbox.inflated(self.clearance)
                ):
                    continue
                if node.bbox.contains_point(a) or node.bbox.contains_point(b):
                    continue
                issues.append(
                    ValidationIssue(
                        f"free arrow {arrow.id!r} crosses node {node.id!r}; "
                        "route it around the node or set avoid_nodes=False"
                    )
                )

    def _validate_free_arrow_against_text(
        self,
        arrow: FreeArrow,
        issues: list[ValidationIssue],
    ) -> None:
        for a, b in zip(arrow.route, arrow.route[1:]):
            for node in self._nodes:
                if _is_attached_to_routed_shape(node, arrow):
                    continue
                text_obstacle = self._protected_text_obstacle(node, arrow.style)
                if text_obstacle is None:
                    continue
                if segment_intersects_bbox(a, b, text_obstacle):
                    issues.append(
                        ValidationIssue(
                            f"free arrow {arrow.id!r} crosses text in node {node.id!r}"
                        )
                    )

    def _edge_text_obstacles(self, edge: Edge) -> tuple[BBox, ...]:
        return tuple(
            obstacle
            for node in (edge.source, edge.target)
            if (obstacle := self._protected_text_obstacle(node, edge.style)) is not None
        )

    def _protected_text_obstacle(
        self, node: Node, arrow_style: ArrowStyle
    ) -> BBox | None:
        if not _has_chromeless_text(node):
            return None
        if not any(line.strip() for line in node.text_block.lines):
            return None
        clearance = max(2.0, arrow_style.stroke_width * 1.5)
        return node.text_bbox.inflated(clearance)

    def _add_node_checked(self, node: Node) -> None:
        if any(existing.id == node.id for existing in self._nodes):
            raise LayoutError(f"duplicate node id: {node.id!r}")
        if not self.page_bbox.contains_bbox(node.bbox):
            raise LayoutError(f"node {node.id!r} is outside the page")
        for existing in self._nodes:
            if node.bbox.inflated(self.clearance).intersects(
                existing.bbox.inflated(self.clearance)
            ):
                raise LayoutError(
                    f"node {node.id!r} overlaps or violates clearance with {existing.id!r}"
                )
        self._nodes.append(node)

    def _resolve_node(self, value: Node | str) -> Node:
        if isinstance(value, Node):
            if value not in self._nodes:
                raise LayoutError(f"node {value.id!r} does not belong to this figure")
            return value
        for node in self._nodes:
            if node.id == value:
                return node
        raise LayoutError(f"unknown node id: {value!r}")

    def _new_node_id(self) -> str:
        value = f"node{self._next_node_number}"
        self._next_node_number += 1
        return value

    def _new_edge_id(self) -> str:
        value = f"edge{self._next_edge_number}"
        self._next_edge_number += 1
        return value

    def _new_panel_id(self) -> str:
        value = f"panel{self._next_panel_number}"
        self._next_panel_number += 1
        return value

    def _new_label_id(self) -> str:
        value = f"label{self._next_label_number}"
        self._next_label_number += 1
        return value

    def _new_free_arrow_id(self) -> str:
        value = f"arrow{self._next_free_arrow_number}"
        self._next_free_arrow_number += 1
        return value


def _label_candidates(
    route: Iterable[Point],
    width: float,
    height: float,
    clearance: float,
) -> list[BBox]:
    points = tuple(route)
    if len(points) < 2:
        return []
    segments = list(zip(points, points[1:]))
    a, b = max(segments, key=lambda segment: _segment_length(*segment))
    mid = Point((a.x + b.x) / 2.0, (a.y + b.y) / 2.0)
    offset = clearance + max(width, height) * 0.2

    candidates: list[BBox] = []
    candidates.append(BBox(mid.x - width / 2.0, mid.y - height / 2.0, width, height))
    if abs(a.y - b.y) <= abs(a.x - b.x):
        candidates.extend(
            [
                BBox(mid.x - width / 2.0, mid.y + offset, width, height),
                BBox(mid.x - width / 2.0, mid.y - offset - height, width, height),
                BBox(mid.x + offset, mid.y - height / 2.0, width, height),
                BBox(mid.x - offset - width, mid.y - height / 2.0, width, height),
            ]
        )
    else:
        candidates.extend(
            [
                BBox(mid.x + offset, mid.y - height / 2.0, width, height),
                BBox(mid.x - offset - width, mid.y - height / 2.0, width, height),
                BBox(mid.x - width / 2.0, mid.y + offset, width, height),
                BBox(mid.x - width / 2.0, mid.y - offset - height, width, height),
            ]
        )
    return candidates


def _arrow_text_box_anchor(
    arrow: FreeArrow | Edge,
    *,
    anchor,
    segment_index: int | None,
    horizontal_segment_index: int | None,
    fraction: float,
) -> Point:
    selectors = (
        anchor is not None,
        segment_index is not None,
        horizontal_segment_index is not None,
    )
    if sum(selectors) > 1:
        raise LayoutError(
            "arrow_text_box accepts only one of anchor, segment_index, or horizontal_segment_index"
        )
    if not getattr(arrow, "route", ()):
        raise LayoutError("arrow_text_box requires a routed arrow")
    if not 0.0 <= fraction <= 1.0:
        raise LayoutError("arrow_text_box fraction must be in the 0..1 range")
    if anchor is not None:
        return _coerce_anchor(anchor)
    if horizontal_segment_index is not None:
        return arrow.horizontal_segment_anchor(horizontal_segment_index, fraction).point
    if segment_index is not None:
        return arrow.segment_anchor(segment_index, fraction).point
    return arrow.point_at(fraction)


def _default_arrow_text_box_style() -> BoxStyle:
    return BoxStyle(
        fill="#ffffff",
        stroke=None,
        background=True,
        outline=False,
        radius=1.5,
        padding_x=3.5,
        padding_y=2.0,
        min_width=0,
        min_height=0,
    )


def _segment_length(a: Point, b: Point) -> float:
    return abs(a.x - b.x) + abs(a.y - b.y)


def _validate_text_alignment(align: str, valign: str) -> None:
    if align not in {"left", "center", "right"}:
        raise LayoutError("text_align must be one of: left, center, right")
    if valign not in {"top", "middle", "center", "bottom"}:
        raise LayoutError("text_valign must be one of: top, middle, center, bottom")


def _validate_box_style(style: BoxStyle) -> None:
    valid_shapes = {"rectangle", "hexagon", "diamond", "ellipse", "burst"}
    if style.shape.lower() not in valid_shapes:
        raise LayoutError(
            f"box style shape must be one of {sorted(valid_shapes)}: {style.shape!r}"
        )
    if style.shape_inset < 0.0:
        raise LayoutError("box style shape_inset must be non-negative")
    if style.burst_points < 4:
        raise LayoutError("box style burst_points must be at least 4")
    if not 0.0 < style.burst_inner_ratio < 1.0:
        raise LayoutError("box style burst_inner_ratio must be in the 0..1 range")


def _wrap_figure_text(
    text: str,
    text_style: TextStyle,
    max_width: float | None,
    rich_text: bool,
):
    if rich_text:
        return wrap_rich_text(text, text_style, max_width)
    return wrap_text(text, text_style, max_width)


def _has_chromeless_text(node: Node) -> bool:
    no_background = not node.style.background or node.style.fill is None
    no_outline = (
        not node.style.outline
        or node.style.stroke is None
        or node.style.stroke_width <= 0
    )
    return bool(node.text.strip()) and no_background and no_outline


def _is_attached_to_routed_shape(node: Node, shape: FreeArrow | Edge) -> bool:
    return getattr(node, "attached_arrow_id", None) == shape.id


def _coerce_port(value) -> NodePort | None:
    return value if isinstance(value, NodePort) else None


def _parallel_ports_aligned(start: NodePort, end: NodePort) -> bool:
    if start.side in {"left", "right"} and end.side in {"left", "right"}:
        return abs(start.point.y - end.point.y) <= 1e-6
    if start.side in {"top", "bottom"} and end.side in {"top", "bottom"}:
        return abs(start.point.x - end.point.x) <= 1e-6
    return True


def _parallel_arrow_delta(mover: NodePort, fixed: NodePort, *, axis: str) -> float:
    if axis == "x":
        return fixed.point.x - mover.point.x
    if axis == "y":
        return fixed.point.y - mover.point.y
    raise ValueError(f"unknown axis: {axis!r}")


def _route_uses_node(route: tuple[Point, ...], node: Node) -> bool:
    return any(node.bbox.contains_point(point) for point in route)


def _orthogonal_route(route: tuple[Point, ...]) -> tuple[Point, ...]:
    if len(route) < 2:
        return route

    orthogonal = [route[0]]
    for index, end in enumerate(route[1:], start=1):
        start = orthogonal[-1]
        if same_point(start, end):
            continue
        if _axis_aligned(start, end):
            orthogonal.append(end)
            continue

        next_point = route[index + 1] if index + 1 < len(route) else None
        bend = _orthogonal_bend(start, end, next_point)
        if not same_point(start, bend):
            orthogonal.append(bend)
        if not same_point(orthogonal[-1], end):
            orthogonal.append(end)

    return _simplify_orthogonal_route(orthogonal)


def _orthogonal_bend(start: Point, end: Point, next_point: Point | None) -> Point:
    if next_point is not None:
        if abs(end.x - next_point.x) <= 1e-6:
            return Point(end.x, start.y)
        if abs(end.y - next_point.y) <= 1e-6:
            return Point(start.x, end.y)
    return Point(end.x, start.y)


def _simplify_orthogonal_route(route: list[Point]) -> tuple[Point, ...]:
    simplified: list[Point] = []
    for point in route:
        if simplified and same_point(simplified[-1], point):
            continue
        simplified.append(point)
        while len(simplified) >= 3:
            a, b, c = simplified[-3:]
            if not _collinear(a, b, c):
                break
            simplified.pop(-2)
    return tuple(simplified)


def _axis_aligned(a: Point, b: Point) -> bool:
    return abs(a.x - b.x) <= 1e-6 or abs(a.y - b.y) <= 1e-6


def _collinear(a: Point, b: Point, c: Point) -> bool:
    return (
        abs(a.x - b.x) <= 1e-6
        and abs(b.x - c.x) <= 1e-6
        or abs(a.y - b.y) <= 1e-6
        and abs(b.y - c.y) <= 1e-6
    )


def _coerce_anchor(value) -> Point:
    point = getattr(value, "point", value)
    return _coerce_point(point)


def _coerce_point(value: Point | tuple[float, float]) -> Point:
    point = getattr(value, "point", value)
    if isinstance(point, Point):
        return point
    x, y = point
    return Point(float(x), float(y))
