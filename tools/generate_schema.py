"""Generate local protobuf bindings. No game data or SDK sources are distributed."""

import argparse
import hashlib
from importlib.resources import files
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.request import urlopen

from grpc_tools import protoc

REVISION = '8838b7c8daa35c5a0f48cc4867c1da6ba54660b7'
FILENAME = 'tf_proto_def_messages.proto'
URL = f'https://raw.githubusercontent.com/ValveSoftware/source-sdk-2013/{REVISION}/src/game/shared/tf/{FILENAME}'
SHA256 = 'bd7f15ef8d69e3418b829fcf5b5c064e1f033377c5170917c9b9da178e057b31'


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source', type=Path, help='use a local copy of the pinned public schema')
    source = parser.parse_args().source
    if source is None:
        with urlopen(URL, timeout=30) as response:
            data = response.read()
    else:
        data = source.read_bytes()
    if hashlib.sha256(data).hexdigest() != SHA256:
        parser.exit(1, 'schema does not match the pinned Source SDK revision\n')
    output = Path(__file__).resolve().parents[1] / 'blood_scope_detector'
    with TemporaryDirectory() as temp:
        schema = Path(temp, FILENAME)
        schema.write_bytes(data)
        result = protoc.main(['protoc', f'-I{temp}', f'-I{files("grpc_tools") / "_proto"}',
                              f'--python_out={output}', str(schema)])
    if result:
        raise SystemExit(result)


if __name__ == '__main__':
    main()
