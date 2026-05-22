"""PDF renderer backed by ReportLab."""

from __future__ import annotations

from dataclasses import replace
from math import atan2, cos, hypot, sin
from pathlib import Path
from reportlab.pdfgen import canvas
from typing import Any

from safefigures.geometry import BBox, Point
from safefigures.styles import Color, color
from safefigures.text import TextBlock, TextSpan, line_alignment, line_baselines
from safefigures.text import span_font, span_line_width, span_size, span_text_width


def render_pdf(figure: Any, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    pdf = canvas.Canvas(
        str(path), pagesize=(figure.width, figure.height), pageCompression=1
    )
    pdf.setTitle(path.stem)

    for panel in figure.panels:
        _draw_panel(pdf, panel)
    for arrow in figure.free_arrows:
        _draw_free_arrow(pdf, arrow)
    for edge in figure.edges:
        _draw_edge(pdf, edge)
    for node in figure.nodes:
        _draw_node(pdf, node)
    for label in figure.labels:
        _draw_standalone_label(pdf, label)
    for edge in figure.edges:
        _draw_edge_label(pdf, edge)

    pdf.showPage()
    pdf.save()


def _draw_panel(pdf: canvas.Canvas, panel: Any) -> None:
    box = panel.bbox
    style = panel.style
    _draw_box(pdf, box, style)


def _draw_node(pdf: canvas.Canvas, node: Any) -> None:
    box = node.bbox
    style = node.style
    if getattr(node, "compartments", ()):
        _draw_compartment_node(pdf, node)
        return

    _draw_box(pdf, box, style)

    _draw_text_block(
        pdf,
        node.text_block,
        node.text_style,
        box,
        align=node.text_align,
        valign=node.text_valign,
        padding_x=style.padding_x,
        padding_y=style.padding_y,
    )


def _draw_box(pdf: canvas.Canvas, box: BBox, style) -> None:
    fill = 1 if style.background and style.fill is not None else 0
    stroke = (
        1
        if style.outline and style.stroke is not None and style.stroke_width > 0
        else 0
    )

    if fill:
        _set_fill(pdf, color(style.fill))
    if stroke:
        _set_stroke(pdf, color(style.stroke), style.stroke_width)
    if not fill and not stroke:
        return

    if style.shape.lower() != "rectangle":
        _draw_non_rect_box(pdf, box, style, stroke=stroke, fill=fill)
        return

    if fill:
        if style.radius > 0:
            pdf.roundRect(
                box.x, box.y, box.width, box.height, style.radius, stroke=0, fill=1
            )
        else:
            pdf.rect(box.x, box.y, box.width, box.height, stroke=0, fill=1)

    if not stroke:
        return

    inset = style.stroke_width / 2.0
    stroke_width = max(box.width - style.stroke_width, 0.0)
    stroke_height = max(box.height - style.stroke_width, 0.0)
    if stroke_width == 0.0 or stroke_height == 0.0:
        return

    stroke_radius = max(style.radius - inset, 0.0)
    if style.radius > 0:
        pdf.roundRect(
            box.x + inset,
            box.y + inset,
            stroke_width,
            stroke_height,
            stroke_radius,
            stroke=1,
            fill=0,
        )
    else:
        pdf.rect(
            box.x + inset,
            box.y + inset,
            stroke_width,
            stroke_height,
            stroke=1,
            fill=0,
        )


def _draw_non_rect_box(
    pdf: canvas.Canvas, box: BBox, style, *, stroke: int, fill: int
) -> None:
    if not stroke and not fill:
        return
    if style.shape.lower() == "ellipse":
        pdf.ellipse(box.x, box.y, box.right, box.top, stroke=stroke, fill=fill)
        return

    points = _shape_points(box, style)
    if not points:
        return
    path = pdf.beginPath()
    path.moveTo(points[0].x, points[0].y)
    for point in points[1:]:
        path.lineTo(point.x, point.y)
    path.close()
    pdf.drawPath(path, stroke=stroke, fill=fill)


def _shape_points(box: BBox, style) -> tuple[Point, ...]:
    shape = style.shape.lower()
    if shape == "hexagon":
        inset = min(max(style.shape_inset, 0.0), box.width / 2.0)
        return (
            Point(box.left + inset, box.bottom),
            Point(box.right - inset, box.bottom),
            Point(box.right, box.center.y),
            Point(box.right - inset, box.top),
            Point(box.left + inset, box.top),
            Point(box.left, box.center.y),
        )
    if shape == "diamond":
        return (
            Point(box.center.x, box.top),
            Point(box.right, box.center.y),
            Point(box.center.x, box.bottom),
            Point(box.left, box.center.y),
        )
    if shape == "burst":
        return _burst_points(box, style)
    return ()


def _burst_points(box: BBox, style) -> tuple[Point, ...]:
    points: list[Point] = []
    count = max(style.burst_points, 4)
    cx = box.center.x
    cy = box.center.y
    rx = box.width / 2.0
    ry = box.height / 2.0
    for index in range(count * 2):
        angle = 1.57079632679 + index * 3.14159265359 / count
        ratio = 1.0 if index % 2 == 0 else style.burst_inner_ratio
        points.append(Point(cx + rx * ratio * cos(angle), cy + ry * ratio * sin(angle)))
    return tuple(points)


def _draw_compartment_node(pdf: canvas.Canvas, node: Any) -> None:
    for compartment in node.compartments:
        _draw_compartment_fill(pdf, compartment)
    if (
        node.style.outline
        and node.style.stroke is not None
        and node.style.stroke_width > 0
    ):
        _draw_box(pdf, node.bbox, replace(node.style, background=False, fill=None))
    _draw_compartment_separators(pdf, node)
    for compartment in node.compartments:
        _draw_text_block(
            pdf,
            compartment.text_block,
            compartment.text_style,
            compartment.bbox,
            align=compartment.text_align,
            valign=compartment.text_valign,
            padding_x=compartment.style.padding_x,
            padding_y=compartment.style.padding_y,
        )


def _draw_compartment_fill(pdf: canvas.Canvas, compartment: Any) -> None:
    style = compartment.style
    if not style.background or style.fill is None:
        return
    _set_fill(pdf, color(style.fill))
    box = compartment.bbox
    pdf.rect(box.x, box.y, box.width, box.height, stroke=0, fill=1)


def _draw_compartment_separators(pdf: canvas.Canvas, node: Any) -> None:
    if (
        not node.style.outline
        or node.style.stroke is None
        or node.style.stroke_width <= 0
    ):
        return
    _set_stroke(pdf, color(node.style.stroke), node.style.stroke_width)
    for compartment in node.compartments[:-1]:
        y = compartment.bbox.bottom
        pdf.line(node.bbox.left, y, node.bbox.right, y)


def _draw_edge(pdf: canvas.Canvas, edge: Any) -> None:
    if len(edge.route) < 2:
        return
    _draw_arrow_route_line(pdf, edge.route, edge.style)
    _draw_arrowhead(pdf, edge.route, edge.style)


def _draw_free_arrow(pdf: canvas.Canvas, arrow: Any) -> None:
    _draw_arrow_route_line(pdf, arrow.route, arrow.style)
    _draw_arrowhead(pdf, arrow.route, arrow.style)


def _draw_arrow_route_line(pdf: canvas.Canvas, route: tuple[Point, ...], style) -> None:
    shaft_route = _shaft_route(route, style)
    if len(shaft_route) < 2:
        return
    stroke = color(style.stroke)
    _set_stroke(pdf, stroke, style.stroke_width)
    if style.dash:
        pdf.setDash(style.dash)
    else:
        pdf.setDash()
    pdf.setFillColorRGB(stroke.r, stroke.g, stroke.b)
    path = pdf.beginPath()
    path.moveTo(shaft_route[0].x, shaft_route[0].y)
    for point in shaft_route[1:]:
        path.lineTo(point.x, point.y)
    pdf.drawPath(path, stroke=1, fill=0)
    pdf.setDash()


def _draw_arrowhead(
    pdf: canvas.Canvas,
    route: tuple[Point, ...],
    style,
) -> None:
    if style.head_length <= 0.0 or style.head_width <= 0.0:
        return

    stroke = color(style.stroke)
    _set_fill(pdf, stroke)
    end = route[-1]
    before = route[-2]
    angle = atan2(end.y - before.y, end.x - before.x)
    length = style.head_length
    half_width = style.head_width / 2.0

    back = Point(end.x - length * cos(angle), end.y - length * sin(angle))
    left = Point(
        back.x + half_width * cos(angle + 1.57079632679),
        back.y + half_width * sin(angle + 1.57079632679),
    )
    right = Point(
        back.x + half_width * cos(angle - 1.57079632679),
        back.y + half_width * sin(angle - 1.57079632679),
    )

    path = pdf.beginPath()
    path.moveTo(end.x, end.y)
    path.lineTo(left.x, left.y)
    path.lineTo(right.x, right.y)
    path.close()
    pdf.drawPath(path, stroke=0, fill=1)


def _shaft_route(route: tuple[Point, ...], style) -> tuple[Point, ...]:
    if len(route) < 2 or style.head_length <= 0.0 or style.head_width <= 0.0:
        return route

    remaining = style.head_length
    shaft = list(route)
    while len(shaft) >= 2 and remaining > 0.0:
        start = shaft[-2]
        end = shaft[-1]
        length = _segment_length(start, end)
        if length == 0.0:
            shaft.pop()
            continue
        if length > remaining:
            fraction = (length - remaining) / length
            shaft[-1] = Point(
                start.x + (end.x - start.x) * fraction,
                start.y + (end.y - start.y) * fraction,
            )
            return tuple(shaft)
        remaining -= length
        shaft.pop()

    return tuple(shaft[:1])


def _draw_standalone_label(pdf: canvas.Canvas, label: Any) -> None:
    _draw_text_block(
        pdf,
        label.text_block,
        label.text_style,
        label.bbox,
        align=label.align,
        valign=label.valign,
    )


def _draw_edge_label(pdf: canvas.Canvas, edge: Any) -> None:
    if edge.label_bbox is None or edge.label_block is None:
        return

    box = edge.label_bbox
    _set_fill(pdf, color(edge.style.label_fill))
    _set_stroke(pdf, color(edge.style.stroke), 0.4)
    pdf.roundRect(box.x, box.y, box.width, box.height, 1.5, stroke=1, fill=1)

    _draw_text_block(
        pdf,
        edge.label_block,
        edge.text_style,
        box,
        align="center",
        valign="middle",
        padding_x=edge.style.label_padding_x,
        padding_y=edge.style.label_padding_y,
    )


def _draw_text_block(
    pdf: canvas.Canvas,
    block: TextBlock,
    text_style,
    box: BBox,
    *,
    align: str,
    valign: str,
    padding_x: float = 0.0,
    padding_y: float = 0.0,
) -> None:
    if not block.lines:
        return

    content = BBox(
        box.x + padding_x,
        box.y + padding_y,
        max(box.width - 2.0 * padding_x, 0.0),
        max(box.height - 2.0 * padding_y, 0.0),
    )
    span_lines = block.span_lines or tuple((TextSpan(line),) for line in block.lines)
    baselines = line_baselines(block, text_style, content, valign)
    for index, spans in enumerate(span_lines):
        width = span_line_width(spans, text_style)
        current_align = line_alignment(block, index, align)
        if current_align == "left":
            x = content.left
        elif current_align == "right":
            x = content.right - width
        else:
            x = content.center.x - width / 2.0
        y = baselines[index]
        cursor = x
        for span in spans:
            text = getattr(span, "text", str(span))
            if not text:
                continue
            span_color = getattr(span, "color", None) or text_style.color
            _set_fill(pdf, color(span_color))
            pdf.setFont(span_font(span, text_style), span_size(span, text_style))
            pdf.drawString(cursor, y, text)
            cursor += span_text_width(span, text_style)


def _set_fill(pdf: canvas.Canvas, value: Color) -> None:
    pdf.setFillColorRGB(value.r, value.g, value.b)


def _set_stroke(pdf: canvas.Canvas, value: Color, width: float) -> None:
    pdf.setStrokeColorRGB(value.r, value.g, value.b)
    pdf.setLineWidth(width)


def _segment_length(start: Point, end: Point) -> float:
    return hypot(end.x - start.x, end.y - start.y)
