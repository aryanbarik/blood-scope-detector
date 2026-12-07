import argparse
from decimal import Decimal, InvalidOperation
import json
from pathlib import Path
import sys

from .detector import detect
from .inputs import decimal, seed_value, tf_directory


def cutoff(text: str) -> Decimal:
    try:
        value = Decimal(text)
    except InvalidOperation:
        value = Decimal('NaN')
    if not value.is_finite() or not 0 < value < 100:
        raise argparse.ArgumentTypeError('expected a percentage strictly between 0 and 100')
    return value


def main() -> int:
    from .recipes import WEARS

    parser = argparse.ArgumentParser(description='Estimate wear-blood coverage on a TF2 Sniper Rifle lens.')
    parser.add_argument('seed', type=seed_value, help='unsigned 64-bit decimal seed from the inspect panel')
    parser.add_argument('--paint', type=decimal, required=True, help='numeric paint-kit ID (not the inventory asset ID)')
    parser.add_argument('--wear', choices=WEARS, required=True)
    parser.add_argument('--team', choices=('red', 'blu'), default='red')
    parser.add_argument('--tf-dir', type=Path, help='stock Team Fortress 2/tf directory (default: registered Steam library)')
    parser.add_argument('--almost-full', type=cutoff, default=Decimal(95), metavar='PERCENT', help='minimum coverage for almost-full (default: 95)')
    args = parser.parse_args()
    try:
        coverage = detect(tf_directory(args.tf_dir), args.paint, args.wear, args.team, args.seed, args.almost_full)
    except (ValueError, OSError, KeyError, RuntimeError, ImportError) as exc:
        print(f'blood-scope-detector: {exc}', file=sys.stderr)
        return 1
    print(json.dumps(coverage.record(), allow_nan=False))
    return 0


if __name__ == '__main__':
    sys.exit(main())
