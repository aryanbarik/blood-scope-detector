# Blood Scope Detector

Deterministically measure wear-blood coverage on the exposed glass lenses of a War Painted or Decorated Team Fortress 2 Sniper Rifle.

Instead of classifying screenshots or looking for red pixels, Blood Scope Detector resolves the retail paintkit graph, reproduces Source's seeded 2D texture composition on CPU, and measures effective wear-blood opacity across the verified LOD0 scope-lens UVs (`2048×2048`). Covers all **177** Sniper Rifle skins (163 modern War Paints + 14 legacy Gun Mettle & Tough Break decorated rifles).

## Execution Modes

| Mode | Runtime Dependencies | Requires TF2 Install? | Best For |
| --- | --- | --- | --- |
| **Standalone Bundle** (`--bundle` / `BLOOD_SCOPE_BUNDLE`) | Python 3.12+, `numpy` | **No** (uses a single ~1.3 MB `.npz` file) | Headless servers, bots, batch scanners, Docker |
| **Direct Retail** (`--tf-dir` or Steam App 440 auto-detect) | Python 3.12+, `numpy`, `srctools`, `protobuf`, `pillow` | **Yes** (`Team Fortress 2/tf`) | Exporting bundles, local verification, full RGBA rendering |

> **Note:** Raw Valve game assets (`.vpk`, `.vtf`, `.mdl`, `.vpd`) and exported `.npz` bundles are gitignored and not committed to this repository. Export a bundle once from a machine with TF2 and deploy that `.npz` file alongside your service.

## Installation

### Headless server (standalone mode — NumPy only)

```bash
python3 -m venv .venv
.venv/bin/pip install .
```

### Local machine with TF2 (direct mode + bundle export)

```bash
python3 -m venv .venv
.venv/bin/pip install -e '.[retail]'
```

### Optional: regenerate protobuf bindings from Valve's pinned Source SDK schema

```bash
.venv/bin/pip install -e '.[retail,schema]'
.venv/bin/python tools/generate_schema.py
```

## Standalone / Headless Server Workflow

1. **Export the bundle once** on a machine with TF2 installed:

```bash
python -m blood_scope_detector export-bundle blood_scope_bundle.npz
```

Prints JSON metadata to stdout:

```json
{"path": "blood_scope_bundle.npz", "bytes": 1307765, "paints": 177, "unique_trees": 28, "blood_textures": 8, "lens_texels": 11586}
```

2. **Deploy `blood_scope_bundle.npz` (~1.3 MB)** to your server and pass it via `--bundle` or `BLOOD_SCOPE_BUNDLE`:

```bash
# Flag
python -m blood_scope_detector 15900429504075716002 --paint 437 --wear battle-scarred --bundle /path/to/blood_scope_bundle.npz

# Environment variable
export BLOOD_SCOPE_BUNDLE=/path/to/blood_scope_bundle.npz
python -m blood_scope_detector 15900429504075716002 --paint 437 --wear battle-scarred
```

Re-export the bundle only when Valve ships new War Paints.

## Extracting Inputs from Steam / TF2 Inventory Data

When integrating with `IEconItems_440/GetPlayerItems/v0001` (Steam Web API) or TF2's inspect panel, map item fields as follows:

### 1. `SEED` (unsigned 64-bit decimal integer, `0`–`18446744073709551615`)

- **Inspect panel:** Pass the exact decimal seed displayed in the War Paint inspect box.
- **Steam Web API (`GetPlayerItems`):**
  - Check for custom seed attributes `custom_paintkit_seed_lo` (defindex **`866`**) and `custom_paintkit_seed_hi` (defindex **`867`**), stored as 32-bit unsigned ints in `value`:
    ```python
    seed = ((int(hi) & 0xFFFFFFFF) << 32) | (int(lo) & 0xFFFFFFFF)
    ```
  - If neither attribute is present, TF2 uses **`int(item["original_id"])`** — **not** the current traded `item["id"]` / `assetid`.

### 2. `--paint PAINT_ID` (numeric paint-kit proto defindex)

- **Modern War Paints** (`item["defindex"] == 201`, Upgradeable Sniper Rifle): read attribute `paintkit_proto_def_index` (defindex **`834`**). Note: this is a paint-kit ID (e.g. `437` for Ocean Mapped, `305` for Anodized Aloha), **not** the inventory `assetid` and **not** `201`.
- **Legacy Gun Mettle & Tough Break Decorated Sniper Rifles** (dedicated `15xxx` item defindices):

| Item `defindex` | `--paint` ID | Skin Name | Collection |
| --- | --- | --- | --- |
| `15000` | `14` | Night Owl | Concealed Killer (Gun Mettle) |
| `15007` | `7` | Purple Range | Concealed Killer (Gun Mettle) |
| `15019` | `19` | Lumber From Down Under | Craftsmann (Gun Mettle) |
| `15023` | `23` | Shot in the Dark | Craftsmann (Gun Mettle) |
| `15033` | `33` | Bogtrotter | Teufort (Gun Mettle) |
| `15059` | `59` | Thunderbolt | Powerhouse (Gun Mettle) |
| `15070` | `62` | Pumpkin Patch | Harvest (Tough Break) |
| `15071` | `64` | Boneyard | Harvest (Tough Break) |
| `15072` | `65` | Wildwood | Harvest (Tough Break) |
| `15111` | `66` | Balloonicorn | Pyroland (Tough Break) |
| `15112` | `67` | Rainbow | Pyroland (Tough Break) |
| `15135` | `76` | Coffin Nail | Gentlemanne's (Tough Break) |
| `15136` | `78` | Dressed to Kill | Gentlemanne's (Tough Break) |
| `15154` | `82` | Airwolf | Warbird (Tough Break) |

To enumerate all 177 supported paint IDs programmatically, call `bundle.supported_paints()` (or `recipes.supported_paints()`).

### 3. `--wear GRADE`

Map attribute `set_item_texture_wear` (defindex **`725`**, `float_value`) to the CLI grade string:

| `float_value` | `--wear` value |
| --- | --- |
| `0.2` (≤ 0.3) | `factory-new` |
| `0.4` (≤ 0.5) | `minimal-wear` |
| `0.6` (≤ 0.7) | `field-tested` |
| `0.8` (≤ 0.9) | `well-worn` |
| `1.0` (> 0.9) | `battle-scarred` |

## CLI Reference

### Detect blood coverage

```bash
python -m blood_scope_detector SEED --paint PAINT_ID --wear GRADE [--team red|blu] [--almost-full PERCENT] [--full PERCENT] [--bundle PATH | --tf-dir PATH]
```

| Argument | Required | Description |
| --- | --- | --- |
| `SEED` | Yes | Unsigned 64-bit decimal seed (`0`–`18446744073709551615`) |
| `--paint PAINT_ID` | Yes | Numeric paint-kit ID (not weapon `defindex` or `assetid`) |
| `--wear GRADE` | Yes | `factory-new`, `minimal-wear`, `field-tested`, `well-worn`, or `battle-scarred` |
| `--team red\|blu` | No | Team variant (`red` by default) |
| `--almost-full PERCENT` | No | Minimum coverage % for `almost-full` (default: `90`; must be `< --full`) |
| `--full PERCENT` | No | Minimum coverage % for `full` (default: `99`; in `(0, 100]`) |
| `--bundle PATH` | No | Standalone `.npz` bundle (overrides `BLOOD_SCOPE_BUNDLE`; mutually exclusive with `--tf-dir`) |
| `--tf-dir PATH` | No | Stock `Team Fortress 2/tf` directory (auto-detected from Steam App 440 if omitted) |

Resolution precedence: `--bundle` → `--tf-dir` → `BLOOD_SCOPE_BUNDLE` env var → Steam App 440 auto-detection.

### Export standalone bundle

```bash
python -m blood_scope_detector export-bundle OUTPUT.npz [--tf-dir PATH]
```

### Exit Codes & Output Contract

- **Exit `0`:** Prints a single JSON object to stdout (and nothing to stderr):
  ```json
  {"category": "full", "coverage_percent": 99.51665803556016, "covered_texels": 11530, "lens_texels": 11586}
  ```
- **Nonzero exit (`1` or `2`):** Empty stdout, human-readable diagnostic on stderr. Returned for malformed/out-of-range seeds, unknown or non-Sniper-Rifle paint IDs, invalid thresholds, missing bundle/TF2 files, or unrecognized model topology hashes.

### Categories

- **`full`**: Coverage ≥ `--full`% (default `99%`). Both community-verified 100% bloodscopes below land at ~99.5%–99.65% because sub-texel boundary pixels tucked against the scope rim are included in the lens mask.
- **`almost-full`**: Coverage ≥ `--almost-full`% (default `90%`) and `< --full`% — good candidates for manual inspection.
- **`partial`**: `0% < coverage < --almost-full`%.
- **`clean`**: `0%` wear-blood coverage on the lens (even if the weapon's base paint is red).

## Python API Reference

### High-throughput standalone server usage (recommended)

Load `StandaloneBundle` **once** at startup and reuse it across requests (no TF2 install or retail dependencies required):

```python
from decimal import Decimal
from blood_scope_detector.bundle import StandaloneBundle

bundle = StandaloneBundle("/path/to/blood_scope_bundle.npz")

# List all 177 supported paintkit IDs
paint_ids: list[int] = bundle.supported_paints()

# Optional: deduplicated blood-behavior profile ID (0 = always clean, e.g. FN/MW;
# 157 standard War Paints share the same profile_id per wear, useful for caching)
pid: int = bundle.profile_id(paint=437, wear="battle-scarred")

# Classify a single item (milliseconds per call)
cov = bundle.detect(
    paint=437,
    wear="battle-scarred",
    team="red",
    seed=15900429504075716002,
    almost_full=Decimal(90),
    full=Decimal(99),
)
# cov.category          -> "full" | "almost-full" | "partial" | "clean"
# cov.coverage_percent  -> float (0.0 .. 100.0)
# cov.covered_texels    -> int
# cov.lens_texels       -> int (11586)
# cov.record()          -> dict matching CLI JSON output

# Raw per-texel float32 blood opacity array in [0, 1] (shape: (11586,))
opacity = bundle.render_blood(paint=437, wear="battle-scarred", team="red", seed=15900429504075716002)
```

Exceptions raised on invalid input: `KeyError` (unsupported/unknown paint ID), `ValueError` (invalid wear, team, seed, or thresholds), `FileNotFoundError` (missing bundle).

### Exporting a bundle from Python (requires `[retail]` + local TF2)

```python
from blood_scope_detector.bundle import export_bundle
from blood_scope_detector.inputs import tf_directory

summary = export_bundle(tf_directory(None), "blood_scope_bundle.npz")
```

### Direct retail API (requires `[retail]` + local TF2)

```python
from decimal import Decimal
from pathlib import Path
from blood_scope_detector.detector import detect
from blood_scope_detector.geometry import lens_texels_by_end

cov = detect(Path("/path/to/Team Fortress 2/tf"), 78, "field-tested", "red", 4425823016, Decimal(90), Decimal(99))

# Optional: inspect front and rear scope lenses separately
ends = lens_texels_by_end(Path("/path/to/Team Fortress 2/tf"), 2048, 2048)
# ends == {"front": (x_arr, y_arr), "rear": (x_arr, y_arr)}
```

## Verified Examples

Verified against retail TF2 build `26937511` previews and community-confirmed bloodscopes:

```bash
# Full blood scope (Anodized Aloha, Battle-Scarred) -> full (100.0%)
python -m blood_scope_detector 32896 --paint 305 --wear battle-scarred

# Community 100% blood scope (Ocean Mapped, Battle-Scarred) -> full (99.52%)
python -m blood_scope_detector 15900429504075716002 --paint 437 --wear battle-scarred

# Community 100% blood scope on legacy Tough Break skin (Dressed to Kill, Field-Tested) -> full (99.65%)
python -m blood_scope_detector 4425823016 --paint 78 --wear field-tested

# Partial blood scope (Anodized Aloha, Battle-Scarred) -> partial (45.33%)
python -m blood_scope_detector 535048 --paint 305 --wear battle-scarred

# Same seed on a kit with naturally red base paint (Piranha Mania) -> clean (0.0%)
python -m blood_scope_detector 32896 --paint 427 --wear battle-scarred
```

## How It Works

1. **Recipe resolution (`blood_scope_detector/recipes.py`)**: Parses `proto_defs.vpd` and `items_game.txt` to resolve Sniper Rifle paintkit operation trees and variable overrides in SDK order across all five wear slots (both item def `201` War Paints and the 14 legacy Gun Mettle / Tough Break decorated Sniper Rifle skins), preserving wear-blood provenance while excluding cosmetic base patterns like `patterns/autumn/bone_blood`.
2. **Deterministic composition (`blood_scope_detector/compositor.py`)**: Splits the 64-bit seed into interleaved even/odd 32-bit streams for Valve's `CUniformRandomStream`, traverses the full graph pre-order to assign stage transforms and levels, and evaluates effective wear-blood opacity at atlas coordinates.
3. **Lens geometry (`blood_scope_detector/geometry.py`)**: Verifies SHA-256 hashes of the stock `c_sniperrifle` MDL/VVD/DX90.VTX companions and rasterizes the front and rear glass lens triangles at native atlas resolution (`2048×2048`), excluding the rim, tube, and cap.
4. **Standalone bundle (`blood_scope_detector/bundle.py`)**: Packs all resolved Sniper Rifle trees, lens UVs, and RGB blood textures into one ~1.3 MB `.npz` file with exact texel-for-texel parity and zero retail dependencies at runtime.
5. **Classification (`blood_scope_detector/detector.py`)**: Computes the fraction of lens texels with ≥ `0.5` wear-blood opacity and assigns `clean`, `partial`, `almost-full`, or `full`.

## Testing

Unit tests run without TF2; set `TF2_DIR` to include all retail recipe, compositor, projection, standalone bundle parity, CLI, and preview-verified integration tests:

```bash
TF2_DIR="/path/to/Team Fortress 2/tf" .venv/bin/python -m unittest discover -s tests -t . -v
```
