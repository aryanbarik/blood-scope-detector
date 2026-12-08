"""Standalone portable bundle export and headless NumPy-only evaluator.

Allows running blood-scope detection on a server without a TF2 installation,
Steam, srctools, protobuf, or Pillow (only NumPy and the Python stdlib).
"""
from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
import json
from pathlib import Path
from typing import Mapping

import numpy as np

from .compositor import (
    _linear_to_srgb,
    _srgb_to_linear,
    assign_random_params,
)
from .detector import Coverage, classify
from .inputs import TEAMS, WEARS

BUNDLE_VERSION = 1
_BLANK_WHITE = 'patterns/blank_white'

_RNG_PARAM_KEYS = (
    'flip_u',
    'flip_v',
    'translate_u',
    'translate_v',
    'rotation',
    'scale_uv',
    'adjust_black',
    'adjust_offset',
    'adjust_gamma',
    'dest_bl',
    'dest_tl',
    'dest_tr',
)


@dataclass(frozen=True, slots=True)
class _BundleSticker:
    weight: float


@dataclass(frozen=True, slots=True)
class _BundleNode:
    op: str
    params: Mapping[str, str]
    children: tuple[_BundleNode, ...] = ()
    stickers: tuple[_BundleSticker, ...] = ()
    is_blood: bool = False


def _is_active_blood_node(node) -> bool:
    if not node.is_blood:
        return False
    tex = node.params.get('texture', '').strip().replace('\\', '/').lower()
    if not tex or tex == _BLANK_WHITE:
        return False
    if node.params.get('adjust_offset', '').strip() == '0':
        return False
    return True


def _has_active_blood(node) -> bool:
    return _is_active_blood_node(node) or any(_has_active_blood(c) for c in node.children)


def _serialize_node(node, prune_after_blood: bool = True) -> dict:
    params = {k: node.params[k] for k in _RNG_PARAM_KEYS if k in node.params}
    if node.is_blood and 'texture' in node.params:
        params['texture'] = node.params['texture'].strip().replace('\\', '/').lower()
    data: dict = {'op': node.op}
    if params:
        data['p'] = params
    if node.is_blood:
        data['b'] = True
    if node.stickers:
        data['s'] = [float(st.weight) for st in node.stickers]
    if node.children:
        children = node.children
        if prune_after_blood:
            # Drop trailing non-blood sibling subtrees: in pre-order DFS they
            # are visited strictly after all blood stages and cannot affect
            # blood RNG state or pixels.
            last_blood = -1
            for idx, child in enumerate(children):
                if _has_active_blood(child):
                    last_blood = idx
            if last_blood >= 0:
                children = children[:last_blood + 1]
        data['c'] = [_serialize_node(c, prune_after_blood) for c in children]
    return data


def _deserialize_node(data: dict) -> _BundleNode:
    return _BundleNode(
        op=data['op'],
        params=data.get('p', {}),
        children=tuple(_deserialize_node(c) for c in data.get('c', ())),
        stickers=tuple(_BundleSticker(w) for w in data.get('s', ())),
        is_blood=bool(data.get('b', False)),
    )


def _has_blood(node: _BundleNode) -> bool:
    return node.is_blood or any(_has_blood(c) for c in node.children)


def _adjust_levels_scalar(val: np.ndarray, black: float, white: float, gamma: float) -> np.ndarray:
    if black == 0.0 and white == 1.0 and gamma == 1.0:
        return val
    srgb = _linear_to_srgb(val)
    denom = float(white - black)
    if denom == 0.0:
        denom = 1e-6
    pcg = np.clip((srgb - black) / denom, 0.0, 1.0)
    return np.clip(_srgb_to_linear(np.power(pcg, gamma)), 0.0, 1.0).astype(np.float32)


def _sample_rgb_bilinear(
    arr: np.ndarray,
    clamp_s: bool,
    clamp_t: bool,
    srgb: bool,
    u: np.ndarray,
    v: np.ndarray,
) -> np.ndarray:
    h, w, _ = arr.shape
    fx = u * np.float32(w) - np.float32(0.5)
    fy = v * np.float32(h) - np.float32(0.5)
    x0 = np.floor(fx).astype(np.int64)
    y0 = np.floor(fy).astype(np.int64)
    tx = (fx - x0).astype(np.float32)[:, None]
    ty = (fy - y0).astype(np.float32)[:, None]

    if clamp_s:
        x0c = np.clip(x0, 0, w - 1)
        x1c = np.clip(x0 + 1, 0, w - 1)
    else:
        x0c = np.mod(x0, w)
        x1c = np.mod(x0 + 1, w)

    if clamp_t:
        y0c = np.clip(y0, 0, h - 1)
        y1c = np.clip(y0 + 1, 0, h - 1)
    else:
        y0c = np.mod(y0, h)
        y1c = np.mod(y0 + 1, h)

    inv255 = np.float32(1.0 / 255.0)
    c00 = arr[y0c, x0c].astype(np.float32) * inv255
    c10 = arr[y0c, x1c].astype(np.float32) * inv255
    c01 = arr[y1c, x0c].astype(np.float32) * inv255
    c11 = arr[y1c, x1c].astype(np.float32) * inv255
    top = c00 * (np.float32(1.0) - tx) + c10 * tx
    bot = c01 * (np.float32(1.0) - tx) + c11 * tx
    out = (top * (np.float32(1.0) - ty) + bot * ty).astype(np.float32)
    if srgb:
        out = _srgb_to_linear(out)
    return out


def export_bundle(tf_dir: Path | str, out_path: Path | str) -> dict:
    """Extract all Sniper Rifle recipes, lens UVs, and blood opacity maps into one .npz file."""
    from .compositor import Textures
    from .geometry import lens_texels
    from .recipes import Recipes

    tf_path = Path(tf_dir)
    out = Path(out_path)
    recipes = Recipes(tf_path)
    textures = Textures(recipes)

    paints = recipes.supported_paints()
    if not paints:
        raise ValueError('no applicable Sniper Rifle War Paints found')

    atlas_size: tuple[int, int] | None = None
    # Profile 0 is always None (no active wear-blood stage, e.g. FN / MW).
    tree_index: dict[str, int] = {}
    trees: list[dict | None] = [None]
    paint_map: dict[str, dict[str, int]] = {}
    blood_tex_names: set[str] = set()

    def collect_blood_textures(node) -> None:
        if _is_active_blood_node(node):
            tname = node.params['texture'].strip().replace('\\', '/').lower()
            blood_tex_names.add(tname)
        for child in node.children:
            collect_blood_textures(child)

    for paint in paints:
        wear_entries: dict[str, int] = {}
        for wear in WEARS:
            graph = recipes.resolve(paint, wear, 'red')
            if atlas_size is None:
                atlas_size = (graph.width, graph.height)
            elif atlas_size != (graph.width, graph.height):
                raise ValueError(f'inconsistent atlas size for paint {paint}: {(graph.width, graph.height)} != {atlas_size}')
            if not _has_active_blood(graph.root):
                wear_entries[wear] = 0
                continue
            collect_blood_textures(graph.root)
            serialized = _serialize_node(graph.root, prune_after_blood=True)
            key = json.dumps(serialized, separators=(',', ':'), sort_keys=True)
            idx = tree_index.get(key)
            if idx is None:
                idx = len(trees)
                tree_index[key] = idx
                trees.append(serialized)
            wear_entries[wear] = idx
        paint_map[str(paint)] = wear_entries

    assert atlas_size is not None
    width, height = atlas_size
    lens_x, lens_y = lens_texels(tf_path, width, height)

    arrays: dict[str, np.ndarray] = {
        'lens_x': lens_x.astype(np.uint16),
        'lens_y': lens_y.astype(np.uint16),
    }
    tex_meta: dict[str, dict] = {}
    for idx, tname in enumerate(sorted(blood_tex_names)):
        loaded = textures.get(tname)
        rgb = np.round(np.clip(loaded.rgba[..., :3], 0.0, 1.0) * 255.0).astype(np.uint8)
        arr_key = f'tex_{idx}'
        arrays[arr_key] = rgb
        tex_meta[tname] = {
            'key': arr_key,
            'clamp_s': loaded.clamp_s,
            'clamp_t': loaded.clamp_t,
            'srgb': loaded.srgb,
        }

    meta = {
        'version': BUNDLE_VERSION,
        'width': width,
        'height': height,
        'trees': trees,
        'paints': paint_map,
        'textures': tex_meta,
    }
    arrays['meta'] = np.frombuffer(json.dumps(meta, separators=(',', ':')).encode('utf-8'), dtype=np.uint8)

    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open('wb') as stream:
        np.savez_compressed(stream, **arrays)

    return {
        'path': str(out),
        'bytes': out.stat().st_size,
        'paints': len(paints),
        'unique_trees': len(trees),
        'blood_textures': len(tex_meta),
        'lens_texels': int(lens_x.size),
    }


class StandaloneBundle:
    """Pure-NumPy blood scope evaluator backed by an exported .npz bundle."""

    def __init__(self, bundle_path: Path | str) -> None:
        path = Path(bundle_path).expanduser().resolve()
        if not path.is_file():
            raise FileNotFoundError(f'bundle file does not exist: {path}')
        with np.load(path, allow_pickle=False) as data:
            meta = json.loads(data['meta'].tobytes().decode('utf-8'))
            if meta.get('version') != BUNDLE_VERSION:
                raise ValueError(f'unsupported bundle version: {meta.get("version")!r}')
            self.width: int = int(meta['width'])
            self.height: int = int(meta['height'])
            self._lens_x = data['lens_x'].astype(np.float32)
            self._lens_y = data['lens_y'].astype(np.float32)
            self._u0 = (self._lens_x + np.float32(0.5)) / np.float32(self.width)
            self._v0 = (self._lens_y + np.float32(0.5)) / np.float32(self.height)
            self._trees = tuple(_deserialize_node(t) if t is not None else None for t in meta['trees'])
            self._paints: dict[int, dict[str, int]] = {
                int(pid): wears for pid, wears in meta['paints'].items()
            }
            self._textures: dict[str, tuple[np.ndarray, bool, bool, bool]] = {}
            for tname, info in meta['textures'].items():
                self._textures[tname] = (
                    data[info['key']].copy(),
                    bool(info['clamp_s']),
                    bool(info['clamp_t']),
                    bool(info['srgb']),
                )

    def supported_paints(self) -> list[int]:
        return sorted(self._paints)

    def profile_id(self, paint: int, wear: str) -> int:
        """Return the deduplicated blood-behavior profile ID for (paint, wear).

        Two (paint, wear) pairs with the same profile_id produce identical blood
        coverage for any seed (0 means always clean, e.g. FN / MW).
        """
        if wear not in WEARS:
            raise ValueError(f'unsupported wear grade {wear!r}; expected one of {WEARS}')
        wear_map = self._paints.get(int(paint))
        if wear_map is None:
            raise KeyError(f'paint-kit {paint} is not in bundle or not applicable to Sniper Rifle')
        return wear_map[wear]

    def render_blood(self, paint: int, wear: str, team: str, seed: int) -> np.ndarray:
        if team not in TEAMS:
            raise ValueError(f'unsupported team {team!r}; expected one of {TEAMS}')
        pid = self.profile_id(paint, wear)
        n_pts = self._u0.size
        root = self._trees[pid]
        if root is None:
            return np.zeros(n_pts, dtype=np.float32)
        randoms = assign_random_params(root, seed)

        def eval_blood(node: _BundleNode) -> np.ndarray:
            if not _has_blood(node):
                return np.zeros(n_pts, dtype=np.float32)
            st = randoms[id(node)]
            if node.op == 'texture_lookup':
                tname = node.params.get('texture', '')
                if not tname or tname == _BLANK_WHITE:
                    return np.zeros(n_pts, dtype=np.float32)
                if st.adjust_black == 0.0 and st.adjust_white == 0.0:
                    # adjust_offset == 0 disables the blood layer (maps everything to 1.0 -> 0 opacity).
                    return np.zeros(n_pts, dtype=np.float32)
                arr, clamp_s, clamp_t, srgb = self._textures[tname]
                mat = st.uv_matrix
                u = mat[0, 0] * self._u0 + mat[0, 1] * self._v0 + mat[0, 2]
                v = mat[1, 0] * self._u0 + mat[1, 1] * self._v0 + mat[1, 2]
                val = _sample_rgb_bilinear(arr, clamp_s, clamp_t, srgb, u, v)
                val = _adjust_levels_scalar(val, st.adjust_black, st.adjust_white, st.adjust_gamma)
                return np.clip(np.float32(1.0) - val.min(axis=-1), 0.0, 1.0).astype(np.float32)

            if node.op == 'combine_multiply':
                acc_clear = np.ones(n_pts, dtype=np.float32)
                for child in node.children:
                    acc_clear *= (np.float32(1.0) - eval_blood(child))
                return np.clip(np.float32(1.0) - acc_clear, 0.0, 1.0).astype(np.float32)

            if node.op == 'combine_add':
                acc = np.zeros(n_pts, dtype=np.float32)
                for child in node.children:
                    acc += eval_blood(child)
                return np.clip(acc, 0.0, 1.0).astype(np.float32)

            if node.op == 'apply_sticker':
                base_blood = eval_blood(node.children[0]) if node.children else np.zeros(n_pts, dtype=np.float32)
                mat = st.uv_matrix
                u = mat[0, 0] * self._u0 + mat[0, 1] * self._v0 + mat[0, 2]
                v = mat[1, 0] * self._u0 + mat[1, 1] * self._v0 + mat[1, 2]
                if np.any((u >= 0.0) & (u <= 1.0) & (v >= 0.0) & (v <= 1.0)):
                    raise ValueError('sticker intersects scope lens; re-export bundle with sticker alpha support')
                return base_blood

            raise ValueError(f'standalone bundle cannot evaluate blood under stage {node.op!r}')

        return eval_blood(root)

    def detect(
        self,
        paint: int,
        wear: str,
        team: str,
        seed: int,
        almost_full: Decimal = Decimal(90),
        full: Decimal = Decimal(99),
    ) -> Coverage:
        return classify(self.render_blood(paint, wear, team, seed), almost_full, full)
