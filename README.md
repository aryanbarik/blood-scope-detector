# Blood Scope Detector

Deterministically measure wear-blood coverage on the exposed glass lenses of a War Painted Team Fortress 2 Sniper Rifle.

Instead of classifying screenshots or looking for red pixels, Blood Scope Detector resolves the retail paintkit graph, reproduces Source's seeded 2D texture composition on CPU, and measures effective wear-blood opacity across the verified LOD0 scope-lens UVs.

Supports two modes:
- **Standalone / Headless Server Mode**: Runs from a single **~1.3 MB `.npz` bundle** covering all 177 Sniper Rifle skins (163 War Paints + 14 Gun Mettle & Tough Break decorated rifles) with **only `numpy`** installed — no TF2 installation, no Steam, no `srctools`/`protobuf`/`Pillow`.
- **Direct Retail Mode**: Reads directly from a local Team Fortress 2 installation (`scripts/protodefs/proto_defs.vpd`, `tf2_misc_dir.vpk`, `tf2_textures_dir.vpk`), ignoring `tf/custom` mods.

## Installation

### Headless server (standalone mode, NumPy only)

```bash
python3 -m venv .venv
.venv/bin/pip install .
```

### Local machine with TF2 (for direct mode or exporting a bundle)

```bash
python3 -m venv .venv
.venv/bin/pip install -e '.[retail]'
```

To regenerate the local protobuf bindings from Valve's pinned public Source SDK schema:

```bash
.venv/bin/pip install -e '.[retail,schema]'
.venv/bin/python tools/generate_schema.py
```

## Standalone / Headless Server Workflow

1. **Export the bundle once** on a machine with TF2 installed:

```bash
python -m blood_scope_detector export-bundle blood_scope_bundle.npz
# -> {"path": "blood_scope_bundle.npz", "bytes": 1318732, "paints": 177, "unique_trees": 355, "blood_textures": 8, "lens_texels": 11586}
```

2. **Copy `blood_scope_bundle.npz` (~1.3 MB)** to your server (or Docker image) and run with `--bundle` or `BLOOD_SCOPE_BUNDLE`:

```bash
python -m blood_scope_detector 32896 --paint 305 --wear battle-scarred --bundle blood_scope_bundle.npz

# Or via environment variable:
export BLOOD_SCOPE_BUNDLE=/path/to/blood_scope_bundle.npz
python -m blood_scope_detector 32896 --paint 305 --wear battle-scarred
```

For high-throughput server use in Python (loads the bundle once into memory):

```python
from blood_scope_detector.bundle import StandaloneBundle

bundle = StandaloneBundle("blood_scope_bundle.npz")
result = bundle.detect(paint=305, wear="battle-scarred", team="red", seed=32896)
print(result.record())
# {'category': 'full', 'coverage_percent': 100.0, 'covered_texels': 11586, 'lens_texels': 11586}
```

Re-export the bundle only when Valve adds new War Paints.

## CLI Reference

```bash
python -m blood_scope_detector SEED --paint PAINT_ID --wear GRADE [--team red|blu] [--almost-full PERCENT] [--full PERCENT] [--bundle PATH | --tf-dir PATH]
```

| Argument | Required | Description |
| --- | --- | --- |
| `SEED` | Yes | Unsigned 64-bit decimal seed (`0`–`18446744073709551615`) from TF2's inspect panel |
| `--paint PAINT_ID` | Yes | Numeric paint-kit ID (not the inventory asset ID) |
| `--wear GRADE` | Yes | One of `factory-new`, `minimal-wear`, `field-tested`, `well-worn`, `battle-scarred` |
| `--team red\|blu` | No | Team variant (`red` by default) |
| `--almost-full PERCENT` | No | Minimum coverage percentage for `almost-full` (default: `90`) |
| `--full PERCENT` | No | Minimum coverage percentage for `full` (default: `99`) |
| `--bundle PATH` | No | Standalone `.npz` bundle (overrides auto-detection; or set `BLOOD_SCOPE_BUNDLE`) |
| `--tf-dir PATH` | No | Path to `Team Fortress 2/tf` (auto-detected from Steam App 440 if omitted) |

### Output

Valid runs exit `0` and print a single JSON object to stdout:

```json
{"category": "full", "coverage_percent": 100.0, "covered_texels": 11586, "lens_texels": 11586}
```

Categories:

- **`full`**: At least `--full`% (default `99%`) of tested lens texels have ≥ 50% effective wear-blood opacity.
- **`almost-full`**: Coverage is at least `--almost-full`% (default `90%`) and below `--full`% (`99%`), ideal for manual review.
- **`partial`**: Some lens texels are covered, below `--almost-full`%.
- **`clean`**: 0% wear-blood coverage on the lens (even if the rifle's base paint is red).

Invalid inputs, unknown or inapplicable paint kits, or missing/unrecognized data write a diagnostic to stderr with empty stdout and exit nonzero.

### Verified Examples

Verified against retail TF2 build `26937511`:

```bash
# Full blood scope (Anodized Aloha, Battle-Scarred) -> full (100.0%)
python -m blood_scope_detector 32896 --paint 305 --wear battle-scarred

# Full blood scope (Ocean Mapped, Battle-Scarred) -> full (99.52%)
python -m blood_scope_detector 15900429504075716002 --paint 437 --wear battle-scarred

# Full blood scope on legacy Tough Break skin (Dressed to Kill, Field-Tested) -> full (99.65%)
python -m blood_scope_detector 4425823016 --paint 78 --wear field-tested

# Partial blood scope (Anodized Aloha, Battle-Scarred) -> partial (45.33%)
python -m blood_scope_detector 535048 --paint 305 --wear battle-scarred

# Same seed on a different kit with red base paint (Piranha Mania) -> clean (0.0%)
python -m blood_scope_detector 32896 --paint 427 --wear battle-scarred
```

## How It Works

1. **Recipe resolution (`recipes.py`)**: Parses `proto_defs.vpd` and `items_game.txt` to resolve Sniper Rifle paintkit operation trees and variable overrides in SDK order across all five wear slots (both item def `201` War Paints and the 14 legacy Gun Mettle / Tough Break decorated Sniper Rifle skins), preserving wear-blood provenance while excluding cosmetic base patterns like `bone_blood`.
2. **Deterministic composition (`compositor.py`)**: Splits the 64-bit seed into interleaved even/odd 32-bit streams for Valve's `CUniformRandomStream`, traverses the full graph pre-order to assign stage transforms and levels, and evaluates effective wear-blood opacity at atlas coordinates.
3. **Lens geometry (`geometry.py`)**: Verifies SHA-256 hashes of the stock `c_sniperrifle` MDL/VVD/DX90.VTX companions and rasterizes the front and rear glass lens triangles at native atlas resolution (`2048×2048`), excluding the rim, tube, and cap.
4. **Standalone bundle (`bundle.py`)**: Packs all resolved Sniper Rifle trees, lens UVs, and RGB blood textures into one ~1.1 MB `.npz` file with exact texel-for-texel parity and zero retail dependencies at runtime.
5. **Classification (`detector.py`)**: Computes the fraction of lens texels with ≥ 0.5 wear-blood opacity and assigns `clean`, `partial`, `almost-full`, or `full`.

## Testing

Unit tests run without TF2; set `TF2_DIR` to include all retail recipe, compositor, projection, standalone bundle parity, CLI, and preview-verified integration tests:

```bash
TF2_DIR="/path/to/Team Fortress 2/tf" .venv/bin/python -m unittest discover -s tests -t . -v
```
