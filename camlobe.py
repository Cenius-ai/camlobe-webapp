#!/usr/bin/env python3
"""CamLobe - radial cam profile plotter, displacement table, and segment editor.

Standard library only. Single file. No network, no colour, no animation.

Design tokens (committed direction, calm-precise / terminal dark):
    accent       #b45f3d   oklch(0.58 0.12 42)
    signal       status is carried by wording and alignment, never by colour
    type         system monospace, compact density
    separators   '=' for the title rule, '-' for section rules
These tokens are documentation for the character grid this tool renders: the
tool itself stays pure ASCII (no ANSI escapes) so output is byte-identical
when piped into a file.

Subcommands:
    plot   render the ASCII radial profile (optionally SVG + CSV)
    table  print the follower displacement table (optionally CSV)
    edit   interactive dwell / rise / return segment editor with JSON save
"""

from __future__ import annotations

import argparse
import csv
import json
import math
import os
import sys
import textwrap
from dataclasses import dataclass, replace

VERSION = "1.0.0"
PROG = "camlobe"

# --- design tokens ---------------------------------------------------------
# One accent for the primary reference mark (the SVG crosshair); every other
# mark is monochrome so status never depends on colour alone.
ACCENT_HEX = "#b45f3d"  # oklch(0.58 0.12 42)

# --- vocabulary ------------------------------------------------------------
SIMPLE_HARMONIC = "simple_harmonic"
CYCLOIDAL = "cycloidal"
CONSTANT_VELOCITY = "constant_velocity"
LAWS = (SIMPLE_HARMONIC, CYCLOIDAL, CONSTANT_VELOCITY)
KINDS = ("dwell", "rise", "return")

LAW_ALIASES = {
    "harmonic": SIMPLE_HARMONIC,
    "shm": SIMPLE_HARMONIC,
    "simple-harmonic": SIMPLE_HARMONIC,
    "simple_harmonic": SIMPLE_HARMONIC,
    "cycloid": CYCLOIDAL,
    "cycloidal": CYCLOIDAL,
    "cyc": CYCLOIDAL,
    "cv": CONSTANT_VELOCITY,
    "const": CONSTANT_VELOCITY,
    "constant": CONSTANT_VELOCITY,
    "const_vel": CONSTANT_VELOCITY,
    "constant_velocity": CONSTANT_VELOCITY,
    "constant-velocity": CONSTANT_VELOCITY,
}

ANGLE_TOLERANCE = 0.01       # degrees of slack accepted on the 360 degree closure
LIFT_TOLERANCE = 1e-6        # millimetres of slack accepted on rise/return balance
PROFILE_SAMPLES = 720       # samples around the cam for plot and SVG curves
MAX_TABLE_ROWS = 100_000

DEFAULT_WIDTH = 72
DEFAULT_HEIGHT = 24
DEFAULT_STEP = 5.0
MIN_WIDTH, MAX_WIDTH = 20, 200
MIN_HEIGHT, MAX_HEIGHT = 8, 80

EDITOR_HINT = "No segments loaded - run camlobe edit --segments cam.json to start"
EXAMPLE_PLOT = "python3 camlobe.py plot --segments examples/heart_cam.json"

CSV_HEADER = (
    "angle_deg",
    "displacement_mm",
    "velocity_mm_per_deg",
    "acceleration_mm_per_deg2",
)


class CamLobeError(Exception):
    """A user-facing failure: one line naming the field, segment, or path."""

    def __init__(self, message: str, hint: str | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.hint = hint


# ---------------------------------------------------------------------------
# Data model
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Segment:
    """One dwell / rise / return span of the cam cycle."""

    kind: str
    angle_deg: float
    law: str | None = None
    lift_mm: float | None = None

    @property
    def effective_law(self) -> str:
        return self.law if self.kind != "dwell" and self.law else SIMPLE_HARMONIC


@dataclass(frozen=True)
class Span:
    """A segment resolved onto the 360 degree cycle."""

    segment: Segment
    start_angle: float
    angle: float
    start_level: float
    end_level: float

    @property
    def end_angle(self) -> float:
        return self.start_angle + self.angle


@dataclass(frozen=True)
class CamSpec:
    """A validated cam definition: the single source of truth for geometry."""

    name: str
    base_radius_mm: float
    lift_mm: float
    roller_radius_mm: float | None
    segments: tuple[Segment, ...]
    source: str = ""
    spans: tuple[Span, ...] = ()

    def with_spans(self, spans: tuple[Span, ...]) -> "CamSpec":
        return replace(self, spans=spans)

    def segment_lift(self, segment: Segment) -> float:
        if segment.lift_mm is not None:
            return segment.lift_mm
        return self.lift_mm


@dataclass(frozen=True)
class DisplacementRow:
    angle_deg: float
    displacement_mm: float
    velocity_mm_per_deg: float
    acceleration_mm_per_deg2: float


@dataclass(frozen=True)
class ProfilePoint:
    angle_deg: float
    displacement_mm: float
    pitch_radius_mm: float
    x_mm: float
    y_mm: float
    cam_x_mm: float | None
    cam_y_mm: float | None


# ---------------------------------------------------------------------------
# Geometry build and validation helpers
# ---------------------------------------------------------------------------


def _resolve_spans(spec: CamSpec) -> tuple[Span, ...]:
    """Walk the segments once, assigning start angles and follower levels."""
    spans: list[Span] = []
    angle = 0.0
    level = 0.0
    for segment in spec.segments:
        if segment.kind == "dwell":
            end_level = level
        elif segment.kind == "rise":
            end_level = level + spec.segment_lift(segment)
        else:  # return
            end_level = level - spec.segment_lift(segment)
        spans.append(
            Span(
                segment=segment,
                start_angle=angle,
                angle=segment.angle_deg,
                start_level=level,
                end_level=end_level,
            )
        )
        angle += segment.angle_deg
        level = end_level
    return tuple(spans)


def build_cam(spec: CamSpec) -> CamSpec:
    return spec.with_spans(_resolve_spans(spec))


def _law_profile(law: str, t: float) -> tuple[float, float, float]:
    """Return (fraction of travel, d/dt, d2/dt2) for a normalised span t in [0,1]."""
    if t < 0.0:
        t = 0.0
    elif t > 1.0:
        t = 1.0
    if law == CYCLOIDAL:
        frac = t - math.sin(2.0 * math.pi * t) / (2.0 * math.pi)
        first = 1.0 - math.cos(2.0 * math.pi * t)
        second = 2.0 * math.pi * math.sin(2.0 * math.pi * t)
        return frac, first, second
    if law == CONSTANT_VELOCITY:
        return t, 1.0, 0.0
    # simple harmonic (default)
    frac = 0.5 * (1.0 - math.cos(math.pi * t))
    first = 0.5 * math.pi * math.sin(math.pi * t)
    second = 0.5 * math.pi * math.pi * math.cos(math.pi * t)
    return frac, first, second


def _span_containing(cam: CamSpec, angle_deg: float) -> Span:
    for span in cam.spans:
        if angle_deg < span.end_angle - 1e-12:
            return span
    return cam.spans[-1]


def evaluate(cam: CamSpec, angle_deg: float) -> tuple[float, float, float]:
    """Return (displacement mm, velocity mm/deg, acceleration mm/deg^2)."""
    theta = angle_deg % 360.0
    span = _span_containing(cam, theta)
    segment = span.segment
    if segment.kind == "dwell" or span.angle <= 0.0:
        return span.start_level, 0.0, 0.0
    t = (theta - span.start_angle) / span.angle
    travel = span.end_level - span.start_level
    frac, first, second = _law_profile(segment.effective_law, t)
    displacement = span.start_level + travel * frac
    velocity = travel * first / span.angle
    acceleration = travel * second / (span.angle * span.angle)
    return displacement, velocity, acceleration


def segment_angles_total(segments: tuple[Segment, ...]) -> float:
    return sum(segment.angle_deg for segment in segments)


def lift_balance(segments: tuple[Segment, ...], default_lift: float) -> float:
    total = 0.0
    for segment in segments:
        lift = segment.lift_mm if segment.lift_mm is not None else default_lift
        if segment.kind == "rise":
            total += lift
        elif segment.kind == "return":
            total -= lift
    return total


def format_value(value: float, digits: int = 3) -> str:
    """Fixed-point text that never prints a negative zero."""
    if abs(value) < 0.5 * 10 ** (-digits):
        value = 0.0
    return f"{value:.{digits}f}"


def format_angle_total(total: float) -> str:
    return f"{total:.1f}"


def check_closure(segments: tuple[Segment, ...], label: str) -> None:
    """Refuse a cycle whose segment angles do not add up to one full turn."""
    total = segment_angles_total(segments)
    if abs(total - 360.0) > ANGLE_TOLERANCE:
        raise CamLobeError(
            f"segments sum to {format_angle_total(total)} degrees, "
            f"expected 360 in {label}",
            hint="adjust segment angles so the cycle closes exactly once around",
        )


def lift_imbalance(segments: tuple[Segment, ...], lift_mm: float) -> float:
    """Positive when the profile ends above its starting level."""
    return lift_balance(segments, lift_mm)


def open_profile_warning(segments: tuple[Segment, ...], lift_mm: float) -> str | None:
    """A cam whose rises and returns differ leaves a step at 0 degrees."""
    balance = lift_imbalance(segments, lift_mm)
    if abs(balance) <= LIFT_TOLERANCE:
        return None
    return (
        f"warning: rise and return lifts differ by {abs(balance):.1f} mm, so the "
        f"profile steps by {abs(balance):.1f} mm at 0 degrees "
        "(total rise lift should equal total return lift)"
    )


# ---------------------------------------------------------------------------
# Segment file loading
# ---------------------------------------------------------------------------


def _require_number(container: dict, key: str, label: str, *, minimum: float) -> float:
    if key not in container or container[key] is None:
        raise CamLobeError(f"{key} is required in {label}")
    value = container[key]
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise CamLobeError(f"{key} must be a number in {label} (got {value!r})")
    number = float(value)
    if not math.isfinite(number):
        raise CamLobeError(f"{key} must be a finite number in {label}")
    if number < minimum:
        if minimum > 0.0:
            raise CamLobeError(
                f"{key} must be greater than {minimum:g} in {label} (got {number:g})"
            )
        raise CamLobeError(
            f"{key} must be zero or greater in {label} (got {number:g})"
        )
    return number


def _parse_segment(raw: object, position: int, label: str) -> Segment:
    where = f"segment {position} of {label}"
    if not isinstance(raw, dict):
        raise CamLobeError(f"{where} must be a JSON object")
    kind = raw.get("kind")
    if kind is None:
        raise CamLobeError(f"kind is required in {where}")
    if not isinstance(kind, str):
        raise CamLobeError(f"kind must be one of dwell, rise, return in {where}")
    kind = kind.strip().lower()
    if kind not in KINDS:
        raise CamLobeError(
            f"unknown kind {kind!r} in {where} (allowed: dwell, rise, return)"
        )
    angle = _require_number(raw, "angle_deg", where, minimum=0.0)
    if angle <= 0.0:
        raise CamLobeError(f"angle_deg must be greater than 0 in {where}")
    if angle > 360.0:
        raise CamLobeError(f"angle_deg must be at most 360 in {where} (got {angle:g})")

    lift: float | None = None
    if "lift_mm" in raw and raw["lift_mm"] is not None:
        lift = _require_number(raw, "lift_mm", where, minimum=0.0)

    law: str | None = None
    if kind != "dwell":
        raw_law = raw.get("law", SIMPLE_HARMONIC)
        if not isinstance(raw_law, str):
            raise CamLobeError(f"law must be a string in {where}")
        law = LAW_ALIASES.get(raw_law.strip().lower())
        if law is None:
            raise CamLobeError(
                f"unknown law {raw_law!r} in {where} "
                f"(allowed: {', '.join(LAWS)})"
            )
    return Segment(kind=kind, angle_deg=angle, law=law, lift_mm=lift)


def parse_cam(payload: object, label: str, fallback_name: str = "cam") -> CamSpec:
    """Turn decoded JSON into a validated CamSpec, or raise CamLobeError."""
    if not isinstance(payload, dict):
        raise CamLobeError(f"top level of {label} must be a JSON object")

    base_radius = _require_number(payload, "base_radius_mm", label, minimum=0.0)
    if base_radius <= 0.0:
        raise CamLobeError(f"base_radius_mm must be greater than 0 in {label}")
    lift = _require_number(payload, "lift_mm", label, minimum=0.0)

    raw_segments = payload.get("segments")
    if raw_segments is None:
        raise CamLobeError(f"segments is required in {label}")
    if not isinstance(raw_segments, list):
        raise CamLobeError(f"segments must be a JSON array in {label}")
    if not raw_segments:
        raise CamLobeError(f"segments must contain at least one segment in {label}")

    segments = tuple(
        _parse_segment(raw, position, label)
        for position, raw in enumerate(raw_segments, start=1)
    )

    roller: float | None = None
    raw_roller = payload.get("roller_radius_mm")
    if raw_roller is not None:
        roller = _require_number(payload, "roller_radius_mm", label, minimum=0.0)
        if roller == 0.0:
            roller = None

    name = payload.get("name")
    if name is None:
        name = fallback_name
    elif not isinstance(name, str) or not name.strip():
        raise CamLobeError(f"name must be a non-empty string in {label}")
    else:
        name = name.strip()

    version = payload.get("version", 1)
    if version is not None and (isinstance(version, bool) or not isinstance(version, int)):
        raise CamLobeError(f"version must be an integer in {label}")

    spec = CamSpec(
        name=name,
        base_radius_mm=base_radius,
        lift_mm=lift,
        roller_radius_mm=roller,
        segments=segments,
        source=label,
    )
    check_closure(segments, label)
    _validate_roller(spec, roller, label)
    return build_cam(spec)


def _validate_roller(spec: CamSpec, roller: float | None, label: str) -> None:
    if roller is None:
        return
    if roller <= 0.0:
        raise CamLobeError(f"roller radius must be greater than 0 in {label}")
    if roller >= spec.base_radius_mm:
        raise CamLobeError(
            "roller radius must be less than base radius "
            f"(roller {roller:g} mm, base radius {spec.base_radius_mm:g} mm)"
        )


def load_cam(path: str) -> CamSpec:
    """Read, decode, and validate a segment file."""
    if not os.path.exists(path):
        raise CamLobeError(
            f"cannot read {path}: file not found",
            hint=f"create one with: camlobe edit --segments {path}",
        )
    if os.path.isdir(path):
        raise CamLobeError(f"cannot read {path}: it is a directory")
    try:
        with open(path, "r", encoding="utf-8") as handle:
            text = handle.read()
    except OSError as error:
        raise CamLobeError(f"cannot read {path}: {error.strerror or error}") from error
    try:
        payload = json.loads(text)
    except json.JSONDecodeError as error:
        raise CamLobeError(
            f"{path} is not valid JSON (line {error.lineno}, column {error.colno}): "
            f"{error.msg}"
        ) from error
    fallback = os.path.splitext(os.path.basename(path))[0].replace("_", " ")
    cam = parse_cam(payload, path, fallback)
    warning = open_profile_warning(cam.segments, cam.lift_mm)
    if warning:
        print(warning, file=sys.stderr)
    return cam


def cam_to_payload(spec: CamSpec) -> dict:
    """Serialise a CamSpec back to the on-disk segment schema."""
    segments: list[dict] = []
    for segment in spec.segments:
        entry: dict[str, object] = {"kind": segment.kind, "angle_deg": _num(segment.angle_deg)}
        if segment.kind != "dwell":
            entry["law"] = segment.effective_law
        if segment.lift_mm is not None:
            entry["lift_mm"] = _num(segment.lift_mm)
        segments.append(entry)
    return {
        "version": 1,
        "name": spec.name,
        "base_radius_mm": _num(spec.base_radius_mm),
        "lift_mm": _num(spec.lift_mm),
        "roller_radius_mm": _num(spec.roller_radius_mm)
        if spec.roller_radius_mm is not None
        else None,
        "segments": segments,
    }


def _num(value: float) -> float | int:
    """Emit integral floats as ints so saved files stay tidy and stable."""
    number = float(value)
    if number.is_integer():
        return int(number)
    return round(number, 6)


def write_cam(spec: CamSpec, path: str) -> None:
    directory = os.path.dirname(os.path.abspath(path))
    if not os.path.isdir(directory):
        raise CamLobeError(
            f"cannot write {path}: directory {os.path.dirname(path) or '.'} does not exist",
            hint="create the directory first, then save again",
        )
    text = json.dumps(cam_to_payload(spec), indent=2) + "\n"
    try:
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(text)
    except OSError as error:
        raise CamLobeError(f"cannot write {path}: {error.strerror or error}") from error


# ---------------------------------------------------------------------------
# Displacement table and CSV export
# ---------------------------------------------------------------------------


def table_angles(step: float) -> list[float]:
    if step <= 0.0:
        raise CamLobeError(f"--step must be greater than 0 (got {step:g})")
    if step > 360.0:
        raise CamLobeError(f"--step must be at most 360 (got {step:g})")
    count = int(math.floor(360.0 / step + 1e-9))
    if count + 1 > MAX_TABLE_ROWS:
        raise CamLobeError(
            f"--step {step:g} would produce {count + 1} rows",
            hint=f"use a step of at least {360.0 / (MAX_TABLE_ROWS - 1):.4f} degrees",
        )
    angles = [round(index * step, 9) for index in range(count + 1)]
    if abs(angles[-1] - 360.0) > 1e-9:
        angles.append(360.0)
    return angles


def displacement_rows(cam: CamSpec, step: float) -> list[DisplacementRow]:
    rows: list[DisplacementRow] = []
    for angle in table_angles(step):
        displacement, velocity, acceleration = evaluate(cam, angle)
        rows.append(
            DisplacementRow(
                angle_deg=angle,
                displacement_mm=displacement,
                velocity_mm_per_deg=velocity,
                acceleration_mm_per_deg2=acceleration,
            )
        )
    return rows


def render_table(rows: list[DisplacementRow]) -> list[str]:
    headers = ("angle", "s (mm)", "v (mm/deg)", "a (mm/deg^2)")
    cells = [
        (
            format_value(row.angle_deg, 2).rjust(7),
            format_value(row.displacement_mm).rjust(9),
            format_value(row.velocity_mm_per_deg).rjust(12),
            format_value(row.acceleration_mm_per_deg2).rjust(15),
        )
        for row in rows
    ]
    widths = [
        max(len(headers[index]), max(len(cell[index]) for cell in cells))
        for index in range(len(headers))
    ]
    lines: list[str] = []
    header_line = (
        f"{headers[0]:>{widths[0]}}  {headers[1]:>{widths[1]}}  "
        f"{headers[2]:>{widths[2]}}  {headers[3]:>{widths[3]}}"
    )
    separator = (
        f"{'-' * widths[0]}  {'-' * widths[1]}  {'-' * widths[2]}  "
        f"{'-' * widths[3]}"
    )
    lines.append(header_line)
    lines.append(separator)
    for row_cells in cells:
        lines.append(
            f"{row_cells[0]:>{widths[0]}}  {row_cells[1]:>{widths[1]}}  "
            f"{row_cells[2]:>{widths[2]}}  {row_cells[3]:>{widths[3]}}"
        )
    return lines


def _rule(width: int, char: str = "-") -> str:
    return char * max(width, 1)


def write_csv(rows: list[DisplacementRow], path: str) -> None:
    check_target(path, "CSV")
    try:
        with open(path, "w", encoding="utf-8", newline="") as handle:
            writer = csv.writer(handle, lineterminator="\n")
            writer.writerow(CSV_HEADER)
            for row in rows:
                writer.writerow(
                    (
                        format_value(row.angle_deg, 2),
                        format_value(row.displacement_mm),
                        format_value(row.velocity_mm_per_deg),
                        format_value(row.acceleration_mm_per_deg2),
                    )
                )
    except OSError as error:
        raise CamLobeError(f"cannot write {path}: {error.strerror or error}") from error


# ---------------------------------------------------------------------------
# Profile sampling (pitch curve and roller contour)
# ---------------------------------------------------------------------------


def sample_profile(cam: CamSpec, samples: int = PROFILE_SAMPLES) -> list[ProfilePoint]:
    """Sample the pitch curve once per fixed increment and offset the contour."""
    pitch: list[tuple[float, float, float, float]] = []
    for index in range(samples):
        angle = 360.0 * index / samples
        displacement = evaluate(cam, angle)[0]
        radius = cam.base_radius_mm + displacement
        radians = math.radians(angle)
        pitch.append(
            (angle, displacement, radius, math.cos(radians), math.sin(radians))
        )

    roller = cam.roller_radius_mm
    points: list[ProfilePoint] = []
    for index, (angle, displacement, radius, cos_a, sin_a) in enumerate(pitch):
        x = radius * cos_a
        y = radius * sin_a
        cam_x: float | None = None
        cam_y: float | None = None
        if roller:
            previous = pitch[index - 1]
            following = pitch[(index + 1) % samples]
            px, py = previous[2] * previous[3], previous[2] * previous[4]
            fx, fy = following[2] * following[3], following[2] * following[4]
            tx, ty = fx - px, fy - py
            length = math.hypot(tx, ty)
            if length > 0.0:
                nx, ny = -ty / length, tx / length
                if nx * x + ny * y > 0.0:  # force the normal to point inward
                    nx, ny = -nx, -ny
                cam_x = x + roller * nx
                cam_y = y + roller * ny
        points.append(
            ProfilePoint(
                angle_deg=angle,
                displacement_mm=displacement,
                pitch_radius_mm=radius,
                x_mm=x,
                y_mm=y,
                cam_x_mm=cam_x,
                cam_y_mm=cam_y,
            )
        )
    return points


def _max_radius(cam: CamSpec, points: list[ProfilePoint]) -> float:
    outer = max(point.pitch_radius_mm for point in points)
    return max(outer, cam.base_radius_mm + cam.lift_mm)


# ---------------------------------------------------------------------------
# ASCII radial profile
# ---------------------------------------------------------------------------


def render_plot(
    cam: CamSpec,
    width: int,
    height: int,
    points: list[ProfilePoint] | None = None,
) -> list[str]:
    if not (MIN_WIDTH <= width <= MAX_WIDTH):
        raise CamLobeError(
            f"--width must be between {MIN_WIDTH} and {MAX_WIDTH} (got {width})"
        )
    if not (MIN_HEIGHT <= height <= MAX_HEIGHT):
        raise CamLobeError(
            f"--height must be between {MIN_HEIGHT} and {MAX_HEIGHT} (got {height})"
        )
    points = points if points is not None else sample_profile(cam)
    max_radius = _max_radius(cam, points)

    # Terminal cells are about twice as tall as they are wide, so a round cam
    # needs a grid roughly twice as wide as it is tall.
    rows = min(height, max(MIN_HEIGHT // 2, (width + 1) // 2))
    cols = min(width, 2 * (rows - 1) + 1)
    if rows < 3 or cols < 5:
        raise CamLobeError(
            f"grid of {width}x{height} is too small to draw a cam",
            hint="try --width 72 --height 24",
        )

    dy = (2.0 * max_radius) / (rows - 1)
    dx = dy / 2.0
    centre_col = (cols - 1) / 2.0

    grid = [[" "] * cols for _ in range(rows)]

    def to_cell(x_mm: float, y_mm: float) -> tuple[int, int] | None:
        column = int(round(centre_col + x_mm / dx))
        row = int(round((max_radius - y_mm) / dy))
        if 0 <= column < cols and 0 <= row < rows:
            return row, column
        return None

    def stroke(mmx: float, mmy: float, glyph: str) -> None:
        cell = to_cell(mmx, mmy)
        if cell is not None:
            grid[cell[0]][cell[1]] = glyph

    def stroke_line(ax: float, ay: float, bx: float, by: float, glyph: str) -> None:
        """Rasterise a segment in millimetres onto the character grid."""
        start = to_cell(ax, ay)
        end = to_cell(bx, by)
        if start is None or end is None:
            stroke(bx, by, glyph)
            return
        x0, y0 = start[1], start[0]  # to_cell returns (row, column)
        x1, y1 = end[1], end[0]
        dx_cells, dy_cells = abs(x1 - x0), abs(y1 - y0)
        step_x = 1 if x0 < x1 else -1
        step_y = 1 if y0 < y1 else -1
        error = dx_cells - dy_cells
        while True:
            grid[y0][x0] = glyph
            if x0 == x1 and y0 == y1:
                break
            doubled = 2 * error
            if doubled > -dy_cells:
                error -= dy_cells
                x0 += step_x
            if doubled < dx_cells:
                error += dx_cells
                y0 += step_y

    def stroke_closed(radius_mm: float, glyph: str) -> None:
        count = 720
        for index in range(count):
            first = 2.0 * math.pi * index / count
            second = 2.0 * math.pi * ((index + 1) % count) / count
            stroke_line(
                radius_mm * math.cos(first),
                radius_mm * math.sin(first),
                radius_mm * math.cos(second),
                radius_mm * math.sin(second),
                glyph,
            )

    def stroke_curve(sampled: list[tuple[float, float]], glyph: str) -> None:
        for index, (x_mm, y_mm) in enumerate(sampled):
            next_x, next_y = sampled[(index + 1) % len(sampled)]
            stroke_line(x_mm, y_mm, next_x, next_y, glyph)

    stroke_closed(cam.base_radius_mm, ".")
    if cam.roller_radius_mm:
        contour = [
            (point.cam_x_mm, point.cam_y_mm)
            for point in points
            if point.cam_x_mm is not None and point.cam_y_mm is not None
        ]
        if contour:
            stroke_curve(contour, "#")
    stroke_curve([(point.x_mm, point.y_mm) for point in points], "*")
    stroke(0.0, 0.0, "+")

    return ["".join(row) for row in grid]


def legend_lines(cam: CamSpec, width: int) -> list[str]:
    """Two aligned columns: label, then measured value."""
    entries = [
        ("Base radius", f"{cam.base_radius_mm:.1f} mm"),
        ("Lift", f"{cam.lift_mm:.1f} mm"),
    ]
    if cam.roller_radius_mm:
        entries.append(("Roller radius", f"{cam.roller_radius_mm:.1f} mm"))
    entries.append(("Segments", str(len(cam.segments))))
    label_width = max(len(label) for label, _ in entries)
    lines = [f"{label:<{label_width}} {value}" for label, value in entries]
    lines.append("")
    lines.append("'+' center  '.' base  '*' pitch curve")
    if cam.roller_radius_mm:
        lines.append("'#' cam contour (roller offset)")
    wrapped: list[str] = []
    for line in lines:
        wrapped.extend(textwrap.wrap(line, width=max(width, 24), break_long_words=False)
                       or [""])
    return wrapped


def wrap_lines(lines: list[str], width: int) -> list[str]:
    """Clip prose to the canvas width without touching the character grid."""
    wrapped: list[str] = []
    for line in lines:
        if len(line) <= width:
            wrapped.append(line)
            continue
        wrapped.extend(
            textwrap.wrap(
                line,
                width=width,
                break_long_words=False,
                break_on_hyphens=False,
                replace_whitespace=False,
                drop_whitespace=True,
            )
            or [""]
        )
    return wrapped


def plot_block(
    cam: CamSpec,
    width: int,
    height: int,
    points: list[ProfilePoint] | None = None,
) -> list[str]:
    lines = render_plot(cam, width, height, points)
    rule = _rule(len(lines[0]), "=")
    block = [rule]
    block.extend(lines)
    block.append(rule)
    block.extend(legend_lines(cam, len(lines[0])))
    return block


# ---------------------------------------------------------------------------
# SVG export
# ---------------------------------------------------------------------------


def _svg_number(value: float) -> str:
    sign = "-" if value < 0 else ""
    text = f"{abs(value):.3f}".rstrip("0").rstrip(".") or "0"
    return f"{sign}{text}"


def build_svg(cam: CamSpec, points: list[ProfilePoint] | None = None) -> str:
    points = points if points is not None else sample_profile(cam)
    radius = _max_radius(cam, points)
    diameter = 2.0 * radius
    pitch_points = " ".join(
        f"{_svg_number(point.x_mm)},{_svg_number(-point.y_mm)}" for point in points
    )
    contour_points = " ".join(
        f"{_svg_number(point.cam_x_mm or 0.0)},{_svg_number(-(point.cam_y_mm or 0.0))}"
        for point in points
        if point.cam_x_mm is not None
    )
    cross = radius * 0.06
    lines = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        '<svg xmlns="http://www.w3.org/2000/svg" version="1.1" '
        f'viewBox="{_svg_number(-radius)} {_svg_number(-radius)} '
        f'{_svg_number(diameter)} {_svg_number(diameter)}" '
        f'width="{_svg_number(diameter)}mm" height="{_svg_number(diameter)}mm">',
        f"  <title>{_escape(cam.name)} cam profile</title>",
        f'  <rect x="{_svg_number(-radius)}" y="{_svg_number(-radius)}" '
        f'width="{_svg_number(diameter)}" height="{_svg_number(diameter)}" '
        'fill="#ffffff"/>',
        f'  <circle id="base-circle" cx="0" cy="0" r="{_svg_number(cam.base_radius_mm)}" '
        'fill="none" stroke="#000000" stroke-width="0.3"/>',
    ]
    if cam.roller_radius_mm and contour_points:
        lines.append(
            '  <polyline id="pitch-curve" points="' + pitch_points + '" '
            'fill="none" stroke="#000000" stroke-width="0.2" '
            'stroke-dasharray="1.2 1.2"/>'
        )
        lines.append(
            '  <polyline id="cam-contour" points="' + contour_points + '" '
            'fill="none" stroke="#000000" stroke-width="0.6"/>'
        )
    else:
        lines.append(
            '  <polyline id="pitch-curve" points="' + pitch_points + '" '
            'fill="none" stroke="#000000" stroke-width="0.6"/>'
        )
    lines.extend(
        [
            f'  <line id="crosshair-h" x1="{_svg_number(-cross)}" y1="0" '
            f'x2="{_svg_number(cross)}" y2="0" stroke="{ACCENT_HEX}" stroke-width="0.2"/>',
            f'  <line id="crosshair-v" x1="0" y1="{_svg_number(-cross)}" '
            f'x2="0" y2="{_svg_number(cross)}" stroke="{ACCENT_HEX}" stroke-width="0.2"/>',
        ]
    )
    label_y = radius - radius * 0.04
    lines.append(
        f'  <text id="legend" x="{_svg_number(-radius * 0.92)}" '
        f'y="{_svg_number(label_y)}" font-family="monospace" font-size="'
        f'{_svg_number(radius * 0.055)}" fill="#000000">'
        f"Base radius {cam.base_radius_mm:g} mm, lift {cam.lift_mm:g} mm</text>"
    )
    if cam.roller_radius_mm:
        lines.append(
            f'  <text id="legend-roller" x="{_svg_number(-radius * 0.92)}" '
            f'y="{_svg_number(radius * 0.96)}" font-family="monospace" font-size="'
            f'{_svg_number(radius * 0.05)}" fill="#000000">'
            f"Cam contour (roller {cam.roller_radius_mm:g} mm), "
            "pitch curve dashed</text>"
        )
    lines.append("</svg>")
    return "\n".join(lines) + "\n"


def _escape(text: str) -> str:
    return (
        text.replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace('"', "&quot;")
    )


def check_target(path: str, kind: str) -> None:
    """Fail before rendering when an export directory is missing."""
    parent = os.path.dirname(path)
    if parent and not os.path.isdir(parent):
        raise CamLobeError(
            f"cannot write {kind} {path}: directory {parent} does not exist",
            hint="create the directory first, or export to the current directory",
        )
    if os.path.isdir(path):
        raise CamLobeError(f"cannot write {kind} {path}: it is a directory")


def write_text(path: str, text: str, kind: str) -> None:
    check_target(path, kind)
    try:
        with open(path, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(text)
    except OSError as error:
        raise CamLobeError(f"cannot write {kind} {path}: {error.strerror or error}") from error


# ---------------------------------------------------------------------------
# Command: plot
# ---------------------------------------------------------------------------


def resolve_roller(cam: CamSpec, cli_roller: float | None) -> CamSpec:
    if cli_roller is None:
        return cam
    if cli_roller <= 0.0:
        raise CamLobeError(f"--roller-radius must be greater than 0 (got {cli_roller:g})")
    if cli_roller >= cam.base_radius_mm:
        raise CamLobeError(
            "roller radius must be less than base radius "
            f"(roller {cli_roller:g} mm, base radius {cam.base_radius_mm:g} mm)"
        )
    return replace(cam, roller_radius_mm=cli_roller)


def command_plot(args: argparse.Namespace) -> int:
    path = require_segments(args)
    print(f"Reading {path}...", flush=True)
    cam = resolve_roller(load_cam(path), args.roller_radius)
    basename = os.path.basename(path)
    for line in wrap_lines(
        [f"Loaded {basename}: {len(cam.segments)} segments"], args.width
    ):
        print(line)
    if args.svg:
        check_target(args.svg, "SVG")
    if args.csv:
        check_target(args.csv, "CSV")
    print()

    points = sample_profile(cam)
    for line in wrap_lines(
        plot_block(cam, args.width, args.height, points), args.width
    ):
        print(line)
    print()

    written: list[str] = []
    if args.svg:
        write_text(args.svg, build_svg(cam, points), "SVG")
        written.append(f"Wrote SVG profile to {args.svg}")
    if args.csv:
        rows = displacement_rows(cam, DEFAULT_STEP)
        write_csv(rows, args.csv)
        written.append(f"Wrote CSV table to {args.csv} ({len(rows)} rows)")

    if open_profile_warning(cam.segments, cam.lift_mm) is None:
        summary = (
            f"Cam profile closed through 360 degrees "
            f"({len(cam.segments)} segments from {basename})."
        )
    else:
        summary = (
            f"Cam profile has a step at 0 degrees "
            f"({len(cam.segments)} segments from {basename})."
        )
    for line in wrap_lines([summary, *written], args.width):
        print(line)
    return 0


# ---------------------------------------------------------------------------
# Command: table
# ---------------------------------------------------------------------------


def command_table(args: argparse.Namespace) -> int:
    path = require_segments(args)
    print(f"Reading {path}...", flush=True)
    cam = load_cam(path)
    basename = os.path.basename(path)
    print(f"Loaded {basename}: {len(cam.segments)} segments")
    if args.csv:
        check_target(args.csv, "CSV")
    print()

    rows = displacement_rows(cam, args.step)
    kinds = [segment.kind for segment in cam.segments]
    print(f"{cam.name} - step {args.step:g} degrees ({'/'.join(kinds)})")
    for line in render_table(rows):
        print(line)
    print()
    first, last = rows[0], rows[-1]
    closed = open_profile_warning(cam.segments, cam.lift_mm) is None
    if closed:
        print(
            f"Closed through 360 degrees: displacement "
            f"{format_value(first.displacement_mm)} mm at 0 and "
            f"{format_value(last.displacement_mm)} mm at 360 degrees "
            f"({len(rows)} rows)."
        )
    else:
        imbalance = lift_imbalance(cam.segments, cam.lift_mm)
        direction = "above" if imbalance > 0 else "below"
        print(
            f"Profile steps at 0 degrees: the follower ends "
            f"{format_value(abs(imbalance))} mm {direction} its starting level "
            f"({len(rows)} rows)."
        )
    if args.csv:
        write_csv(rows, args.csv)
        print(f"Wrote CSV table to {args.csv} ({len(rows)} rows)")
    return 0


# ---------------------------------------------------------------------------
# Command: edit
# ---------------------------------------------------------------------------

EDITOR_HELP = (
    ("list", "show numbered segments and the remaining angle budget"),
    ("add <kind> <angle> [law] [lift]", "append dwell/rise/return, e.g. add rise 60 harmonic 8"),
    ("edit <index> <field> <value>", "change angle, law, lift, or kind, e.g. edit 1 lift 12"),
    ("remove <index>", "delete a segment and renumber the rest"),
    ("set <field> <value>", "name, base, lift, or roller (roller none clears it)"),
    ("save [path]", "validate the 360 degree closure and write the JSON file"),
    ("load <path>", "replace the session with segments from an existing file"),
    ("status", "show file, geometry, and the angle budget"),
    ("help", "show this command list"),
    ("quit", "leave the session (unsaved changes are discarded)"),
)

EDITOR_START = "CamLobe segment editor. Type help for commands."


class Editor:
    """A small REPL over an in-memory segment list with explicit save."""

    def __init__(self, path: str | None, cam: CamSpec | None) -> None:
        self.path = path
        self.name = cam.name if cam else "Untitled cam"
        self.base_radius = cam.base_radius_mm if cam else 30.0
        self.lift = cam.lift_mm if cam else 10.0
        self.roller = cam.roller_radius_mm if cam else None
        self.segments: list[Segment] = list(cam.segments) if cam else []
        self.dirty = False

    # -- helpers ---------------------------------------------------------
    def budget(self) -> float:
        return 360.0 - segment_angles_total(tuple(self.segments))

    def spec(self) -> CamSpec:
        return CamSpec(
            name=self.name,
            base_radius_mm=self.base_radius,
            lift_mm=self.lift,
            roller_radius_mm=self.roller,
            segments=tuple(self.segments),
            source=self.path or "<editor>",
        )

    def print_list(self) -> None:
        lines = print
        if not self.segments:
            lines("No segments yet - add dwell, rise, or return to begin.")
            lines(f"{self.budget():.1f} of 360 degrees unassigned.")
            return
        header = f"{'idx':>3}  {'kind':<7}{'angle':>8}  {'law':<18}{'lift':>8}"
        lines(header)
        lines("-" * len(header))
        for index, segment in enumerate(self.segments, start=1):
            law = "-" if segment.kind == "dwell" else segment.effective_law
            if segment.kind == "dwell" and segment.lift_mm is None:
                lift_text = "-"
            else:
                lift = self.lift if segment.lift_mm is None else segment.lift_mm
                lift_text = f"{lift:.1f}"
            lines(
                f"{index:>3}  {segment.kind:<7}{segment.angle_deg:>8.1f}  "
                f"{law:<18}{lift_text:>8}"
            )
        lines("-" * len(header))
        assigned = segment_angles_total(tuple(self.segments))
        lines(
            f"Assigned {assigned:.1f} of 360.0 degrees "
            f"({self.budget():.1f} remaining)."
        )

    def print_status(self) -> None:
        roller = "none" if self.roller is None else f"{self.roller:.1f} mm"
        print(f"file      {self.path or '(unsaved)'}")
        print(f"name      {self.name}")
        print(f"base      {self.base_radius:.1f} mm")
        print(f"lift      {self.lift:.1f} mm")
        print(f"roller    {roller}")
        print(f"segments  {len(self.segments)}")
        print(
            f"angles    {segment_angles_total(tuple(self.segments)):.1f} "
            f"of 360.0 degrees ({self.budget():.1f} remaining)"
        )
        if self.dirty:
            print("state     unsaved changes")

    def print_help(self) -> None:
        for command, description in EDITOR_HELP:
            print(f"  {command:<38}{description}")

    @staticmethod
    def _parse_index(token: str) -> int:
        try:
            index = int(token)
        except ValueError as error:
            raise CamLobeError(f"{token!r} is not a segment index") from error
        return index

    def require_index(self, token: str) -> int:
        index = self._parse_index(token)
        if not 1 <= index <= len(self.segments):
            raise CamLobeError(
                f"segment {index} does not exist "
                f"(session has {len(self.segments)} segment"
                f"{'' if len(self.segments) == 1 else 's'})"
            )
        return index - 1

    # -- commands --------------------------------------------------------
    def do_add(self, tokens: list[str]) -> None:
        if len(tokens) < 2:
            raise CamLobeError(
                "usage: add <dwell|rise|return> <angle> [law] [lift]",
                hint="example: add rise 60 harmonic 8",
            )
        kind = tokens[0].lower()
        if kind not in KINDS:
            raise CamLobeError(
                f"unknown kind {kind!r} (allowed: dwell, rise, return)"
            )
        try:
            angle = float(tokens[1])
        except ValueError as error:
            raise CamLobeError(f"angle {tokens[1]!r} is not a number") from error
        if angle <= 0.0:
            raise CamLobeError(f"angle must be greater than 0 (got {angle:g})")

        law: str | None = None
        lift: float | None = None
        rest = tokens[2:]
        if kind != "dwell":
            if rest:
                key = rest[0].lower()
                if key in LAW_ALIASES:
                    law = LAW_ALIASES[key]
                    rest = rest[1:]
                elif _looks_numeric(key):
                    law = SIMPLE_HARMONIC
                else:
                    raise CamLobeError(
                        f"unknown law {rest[0]!r} (allowed: {', '.join(LAWS)})",
                        hint="laws: harmonic, cycloidal, cv",
                    )
            else:
                law = SIMPLE_HARMONIC
            if rest:
                lift = _parse_positive(rest[0], "lift")
                rest = rest[1:]
        if rest:
            raise CamLobeError(
                f"unexpected argument {rest[0]!r}",
                hint="usage: add <kind> <angle> [law] [lift]",
            )
        if angle > self.budget() + ANGLE_TOLERANCE:
            raise CamLobeError(
                f"{angle:g} degrees exceeds the {self.budget():.1f} degrees "
                "still unassigned"
            )
        self.segments.append(Segment(kind=kind, angle_deg=angle, law=law, lift_mm=lift))
        self.dirty = True
        law_text = "dwell" if kind == "dwell" else (law or SIMPLE_HARMONIC)
        print(
            f"Added {kind} {angle:g} degrees ({law_text}) as segment "
            f"{len(self.segments)}; {self.budget():.1f} degrees remaining."
        )

    def do_edit(self, tokens: list[str]) -> None:
        if len(tokens) < 3:
            raise CamLobeError(
                "usage: edit <index> <angle|law|lift|kind> <value>",
                hint="example: edit 1 angle 45",
            )
        index = self.require_index(tokens[0])
        field = tokens[1].lower()
        value = tokens[2]
        segment = self.segments[index]
        if field in ("angle", "angle_deg"):
            number = _parse_positive(value, "angle")
            if number > 360.0:
                raise CamLobeError(f"angle must be at most 360 (got {number:g})")
            updated = replace(segment, angle_deg=number)
        elif field == "lift":
            updated = replace(segment, lift_mm=_parse_positive(value, "lift"))
        elif field == "law":
            key = value.lower()
            if key not in LAW_ALIASES:
                raise CamLobeError(
                    f"unknown law {value!r} (allowed: {', '.join(LAWS)})"
                )
            if segment.kind == "dwell":
                raise CamLobeError("dwell segments have no law; change its kind first")
            updated = replace(segment, law=LAW_ALIASES[key])
        elif field == "kind":
            kind = value.lower()
            if kind not in KINDS:
                raise CamLobeError(
                    f"unknown kind {kind!r} (allowed: dwell, rise, return)"
                )
            law = segment.law
            if kind == "dwell":
                law = None
            elif law is None:
                law = SIMPLE_HARMONIC
            updated = replace(segment, kind=kind, law=law)
        else:
            raise CamLobeError(
                f"cannot edit field {field!r} (allowed: angle, law, lift, kind)"
            )
        self.segments[index] = updated
        self.dirty = True
        print(f"Segment {index + 1} updated.")

    def do_remove(self, tokens: list[str]) -> None:
        if len(tokens) != 1:
            raise CamLobeError("usage: remove <index>")
        index = self.require_index(tokens[0])
        removed = self.segments.pop(index)
        self.dirty = True
        print(
            f"Removed segment {index + 1} ({removed.kind} "
            f"{removed.angle_deg:g} degrees); "
            f"{len(self.segments)} segment"
            f"{'' if len(self.segments) == 1 else 's'} remain."
        )

    def do_set(self, tokens: list[str]) -> None:
        if len(tokens) < 2:
            raise CamLobeError(
                "usage: set <name|base|lift|roller> <value>",
                hint="set roller none clears a roller follower",
            )
        field = tokens[0].lower()
        value = " ".join(tokens[1:]).strip()
        if field == "name":
            if not value:
                raise CamLobeError("name must not be empty")
            self.name = value
        elif field in ("base", "base_radius", "base_radius_mm"):
            self.base_radius = _parse_positive(value, "base radius")
            if self.roller is not None and self.roller >= self.base_radius:
                raise CamLobeError(
                    "roller radius must be less than base radius "
                    f"(roller {self.roller:g} mm, base radius {self.base_radius:g} mm)"
                )
        elif field in ("lift", "lift_mm"):
            self.lift = _parse_positive(value, "lift")
        elif field in ("roller", "roller_radius", "roller_radius_mm"):
            if value.lower() in ("none", "off", "0", "-"):
                self.roller = None
            else:
                roller = _parse_positive(value, "roller radius")
                if roller >= self.base_radius:
                    raise CamLobeError(
                        "roller radius must be less than base radius "
                        f"(roller {roller:g} mm, base radius {self.base_radius:g} mm)"
                    )
                self.roller = roller
        else:
            raise CamLobeError(
                f"cannot set field {field!r} (allowed: name, base, lift, roller)"
            )
        self.dirty = True
        print(f"Set {field} to {value}.")

    def do_save(self, tokens: list[str]) -> None:
        target = tokens[0] if tokens else self.path
        if not target:
            raise CamLobeError(
                "no save path given and the session was not started with --segments",
                hint="usage: save path/to/cam.json",
            )
        if not self.segments:
            raise CamLobeError("refusing to save a cam with no segments")
        spec = self.spec()
        total = segment_angles_total(tuple(self.segments))
        if abs(total - 360.0) > ANGLE_TOLERANCE:
            raise CamLobeError(
                f"refusing to save: segments sum to {format_angle_total(total)} "
                f"degrees, expected 360 (add or remove "
                f"{abs(360.0 - total):.1f} degrees)",
            )
        check_closure(tuple(self.segments), target)
        warning = open_profile_warning(tuple(self.segments), self.lift)
        if warning:
            print(warning, file=sys.stderr)
        _validate_roller(build_cam(spec), self.roller, target)
        write_cam(spec, target)
        self.path = target
        self.dirty = False
        print(f"Saved {len(self.segments)} segments to {target}")

    def do_load(self, tokens: list[str]) -> None:
        if len(tokens) != 1:
            raise CamLobeError("usage: load <path>")
        cam = load_cam(tokens[0])
        self.__init__(tokens[0], cam)
        print(f"Loaded {len(cam.segments)} segments from {tokens[0]}")

    def handle(self, line: str) -> bool:
        """Execute one editor command. Returns False when the session should end."""
        tokens = line.split()
        if not tokens:
            return True
        command = tokens[0].lower()
        rest = tokens[1:]
        if command in ("quit", "exit", "q"):
            if self.dirty:
                print("Unsaved changes discarded.")
            print("Bye.")
            return False
        try:
            if command in ("help", "?", "h"):
                self.print_help()
            elif command in ("list", "ls", "l"):
                self.print_list()
            elif command == "status":
                self.print_status()
            elif command == "add":
                self.do_add(rest)
            elif command == "edit":
                self.do_edit(rest)
            elif command in ("remove", "rm", "del", "delete"):
                self.do_remove(rest)
            elif command == "set":
                self.do_set(rest)
            elif command == "save":
                self.do_save(rest)
            elif command == "load":
                self.do_load(rest)
            else:
                raise CamLobeError(
                    f"unknown command {command!r}",
                    hint="type help for the command list",
                )
        except CamLobeError as error:
            emit_error(error)
        return True


def _looks_numeric(token: str) -> bool:
    try:
        float(token)
    except ValueError:
        return False
    return True


def _parse_positive(token: str, field: str) -> float:
    try:
        value = float(token)
    except ValueError as error:
        raise CamLobeError(f"{field} {token!r} is not a number") from error
    if not math.isfinite(value):
        raise CamLobeError(f"{field} must be a finite number")
    if value <= 0.0:
        raise CamLobeError(f"{field} must be greater than 0 (got {value:g})")
    return value


def command_edit(args: argparse.Namespace) -> int:
    path = args.segments
    cam: CamSpec | None = None
    if path and os.path.exists(path):
        cam = load_cam(path)  # malformed JSON exits 2 before the session opens

    editor = Editor(path, cam)
    print(EDITOR_START)
    if cam is not None:
        print(f"Loaded {len(cam.segments)} segments from {path}")
    else:
        print(
            f"0 of 360 degrees assigned - type add to begin "
            f"(file {path or 'unsaved'})"
        )
    editor.print_list()
    print("Type help for commands, quit to leave without saving.")

    interactive = sys.stdin is not None and sys.stdin.isatty()
    if interactive:
        while True:
            try:
                line = input("> ")
            except EOFError:
                break
            if not editor.handle(line.strip()):
                return 0
    else:
        for raw_line in sys.stdin:
            if not editor.handle(raw_line.strip()):
                return 0
    if editor.dirty:
        print("Input closed with unsaved changes; nothing was written.")
    return 0


# ---------------------------------------------------------------------------
# CLI wiring
# ---------------------------------------------------------------------------


def emit_error(error: CamLobeError) -> None:
    print(f"error: {error.message}", file=sys.stderr)
    if error.hint:
        print(f"hint: {error.hint}", file=sys.stderr)


class CamLobeParser(argparse.ArgumentParser):
    """Argparse tweaked for the plan's exact error wording and exit codes."""

    def error(self, message: str) -> None:  # type: ignore[override]
        text = message
        if message.startswith("unrecognized arguments:"):
            unknown = message.split(":", 1)[1].strip().split()
            flag = next((token for token in unknown if token.startswith("-")), None)
            if flag:
                text = f"unknown option {flag}"
            else:
                text = f"unknown argument {unknown[0] if unknown else ''}".strip()
        elif message.startswith("unrecognized argument:"):
            text = message.replace("unrecognized argument:", "unknown option", 1)
        elif message.startswith("no such option:"):
            text = message.replace("no such option:", "unknown option", 1)
        else:
            text = message
        print(f"error: {text}", file=sys.stderr)
        self.print_usage(sys.stderr)
        sys.exit(2)


EPILOG = """\
examples:
  python3 camlobe.py plot --segments examples/heart_cam.json
  python3 camlobe.py table --segments examples/heart_cam.json --step 10 --csv table.csv
  python3 camlobe.py edit --segments examples/heart_cam.json
"""


def build_parser() -> argparse.ArgumentParser:
    parser = CamLobeParser(
        prog=PROG,
        description="CamLobe - radial cam profile plotter, displacement table, "
        "and dwell/rise segment editor.",
        epilog=EPILOG,
        formatter_class=argparse.RawDescriptionHelpFormatter,
        allow_abbrev=False,
    )
    parser.add_argument("--version", action="version", version=f"camlobe {VERSION}")
    subparsers = parser.add_subparsers(dest="command", metavar="command")

    plot = subparsers.add_parser(
        "plot",
        help="draw the ASCII radial profile (optionally SVG and CSV)",
        description="Draw the cam center, base circle, and closed pitch curve as "
        "ASCII art, then print the legend.",
        epilog=EPILOG,
        formatter_class=argparse.RawDescriptionHelpFormatter,
        allow_abbrev=False,
    )
    plot.add_argument("--segments", metavar="PATH", help="JSON segment file to plot")
    plot.add_argument("--width", type=int, default=DEFAULT_WIDTH,
                      help=f"canvas width in characters (default {DEFAULT_WIDTH})")
    plot.add_argument("--height", type=int, default=DEFAULT_HEIGHT,
                      help=f"canvas height in characters (default {DEFAULT_HEIGHT})")
    plot.add_argument("--svg", metavar="PATH", help="also write an SVG profile")
    plot.add_argument("--csv", metavar="PATH",
                      help="also write the displacement table as CSV")
    plot.add_argument("--roller-radius", type=float, default=None, metavar="MM",
                      help="roller follower radius in mm (offsets the cam contour)")
    plot.set_defaults(func=command_plot)

    table = subparsers.add_parser(
        "table",
        help="print the follower displacement table (optionally CSV)",
        description="Print angle, displacement, velocity, and acceleration rows at "
        "a chosen crank-angle step.",
        epilog=EPILOG,
        formatter_class=argparse.RawDescriptionHelpFormatter,
        allow_abbrev=False,
    )
    table.add_argument("--segments", metavar="PATH", help="JSON segment file to tabulate")
    table.add_argument("--step", type=float, default=DEFAULT_STEP, metavar="DEG",
                       help=f"crank-angle step in degrees (default {DEFAULT_STEP:g})")
    table.add_argument("--csv", metavar="PATH", help="also write the table as CSV")
    table.set_defaults(func=command_table)

    edit = subparsers.add_parser(
        "edit",
        help="open the interactive dwell/rise/return segment editor",
        description="Interactive session that adds, edits, removes, lists, loads, "
        "and saves dwell/rise/return segments in a JSON file.",
        epilog=EPILOG,
        formatter_class=argparse.RawDescriptionHelpFormatter,
        allow_abbrev=False,
    )
    edit.add_argument("--segments", metavar="PATH",
                      help="JSON segment file to load (and default save target)")
    edit.set_defaults(func=command_edit)

    return parser


def require_segments(args: argparse.Namespace) -> str:
    path = getattr(args, "segments", None)
    if not path:
        print(f"error: --segments is required for {args.command}", file=sys.stderr)
        print(EDITOR_HINT, file=sys.stderr)
        print(f"example: {EXAMPLE_PLOT}", file=sys.stderr)
        raise SystemExit(2)
    return path


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if not getattr(args, "command", None) or not hasattr(args, "func"):
        parser.print_help()
        return 0
    try:
        return int(args.func(args))
    except CamLobeError as error:
        emit_error(error)
        return 2
    except BrokenPipeError:  # pragma: no cover - piping into head
        try:
            sys.stdout.close()
        finally:
            return 0
    except KeyboardInterrupt:  # pragma: no cover - interactive only
        print("\ninterrupted", file=sys.stderr)
        return 130


if __name__ == "__main__":
    sys.exit(main())
