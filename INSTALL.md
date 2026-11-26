# Installing CamLobe

CamLobe is a single Python file with no third-party dependencies. These steps
take a fresh checkout to a working tool.

## 1. Prerequisites

- Python 3.9 or newer on `PATH` as `python3`. Check with:

  ```bash
  python3 -V
  ```

  Nothing else is required: no compiler, no pip packages, no database, no
  network access.

## 2. Install

```bash
bash install.sh
```

What it does, in order:

1. Verifies `python3` exists and is 3.9+.
2. Runs `pip install -r requirements.txt` if pip is present. The file lists no
   runtime packages, so this is a no-op and needs no network.
3. Installs the optional `camlobe` console command from the local tree
   (`pip install --no-index --no-build-isolation -e .`). If that fails, the tool
   still runs as `python3 camlobe.py`.
4. Byte-compiles `camlobe.py` and imports it as a self-check.
5. Prints the quickstart commands and exits. It never starts a long-running
   process.

Run it as many times as you like - it is idempotent and installs no system
packages.

## 3. Verify

```bash
python3 camlobe.py --version
python3 camlobe.py --help
python3 camlobe.py plot --segments examples/heart_cam.json
```

You should see `camlobe 1.0.0`, the three subcommands, and an ASCII cam with a
legend reading `Base radius 30.0 mm`, `Lift 10.0 mm`.

## 4. Run

```bash
python3 camlobe.py table --segments examples/heart_cam.json --step 5
python3 camlobe.py plot --segments examples/heart_cam.json --svg profile.svg
python3 camlobe.py edit --segments my_cam.json
```

If the optional console command was installed, `camlobe ...` works instead of
`python3 camlobe.py ...`.

The scripted walkthrough is:

```bash
bash demo.sh
```

## 5. Test

```bash
python3 -m pytest
```

The suite needs `pytest` only:

```bash
python3 -m pip install -r requirements-dev.txt
python3 -m pytest
```

It runs offline against the bundled `examples/heart_cam.json` and temporary
files only.

## Uninstall

Delete the folder. If you installed the optional console command:

```bash
python3 -m pip uninstall camlobe
```
