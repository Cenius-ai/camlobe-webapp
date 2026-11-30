# CamLobe — complete Full-stack app command-line tool example app

Need a self-hosted command-line tool? **CamLobe** is the open-source answer: a Full-stack app project you can clone, run, and own. CamLobe is a single-file, standard-library-only Python 3 command-line tool for radial cam design. Every CamLobe line of code is here — no stripped demo, no paywalled features. Apache-2.0-licensed; [remix CamLobe on cenius.ai](https://cenius.ai/marketplace/p/camlobe?ref=gh&utm_campaign=camlobe-webapp) for a bespoke custom version.


[![License: Apache 2.0](https://img.shields.io/badge/License-Apache%202.0-blue.svg)](LICENSE) ![Stack](https://img.shields.io/badge/Stack-Full--stack%20app-3b82f6) [![Built with cenius.ai](https://img.shields.io/badge/Built%20with-cenius.ai-8b5cf6)](https://cenius.ai)

[![Open in cenius.ai](https://img.shields.io/badge/▶%20Open%20%26%20edit%20in-cenius.ai-8b5cf6?style=for-the-badge)](https://cenius.ai/marketplace/p/camlobe?ref=gh&utm_campaign=camlobe-webapp)

> **▶ [Open & edit in cenius.ai](https://cenius.ai/marketplace/p/camlobe?ref=gh&utm_campaign=camlobe-webapp)** — one click to an editable workspace: describe changes in plain English, get an instant preview, one-click deploy and host. Modifications made on the platform come with full rebrand & relicense rights.

_Local clone? See [Quick start](#quick-start) below. cenius.ai is the zero-setup path._

## Demo

![CamLobe demo — command-line tool built with Full-stack app](.github/media/hero.gif)

📽 **[Watch the walkthrough](https://cenius.ai/marketplace/p/camlobe?ref=gh&utm_campaign=camlobe-webapp)** — plays on cenius.ai · [MP4 file](.github/media/demo.mp4)

## Screenshots

<img src=".github/media/shot-1.png" width="32%" alt="CamLobe command-line tool screenshot 1"/> <img src=".github/media/shot-2.png" width="32%" alt="CamLobe command-line tool screenshot 2"/>

## Features

- Segment file load and validation
- Displacement law engine
- ASCII radial profile plot
- Follower displacement table
- Dwell and rise segment editor
- CSV export
- SVG export
- Roller radius offset
- Help, usage, and exit codes

## Architecture

No external services required: the entire command-line tool runs from this Full-stack app repo (14 files). Top-level layout: `examples/`, `tests/`. `./install.sh` gets you from a fresh clone to a running instance with sample data in a single step. Step-by-step setup guide: [`INSTALL.md`](INSTALL.md).

## Quick start

```bash
./install.sh   # installs dependencies + seeds demo data
```

See [`INSTALL.md`](INSTALL.md) for full setup and usage instructions.

## Usage guide

Four worked walkthroughs. Every command below is copy-pasteable and runs offline.

### 1. Look at the shipped example cam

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

### 2. Read the displacement table and export it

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

_Full guide: [`USAGE.md`](USAGE.md)_

## FAQ

### How do I self-host CamLobe?

Pull the repo, run `./install.sh`, and you are up — the script installs packages and pre-seeds the database. [`INSTALL.md`](INSTALL.md) covers any platform-specific tweaks.

### Which technology stack does CamLobe use?

Full-stack app end-to-end. Every file you need to run the app is here in this repository — code, configuration, seed data. Highlights include follower displacement table.

### What if I want to add features to CamLobe without coding?

Non-developers can use [cenius.ai](https://cenius.ai/marketplace/p/camlobe?ref=gh&utm_campaign=camlobe-webapp) to make changes. Describe your goal in everyday language and the platform delivers an updated, ready-to-run project — zero coding on your part.

### Can I remove the CamLobe name and use my own?

Yes. You can edit the source directly under the MIT license, or [remix it on cenius.ai](https://cenius.ai/marketplace/p/camlobe?ref=gh&utm_campaign=camlobe-webapp) — the platform route grants full rebrand and relicense rights over your derivative.

### Is it OK to ship CamLobe as part of a product?

Confirmed free for commercial use — MIT terms let you incorporate, resell, or ship it in any product. [LICENSE](LICENSE).

## License & rebranding

Released under the [Apache License 2.0](LICENSE) (© 2026 Cenius AI) — free for personal and commercial use. The Cenius name/logo are trademarks (see NOTICE).

**Need a customized version?** [Remix this app on cenius.ai](https://cenius.ai/marketplace/p/camlobe?ref=gh&utm_campaign=camlobe-webapp) — modifications made on the platform come with **full rebrand & relicense rights** over your derivative.

## Built with cenius.ai

This entire application — code, design, seeded demo data — was generated on **[cenius.ai](https://cenius.ai)** from a plain-English description.

- 🚀 [Build your own app on cenius.ai](https://cenius.ai)
- 🎛️ [Remix CamLobe on the marketplace](https://cenius.ai/marketplace/p/camlobe?ref=gh&utm_campaign=camlobe-webapp) — open it in a workspace, prompt for changes, and ship your own version.

More open-source apps: [the Cenius-ai catalog](https://github.com/Cenius-ai) · [showcase index](https://github.com/Cenius-ai/showcase)
