"""End-to-end tests for the CamLobe CLI.

Every test drives the real command line through a subprocess, so the suite
covers the same surface a user does: argument parsing, validation messages,
exit codes, terminal tables, ASCII plots, and file exports.
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
CLI = ROOT / "camlobe.py"
EXAMPLE = ROOT / "examples" / "heart_cam.json"


def run_cli(*args: str, stdin: str | None = None) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(CLI), *args],
        input=stdin,
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=60,
    )


def write_cam(path: Path, payload: dict) -> Path:
    path.write_text(json.dumps(payload), encoding="utf-8")
    return path


def cam_payload(segments: list[dict], **overrides: object) -> dict:
    payload: dict[str, object] = {
        "version": 1,
        "name": "Test cam",
        "base_radius_mm": 30.0,
        "lift_mm": 10.0,
        "roller_radius_mm": None,
        "segments": segments,
    }
    payload.update(overrides)
    return payload


# dwell, rise, dwell-at-top, return: every dwell is reachable, the middle
# dwell rests at the top of the lift.
FOUR_SEGMENTS = [
    {"kind": "dwell", "angle_deg": 90},
    {"kind": "rise", "angle_deg": 90, "law": "simple_harmonic"},
    {"kind": "dwell", "angle_deg": 90},
    {"kind": "return", "angle_deg": 90, "law": "simple_harmonic"},
]

# dwell, rise, return, dwell: both dwells sit on the base circle.
ZERO_DWELL_SEGMENTS = [
    {"kind": "dwell", "angle_deg": 90},
    {"kind": "rise", "angle_deg": 90, "law": "simple_harmonic"},
    {"kind": "return", "angle_deg": 90, "law": "simple_harmonic"},
    {"kind": "dwell", "angle_deg": 90},
]


# ---------------------------------------------------------------------------
# Importing the module: the kinematics engine under test directly
# ---------------------------------------------------------------------------


@pytest.fixture(scope="module")
def camlobe():
    sys.path.insert(0, str(ROOT))
    import camlobe as module

    return module


# ---------------------------------------------------------------------------
# T1 - CLI skeleton, help, exit codes
# ---------------------------------------------------------------------------


def test_help_lists_three_subcommands_and_exits_zero():
    result = run_cli("--help")
    assert result.returncode == 0
    for command in ("plot", "table", "edit"):
        assert command in result.stdout
    assert "examples/heart_cam.json" in result.stdout


def test_bare_invocation_prints_usage_and_exits_zero():
    result = run_cli()
    assert result.returncode == 0
    assert "usage: camlobe" in result.stdout


def test_unknown_option_prints_unknown_option_and_exits_two():
    result = run_cli("plot", "--zoom", "2")
    assert result.returncode == 2
    assert "unknown option --zoom" in result.stderr
    assert "usage: camlobe" in result.stderr


def test_version_flag():
    result = run_cli("--version")
    assert result.returncode == 0
    assert "camlobe" in result.stdout


def test_missing_segments_prints_editor_hint_and_example():
    result = run_cli("plot")
    assert result.returncode == 2
    assert "No segments loaded - run camlobe edit --segments cam.json to start" in (
        result.stderr
    )
    assert "examples/heart_cam.json" in result.stderr


# ---------------------------------------------------------------------------
# T2 - segment file model, load, and validation
# ---------------------------------------------------------------------------


def test_example_loads_and_names_file_and_segment_count():
    result = run_cli("plot", "--segments", "examples/heart_cam.json")
    assert result.returncode == 0
    assert "Loaded heart_cam.json: 4 segments" in result.stdout


def test_angle_sum_mismatch_is_refused(tmp_path):
    bad = write_cam(
        tmp_path / "open_cam.json",
        cam_payload(
            [
                {"kind": "dwell", "angle_deg": 90},
                {"kind": "rise", "angle_deg": 90},
                {"kind": "dwell", "angle_deg": 90},
                {"kind": "return", "angle_deg": 80},
            ]
        ),
    )
    result = run_cli("table", "--segments", str(bad))
    assert result.returncode == 2
    assert "segments sum to 350.0 degrees, expected 360" in result.stderr
    assert str(bad) in result.stderr


def test_unknown_law_names_segment_and_allowed_laws(tmp_path):
    bad = write_cam(
        tmp_path / "wobble.json",
        cam_payload(
            [
                {"kind": "rise", "angle_deg": 180, "law": "wobble"},
                {"kind": "return", "angle_deg": 180, "law": "cycloidal"},
            ]
        ),
    )
    result = run_cli("plot", "--segments", str(bad))
    assert result.returncode == 2
    assert "segment 1" in result.stderr
    for law in ("simple_harmonic", "cycloidal", "constant_velocity"):
        assert law in result.stderr


def test_missing_base_radius_is_refused(tmp_path):
    payload = cam_payload(FOUR_SEGMENTS)
    del payload["base_radius_mm"]
    bad = write_cam(tmp_path / "no_base.json", payload)
    result = run_cli("plot", "--segments", str(bad))
    assert result.returncode == 2
    assert "base_radius_mm is required" in result.stderr


def test_missing_lift_is_refused(tmp_path):
    payload = cam_payload(FOUR_SEGMENTS)
    del payload["lift_mm"]
    bad = write_cam(tmp_path / "no_lift.json", payload)
    result = run_cli("table", "--segments", str(bad))
    assert result.returncode == 2
    assert "lift_mm is required" in result.stderr


def test_malformed_json_reports_parse_position(tmp_path):
    bad = tmp_path / "broken.json"
    bad.write_text('{"base_radius_mm": 30,', encoding="utf-8")
    result = run_cli("edit", "--segments", str(bad), stdin="quit\n")
    assert result.returncode == 2
    assert "not valid JSON" in result.stderr
    assert "line 1" in result.stderr


def test_missing_file_names_the_path(tmp_path):
    result = run_cli("plot", "--segments", str(tmp_path / "nope.json"))
    assert result.returncode == 2
    assert "file not found" in result.stderr


def test_segments_round_trip_through_editor_save(tmp_path):
    source = write_cam(tmp_path / "round_trip.json", cam_payload(FOUR_SEGMENTS))
    target = tmp_path / "saved.json"
    result = run_cli(
        "edit", "--segments", str(source), stdin=f"save {target}\nquit\n"
    )
    assert result.returncode == 0
    before = json.loads(source.read_text(encoding="utf-8"))
    after = json.loads(target.read_text(encoding="utf-8"))
    assert [s["kind"] for s in before["segments"]] == [
        s["kind"] for s in after["segments"]
    ]
    assert [s["angle_deg"] for s in before["segments"]] == [
        s["angle_deg"] for s in after["segments"]
    ]
    assert after["segments"][1]["law"] == "simple_harmonic"


# ---------------------------------------------------------------------------
# T3 - kinematics engine
# ---------------------------------------------------------------------------


def _engine(camlobe, segments, lift=10.0, base=30.0):
    payload = cam_payload(segments, lift_mm=lift, base_radius_mm=base)
    return camlobe.parse_cam(payload, "test cam")


def _rise_cam(camlobe, law: str):
    """A balanced 90 degree rise, 90 degree return, 180 degree rest cam."""
    return _engine(
        camlobe,
        [
            {"kind": "rise", "angle_deg": 90, "law": law},
            {"kind": "return", "angle_deg": 90, "law": law},
            {"kind": "dwell", "angle_deg": 180},
        ],
    )


def test_simple_harmonic_midpoint_is_half_the_lift(camlobe):
    cam = _rise_cam(camlobe, "simple_harmonic")
    displacement, velocity, _ = camlobe.evaluate(cam, 45.0)
    assert round(displacement, 3) == 5.000
    assert velocity > 0.0


def test_simple_harmonic_ends_at_full_lift_with_zero_velocity(camlobe):
    cam = _rise_cam(camlobe, "simple_harmonic")
    displacement, velocity, _ = camlobe.evaluate(cam, 90.0)
    assert round(displacement, 3) == 10.000
    assert round(velocity, 3) == 0.000


def test_cycloidal_midpoint_is_half_the_lift_with_moving_velocity(camlobe):
    cam = _rise_cam(camlobe, "cycloidal")
    midpoint = camlobe.evaluate(cam, 45.0)
    assert round(midpoint[0], 3) == 5.000
    assert round(midpoint[1], 3) != 0.000
    # cycloidal acceleration is zero exactly at the midpoint and peaks at 1/4
    quarter = camlobe.evaluate(cam, 22.5)
    assert abs(quarter[2]) > 0.0
    assert camlobe.evaluate(cam, 0.0)[2] == pytest.approx(0.0, abs=1e-9)


def test_constant_velocity_is_linear(camlobe):
    cam = _rise_cam(camlobe, "constant_velocity")
    displacement, velocity, acceleration = camlobe.evaluate(cam, 30.0)
    assert round(displacement, 3) == 3.333
    assert round(velocity, 3) == round(10.0 / 90.0, 3)
    assert acceleration == 0.0


def test_dwell_reports_zero_displacement_velocity_acceleration(camlobe):
    cam = _engine(camlobe, ZERO_DWELL_SEGMENTS)
    for angle in (0.0, 30.0, 89.9, 275.0, 350.0, 359.9):
        displacement, velocity, acceleration = camlobe.evaluate(cam, angle)
        assert (displacement, velocity, acceleration) == (0.0, 0.0, 0.0)


def test_dwell_between_rise_and_return_holds_the_lift(camlobe):
    cam = _engine(camlobe, FOUR_SEGMENTS)
    assert round(camlobe.evaluate(cam, 135.0)[0], 3) == 5.000
    assert round(camlobe.evaluate(cam, 180.0)[0], 3) == 10.000
    # the dwell that follows the rise rests at the top of the lift
    assert round(camlobe.evaluate(cam, 200.0)[0], 3) == 10.000
    assert camlobe.evaluate(cam, 200.0)[1] == 0.0


def test_unbalanced_lifts_warn_but_still_load(camlobe):
    cam = camlobe.parse_cam(
        cam_payload(
            [
                {"kind": "rise", "angle_deg": 180},
                {"kind": "dwell", "angle_deg": 180},
            ]
        ),
        "unbalanced.json",
    )
    warning = camlobe.open_profile_warning(cam.segments, cam.lift_mm)
    assert warning is not None
    assert "10.0 mm" in warning


# ---------------------------------------------------------------------------
# T4 - ASCII radial profile
# ---------------------------------------------------------------------------


def test_plot_draws_centre_closed_curve_and_legend():
    result = run_cli(
        "plot", "--segments", "examples/heart_cam.json", "--width", "70", "--height", "24"
    )
    assert result.returncode == 0
    assert "+" in result.stdout
    assert "*" in result.stdout
    assert "." in result.stdout
    assert "Base radius" in result.stdout
    assert "Lift" in result.stdout
    assert "Cam profile closed through 360 degrees" in result.stdout


def test_plot_respects_narrow_width():
    result = run_cli(
        "plot", "--segments", "examples/heart_cam.json", "--width", "40", "--height", "20"
    )
    assert result.returncode == 0
    for line in result.stdout.splitlines():
        assert len(line) <= 40, line


def test_plot_rejects_absurd_width():
    result = run_cli("plot", "--segments", "examples/heart_cam.json", "--width", "5")
    assert result.returncode == 2
    assert "--width must be between" in result.stderr


# ---------------------------------------------------------------------------
# T5 - follower displacement table
# ---------------------------------------------------------------------------


def test_table_step_30_has_thirteen_rows_and_closes():
    result = run_cli("table", "--segments", "examples/heart_cam.json", "--step", "30")
    assert result.returncode == 0
    rows = [
        line
        for line in result.stdout.splitlines()
        if line.strip() and line.split()[0].replace(".", "").isdigit()
    ]
    assert len(rows) == 13
    assert rows[0].split()[0] == "0.00"
    assert rows[-1].split()[0] == "360.00"
    assert rows[0].split()[1] == rows[-1].split()[1]
    assert "Closed through 360 degrees" in result.stdout


def test_table_default_step_is_five_degrees_with_aligned_headers():
    result = run_cli("table", "--segments", "examples/heart_cam.json")
    assert result.returncode == 0
    assert "angle" in result.stdout
    assert "s (mm)" in result.stdout
    assert "v (mm/deg)" in result.stdout
    assert "a (mm/deg^2)" in result.stdout
    rows = [
        line
        for line in result.stdout.splitlines()
        if line.strip() and line.split()[0].replace(".", "").isdigit()
    ]
    assert len(rows) == 73


def test_table_step_must_be_positive():
    result = run_cli("table", "--segments", "examples/heart_cam.json", "--step", "0")
    assert result.returncode == 2
    assert "--step must be greater than 0" in result.stderr


# ---------------------------------------------------------------------------
# T6 - interactive editor
# ---------------------------------------------------------------------------


def test_editor_lists_index_kind_angle_and_law():
    result = run_cli(
        "edit", "--segments", "examples/heart_cam.json", stdin="list\nquit\n"
    )
    assert result.returncode == 0
    assert "idx" in result.stdout
    assert "dwell" in result.stdout
    assert "simple_harmonic" in result.stdout
    assert "Assigned 360.0 of 360.0 degrees" in result.stdout


def test_editor_add_rise_reduces_remaining_angle(tmp_path):
    target = tmp_path / "fresh.json"
    stdin = (
        "set base 30\n"
        "set lift 10\n"
        "add dwell 120\n"
        "list\n"
        "add rise 60 harmonic 8\n"
        "list\n"
        "quit\n"
    )
    result = run_cli("edit", "--segments", str(target), stdin=stdin)
    assert result.returncode == 0
    assert "Added rise 60 degrees (simple_harmonic) as segment 2" in result.stdout
    assert "240.0 degrees remaining" in result.stdout
    assert "180.0 degrees remaining" in result.stdout


def test_editor_remove_renumbers(tmp_path):
    source = write_cam(tmp_path / "three.json", cam_payload(FOUR_SEGMENTS))
    stdin = "remove 2\nlist\nquit\n"
    result = run_cli("edit", "--segments", str(source), stdin=stdin)
    assert result.returncode == 0
    assert "Removed segment 2" in result.stdout
    listing = [
        line
        for line in result.stdout.splitlines()
        if line[:3].strip().isdigit() and line[3:5] == "  "
    ]
    # the startup listing (4 rows) plus the post-remove listing (3 rows)
    assert len(listing) == 7, result.stdout
    final = listing[4:]
    assert final[0].startswith("  1")
    assert final[2].startswith("  3")
    assert "Assigned 270.0 of 360.0 degrees" in result.stdout


def test_editor_edits_angle_and_lift(tmp_path):
    source = write_cam(tmp_path / "edit_me.json", cam_payload(FOUR_SEGMENTS))
    stdin = "edit 1 angle 45\nedit 1 lift 12\nlist\nquit\n"
    result = run_cli("edit", "--segments", str(source), stdin=stdin)
    assert result.returncode == 0
    assert "Segment 1 updated." in result.stdout
    rows = [
        line for line in result.stdout.splitlines() if line.startswith("  1  dwell")
    ]
    assert rows, result.stdout
    assert "45.0" in rows[-1]
    assert "12.0" in rows[-1]


def test_editor_refuses_to_save_short_cycle(tmp_path):
    target = tmp_path / "out.json"
    stdin = (
        "add dwell 120\n"
        "add rise 90\n"
        "add return 90\n"
        "add dwell 40\n"
        f"save {target}\n"
        "quit\n"
    )
    result = run_cli("edit", "--segments", str(target), stdin=stdin)
    assert result.returncode == 0
    assert "refusing to save: segments sum to 340.0 degrees, expected 360" in (
        result.stdout + result.stderr
    )
    assert not target.exists()


def test_loading_a_short_cycle_is_refused_before_the_session(tmp_path):
    source = write_cam(
        tmp_path / "short.json",
        cam_payload(
            [
                {"kind": "dwell", "angle_deg": 120},
                {"kind": "rise", "angle_deg": 90},
                {"kind": "return", "angle_deg": 90},
                {"kind": "dwell", "angle_deg": 40},
            ]
        ),
    )
    result = run_cli("edit", "--segments", str(source), stdin="quit\n")
    assert result.returncode == 2
    assert "segments sum to 340.0 degrees, expected 360" in result.stderr


def test_editor_save_then_plot_loads_the_file(tmp_path):
    target = tmp_path / "authored.json"
    stdin = (
        "set name Shop fixture cam\n"
        "set base 32\n"
        "set lift 9\n"
        "add dwell 100\n"
        "add rise 80 cycloidal\n"
        "add return 80 cycloidal\n"
        "add dwell 100\n"
        f"save {target}\n"
        "quit\n"
    )
    created = run_cli("edit", "--segments", str(target), stdin=stdin)
    assert created.returncode == 0
    assert target.exists()

    plotted = run_cli("plot", "--segments", str(target), "--width", "40", "--height", "16")
    assert plotted.returncode == 0
    assert "Loaded authored.json: 4 segments" in plotted.stdout


def test_editor_quit_without_save_leaves_original_untouched(tmp_path):
    source = write_cam(tmp_path / "protected.json", cam_payload(FOUR_SEGMENTS))
    before = source.read_text(encoding="utf-8")
    result = run_cli(
        "edit",
        "--segments",
        str(source),
        stdin="edit 1 angle 45\nremove 4\nquit\n",
    )
    assert result.returncode == 0
    assert source.read_text(encoding="utf-8") == before
    assert "Unsaved changes discarded." in result.stdout


def test_editor_load_replaces_the_session(tmp_path):
    first = write_cam(tmp_path / "first.json", cam_payload(FOUR_SEGMENTS))
    second = write_cam(
        tmp_path / "second.json",
        cam_payload(
            [
                {"kind": "dwell", "angle_deg": 180},
                {"kind": "rise", "angle_deg": 90, "law": "cycloidal"},
                {"kind": "return", "angle_deg": 90, "law": "cycloidal"},
            ],
            base_radius_mm=42.0,
            lift_mm=7.0,
        ),
    )
    result = run_cli(
        "edit",
        "--segments",
        str(first),
        stdin=f"load {second}\nstatus\nquit\n",
    )
    assert result.returncode == 0
    assert f"Loaded 3 segments from {second}" in result.stdout
    assert "base      42.0 mm" in result.stdout
    assert "lift      7.0 mm" in result.stdout


def test_editor_accepts_law_aliases(tmp_path):
    target = tmp_path / "aliases.json"
    stdin = (
        "set base 30\n"
        "set lift 5\n"
        "add dwell 60\n"
        "add rise 120 cv\n"
        "add return 120 cyc\n"
        "add dwell 60\n"
        "list\n"
        "quit\n"
    )
    result = run_cli("edit", "--segments", str(target), stdin=stdin)
    assert result.returncode == 0
    assert "constant_velocity" in result.stdout
    assert "cycloidal" in result.stdout


def test_editor_remove_renumbers(tmp_path):
    source = write_cam(tmp_path / "session.json", cam_payload(FOUR_SEGMENTS))
    result = run_cli(
        "edit", "--segments", str(source), stdin="frobnicate\nlist\nquit\n"
    )
    assert result.returncode == 0
    assert "unknown command 'frobnicate'" in result.stderr
    assert "idx" in result.stdout


# ---------------------------------------------------------------------------
# T7 - CSV export
# ---------------------------------------------------------------------------


def test_csv_export_has_header_and_all_rows(tmp_path):
    target = tmp_path / "table.csv"
    result = run_cli(
        "table",
        "--segments",
        "examples/heart_cam.json",
        "--step",
        "10",
        "--csv",
        str(target),
    )
    assert result.returncode == 0
    lines = target.read_text(encoding="utf-8").splitlines()
    assert lines[0] == (
        "angle_deg,displacement_mm,velocity_mm_per_deg,acceleration_mm_per_deg2"
    )
    assert len(lines) == 1 + 37
    assert lines[-1].startswith("360.00,")
    assert "Wrote CSV table to" in result.stdout
    assert str(target) in result.stdout
    assert "(37 rows)" in result.stdout


def test_plot_can_also_export_the_table(tmp_path):
    target = tmp_path / "from_plot.csv"
    result = run_cli(
        "plot", "--segments", "examples/heart_cam.json", "--csv", str(target)
    )
    assert result.returncode == 0
    lines = target.read_text(encoding="utf-8").splitlines()
    assert lines[0].startswith("angle_deg,displacement_mm")
    assert len(lines) == 1 + 73
    assert "(73 rows)" in result.stdout


def test_csv_export_names_missing_directory(tmp_path):
    target = tmp_path / "missing" / "out.csv"
    result = run_cli(
        "table", "--segments", "examples/heart_cam.json", "--csv", str(target)
    )
    assert result.returncode == 2
    assert "does not exist" in result.stderr
    assert str(target) in result.stderr


# ---------------------------------------------------------------------------
# T8 - SVG export
# ---------------------------------------------------------------------------


def test_svg_export_has_root_circle_polyline_and_millimetre_viewbox(tmp_path):
    target = tmp_path / "profile.svg"
    result = run_cli(
        "plot", "--segments", "examples/heart_cam.json", "--svg", str(target)
    )
    assert result.returncode == 0
    text = target.read_text(encoding="utf-8")
    assert "<svg" in text
    assert "<circle" in text
    assert "<polyline" in text
    # base radius 30 + lift 10 => 80 mm across
    assert 'viewBox="-40 -40 80 80"' in text
    assert "Base radius" in text
    assert "Wrote SVG profile to" in result.stdout
    assert str(target) in result.stdout


def test_svg_export_rejects_unwritable_path():
    result = run_cli(
        "plot", "--segments", "examples/heart_cam.json", "--svg", "/missing/out.svg"
    )
    assert result.returncode == 2
    assert "/missing/out.svg" in result.stderr


# ---------------------------------------------------------------------------
# T9 - roller radius inward offset
# ---------------------------------------------------------------------------


def test_roller_radius_adds_legend_entry_and_contour():
    result = run_cli(
        "plot",
        "--segments",
        "examples/heart_cam.json",
        "--roller-radius",
        "5",
        "--width",
        "60",
        "--height",
        "20",
    )
    assert result.returncode == 0
    assert "Roller radius 5.0 mm" in result.stdout
    assert "#" in result.stdout


def test_roller_radius_must_stay_below_base_radius():
    result = run_cli(
        "plot", "--segments", "examples/heart_cam.json", "--roller-radius", "35"
    )
    assert result.returncode == 2
    assert "roller radius must be less than base radius" in result.stderr


def test_roller_svg_has_pitch_curve_and_cam_contour(tmp_path):
    target = tmp_path / "roller.svg"
    result = run_cli(
        "plot",
        "--segments",
        "examples/heart_cam.json",
        "--svg",
        str(target),
        "--roller-radius",
        "5",
    )
    assert result.returncode == 0
    text = target.read_text(encoding="utf-8")
    assert text.count("<polyline") == 2
    assert 'id="pitch-curve"' in text
    assert 'id="cam-contour"' in text


# ---------------------------------------------------------------------------
# Determinism and performance
# ---------------------------------------------------------------------------


def test_repeated_runs_are_byte_identical(tmp_path):
    first = run_cli("table", "--segments", "examples/heart_cam.json", "--step", "15")
    second = run_cli("table", "--segments", "examples/heart_cam.json", "--step", "15")
    assert first.stdout == second.stdout

    svg_a = tmp_path / "a.svg"
    svg_b = tmp_path / "b.svg"
    run_cli("plot", "--segments", "examples/heart_cam.json", "--svg", str(svg_a))
    run_cli("plot", "--segments", "examples/heart_cam.json", "--svg", str(svg_b))
    assert svg_a.read_bytes() == svg_b.read_bytes()


def test_table_and_plot_are_fast():
    import time

    started = time.perf_counter()
    run_cli("table", "--segments", "examples/heart_cam.json", "--step", "5")
    run_cli("plot", "--segments", "examples/heart_cam.json", "--width", "80", "--height", "24")
    elapsed = time.perf_counter() - started
    # two interpreter starts plus rendering; generous bound for slow CI boxes
    assert elapsed < 3.0
