"""Exposed LOD0 glass on TF2's stock Sniper Rifle, in paint-atlas coordinates."""
from hashlib import sha256
from pathlib import Path
from struct import unpack_from

import numpy as np
from srctools.vpk import VPK

_MODEL = 'models/weapons/c_models/c_sniperrifle/c_sniperrifle'
# Hash the complete companions, not just the shared MDL checksum: a changed UV,
# vertex reorder or strip layout invalidates the hand-reviewed face selection.
_HASHES = {
    'mdl': 'ea15a0a0850262297b50d8e6dc312f39b4ffeb82ae4598d283d8457caf193200',
    'vvd': '8219907d0bb8cdc8fb522459f5a11dda2dd9d0dcc0866fbbff741f52cf1905b0',
    'dx90.vtx': 'b1120b61d1ac8af36e516d103503a337313827e05dbed827636fab3c84d164b3',
}
# LOD0 triangle-list order, zero-based. The front disk is recessed and flat;
# the smaller rear glass bulges out. Neither annular lip is part of the glass.
_GLASS = {'front': slice(881, 911), 'rear': slice(1881, 2105)}


def _checked(ext, data):
    if sha256(data).hexdigest() != _HASHES[ext]:
        raise ValueError(f'Unrecognized Sniper Rifle {ext} topology; revalidate lens faces')
    return data


def _mesh(tf_dir):
    """Read the verified model's sole mesh and LOD0 triangle-list strip."""
    with VPK(Path(tf_dir) / 'tf2_misc_dir.vpk') as archive:
        mdl, vvd, vtx = (_checked(ext, archive[f'{_MODEL}.{ext}'].read()) for ext in _HASHES)

    def offset(buf, base, field):
        return base + unpack_from('<i', buf, base + field)[0]

    body = offset(mdl, 0, 236)
    model = offset(mdl, body, 12)
    mesh = offset(mdl, model, 76)
    vertex_count, vertex_base = unpack_from('<ii', mdl, mesh + 8)
    # No fixup table on this model. The 48-byte VVD vertex has 16 bytes of
    # bone data followed by XYZ, normal and UV. t=0 is the atlas's top row.
    vertices = np.ndarray((vertex_count, 8), '<f4', buffer=vvd,
                          offset=offset(vvd, 0, 56) + vertex_base * 48 + 16,
                          strides=(48, 4))
    body = offset(vtx, 0, 32)
    model = offset(vtx, body, 4)
    lod = offset(vtx, model, 4)
    mesh = offset(vtx, lod, 4)
    group = offset(vtx, mesh, 4)
    count, verts, index_count, indices = unpack_from('<4i', vtx, group)
    # Packed VTX vertices name mesh-relative VVD vertex IDs; strip indices
    # address these records, *not* vertices directly.
    remap = np.ndarray((count,), '<u2', buffer=vtx, offset=group + verts + 4, strides=(9,))
    strip_indices = np.frombuffer(vtx, '<u2', index_count, group + indices).reshape(-1, 3)
    return vertices, remap[strip_indices]


def _rasterize(uv, width, height):
    """Sparse row-major texel IDs. Include a pixel even on exact edge contact."""
    if width <= 0 or height <= 0 or not len(uv):
        raise ValueError('Empty atlas or lens triangle selection')
    triangles = uv * np.array([width, height], dtype=np.float64)
    lo = np.maximum(0, np.ceil(triangles.min(axis=1)).astype(np.intp) - 1)
    hi = np.minimum([width - 1, height - 1], np.floor(triangles.max(axis=1)).astype(np.intp))
    x0, y0 = lo.min(axis=0)
    x1, y1 = hi.max(axis=0)
    if x1 < x0 or y1 < y0:
        raise ValueError('Lens UVs do not intersect the atlas')
    mask = np.zeros((y1 - y0 + 1, x1 - x0 + 1), dtype=bool)
    for tri, (left, top), (right, bottom) in zip(triangles, lo, hi):
        if right < left or bottom < top:
            continue
        x = np.arange(left, right + 1)
        y = np.arange(top, bottom + 1)[:, None]
        hit = np.ones((len(y), len(x)), dtype=bool)
        # Separating axis test: AABB bounds handled above; the three other
        # possible separating axes are the triangle's outward edge normals.
        for i, a in enumerate(tri):
            dx, dy = tri[(i + 1) % 3] - a
            ox, oy = tri[(i + 2) % 3] - a
            winding = dx * oy - dy * ox
            if winding == 0:
                raise ValueError('Degenerate glass UV triangle')
            nx, ny = (-dy, dx) if winding > 0 else (dy, -dx)
            hit &= nx * (x - a[0] + (nx > 0)) + ny * (y - a[1] + (ny > 0)) >= 0
        mask[top-y0:bottom-y0+1, left-x0:right-x0+1] |= hit
    yy, xx = mask.nonzero()
    if not len(xx):
        raise ValueError('Empty rasterized lens')
    return (yy + y0) * width + xx + x0


def _end_ids(tf_dir, width, height):
    vertices, faces = _mesh(tf_dir)
    return {end: _rasterize(vertices[faces[selection], 6:8], width, height)
            for end, selection in _GLASS.items()}


def lens_texels_by_end(tf_dir, width, height):
    """Return {'front': (x, y), 'rear': (x, y)} at the supplied native atlas size."""
    return {end: (ids % width, ids // width) for end, ids in _end_ids(tf_dir, width, height).items()}


def lens_texels(tf_dir, width, height):
    """Union of both ends as unique integer (x, y) arrays, origin top left."""
    ids = np.union1d(*_end_ids(tf_dir, width, height).values())
    return ids % width, ids // width
