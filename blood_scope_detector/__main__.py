import argparse
from decimal import Decimal, InvalidOperation
import json
import os
from pathlib import Path
import sys

from .detector import detect
from .inputs import TEAMS, WEARS, decimal, seed_value, tf_directory


def cutoff(text: str) -> Decimal:
    try:
        value = Decimal(text)
    except InvalidOperation:
        value = Decimal('NaN')
    if not value.is_finite() or not 0 < value < 100:
        raise argparse.ArgumentTypeError('expected a percentage strictly between 0 and 100')
    return value


def full_cutoff(text: str) -> Decimal:
    try:
        value = Decimal(text)
    except InvalidOperation:
        value = Decimal('NaN')
    if not value.is_finite() or not 0 < value <= 100:
        raise argparse.ArgumentTypeError('expected a percentage in (0, 100]')
    return value


def _run_export(argv: list[str]) -> int:
    from .bundle import export_bundle

    parser = argparse.ArgumentParser(
        prog='blood-scope-detector export-bundle',
        description='Export a standalone ~700 KB .npz bundle from a local TF2 installation for headless server use.',
    )
    parser.add_argument('output', type=Path, help='destination .npz bundle path')
    parser.add_argument('--tf-dir', type=Path, help='stock Team Fortress 2/tf directory (default: registered Steam library)')
    args = parser.parse_args(argv)
    try:
        summary = export_bundle(tf_directory(args.tf_dir), args.output)
    except (ValueError, OSError, KeyError, RuntimeError, ImportError) as exc:
        print(f'blood-scope-detector: {exc}', file=sys.stderr)
        return 1
    print(json.dumps(summary, allow_nan=False))
    return 0


def main(argv: list[str] | None = None) -> int:
    args_in = sys.argv[1:] if argv is None else argv
    if args_in and args_in[0] == 'export-bundle':
        return _run_export(args_in[1:])

    parser = argparse.ArgumentParser(description='Estimate wear-blood coverage on a TF2 Sniper Rifle lens.')
    parser.add_argument('seed', type=seed_value, help='unsigned 64-bit decimal seed from the inspect panel')
    parser.add_argument('--paint', type=decimal, required=True, help='numeric paint-kit ID (not the inventory asset ID)')
    parser.add_argument('--wear', choices=WEARS, required=True)
    parser.add_argument('--team', choices=TEAMS, default='red')
    parser.add_argument('--tf-dir', type=Path, help='stock Team Fortress 2/tf directory (default: registered Steam library)')
    parser.add_argument('--bundle', type=Path, help='standalone .npz bundle exported via export-bundle (or set BLOOD_SCOPE_BUNDLE)')
    parser.add_argument('--almost-full', type=cutoff, default=Decimal(90), metavar='PERCENT', help='minimum coverage for almost-full (default: 90)')
    parser.add_argument('--full', type=full_cutoff, default=Decimal(99), metavar='PERCENT', help='minimum coverage for full (default: 99)')
    args = parser.parse_args(args_in)

    if args.bundle is not None and args.tf_dir is not None:
        parser.error('specify either --bundle or --tf-dir, not both')
    if not args.almost_full < args.full:
        parser.error('--almost-full must be strictly less than --full')

    bundle_path = args.bundle
    if bundle_path is None and args.tf_dir is None:
        env_bundle = os.environ.get('BLOOD_SCOPE_BUNDLE', '').strip()
        if env_bundle:
            bundle_path = Path(env_bundle)

    try:
        if bundle_path is not None:
            from .bundle import StandaloneBundle

            coverage = StandaloneBundle(bundle_path).detect(args.paint, args.wear, args.team, args.seed, args.almost_full, args.full)
        else:
            coverage = detect(tf_directory(args.tf_dir), args.paint, args.wear, args.team, args.seed, args.almost_full, args.full)
    except (ValueError, OSError, KeyError, RuntimeError, ImportError) as exc:
        print(f'blood-scope-detector: {exc}', file=sys.stderr)
        return 1
    print(json.dumps(coverage.record(), allow_nan=False))
    return 0


if __name__ == '__main__':
    sys.exit(main())
