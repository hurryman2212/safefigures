"""Text measurement and wrapping."""

from __future__ import annotations

import re

from dataclasses import dataclass
from html.parser import HTMLParser
from reportlab.pdfbase.pdfmetrics import getAscent, getDescent, stringWidth

from safefigures.errors import LayoutError
from safefigures.geometry import BBox
from safefigures.styles import TextStyle, color

MEASUREMENT_TOLERANCE = 1e-6
_BOLD_FONT_BY_BASE_FONT = {
    "Courier": "Courier-Bold",
    "Courier-Oblique": "Courier-BoldOblique",
    "Helvetica": "Helvetica-Bold",
    "Helvetica-Oblique": "Helvetica-BoldOblique",
    "Times-Italic": "Times-BoldItalic",
    "Times-Roman": "Times-Bold",
}


@dataclass(frozen=True)
class TextSpan:
    text: str
    color: str | None = None
    bold: bool = False
    code: bool = False
    size: float | None = None


@dataclass(frozen=True)
class TextBlock:
    lines: tuple[str, ...]
    width: float
    height: float
    line_height: float
    span_lines: tuple[tuple[TextSpan, ...], ...] = ()
    line_aligns: tuple[str | None, ...] = ()
    line_heights: tuple[float, ...] = ()


@dataclass(frozen=True)
class _RichLine:
    spans: tuple[TextSpan, ...]
    align: str | None = None


@dataclass(frozen=True)
class _RichStyle:
    color: str | None = None
    bold: bool = False
    code: bool = False
    size: float | None = None


def text_width(text: str, style: TextStyle) -> float:
    if not text:
        return 0.0
    return float(stringWidth(text, style.font, style.size))


def font_metrics(style: TextStyle) -> tuple[float, float]:
    return _font_metrics(style.font, style.size)


def _font_metrics(font: str, size: float) -> tuple[float, float]:
    return float(getAscent(font, size)), abs(float(getDescent(font, size)))


def span_font(span: TextSpan, style: TextStyle) -> str:
    font = "Courier" if span.code else style.font
    if not span.bold:
        return font
    return _BOLD_FONT_BY_BASE_FONT.get(font, font)


def span_size(span: TextSpan, style: TextStyle) -> float:
    return span.size if span.size is not None else style.size


def span_text_width(span: TextSpan, style: TextStyle) -> float:
    if not span.text:
        return 0.0
    return float(stringWidth(span.text, span_font(span, style), span_size(span, style)))


def span_line_width(spans: tuple[TextSpan, ...], style: TextStyle) -> float:
    return sum(span_text_width(span, style) for span in spans)


def span_metrics(span: TextSpan, style: TextStyle) -> tuple[float, float]:
    return _font_metrics(span_font(span, style), span_size(span, style))


def span_line_height(span: TextSpan, style: TextStyle) -> float:
    size = span_size(span, style)
    if span.size is None:
        return style.line_height
    if style.leading is None:
        return size * 1.2
    return style.leading * size / style.size


def line_metrics(spans: tuple[TextSpan, ...], style: TextStyle) -> tuple[float, float]:
    if not spans:
        return font_metrics(style)
    ascents: list[float] = []
    descents: list[float] = []
    for span in spans:
        ascent, descent = span_metrics(span, style)
        ascents.append(ascent)
        descents.append(descent)
    return max(ascents), max(descents)


def line_height(spans: tuple[TextSpan, ...], style: TextStyle) -> float:
    if not spans:
        return style.line_height
    return max(span_line_height(span, style) for span in spans)


def line_alignment(block: TextBlock, index: int, fallback: str) -> str:
    if index < len(block.line_aligns):
        return block.line_aligns[index] or fallback
    return fallback


def line_baselines(
    block: TextBlock, style: TextStyle, content: BBox, valign: str
) -> tuple[float, ...]:
    if not block.lines:
        return ()
    span_lines = block.span_lines or tuple((TextSpan(line),) for line in block.lines)
    line_heights = _block_line_heights(block, span_lines, style)
    first_ascent, _first_descent = line_metrics(span_lines[0], style)
    _last_ascent, last_descent = line_metrics(span_lines[-1], style)
    baseline_gap = sum(line_heights[:-1])
    actual_height = first_ascent + baseline_gap + last_descent

    if valign == "top":
        first_baseline = content.top - first_ascent
    elif valign == "bottom":
        first_baseline = content.bottom + last_descent + baseline_gap
    else:
        content_bottom = content.bottom + (content.height - actual_height) / 2.0
        first_baseline = content_bottom + last_descent + baseline_gap

    baselines: list[float] = []
    baseline = first_baseline
    for index, _line in enumerate(span_lines):
        baselines.append(baseline)
        if index < len(line_heights) - 1:
            baseline -= line_heights[index]
    return tuple(baselines)


def text_block_bbox(
    block: TextBlock,
    style: TextStyle,
    box: BBox,
    *,
    align: str,
    valign: str,
    padding_x: float = 0.0,
    padding_y: float = 0.0,
) -> BBox:
    """Return the actual area occupied by a laid-out text block."""

    content = BBox(
        box.x + padding_x,
        box.y + padding_y,
        max(box.width - 2.0 * padding_x, 0.0),
        max(box.height - 2.0 * padding_y, 0.0),
    )
    if not block.lines:
        return BBox(content.center.x, content.center.y, 0.0, 0.0)

    boxes: list[BBox] = []
    span_lines = block.span_lines or tuple((TextSpan(line),) for line in block.lines)
    baselines = line_baselines(block, style, content, valign)
    for index, spans in enumerate(span_lines):
        ascent, descent = line_metrics(spans, style)
        width = span_line_width(spans, style)
        current_align = line_alignment(block, index, align)
        if current_align == "left":
            x = content.left
        elif current_align == "right":
            x = content.right - width
        else:
            x = content.center.x - width / 2.0
        baseline = baselines[index]
        boxes.append(BBox(x, baseline - descent, width, ascent + descent))

    return _bbox_union(boxes)


def wrap_text(text: str, style: TextStyle, max_width: float | None = None) -> TextBlock:
    """Wrap text into a measured block.

    Long words are split by character so rendered text never exceeds max_width.
    """

    paragraphs = text.splitlines() or [""]
    lines: list[str] = []

    for paragraph in paragraphs:
        words = paragraph.split(" ")
        current = ""
        for word in words:
            if word == "" and current == "":
                continue
            candidate = word if current == "" else f"{current} {word}"
            if (
                max_width is None
                or text_width(candidate, style) <= max_width + MEASUREMENT_TOLERANCE
            ):
                current = candidate
                continue
            if current:
                lines.append(current)
            current = _split_long_word(word, style, max_width, lines)
        lines.append(current)

    if not lines:
        lines = [""]

    span_lines = tuple((TextSpan(line),) for line in lines)
    line_heights = tuple(line_height(spans, style) for spans in span_lines)
    measured_width = max(span_line_width(spans, style) for spans in span_lines)
    height = _text_block_height(span_lines, line_heights, style)

    if max_width is not None and measured_width > max_width + MEASUREMENT_TOLERANCE:
        raise LayoutError(
            f"text cannot fit within {max_width:.2f}pt: {text!r} needs {measured_width:.2f}pt"
        )

    line_aligns = tuple(None for _line in lines)
    return TextBlock(
        tuple(lines),
        measured_width,
        height,
        style.line_height,
        span_lines,
        line_aligns,
        line_heights,
    )


def wrap_rich_text(
    text: str, style: TextStyle, max_width: float | None = None
) -> TextBlock:
    """Wrap an HTML-like rich text subset into a measured block.

    Supported markup:
    - ``<span color="#008080">text</span>``
    - ``<span style="color: #008080">text</span>``
    - ``<font color="#008080">text</font>``
    - ``<b>bold text</b>`` / ``<strong>bold text</strong>``
    - ``<code>monospace text</code>``
    - ``<p align="center">centered line</p>``
    - ``<p style="text-align: right">right aligned line</p>``
    - ``<br>`` / ``<br/>``
    """

    rich_lines = _parse_rich_text(text)
    wrapped_lines: list[tuple[TextSpan, ...]] = []
    line_aligns: list[str | None] = []
    for rich_line in rich_lines:
        for wrapped_line in _wrap_span_line(rich_line.spans, style, max_width):
            wrapped_lines.append(wrapped_line)
            line_aligns.append(rich_line.align)

    if not wrapped_lines:
        wrapped_lines = [(TextSpan(""),)]
        line_aligns = [None]

    plain_lines = tuple("".join(span.text for span in line) for line in wrapped_lines)
    measured_width = max(span_line_width(line, style) for line in wrapped_lines)
    line_heights = tuple(line_height(line, style) for line in wrapped_lines)
    height = _text_block_height(tuple(wrapped_lines), line_heights, style)

    if max_width is not None and measured_width > max_width + MEASUREMENT_TOLERANCE:
        raise LayoutError(
            f"rich text cannot fit within {max_width:.2f}pt: needs {measured_width:.2f}pt"
        )

    return TextBlock(
        plain_lines,
        measured_width,
        height,
        style.line_height,
        tuple(wrapped_lines),
        tuple(line_aligns),
        line_heights,
    )


def _split_long_word(
    word: str,
    style: TextStyle,
    max_width: float | None,
    completed_lines: list[str],
) -> str:
    if (
        max_width is None
        or text_width(word, style) <= max_width + MEASUREMENT_TOLERANCE
    ):
        return word

    current = ""
    for char in word:
        candidate = current + char
        if text_width(candidate, style) <= max_width + MEASUREMENT_TOLERANCE:
            current = candidate
            continue
        if not current:
            raise LayoutError(
                f"single character {char!r} cannot fit within {max_width:.2f}pt"
            )
        completed_lines.append(current)
        current = char
    return current


def _bbox_union(boxes: list[BBox]) -> BBox:
    if not boxes:
        return BBox(0.0, 0.0, 0.0, 0.0)
    left = min(box.left for box in boxes)
    right = max(box.right for box in boxes)
    bottom = min(box.bottom for box in boxes)
    top = max(box.top for box in boxes)
    return BBox(left, bottom, right - left, top - bottom)


def _text_block_height(
    span_lines: tuple[tuple[TextSpan, ...], ...],
    line_heights: tuple[float, ...],
    style: TextStyle,
) -> float:
    if not span_lines:
        return 0.0
    first_ascent, _first_descent = line_metrics(span_lines[0], style)
    _last_ascent, last_descent = line_metrics(span_lines[-1], style)
    return first_ascent + sum(line_heights[:-1]) + last_descent


def _block_line_heights(
    block: TextBlock,
    span_lines: tuple[tuple[TextSpan, ...], ...],
    style: TextStyle,
) -> tuple[float, ...]:
    if block.line_heights:
        return block.line_heights
    return tuple(line_height(spans, style) for spans in span_lines)


class _RichTextParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self._line_spans: list[list[TextSpan]] = [[]]
        self._line_aligns: list[str | None] = [None]
        self._preserve_empty_lines: list[bool] = [False]
        self._styles: list[_RichStyle] = [_RichStyle()]
        self._aligns: list[str | None] = [None]

    @property
    def current_style(self) -> _RichStyle:
        return self._styles[-1]

    @property
    def current_align(self) -> str | None:
        return self._aligns[-1]

    def handle_starttag(self, tag: str, attrs) -> None:
        tag_name = tag.lower()
        attr_map = _attribute_map(attrs)
        if tag_name == "br":
            self._start_line(self.current_align, preserve_empty=True)
            return
        if tag_name in {"p", "div"}:
            self._start_block(_block_align(attr_map) or self.current_align)
            self._styles.append(
                _next_rich_style(tag_name, attr_map, self.current_style)
            )
            return
        if tag_name == "center":
            self._start_block("center")
            self._styles.append(
                _next_rich_style(tag_name, attr_map, self.current_style)
            )
            return
        self._styles.append(_next_rich_style(tag_name, attr_map, self.current_style))

    def handle_startendtag(self, tag: str, attrs) -> None:
        if tag.lower() == "br":
            self._start_line(self.current_align, preserve_empty=True)

    def handle_endtag(self, tag: str) -> None:
        tag_name = tag.lower()
        if tag_name in {"p", "div", "center"}:
            self._end_block()
            if len(self._styles) > 1:
                self._styles.pop()
            return
        if tag_name != "br" and len(self._styles) > 1:
            self._styles.pop()

    def handle_data(self, data: str) -> None:
        if data:
            if "\n" in data and not self.current_style.code and not data.strip():
                return
            self._append_data(data)

    def rich_lines(self) -> tuple[_RichLine, ...]:
        while (
            len(self._line_spans) > 1
            and not self._line_spans[-1]
            and not self._preserve_empty_lines[-1]
        ):
            self._line_spans.pop()
            self._line_aligns.pop()
            self._preserve_empty_lines.pop()

        lines = [
            _RichLine(_merge_adjacent_spans(tuple(spans)), align)
            for spans, align in zip(self._line_spans, self._line_aligns)
        ]
        return tuple(lines) or (_RichLine((TextSpan(""),), None),)

    def _start_block(self, align: str | None) -> None:
        if self._current_line_has_content() or self._current_line_preserves_empty():
            self._start_line(align)
        else:
            self._line_aligns[-1] = align
        self._aligns.append(align)

    def _end_block(self) -> None:
        parent_align = self._aligns[-2] if len(self._aligns) > 1 else None
        if not self._current_line_has_content() and self._line_aligns:
            self._line_aligns[-1] = parent_align
        if len(self._aligns) > 1:
            self._aligns.pop()

    def _append_data(self, data: str) -> None:
        parts = data.split("\n")
        for index, part in enumerate(parts):
            if index > 0:
                self._start_line(self.current_align, preserve_empty=True)
            if part:
                style = self.current_style
                self._line_spans[-1].append(
                    TextSpan(part, style.color, style.bold, style.code, style.size)
                )

    def _start_line(self, align: str | None, *, preserve_empty: bool = False) -> None:
        self._line_spans.append([])
        self._line_aligns.append(align)
        self._preserve_empty_lines.append(preserve_empty)

    def _current_line_has_content(self) -> bool:
        return bool(self._line_spans and self._line_spans[-1])

    def _current_line_preserves_empty(self) -> bool:
        return bool(self._preserve_empty_lines and self._preserve_empty_lines[-1])


def _parse_rich_text(text: str) -> tuple[_RichLine, ...]:
    parser = _RichTextParser()
    parser.feed(text)
    parser.close()
    return parser.rich_lines()


def _attribute_map(attrs) -> dict[str, str | None]:
    return {name.lower(): value for name, value in attrs}


def _next_rich_style(
    tag: str, attrs: dict[str, str | None], current: _RichStyle
) -> _RichStyle:
    color_value = _span_color(attrs)
    bold_value = _span_bold(tag, attrs)
    size_value = _span_size(attrs)
    return _RichStyle(
        color=color_value if color_value is not None else current.color,
        bold=bold_value if bold_value is not None else current.bold,
        code=current.code or _span_code(tag, attrs),
        size=size_value if size_value is not None else current.size,
    )


def _span_color(attrs: dict[str, str | None]) -> str | None:
    if attrs.get("color"):
        return _validated_color(attrs["color"])
    value = _css_property(attrs, "color")
    if value:
        return _validated_color(value)
    return None


def _span_bold(tag: str, attrs: dict[str, str | None]) -> bool | None:
    if tag in {"b", "strong"}:
        return True
    value = _css_property(attrs, "font-weight")
    if value is None:
        return None
    cleaned = value.strip().lower()
    if cleaned in {"bold", "bolder"}:
        return True
    if cleaned in {"normal", "lighter"}:
        return False
    if cleaned.isdigit():
        return int(cleaned) >= 600
    return None


def _span_size(attrs: dict[str, str | None]) -> float | None:
    value = attrs.get("size") or _css_property(attrs, "font-size")
    if value:
        return _validated_size(value)
    return None


def _span_code(tag: str, attrs: dict[str, str | None]) -> bool:
    if tag == "code":
        return True
    family = _css_property(attrs, "font-family")
    if family is None:
        return False
    return any(name in family.lower() for name in ("monospace", "courier"))


def _block_align(attrs: dict[str, str | None]) -> str | None:
    if attrs.get("align"):
        return _validated_align(attrs["align"])
    value = _css_property(attrs, "text-align")
    if value:
        return _validated_align(value)
    return None


def _css_property(attrs: dict[str, str | None], name: str) -> str | None:
    style = attrs.get("style") or ""
    match = re.search(
        rf"(?:^|;)\s*{re.escape(name)}\s*:\s*([^;]+)",
        style,
        flags=re.IGNORECASE,
    )
    if match:
        return match.group(1)
    return None


def _validated_align(value: str | None) -> str | None:
    if value is None:
        return None
    cleaned = value.strip().lower()
    if cleaned not in {"left", "center", "right"}:
        raise LayoutError(f"unsupported rich text alignment: {cleaned!r}")
    return cleaned


def _validated_color(value: str | None) -> str | None:
    if value is None:
        return None
    cleaned = value.strip()
    try:
        color(cleaned)
    except ValueError as exc:
        raise LayoutError(f"unsupported rich text color: {cleaned!r}") from exc
    return cleaned


def _validated_size(value: str | None) -> float | None:
    if value is None:
        return None
    cleaned = value.strip().lower()
    match = re.fullmatch(r"([0-9]+(?:\.[0-9]+)?)(pt|px)?", cleaned)
    if not match:
        raise LayoutError(f"unsupported rich text font size: {cleaned!r}")
    size = float(match.group(1))
    if size <= 0.0:
        raise LayoutError(f"rich text font size must be positive: {cleaned!r}")
    return size


def _wrap_span_line(
    spans: tuple[TextSpan, ...],
    style: TextStyle,
    max_width: float | None,
) -> list[tuple[TextSpan, ...]]:
    if max_width is None:
        return [_merge_adjacent_spans(spans)]

    lines: list[tuple[TextSpan, ...]] = []
    current: list[TextSpan] = []
    for token in _span_tokens(spans):
        candidate = _merge_adjacent_spans(tuple(current + [token]))
        if span_line_width(candidate, style) <= max_width + MEASUREMENT_TOLERANCE:
            current.append(token)
            continue
        if current:
            lines.append(_merge_adjacent_spans(tuple(current)))
            current = []
        if token.text.isspace():
            continue
        if span_text_width(token, style) <= max_width + MEASUREMENT_TOLERANCE:
            current.append(token)
            continue
        pieces = _split_long_span(token, style, max_width)
        lines.extend((piece,) for piece in pieces[:-1])
        current = [pieces[-1]] if pieces else []

    lines.append(_merge_adjacent_spans(tuple(current)))
    return lines


def _span_tokens(spans: tuple[TextSpan, ...]) -> list[TextSpan]:
    tokens: list[TextSpan] = []
    for span in spans:
        for token in re.findall(r"\S+|\s+", span.text):
            tokens.append(TextSpan(token, span.color, span.bold, span.code, span.size))
    return tokens


def _split_long_span(
    span: TextSpan, style: TextStyle, max_width: float
) -> list[TextSpan]:
    pieces: list[TextSpan] = []
    current = ""
    for char in span.text:
        candidate = current + char
        candidate_span = TextSpan(
            candidate, span.color, span.bold, span.code, span.size
        )
        if span_text_width(candidate_span, style) <= max_width + MEASUREMENT_TOLERANCE:
            current = candidate
            continue
        if not current:
            raise LayoutError(
                f"single character {char!r} cannot fit within {max_width:.2f}pt"
            )
        pieces.append(TextSpan(current, span.color, span.bold, span.code, span.size))
        current = char
    if current:
        pieces.append(TextSpan(current, span.color, span.bold, span.code, span.size))
    return pieces


def _merge_adjacent_spans(spans: tuple[TextSpan, ...]) -> tuple[TextSpan, ...]:
    merged: list[TextSpan] = []
    for span in spans:
        if not span.text:
            continue
        if (
            merged
            and merged[-1].color == span.color
            and merged[-1].bold == span.bold
            and merged[-1].code == span.code
            and merged[-1].size == span.size
        ):
            merged[-1] = TextSpan(
                merged[-1].text + span.text,
                span.color,
                span.bold,
                span.code,
                span.size,
            )
        else:
            merged.append(span)
    return tuple(merged) or (TextSpan(""),)
