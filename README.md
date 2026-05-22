# safefigures

safefigures is a small Python library for generating vector PDF figures that are safe to
include in LaTeX papers. It is designed for workflows that generate figures through
constrained Python code instead of raw TikZ/SVG/PDF coordinates.

The core rule is simple: invalid diagrams do not render. Before writing a PDF,
safefigures checks that:

- node boxes, text, labels, and arrows stay inside the page,
- node boxes have enough room for their text,
- nodes do not overlap each other,
- arrows attach exactly to node boundaries,
- arrows do not pass through unrelated nodes,
- arrows do not run through text inside outline-free transparent text boxes,
- arrow labels are placed in free space.

The output is a vector PDF, so text and geometry remain sharp when the figure is
embedded in a final PDF document, including documents generated with LaTeX.

## Install

```bash
python -m pip install .
```

## Quick Start

```python
from safefigures import ArrowStyle, BoxStyle, Figure, TextStyle, cm


def main() -> None:
    fig = Figure(
        width=20.0 * cm,
        height=7.5 * cm,
        margin=0.45 * cm,
        clearance=0.25 * cm,
        default_box_style=BoxStyle(radius=3, fill="#f8fafc", stroke="#1f2937"),
        default_text_style=TextStyle(size=8.5),
        default_arrow_style=ArrowStyle(stroke="#1f2937"),
    )
    grid = fig.grid(rows=2, cols=4, gap=(0.7 * cm, 0.55 * cm))

    prompt = grid.node(0, 0, "Prompt")
    planner = grid.node(0, 1, "safefigures API")
    layout = grid.node(0, 2, "Constraint layout")
    pdf = grid.node(0, 3, "Vector PDF")
    validator = grid.node(1, 1, "Validation")
    latex = grid.node(1, 3, "LaTeX paper")

    fig.connect(prompt, planner)
    fig.connect(planner, layout, label="nodes")
    fig.connect(layout, pdf, label="routes")
    fig.connect(validator, planner, label="validates")
    fig.connect(pdf, latex)

    fig.save_pdf("examples/paper_pipeline.pdf")


if __name__ == "__main__":
    main()
```

If any object would overlap or any arrow cannot be routed safely, safefigures raises
`SafefiguresError` instead of producing a bad PDF. Some invalid placements, such as
overlapping nodes, fail immediately when the object is created.

## API

### Overview

Import public objects from `safefigures`:

```python
from safefigures import (
    ANCHOR_FRACTIONS,
    ArrowStyle,
    BBox,
    BoxStyle,
    Color,
    Compartment,
    CompartmentNode,
    CompartmentSpec,
    Edge,
    Figure,
    FreeArrow,
    INTERIOR_ANCHOR_FRACTIONS,
    Label,
    LayoutError,
    NodePort,
    Panel,
    Point,
    RouteAnchor,
    RoutingError,
    SafefiguresError,
    TextBox,
    TextSpan,
    TextStyle,
    ValidationError,
    cm,
    inch,
    mm,
    pt,
)
```

Rules:

- Use PDF points for all coordinates. `pt` is `1.0`; `inch`, `cm`, and `mm` are
  point conversion helpers.
- The coordinate origin is the bottom-left corner of the PDF page.
- Create diagrams through `Figure`; do not instantiate returned model objects directly
  unless a method explicitly accepts them.
- Treat layout validation as part of the API. Invalid geometry raises `LayoutError`
  during construction or `ValidationError` during `save_pdf()`.
- Prefer `grid()`, `node_in()`, `connect()`, ports, and `*_between()` helpers over raw
  coordinate arithmetic when possible.

### `Figure`

Create one page-sized vector drawing surface:

```python
fig = Figure(
    width=6.0 * inch,
    height=3.5 * inch,
    margin=18.0,
    clearance=8.0,
    default_box_style=None,
    default_text_style=None,
    default_arrow_style=None,
)
```

Arguments:

- `width`, `height`: page size in points.
- `margin`: inset used by `content_bbox` and default grid bounds.
- `clearance`: minimum spacing used by node overlap checks and routing validation.
- `default_box_style`, `default_text_style`, `default_arrow_style`: defaults used by
  nodes, text boxes, labels, arrows, and edges when no explicit style is passed.

Readable properties:

- `fig.page_bbox`: `BBox(0, 0, width, height)`.
- `fig.content_bbox`: page bounds inset by `margin`.
- `fig.nodes`, `fig.edges`, `fig.panels`, `fig.labels`, `fig.free_arrows`: immutable
  tuples of created objects.

Output and validation:

```python
report = fig.validate()
fig.save_pdf("figure.pdf")
fig.save("figure.pdf")
```

- `validate()` returns a `ValidationReport` with `ok`, `issues`, and
  `raise_if_failed()`.
- `save_pdf()` validates first and writes a vector PDF only if validation succeeds.
- `save()` is an alias for `save_pdf()`.
- Calling `validate()` or `save_pdf()` prepares routed edges. Read `edge.route` after
  validation when route points are needed.

### Layout

Use `grid()` for regular layouts:

```python
grid = fig.grid(rows=2, cols=4, gap=(0.7 * cm, 0.55 * cm))
cell = grid.cell(0, 1)
node = grid.node(0, 1, "Label")
```

API:

- `fig.grid(rows, cols, gap=18.0, bounds=None) -> GridLayout`
- `grid.cell(row, col) -> BBox`
- `grid.node(row, col, text, **kwargs) -> Node`

Rules:

- `rows` and `cols` must be positive.
- `gap` may be one number or `(gap_x, gap_y)`.
- `bounds` defaults to `fig.content_bbox`.
- `grid.node()` delegates to `fig.node_in()`, so it centers the node in the cell and
  fails if the node cannot fit.

### Nodes And Boxes

Use `node()` for a normal shape that may grow to fit text:

```python
node = fig.node(
    "Application",
    x=30,
    y=70,
    width=100,
    height=34,
    style=BoxStyle(fill="#dbeafe"),
    text_style=TextStyle(size=9),
    text_align="center",
    text_valign="middle",
)
```

Use `BoxStyle(shape=...)` for UML-style and diagram nodes:

```python
hook = fig.text_box(
    "Hotpatching\nmechanism\nsyscall hook",
    x=40,
    y=80,
    width=120,
    height=54,
    style=BoxStyle(shape="hexagon", shape_inset=16, fill="#ffd28e"),
    text_align="center",
)
signal = fig.text_box(
    "SIGSEGV",
    x=190,
    y=70,
    width=90,
    height=70,
    style=BoxStyle(shape="burst", burst_points=12, fill="#ff6b65"),
    text_align="center",
)
```

API:

- `fig.node(text, *, id=None, x=None, y=None, width=None, height=None, style=None, text_style=None, max_text_width=150.0, text_align="center", text_valign="middle", rich_text=False) -> Node`
- `fig.node_in(bounds, text, *, id=None, width=None, height=None, style=None, text_style=None, max_text_width=None, text_align="center", text_valign="middle", rich_text=False) -> Node`
- `fig.box(*args, **kwargs) -> Node`

Rules:

- `node()` requires both `x` and `y`; they are the bottom-left corner.
- If `width` or `height` is omitted, `node()` uses the natural text size plus padding.
- If `width` or `height` is too small, `node()` grows the box to fit text and style
  minimums.
- `node_in()` centers the node inside a `BBox` and raises `LayoutError` if it cannot
  fit.
- `box()` is an alias for `node()`.
- Set `BoxStyle(shape=...)` to `"rectangle"`, `"hexagon"`, `"diamond"`,
  `"ellipse"`, or `"burst"`. Rectangle nodes still use `radius` for rounded corners.
- `shape_inset` controls the side slope of hexagons. `burst_points` and
  `burst_inner_ratio` control burst/star nodes.
- `text_align` must be `left`, `center`, or `right`.
- `text_valign` must be `top`, `middle`, `center`, or `bottom`.

Returned node API:

- `node.id`, `node.text`, `node.bbox`, `node.style`, `node.text_style`.
- `node.center -> Point`.
- `node.text_bbox -> BBox`, the actual occupied text area after alignment and padding.
- `node.port(side, fraction=0.5) -> NodePort`.
- `node.ports(side=None, fractions=ANCHOR_FRACTIONS) -> tuple[NodePort, ...]`.

Port rules:

- `side` must be `left`, `right`, `bottom`, or `top`.
- Fractions are in the `0.0..1.0` range.
- On `top` and `bottom`, fractions run left-to-right.
- On `left` and `right`, fractions run bottom-to-top.
- `ANCHOR_FRACTIONS` is `(0.0, 0.25, 0.5, 0.75, 1.0)`.
- `INTERIOR_ANCHOR_FRACTIONS` is `(0.25, 0.5, 0.75)`.

### Compartment Boxes

Use `compartment_box()` for UML class-style boxes and header/body diagram blocks:

```python
hook_box = fig.compartment_box(
    [
        CompartmentSpec(
            "open() Hook",
            height=24,
            style=BoxStyle(fill="#cfe3f8", outline=False, stroke=None),
            text_style=TextStyle(font="Helvetica-Bold", size=11),
        ),
        CompartmentSpec(
            "- Call real open()\n- Track matching file descriptors",
            style=BoxStyle(fill="#ffffff", outline=False, stroke=None),
            text_style=TextStyle(size=10),
            text_align="left",
        ),
    ],
    x=40,
    y=40,
    width=260,
    height=92,
    style=BoxStyle(fill=None, background=False, radius=0),
)
```

API:

- `CompartmentSpec(text, height=None, style=None, text_style=None, text_align="center", text_valign="middle", rich_text=False)`.
- `fig.compartment_box(compartments, *, x, y, width, height, id=None, style=None) -> CompartmentNode`.

Rules:

- `compartments` must contain at least one `CompartmentSpec`.
- Fixed `height` values are consumed first; compartments with `height=None` split the
  remaining height equally.
- Each compartment validates its own text against its own padding and dimensions.
- The returned `CompartmentNode` behaves like a normal node for ports, arrows, overlap
  checks, and rendering order.

### Text Boxes

Use `text_box()` for exact-size text containers:

```python
box = fig.text_box(
    "for each chunk:\n  stream_floats_to_dram(...)\n  sfence()",
    x=30,
    y=40,
    width=220,
    height=70,
    text_align="left",
)
```

API:

- `fig.text_box(text, *, x, y, width, height, id=None, style=None, text_style=None, text_align="left", text_valign="middle", rich_text=False) -> TextBox`
- `fig.text_box_at(text, anchor, *, width, height, id=None, style=None, text_style=None, text_align="center", text_valign="middle", rich_text=False, offset=None) -> TextBox`
- `fig.text_box_between(text, anchor_a, anchor_b, *, width, height, id=None, style=None, text_style=None, text_align="left", text_valign="middle", rich_text=False, offset=None) -> TextBox`
- `fig.arrow_text_box(text, arrow, *, width, height, anchor=None, segment_index=None, horizontal_segment_index=None, fraction=0.5, id=None, style=None, text_style=None, text_align="center", text_valign="middle", rich_text=False, offset=None) -> TextBox`
- `fig.bbox_at(anchor, *, width, height, offset=None) -> BBox`

Rules:

- `text_box()` keeps the requested `width` and `height`; it does not grow.
- If text cannot fit inside the content area after padding, `text_box()` raises
  `LayoutError`.
- Text boxes use vertical middle alignment by default. Pass
  `text_valign="top"` or `text_valign="bottom"` only when that placement is
  intentional.
- Use `BoxStyle(background=False, outline=False, fill=None, stroke=None)` for an
  outline-free transparent text container.
- Use `BoxStyle(background=True, outline=False, fill="#ffffff", stroke=None)` for an
  outline-free text container that still draws a background.
- Transparent text containers still protect their actual text area from crossing
  arrows.
- `text_box_at()` centers the text box on one anchor. Anchors may be `Point`,
  `(x, y)`, `NodePort`, or `RouteAnchor`.
- `text_box_between()` centers the text box between two anchors. Anchors may be
  `Point`, `(x, y)`, or a `RouteAnchor`.
- `arrow_text_box()` centers the text box on an arrow anchor or route fraction. By
  default it uses an outline-free white background so the arrow runs underneath the
  label without showing through. The owning arrow is allowed to pass under that box;
  other arrows and edges still treat the box as an obstacle.

Rich text:

```python
fig.text_box(
    '<p align="center" style="font-size: 16pt"><b>Per-Monitor Loop</b></p>'
    '<br/>'
    '<p align="left"><code>assigned = shard<br/>while polling:</code></p>',
    x=30,
    y=40,
    width=220,
    height=70,
    rich_text=True,
)
```

- Set `rich_text=True` to enable HTML-like inline formatting.
- Supported tags are `<span color="...">`, `<span style="color: ...">`,
  `<font color="...">`, `<b>`, `<strong>`, `<code>`, `<br>`, and `<br/>`.
- Supported block alignment tags are `<p align="left|center|right">`,
  `<p style="text-align: ...">`, matching `<div ...>` forms, and `<center>`.
- `style="font-size: 16pt"` or `size="16"` sets span or block-local PDF-point
  text size. Rich text measurement, wrapping, vertical placement, and collision
  boxes use the same per-span font size as rendering.
- A rich-text line with explicit alignment overrides the surrounding `text_align`
  value; lines without explicit alignment still use `text_align`.
- `<b>` and `<strong>` use the bold form of the current PDF base font when a
  built-in ReportLab bold face is known. `<code>` uses Courier.
- Colors accept `#rrggbb`, `#rgb`, `rgb(r, g, b)`, `rgba(r, g, b, a)`, and common CSS
  names such as `black`, `white`, `red`, `blue`, `teal`, and `purple`.
- `rgba()` alpha is accepted for CSS compatibility but rendered as opaque PDF text.
- `TextSpan(text, color=None, bold=False, code=False, size=None)` is the public span
  representation stored in measured rich text blocks.

### Labels And Panels

Use `panel()` for background or grouping boxes:

```python
panel = fig.panel(x=10, y=10, width=300, height=160, style=BoxStyle(fill="#f8fafc"))
```

Use `label()` for standalone text:

```python
label = fig.label("Kernel space", x=20, y=150, width=120, height=18)
```

API:

- `fig.panel(*, x, y, width, height, id=None, style=None) -> Panel`
- `fig.label(text, *, x, y, width, height, id=None, text_style=None, align="center", valign="middle", rich_text=False) -> Label`
- `fig.label_between(text, anchor_a, anchor_b, *, width, height, id=None, text_style=None, align="center", valign="middle", rich_text=False, offset=None) -> Label`
- `fig.bbox_between(anchor_a, anchor_b, *, width, height, offset=None) -> BBox`

Rules:

- Panels must stay inside the page.
- Labels must stay inside the page and must have enough height for wrapped text.
- `label_between()` and `bbox_between()` center fixed-size boxes between two anchors.
- `offset` may be `Point` or `(dx, dy)` and is applied after midpoint calculation.

Returned object API:

- `Panel`: `id`, `bbox`, `style`.
- `Label`: `id`, `text`, `bbox`, `text_block`, `text_style`, `align`, `valign`,
  `text_bbox`.

### Arrows And Edges

Use `connect()` for automatically routed node-to-node arrows:

```python
edge = fig.connect(source, target, label="message")
```

API:

- `fig.connect(source, target, *, id=None, label=None, style=None, text_style=None) -> Edge`

Rules:

- `source` and `target` may be a returned node object or a node id string.
- Self-edges are not supported.
- Routes are orthogonal polylines.
- Routing tries the standard node ports and chooses the shortest valid route.
- Edge labels are placed automatically near the route and are rejected if no safe
  label position exists.
- Edge routes and label boxes are prepared by `validate()` and `save_pdf()`.

Use `arrow()` for a manually routed free arrow:

```python
arrow = fig.arrow(
    [
        source.port("right", 0.25),
        Point(180, 120),
        target.port("left", 0.75),
    ]
)
```

API:

- `fig.arrow(points, *, id=None, style=None, avoid_nodes=True, override=False, orthogonal=False) -> FreeArrow`

Rules:

- `points` must contain at least two node ports, `Point`, or `(x, y)` values.
- With the default `override=False`, a two-point arrow between opposite horizontal
  ports or opposite vertical ports may move the less-connected endpoint node so the
  two ports align and the arrow can be drawn as one parallel straight segment.
- Set `override=True` to keep endpoint node coordinates exactly as supplied; the
  route itself still follows `orthogonal`.
- All points must be inside the page.
- With the default `orthogonal=False`, free arrows connect each adjacent input point
  directly, preserving point-to-point straight segments.
- Set `orthogonal=True` only when a right-angle route is wanted. In that mode, every
  diagonal input segment is replaced by horizontal/vertical segments so every routed
  segment is axis-aligned.
- With `avoid_nodes=True`, free arrows are rejected if they cross node boxes or their
  clearance area.
- Free arrows always reject intersections with protected text areas inside
  outline-free transparent text boxes.
- Use `avoid_nodes=False` only when a free arrow intentionally touches or enters a
  visible node.

Returned routed object API:

- `FreeArrow`: `id`, `route`, `style`, `avoid_nodes`.
- `Edge`: `id`, `source`, `target`, `label`, `style`, `text_style`, `route`,
  `label_bbox`, `label_block`.
- Both `FreeArrow` and `Edge` support `point_at(fraction)`,
  `segment_point(segment_index, fraction)`, `segment_anchor(segment_index, fraction)`,
  `segment_anchors(fractions=ANCHOR_FRACTIONS)`,
  `horizontal_segment_anchor(horizontal_segment_index, fraction)`, and
  `horizontal_segment_anchors(fractions=INTERIOR_ANCHOR_FRACTIONS)`.

Anchor rules:

- `point_at(fraction)` measures along the full routed polyline length.
- `segment_point(segment_index, fraction)` measures along one straight segment.
- `segment_anchors()` returns `RouteAnchor(segment_index, fraction, point)` values for
  each route segment.
- `horizontal_segment_anchor()` counts only non-zero horizontal route segments, so
  vertical bends in an orthogonal arrow do not affect the requested horizontal segment
  index.
- `horizontal_segment_anchors()` returns the 25%, 50%, and 75% points for every
  non-zero horizontal route segment by default.
- `RouteAnchor` exposes `segment_index`, `fraction`, `point`, `x`, and `y`.
- Fractions must be in the `0.0..1.0` range.
- Segment indexes are zero-based.

### Styles

Use immutable style objects and pass them into `Figure` defaults or individual drawing
methods:

```python
box_style = BoxStyle(fill="#dbeafe", stroke="#1f2937", radius=3)
text_style = TextStyle(font="Helvetica", size=9, color="#111827")
arrow_style = ArrowStyle(stroke="#1f2937", stroke_width=1.1)
```

API:

- `Color(r, g, b)`: RGB channels in the `0.0..1.0` range.
- `Color.from_hex(value) -> Color`: accepts three or six hex digits, with or without a
  leading `#`.
- `TextStyle(font="Helvetica", size=9.0, leading=None, color="#111827")`.
- `BoxStyle(fill="#ffffff", stroke="#111827", background=True, outline=True, stroke_width=1.0, radius=3.0, shape="rectangle", shape_inset=14.0, burst_points=12, burst_inner_ratio=0.68, padding_x=8.0, padding_y=6.0, min_width=64.0, min_height=30.0)`.
- `ArrowStyle(stroke="#111827", stroke_width=1.1, head_length=7.0, head_width=5.0, dash=None, label_fill="#ffffff", label_padding_x=3.5, label_padding_y=2.0)`.

Color rules:

- Style colors may be `Color` objects or strings.
- String colors may be hex, `rgb(...)`, `rgba(...)`, or supported names.
- `background=False` disables fill drawing even when `fill` is set.
- `outline=False` disables border drawing even when `stroke` is set.
- `fill=None` means no fill. `stroke=None` means no stroke.

### Geometry

Use `Point` and `BBox` for explicit geometry and anchors:

```python
p = Point(10, 20)
box = BBox(10, 20, 120, 40)
```

`Point` API:

- `Point(x, y)`.
- `point.moved(dx=0.0, dy=0.0) -> Point`.

`BBox` API:

- `BBox(x, y, width, height)`.
- `left`, `right`, `bottom`, `top`, `center`.
- `inflated(amount) -> BBox`.
- `contains_point(point, tolerance=...) -> bool`.
- `contains_bbox(other, tolerance=...) -> bool`.
- `intersects(other, tolerance=...) -> bool`.
- `touches_or_intersects(other, tolerance=...) -> bool`.
- `boundary_point(side) -> Point`.
- `boundary_point_at(side, fraction) -> Point`.

Rules:

- `width` and `height` must be non-negative.
- `boundary_point(side)` is equivalent to `boundary_point_at(side, 0.5)`.
- `boundary_point_at()` uses the same side and fraction rules as node ports.

### Errors

All safefigures exceptions inherit from `SafefiguresError`:

- `LayoutError`: invalid placement, duplicate ids, text overflow, out-of-page objects,
  or unsupported alignment values.
- `RoutingError`: no valid route can be found.
- `ValidationError`: final validation failed before PDF output.

Use `ValidationError` for save-time failures and `LayoutError` for construction-time
failures. `save_pdf()` does not write the PDF when validation fails.
