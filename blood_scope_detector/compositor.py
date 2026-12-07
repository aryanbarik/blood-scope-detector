"""Deterministic CPU paintkit texture compositor and wear-blood mask evaluator."""
from __future__ import annotations

from dataclasses import dataclass
from io import BytesIO
import math
from typing import TYPE_CHECKING, Mapping

import numpy as np

if TYPE_CHECKING:
    from .recipes import Graph, Node, Recipes

_IA = 16807
_IM = 2147483647
_IQ = 127773
_IR = 2836
_NTAB = 32
_NDIV = 1 + (_IM - 1) // _NTAB
_MAX_RANDOM_RANGE = 0x7FFFFFFF
_AM = 1.0 / _IM
_RNMX = np.float32(1.0 - 1.2e-7)


def _to_int32(value: int) -> int:
    value &= 0xFFFFFFFF
    return value - 0x100000000 if value >= 0x80000000 else value


def split_seed_bits(seed: int) -> tuple[int, int]:
    """Pack even bits into stream 0 seed and odd bits into stream 1 seed."""
    if not isinstance(seed, int) or seed < 0 or seed >= (1 << 64):
        raise ValueError(f'seed must be an unsigned 64-bit integer, got {seed!r}')
    even = 0
    odd = 0
    for i in range(32):
        even |= ((seed >> (2 * i)) & 1) << i
        odd |= ((seed >> (2 * i + 1)) & 1) << i
    return even, odd


class UniformRandomStream:
    """Valve CUniformRandomStream (Park-Miller LCG with 32-entry Bays-Durham shuffle)."""

    __slots__ = ('_idum', '_iy', '_iv')

    def __init__(self, seed: int = 0) -> None:
        self._idum = 0
        self._iy = 0
        self._iv = [0] * _NTAB
        self.set_seed(seed)

    def set_seed(self, seed: int) -> None:
        signed = _to_int32(seed)
        self._idum = signed if signed < 0 else -signed
        self._iy = 0

    def generate(self) -> int:
        if self._idum <= 0 or not self._iy:
            # Replicate 32-bit signed negation (including INT32_MIN overflow -> 1).
            neg = _to_int32(-self._idum)
            self._idum = 1 if neg < 1 else neg
            for j in range(_NTAB + 7, -1, -1):
                k = self._idum // _IQ
                self._idum = _IA * (self._idum - k * _IQ) - _IR * k
                if self._idum < 0:
                    self._idum += _IM
                if j < _NTAB:
                    self._iv[j] = self._idum
            self._iy = self._iv[0]

        k = self._idum // _IQ
        self._idum = _IA * (self._idum - k * _IQ) - _IR * k
        if self._idum < 0:
            self._idum += _IM
        j = self._iy // _NDIV
        if j >= _NTAB or j < 0:
            j &= _NTAB - 1
        self._iy = self._iv[j]
        self._iv[j] = self._idum
        return self._iy

    def random_float(self, low: float = 0.0, high: float = 1.0) -> float:
        fl = np.float32(_AM * self.generate())
        if fl > _RNMX:
            fl = _RNMX
        lo = np.float32(low)
        hi = np.float32(high)
        return float(np.float32(fl * np.float32(hi - lo) + lo))

    def random_int(self, low: int, high: int) -> int:
        x = high - low + 1
        if x <= 1 or _MAX_RANDOM_RANGE < x - 1:
            return low
        max_acceptable = _MAX_RANDOM_RANGE - ((_MAX_RANDOM_RANGE + 1) % x)
        while True:
            n = self.generate()
            if n <= max_acceptable:
                return low + (n % x)


def _parse_range(text: str | None, default: tuple[float, float]) -> tuple[float, float]:
    if not text or not text.strip():
        return default
    parts = text.strip().split()
    if len(parts) == 1:
        val = float(parts[0])
        return (val, val)
    if len(parts) >= 2:
        return (float(parts[0]), float(parts[1]))
    raise ValueError(f'invalid range parameter: {text!r}')


def _parse_range_div255(text: str | None, default: tuple[float, float]) -> tuple[float, float]:
    if not text or not text.strip():
        return default
    lo, hi = _parse_range(text, default)
    return (float(np.float32(lo) / np.float32(255.0)), float(np.float32(hi) / np.float32(255.0)))


def _parse_inverse_range(text: str | None, default: tuple[float, float]) -> tuple[float, float]:
    if not text or not text.strip():
        return default
    lo, hi = _parse_range(text, default)
    sub = 0.00001
    inv_lo = float(np.float32(1.0) / np.float32(lo)) if lo != 0.0 else sub
    inv_hi = float(np.float32(1.0) / np.float32(hi)) if hi != 0.0 else sub
    return (inv_lo, inv_hi)


def _parse_bool(text: str | None, default: bool = False) -> bool:
    if text is None or not text.strip():
        return default
    s = text.strip().lower()
    if s in ('1', 'true', 'yes'):
        return True
    if s in ('0', 'false', 'no'):
        return False
    try:
        return int(s) != 0
    except ValueError:
        return default


def _parse_vec2(text: str | None) -> tuple[float, float]:
    if not text or not text.strip():
        return (0.0, 0.0)
    parts = text.strip().split()
    if len(parts) < 2:
        raise ValueError(f'invalid Vector2D parameter: {text!r}')
    return (float(parts[0]), float(parts[1]))


def _build_texture_uv_matrix(
    rotation_deg: float,
    scale_u: float,
    scale_v: float,
    translate_u: float,
    translate_v: float,
) -> np.ndarray:
    """Build Source's 2x3 UV affine matrix: R(rot) @ S(su, sv) @ T(tu, tv)."""
    rad = math.radians(rotation_deg)
    c = float(np.float32(math.cos(rad)))
    s = float(np.float32(math.sin(rad)))
    su = float(np.float32(scale_u))
    sv = float(np.float32(scale_v))
    tu = float(np.float32(translate_u))
    tv = float(np.float32(translate_v))

    a00 = c * su
    a01 = -s * sv
    a10 = s * su
    a11 = c * sv
    tx = a00 * tu + a01 * tv
    ty = a10 * tu + a11 * tv
    return np.array([[a00, a01, tx], [a10, a11, ty]], dtype=np.float32)


def _build_sticker_uv_matrix(
    bl: tuple[float, float],
    tl: tuple[float, float],
    tr: tuple[float, float],
) -> np.ndarray:
    """Inverse of the sticker placement transform mapping atlas UVs into sticker [0,1]^2."""
    lx, ly = bl[0] - tl[0], bl[1] - tl[1]
    tx, ty = tr[0] - tl[0], tr[1] - tl[1]
    mag_left = math.hypot(lx, ly)
    mag_top = math.hypot(tx, ty)
    if mag_left == 0.0 or mag_top == 0.0:
        return np.array([[1.0, 0.0, 0.0], [0.0, 1.0, 0.0]], dtype=np.float32)
    perp_dot = (-ty) * lx + tx * ly
    x_scalar = 1.0 if perp_dot > 0.0 else -1.0
    cos_a = max(-1.0, min(1.0, ly / mag_left))
    rot_deg = math.degrees(math.acos(cos_a)) * (1.0 if lx < 0.0 else -1.0)
    rad = math.radians(rot_deg)
    c, s = math.cos(rad), math.sin(rad)
    sx = x_scalar * mag_top
    sy = mag_left
    # Forward matrix: T(tl) @ R(rot_deg) @ S(sx, sy)
    fwd = np.array([
        [c * sx, -s * sy, tl[0]],
        [s * sx,  c * sy, tl[1]],
        [0.0,     0.0,    1.0],
    ], dtype=np.float64)
    inv = np.linalg.inv(fwd)
    return inv[:2, :].astype(np.float32)


@dataclass(frozen=True, slots=True)
class StageRandom:
    adjust_black: float = 0.0
    adjust_white: float = 1.0
    adjust_gamma: float = 1.0
    uv_matrix: np.ndarray | None = None
    sticker_choice: int = 0


def assign_random_params(root: Node, seed: int) -> dict[int, StageRandom]:
    """Traverse the full graph pre-order, alternating streams per RNG-consuming node."""
    even, odd = split_seed_bits(seed)
    streams = (UniformRandomStream(even), UniformRandomStream(odd))
    stream_idx = 0
    assigned: dict[int, StageRandom] = {}

    def visit(node: Node) -> None:
        nonlocal stream_idx
        rng = streams[stream_idx]
        consumed = False
        p = node.params

        if node.op == 'texture_lookup':
            allow_fu = _parse_bool(p.get('flip_u'), False)
            allow_fv = _parse_bool(p.get('flip_v'), False)
            flip_u = (rng.random_int(0, 1) != 0) if allow_fu else False
            flip_v = (rng.random_int(0, 1) != 0) if allow_fv else False
            tu = rng.random_float(*_parse_range(p.get('translate_u'), (0.0, 0.0)))
            tv = rng.random_float(*_parse_range(p.get('translate_v'), (0.0, 0.0)))
            rot = rng.random_float(*_parse_range(p.get('rotation'), (0.0, 0.0)))
            scale = rng.random_float(*_parse_range(p.get('scale_uv'), (1.0, 1.0)))
            ab = rng.random_float(*_parse_range_div255(p.get('adjust_black'), (0.0, 0.0)))
            ao = rng.random_float(*_parse_range_div255(p.get('adjust_offset'), (1.0, 1.0)))
            ag = rng.random_float(*_parse_inverse_range(p.get('adjust_gamma'), (1.0, 1.0)))
            su = scale * (-1.0 if flip_u else 1.0)
            sv = scale * (-1.0 if flip_v else 1.0)
            mat = _build_texture_uv_matrix(rot, su, sv, tu, tv)
            assigned[id(node)] = StageRandom(ab, ab + ao, ag, mat)
            consumed = True

        elif node.op in ('combine_multiply', 'combine_add', 'combine_lerp'):
            ab = rng.random_float(*_parse_range_div255(p.get('adjust_black'), (0.0, 0.0)))
            ao = rng.random_float(*_parse_range_div255(p.get('adjust_offset'), (1.0, 1.0)))
            ag = rng.random_float(*_parse_inverse_range(p.get('adjust_gamma'), (1.0, 1.0)))
            assigned[id(node)] = StageRandom(ab, ab + ao, ag, None)
            consumed = True

        elif node.op == 'apply_sticker':
            total_w = float(sum(st.weight for st in node.stickers))
            pick = rng.random_float(0.0, total_w)
            choice = 0
            for idx, st in enumerate(node.stickers):
                if pick < st.weight:
                    choice = idx
                    break
                pick -= st.weight
            ab = rng.random_float(*_parse_range_div255(p.get('adjust_black'), (0.0, 0.0)))
            ao = rng.random_float(*_parse_range_div255(p.get('adjust_offset'), (1.0, 1.0)))
            ag = rng.random_float(*_parse_inverse_range(p.get('adjust_gamma'), (1.0, 1.0)))
            mat = _build_sticker_uv_matrix(
                _parse_vec2(p.get('dest_bl')),
                _parse_vec2(p.get('dest_tl')),
                _parse_vec2(p.get('dest_tr')),
            )
            assigned[id(node)] = StageRandom(ab, ab + ao, ag, mat, choice)
            consumed = True

        elif node.op == 'select':
            assigned[id(node)] = StageRandom()
            consumed = False

        else:
            raise ValueError(f'unsupported stage op: {node.op!r}')

        if consumed:
            stream_idx = (stream_idx + 1) % 2

        for child in node.children:
            visit(child)

    visit(root)
    return assigned


@dataclass(frozen=True, slots=True)
class LoadedTexture:
    rgba: np.ndarray  # float32 (H, W, 4) in [0, 1]
    clamp_s: bool
    clamp_t: bool
    srgb: bool


class Textures:
    """Lazy cache of decoded stock VTF textures."""

    def __init__(self, recipes: Recipes) -> None:
        self._recipes = recipes
        self._cache: dict[str, LoadedTexture] = {}

    def get(self, texture_name: str) -> LoadedTexture:
        from srctools.vtf import VTF, VTFFlags
        from .recipes import normalize_texture_path

        key = normalize_texture_path(texture_name)
        cached = self._cache.get(key)
        if cached is not None:
            return cached
        raw = self._recipes.read_asset(key)
        vtf = VTF.read(BytesIO(raw))
        arr = np.asarray(vtf.get().to_PIL().convert('RGBA'), dtype=np.float32) / np.float32(255.0)
        flags = vtf.flags
        loaded = LoadedTexture(
            rgba=arr,
            clamp_s=bool(flags & VTFFlags.CLAMP_S),
            clamp_t=bool(flags & VTFFlags.CLAMP_T),
            srgb=bool(flags & VTFFlags.PWL_CORRECTED),
        )
        self._cache[key] = loaded
        return loaded


def _linear_to_srgb(x: np.ndarray) -> np.ndarray:
    x = np.clip(x, 0.0, 1.0)
    return np.where(x <= 0.0031308, x * 12.92, 1.055 * np.power(np.maximum(x, 0.0031308), 1.0 / 2.4) - 0.055).astype(np.float32)


def _srgb_to_linear(x: np.ndarray) -> np.ndarray:
    x = np.clip(x, 0.0, 1.0)
    return np.where(x <= 0.04045, x / 12.92, np.power((x + 0.055) / 1.055, 2.4)).astype(np.float32)


def adjust_levels(rgba: np.ndarray, black: float, white: float, gamma: float) -> np.ndarray:
    """Match compositor_ps2x.fxc AdjustLevels (Photoshop sRGB levels on RGB, linear on A)."""
    if black == 0.0 and white == 1.0 and gamma == 1.0:
        return rgba
    out = rgba.copy()
    rgb = _linear_to_srgb(out[..., :3])
    denom = float(white - black)
    if denom == 0.0:
        denom = 1e-6
    pcg_rgb = np.clip((rgb - black) / denom, 0.0, 1.0)
    out[..., :3] = np.clip(_srgb_to_linear(np.power(pcg_rgb, gamma)), 0.0, 1.0)
    pcg_a = np.clip((out[..., 3] - black) / denom, 0.0, 1.0)
    out[..., 3] = np.clip(np.power(pcg_a, gamma), 0.0, 1.0)
    return out


def _sample_bilinear(tex: LoadedTexture, u: np.ndarray, v: np.ndarray) -> np.ndarray:
    h, w, _ = tex.rgba.shape
    fx = u * np.float32(w) - np.float32(0.5)
    fy = v * np.float32(h) - np.float32(0.5)
    x0 = np.floor(fx).astype(np.int64)
    y0 = np.floor(fy).astype(np.int64)
    tx = (fx - x0).astype(np.float32)[:, None]
    ty = (fy - y0).astype(np.float32)[:, None]

    if tex.clamp_s:
        x0c = np.clip(x0, 0, w - 1)
        x1c = np.clip(x0 + 1, 0, w - 1)
    else:
        x0c = np.mod(x0, w)
        x1c = np.mod(x0 + 1, w)

    if tex.clamp_t:
        y0c = np.clip(y0, 0, h - 1)
        y1c = np.clip(y0 + 1, 0, h - 1)
    else:
        y0c = np.mod(y0, h)
        y1c = np.mod(y0 + 1, h)

    c00 = tex.rgba[y0c, x0c]
    c10 = tex.rgba[y0c, x1c]
    c01 = tex.rgba[y1c, x0c]
    c11 = tex.rgba[y1c, x1c]
    top = c00 * (1.0 - tx) + c10 * tx
    bot = c01 * (1.0 - tx) + c11 * tx
    rgba = (top * (1.0 - ty) + bot * ty).astype(np.float32)
    if tex.srgb:
        rgba[..., :3] = _srgb_to_linear(rgba[..., :3])
    return rgba


def _active_texture(params: Mapping[str, str], team: str) -> str:
    if team == 'blu' and params.get('texture_blue'):
        return params['texture_blue']
    if team == 'red' and params.get('texture_red'):
        return params['texture_red']
    return params.get('texture') or params.get('texture_red') or params.get('texture_blue') or ''


def _quantize_rt(rgba: np.ndarray) -> np.ndarray:
    """Match 8-bit UNORM intermediate render-target quantization."""
    return np.round(np.clip(rgba, 0.0, 1.0) * np.float32(255.0)) / np.float32(255.0)


def _evaluate(
    graph: Graph,
    textures: Textures,
    seed: int,
    x: np.ndarray,
    y: np.ndarray,
    need_rgba: bool,
) -> tuple[np.ndarray | None, np.ndarray]:
    x_arr = np.asarray(x, dtype=np.float32).ravel()
    y_arr = np.asarray(y, dtype=np.float32).ravel()
    if x_arr.shape != y_arr.shape or x_arr.size == 0:
        raise ValueError('x and y must be non-empty same-shape coordinate arrays')
    u0 = (x_arr + np.float32(0.5)) / np.float32(graph.width)
    v0 = (y_arr + np.float32(0.5)) / np.float32(graph.height)
    n_pts = u0.size

    randoms = assign_random_params(graph.root, seed)

    def has_blood_in_subtree(node: Node) -> bool:
        return node.is_blood or any(has_blood_in_subtree(c) for c in node.children)

    def eval_node(node: Node, want_rgba: bool) -> tuple[np.ndarray | None, np.ndarray]:
        st = randoms[id(node)]
        blood_relevant = has_blood_in_subtree(node)
        if not want_rgba and not blood_relevant:
            return None, np.zeros(n_pts, dtype=np.float32)

        if node.op == 'texture_lookup':
            tex_name = _active_texture(node.params, graph.team)
            tex = textures.get(tex_name)
            mat = st.uv_matrix
            u = mat[0, 0] * u0 + mat[0, 1] * v0 + mat[0, 2]
            v = mat[1, 0] * u0 + mat[1, 1] * v0 + mat[1, 2]
            rgba = _sample_bilinear(tex, u, v)
            rgba = adjust_levels(rgba, st.adjust_black, st.adjust_white, st.adjust_gamma)
            if node.is_blood:
                # Effective wear-blood opacity is RGB attenuation from white (1,1,1),
                # since the blood VTF multiplies onto the rifle albedo (alpha is specular).
                blood = np.clip(np.float32(1.0) - rgba[..., :3].min(axis=-1), 0.0, 1.0).astype(np.float32)
            else:
                blood = np.zeros(n_pts, dtype=np.float32)
            return (rgba if want_rgba else None), blood

        if node.op == 'select':
            tex = textures.get(node.params['groups'])
            rgba = _sample_bilinear(tex, u0, v0)
            group_val = np.round(rgba[..., 0] * np.float32(255.0) / np.float32(16.0))
            matched = np.zeros(n_pts, dtype=bool)
            for sel in node.select:
                if sel != 0:
                    matched |= (group_val == round(sel / 16.0)) if sel > 15 else (group_val == sel)
            out = np.where(matched[:, None], np.float32(1.0), np.float32(0.0)).astype(np.float32)
            out = np.repeat(out, 4, axis=1)
            return (out if want_rgba else None), np.zeros(n_pts, dtype=np.float32)

        if node.op == 'combine_multiply':
            acc_rgba = np.ones((n_pts, 4), dtype=np.float32) if want_rgba else None
            acc_clear = np.ones(n_pts, dtype=np.float32)
            for child in node.children:
                c_rgba, c_blood = eval_node(child, want_rgba)
                if want_rgba and c_rgba is not None:
                    acc_rgba *= c_rgba
                acc_clear *= (np.float32(1.0) - c_blood)
            blood = np.clip(np.float32(1.0) - acc_clear, 0.0, 1.0).astype(np.float32)
            if want_rgba and acc_rgba is not None:
                acc_rgba = _quantize_rt(acc_rgba)
                acc_rgba = adjust_levels(acc_rgba, st.adjust_black, st.adjust_white, st.adjust_gamma)
            return acc_rgba, blood

        if node.op == 'combine_add':
            acc_rgba = np.zeros((n_pts, 4), dtype=np.float32) if want_rgba else None
            acc_blood = np.zeros(n_pts, dtype=np.float32)
            for child in node.children:
                c_rgba, c_blood = eval_node(child, want_rgba)
                if want_rgba and c_rgba is not None:
                    acc_rgba += c_rgba
                acc_blood += c_blood
            blood = np.clip(acc_blood, 0.0, 1.0).astype(np.float32)
            if want_rgba and acc_rgba is not None:
                acc_rgba = _quantize_rt(acc_rgba)
                acc_rgba = adjust_levels(acc_rgba, st.adjust_black, st.adjust_white, st.adjust_gamma)
            return acc_rgba, blood

        if node.op == 'combine_lerp':
            if len(node.children) != 3:
                raise ValueError(f'combine_lerp requires 3 children, got {len(node.children)}')
            c0_rgba, c0_blood = eval_node(node.children[0], want_rgba)
            c1_rgba, c1_blood = eval_node(node.children[1], want_rgba)
            need_sel = want_rgba or np.any(c0_blood != c1_blood)
            sel_rgba, _ = eval_node(node.children[2], need_sel)
            if need_sel and sel_rgba is not None:
                sel = sel_rgba[..., 0]
                blood = ((np.float32(1.0) - sel) * c0_blood + sel * c1_blood).astype(np.float32)
            else:
                blood = c0_blood
            out_rgba = None
            if want_rgba and c0_rgba is not None and c1_rgba is not None and sel_rgba is not None:
                s = sel_rgba[..., 0:1]
                out_rgba = c0_rgba * (np.float32(1.0) - s) + c1_rgba * s
                out_rgba = _quantize_rt(out_rgba)
                out_rgba = adjust_levels(out_rgba, st.adjust_black, st.adjust_white, st.adjust_gamma)
            return out_rgba, np.clip(blood, 0.0, 1.0).astype(np.float32)

        if node.op == 'apply_sticker':
            base_rgba, base_blood = (
                eval_node(node.children[0], want_rgba)
                if node.children
                else (np.zeros((n_pts, 4), dtype=np.float32) if want_rgba else None, np.zeros(n_pts, dtype=np.float32))
            )
            chosen = node.stickers[st.sticker_choice]
            tex = textures.get(chosen.base)
            mat = st.uv_matrix
            u = mat[0, 0] * u0 + mat[0, 1] * v0 + mat[0, 2]
            v = mat[1, 0] * u0 + mat[1, 1] * v0 + mat[1, 2]
            in_bounds = (u >= 0.0) & (u <= 1.0) & (v >= 0.0) & (v <= 1.0)
            st_rgba = _sample_bilinear(tex, np.clip(u, 0.0, 1.0), np.clip(v, 0.0, 1.0))
            alpha = np.where(in_bounds, st_rgba[..., 3], np.float32(0.0)).astype(np.float32)
            blood = (base_blood * (np.float32(1.0) - alpha)).astype(np.float32)
            out_rgba = None
            if want_rgba and base_rgba is not None:
                a = alpha[:, None]
                rgb = (np.float32(1.0) - a) * base_rgba[..., :3] + a * st_rgba[..., :3]
                if chosen.spec:
                    spec_rgba = _sample_bilinear(textures.get(chosen.spec), np.clip(u, 0.0, 1.0), np.clip(v, 0.0, 1.0))
                    spec_val = spec_rgba[..., 0]
                else:
                    spec_val = np.ones(n_pts, dtype=np.float32)
                out_a = (np.float32(1.0) - alpha) * base_rgba[..., 3] + alpha * spec_val
                out_rgba = np.concatenate([rgb, out_a[:, None]], axis=1)
                out_rgba = _quantize_rt(out_rgba)
                out_rgba = adjust_levels(out_rgba, st.adjust_black, st.adjust_white, st.adjust_gamma)
            return out_rgba, np.clip(blood, 0.0, 1.0).astype(np.float32)

        raise ValueError(f'unsupported stage op: {node.op!r}')

    return eval_node(graph.root, need_rgba)


def render_blood(graph: Graph, textures: Textures, seed: int, x: np.ndarray, y: np.ndarray) -> np.ndarray:
    """Return float32 effective wear-blood opacity in [0, 1] for each (x, y) atlas texel."""
    _, blood = _evaluate(graph, textures, seed, x, y, need_rgba=False)
    return blood


def render_rgba(graph: Graph, textures: Textures, seed: int, x: np.ndarray, y: np.ndarray) -> np.ndarray:
    """Return float32 RGBA in [0, 1] for each (x, y) atlas texel."""
    rgba, _ = _evaluate(graph, textures, seed, x, y, need_rgba=True)
    assert rgba is not None
    return rgba
