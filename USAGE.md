# Using CamLobe

Four worked walkthroughs. Every command below is copy-pasteable and runs offline.

## 1. Look at the shipped example cam

```bash
python3 camlobe.py plot --segments examples/heart_cam.json
```

```
Reading examples/heart_cam.json...
Loaded heart_cam.json: 4 segments

===============================================
             *****************
        ******....           *****
      ***  ...                   ***
...
===============================================
Base radius 30.0 mm
Lift        10.0 mm
Segments    4

'+' center  '.' base  '*' pitch curve
```

`examples/heart_cam.json` is a 90 degree dwell, a 90 degree simple-harmonic
rise to 10 mm, a 90 degree cycloidal return and a final 90 degree dwell.

Terminal cells are about twice as tall as they are wide, so the canvas is kept
to `2 * height` columns to make the cam round. `--width 40 --height 20` gives a
narrow canvas; every line stays within 40 characters.

## 2. Read the displacement table and export it

```bash
python3 camlobe.py table --segments examples/heart_cam.json --step 30
```

```
  angle     s (mm)    v (mm/deg)     a (mm/deg^2)
-------  ---------  ------------  ---------------
   0.00      0.000         0.000            0.000
  ...
  90.00      0.000         0.000            0.006
 120.00      2.500         0.151            0.003
 150.00      7.500         0.151           -0.003
 180.00     10.000         0.000            0.000
  ...
 360.00      0.000         0.000            0.000

Closed through 360 degrees: displacement 0.000 mm at 0 and 0.000 mm at 360 degrees (13 rows).
```

Add `--csv table.csv` to write the same rows:

```
angle_deg,displacement_mm,velocity_mm_per_deg,acceleration_mm_per_deg2
0.00,0.000,0.000,0.000
10.00,0.000,0.000,0.000
```

Rows always run from 0 to 360 degrees inclusive, so the CSV has
`360 / step + 1` data rows.

## 3. Export an SVG for a CAD sketch

```bash
python3 camlobe.py plot --segments examples/heart_cam.json --svg profile.svg
```

The file uses millimetres directly: the `viewBox` spans the cam diameter
(`-40 -40 80 80` for a 30 mm base radius with 10 mm lift). It contains the base
circle, the pitch-curve polyline, a centre crosshair and a text label stating
the base radius and lift. Thin black strokes on white - no fonts to load, no
scripts.

With a roller follower the SVG carries two polylines, `id="pitch-curve"`
(dashed) and `id="cam-contour"` (solid):

```bash
python3 camlobe.py plot --segments examples/heart_cam.json --svg roller.svg --roller-radius 5
```

## 4. Author a cam in the editor

```bash
python3 camlobe.py edit --segments my_cam.json
```

```
CamLobe segment editor. Type help for commands.
0 of 360 degrees assigned - type add to begin (file my_cam.json)
No segments yet - add dwell, rise, or return to begin.
360.0 of 360 degrees unassigned.
Type help for commands, quit to leave without saving.
> set base 30
Set base to 30.
> set lift 8
Set lift to 8.
> add dwell 90
Added dwell 90 degrees (dwell) as segment 1; 270.0 degrees remaining.
> add rise 60 harmonic
Added rise 60 degrees (simple_harmonic) as segment 2; 210.0 degrees remaining.
> add dwell 90
Added dwell 90 degrees (dwell) as segment 3; 120.0 degrees remaining.
> add return 120 cycloidal
Added return 120 degrees (cycloidal) as segment 4; 0.0 degrees remaining.
> list
idx  kind      angle  law                   lift
------------------------------------------------
  1  dwell      90.0  -                        -
  2  rise       60.0  simple_harmonic        8.0
  3  dwell      90.0  -                        -
  4  return    120.0  cycloidal              8.0
------------------------------------------------
Assigned 360.0 of 360.0 degrees (0.0 remaining).
> save
Saved 4 segments to my_cam.json
> quit
Bye.
```

Then:

```bash
python3 camlobe.py plot --segments my_cam.json
```

Saving is validated: if the segments add up to anything other than 360 degrees
the save is refused and the message names the current sum:

```
error: refusing to save: segments sum to 340.0 degrees, expected 360 (add or remove 20.0 degrees)
```

`quit` before `save` changes nothing on disk.

## 5. When something is wrong

Every invalid input exits `2` with one line naming the field, segment or path:

```
$ python3 camlobe.py plot --zoom 2
error: unknown option --zoom
usage: camlobe [-h] [--version] command ...

$ python3 camlobe.py plot
error: --segments is required for plot
No segments loaded - run camlobe edit --segments cam.json to start
example: python3 camlobe.py plot --segments examples/heart_cam.json

$ python3 camlobe.py plot --segments examples/heart_cam.json --roller-radius 35
error: roller radius must be less than base radius (roller 35 mm, base radius 30 mm)

$ python3 camlobe.py table --segments cam.json --csv missing/out.csv
error: cannot write CSV missing/out.csv: directory missing does not exist
hint: create the directory first, or export to the current directory
```
