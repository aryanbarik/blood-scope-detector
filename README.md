# Blood Scope Detector

Deterministically measure wear-blood coverage on the exposed glass lenses of a War Painted Team Fortress 2 Sniper Rifle.

Instead of classifying screenshots or looking for red pixels, Blood Scope Detector resolves the retail paintkit graph from your local TF2 installation, reproduces Source's seeded 2D texture composition on CPU, and measures effective wear-blood opacity across the verified LOD0 scope-lens UVs.

## Requirements

- Python 3.12+
- A local retail Team Fortress 2 installation (`scripts/protodefs/proto_defs.vpd`, `tf2_misc_dir.vpk`, `tf2_textures_dir.vpk`). Stock archives are read directly; `tf/custom` mods are ignored and no game assets are bundled in this repository.

## Installation

```bash
python3 -m venv .venv
.venv/bin/pip install -e .
```

To regenerate the local protobuf bindings from Valve's pinned public Source SDK schema:

```bash
.venv/bin/pip install -e '.[schema]'
.venv/bin/python tools/generate_schema.py
```

## Usage

```bash
python -m blood_scope_detector SEED --paint PAINT_ID --wear GRADE [--team red|blu] [--almost-full PERCENT] [--tf-dir PATH]
```

### Arguments

| Argument | Required | Description |
| --- | --- | --- |
| `SEED` | Yes | Unsigned 64-bit decimal seed (`0`–`18446744073709551615`) from TF2's inspect panel |
| `--paint PAINT_ID` | Yes | Numeric paint-kit ID (not the inventory asset ID) |
| `--wear GRADE` | Yes | One of `factory-new`, `minimal-wear`, `field-tested`, `well-worn`, `battle-scarred` |
| `--team red\|blu` | No | Team variant (`red` by default) |
| `--almost-full PERCENT` | No | Minimum coverage percentage for `almost-full` (default: `95`) |
| `--tf-dir PATH` | No | Path to `Team Fortress 2/tf` (auto-detected from Steam's App 440 library if omitted) |

### Output

Valid runs exit `0` and print a single JSON object to stdout:

```json
{"category": "full", "coverage_percent": 100.0, "covered_texels": 11586, "lens_texels": 11586}
```

Categories:

- **`full`**: 100% of tested lens texels have ≥ 50% effective wear-blood opacity.
- **`almost-full`**: Coverage is at least `--almost-full`% (default 95%) but under 100%, ideal for manual review.
- **`partial`**: Some lens texels are covered, below `--almost-full`%.
- **`clean`**: 0% wear-blood coverage on the lens (even if the rifle's base paint is red).

Invalid inputs, unknown or inapplicable paint kits, or missing/unrecognized retail data write a diagnostic to stderr with empty stdout and exit nonzero.

### Examples

Verified against retail TF2 build `26937511`:

```bash
# Full blood scope (Anodized Aloha, Battle-Scarred) -> full (100.0%)
python -m blood_scope_detector 32896 --paint 305 --wear battle-scarred

# Almost-full blood scope -> almost-full (99.27%)
python -m blood_scope_detector 532608 --paint 305 --wear battle-scarred

# Partial blood scope -> partial (45.33%)
python -m blood_scope_detector 535048 --paint 305 --wear battle-scarred

# Same seed on a different kit with red base paint (Piranha Mania) -> clean (0.0%)
python -m blood_scope_detector 32896 --paint 427 --wear battle-scarred
```

## How It Works

1. **Recipe resolution (`recipes.py`)**: Parses `proto_defs.vpd` and resolves Sniper Rifle (item def `201`) paintkit operation trees and variable overrides in SDK order across all five wear slots, preserving wear-blood variable provenance.
2. **Deterministic composition (`compositor.py`)**: Splits the 64-bit seed into interleaved even/odd 32-bit streams for Valve's `CUniformRandomStream`, traverses the full graph pre-order to assign stage transforms and levels, and evaluates effective wear-blood opacity at atlas coordinates.
3. **Lens geometry (`geometry.py`)**: Verifies SHA-256 hashes of the stock `c_sniperrifle` MDL/VVD/DX90.VTX companions and rasterizes the front and rear glass lens triangles at native atlas resolution (`2048×2048`), excluding the rim, tube, and cap.
4. **Classification (`detector.py`)**: Computes the fraction of lens texels with ≥ 0.5 wear-blood opacity and assigns `clean`, `partial`, `almost-full`, or `full`.

## Testing

Unit tests run without TF2; set `TF2_DIR` to include all retail recipe, compositor, projection, CLI, and preview-verified integration tests:

```bash
TF2_DIR="/path/to/Team Fortress 2/tf" .venv/bin/python -m unittest discover -s tests -t . -v
```
