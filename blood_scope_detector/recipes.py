"""Resolve retail TF2 Sniper Rifle War Paint graphs from stock game data."""
from __future__ import annotations

from dataclasses import dataclass
from io import BytesIO
from pathlib import Path
import re
from struct import unpack_from
from typing import Mapping

from srctools import KeyValError, Keyvalues
from srctools.vpk import VPK
from srctools.vtf import VTF

from . import tf_proto_def_messages_pb2 as pb
from .inputs import TEAMS, WEARS

SNIPER_RIFLE_DEFINDEX = 201
_DEFAULT_MATERIAL = 'models/weapons/c_models/c_sniperrifle/c_sniperrifle'

_TYPE_MAP = {
    pb.DEF_TYPE_PAINTKIT_OPERATION: pb.CMsgPaintKit_Operation,
    pb.DEF_TYPE_PAINTKIT_ITEM_DEFINITION: pb.CMsgPaintKit_ItemDefinition,
    pb.DEF_TYPE_PAINTKIT_DEFINITION: pb.CMsgPaintKit_Definition,
}

_SUPPORTED_OPS = frozenset({
    'texture_lookup',
    'combine_add',
    'combine_lerp',
    'combine_multiply',
    'select',
    'apply_sticker',
})


@dataclass(frozen=True, slots=True)
class Sticker:
    base: str
    spec: str
    weight: float


@dataclass(frozen=True, slots=True)
class Node:
    op: str
    params: Mapping[str, str]
    var_sources: Mapping[str, str]
    children: tuple[Node, ...] = ()
    select: tuple[int, ...] = ()
    stickers: tuple[Sticker, ...] = ()
    is_blood: bool = False


@dataclass(frozen=True, slots=True)
class Graph:
    paint: int
    name: str
    wear: str
    team: str
    material: str
    width: int
    height: int
    has_team_textures: bool
    root: Node


def normalize_texture_path(raw: str) -> str:
    """Normalize a Valve material/texture path to a lowercase VPK .vtf path."""
    path = raw.strip().replace('\\', '/').lstrip('/').lower()
    if not path:
        return ''
    for ext in ('.vtf', '.tga', '.vmt'):
        if path.endswith(ext):
            path = path[:-len(ext)]
            break
    if not path.startswith('materials/'):
        path = f'materials/{path}'
    return f'{path}.vtf'


def normalize_material_path(raw: str) -> str:
    path = raw.strip().replace('\\', '/').lstrip('/').lower()
    if path.endswith('.vmt'):
        path = path[:-4]
    if not path.startswith('materials/'):
        path = f'materials/{path}'
    return f'{path}.vmt'


def _load_vpd(path: Path) -> dict[tuple[int, int], object]:
    if not path.is_file():
        raise FileNotFoundError(f'missing proto definitions: {path}')
    data = path.read_bytes()
    defs: dict[tuple[int, int], object] = {}
    offset = 0
    total = len(data)
    while offset < total:
        if offset + 8 > total:
            raise ValueError(f'truncated VPD header in {path}')
        def_type, count = unpack_from('<II', data, offset)
        offset += 8
        cls = _TYPE_MAP.get(def_type)
        for _ in range(count):
            if offset + 4 > total:
                raise ValueError(f'truncated VPD entry length in {path}')
            (length,) = unpack_from('<I', data, offset)
            offset += 4
            if offset + length > total:
                raise ValueError(f'truncated VPD entry payload in {path}')
            if cls is not None:
                msg = cls()
                msg.ParseFromString(data[offset:offset + length])
                defs[(def_type, msg.header.defindex)] = msg
            offset += length
    return defs


def _iter_kit_items(kit: pb.CMsgPaintKit_Definition):
    item_desc = pb.CMsgPaintKit_Definition.Item.DESCRIPTOR
    for field, value in kit.ListFields():
        if field.message_type == item_desc:
            if field.is_repeated:
                yield from value
            else:
                yield value


def _default_spec_path(base: str) -> str:
    if not base:
        return ''
    cleaned = base.strip().replace('\\', '/')
    dot = cleaned.rfind('.')
    if dot > cleaned.rfind('/'):
        return f'{cleaned[:dot]}_s{cleaned[dot:]}'
    return f'{cleaned}_s'


def _is_blood_stage(op: str, params: Mapping[str, str], var_sources: Mapping[str, str]) -> bool:
    if op != 'texture_lookup':
        return False
    if var_sources.get('texture') == 'texture_blood':
        return True
    if any(name.startswith('blood_') for name in var_sources.values()):
        return True
    # Legacy Gun Mettle / Tough Break skins hardcode wear blood as a literal
    # path without variable indirection (distinct from base patterns like bone_blood).
    tex = params.get('texture', '').strip().replace('\\', '/').lower()
    return tex.startswith('patterns/paint_blood')


def _load_sniper_defindices(tf_dir: Path) -> frozenset[int]:
    """Return item defindex 201 plus all legacy decorated Sniper Rifle defindices."""
    defindices = {SNIPER_RIFLE_DEFINDEX}
    items_game = tf_dir / 'scripts' / 'items' / 'items_game.txt'
    if items_game.is_file():
        text = items_game.read_text(encoding='utf-8-sig', errors='replace')
        for match in re.finditer(
            r'"(\d+)"\s*\{\s*[^}]*"prefab"\s*"[^"]*paintkit_weapon_sniperrifle[^"]*"',
            text,
        ):
            defindices.add(int(match.group(1)))
    return frozenset(defindices)


class Recipes:
    """Resolve Sniper Rifle paintkit graphs and read stock VPK assets."""

    def __init__(self, tf_dir: Path | str) -> None:
        self.tf_dir = Path(tf_dir)
        self._defs = _load_vpd(self.tf_dir / 'scripts' / 'protodefs' / 'proto_defs.vpd')
        self._sniper_defindices = _load_sniper_defindices(self.tf_dir)
        misc_path = self.tf_dir / 'tf2_misc_dir.vpk'
        tex_path = self.tf_dir / 'tf2_textures_dir.vpk'
        if not misc_path.is_file() or not tex_path.is_file():
            raise FileNotFoundError(f'missing stock VPK archives in {self.tf_dir}')
        self._misc_vpk = VPK(misc_path)
        self._tex_vpk = VPK(tex_path)
        self._misc_files = {name.lower(): name for name in self._misc_vpk.filenames()}
        self._tex_files = {name.lower(): name for name in self._tex_vpk.filenames()}
        self._graph_cache: dict[tuple[int, str, str], Graph] = {}
        self._size_cache: dict[str, tuple[int, int]] = {}

    def has_asset(self, vpk_path: str) -> bool:
        key = vpk_path.lower()
        return key in self._tex_files or key in self._misc_files

    def read_asset(self, vpk_path: str) -> bytes:
        key = vpk_path.lower()
        if key in self._tex_files:
            return self._tex_vpk[self._tex_files[key]].read()
        if key in self._misc_files:
            return self._misc_vpk[self._misc_files[key]].read()
        raise FileNotFoundError(f'missing stock asset: {vpk_path}')

    def read_vtf_bytes(self, texture_name: str) -> bytes:
        return self.read_asset(normalize_texture_path(texture_name))

    def _sniper_item_entry(self, kit: pb.CMsgPaintKit_Definition):
        for item in _iter_kit_items(kit):
            if not item.HasField('item_definition_template'):
                continue
            if not item.data.can_apply_paintkit:
                continue
            ref = item.item_definition_template
            item_def = self._defs.get((ref.type, ref.defindex))
            if item_def is None:
                raise KeyError(f'missing item definition template ({ref.type}, {ref.defindex})')
            if item_def.item_definition_index in self._sniper_defindices:
                return item, item_def
        return None

    def supported_paints(self) -> list[int]:
        paints = []
        for (def_type, defindex), msg in self._defs.items():
            if def_type != pb.DEF_TYPE_PAINTKIT_DEFINITION:
                continue
            if self._sniper_item_entry(msg) is not None:
                paints.append(defindex)
        paints.sort()
        return paints

    def _material_atlas_size(self, material_name: str) -> tuple[int, int]:
        vmt_path = normalize_material_path(material_name)
        cached = self._size_cache.get(vmt_path)
        if cached is not None:
            return cached
        raw = self.read_asset(vmt_path).decode('utf-8-sig', errors='replace')
        try:
            kv = Keyvalues.parse(raw, vmt_path)
        except KeyValError as exc:
            raise ValueError(f'invalid VMT {vmt_path}: {exc}') from exc
        basetex = ''
        for block in kv:
            if block.has_children():
                for child in block:
                    if child.name.lower() == '$basetexture':
                        basetex = child.value
                        break
            if basetex:
                break
        if not basetex:
            raise ValueError(f'material {vmt_path} has no $basetexture')
        vtf = VTF.read(BytesIO(self.read_vtf_bytes(basetex)))
        size = (int(vtf.width), int(vtf.height))
        if size[0] <= 0 or size[1] <= 0:
            raise ValueError(f'invalid atlas size {size} for {basetex}')
        self._size_cache[vmt_path] = size
        return size

    def _resolve_var(self, field: pb.CMsgVarField, variables: Mapping[str, str]) -> tuple[str, str | None]:
        if field.HasField('variable'):
            name = field.variable
            if name not in variables:
                raise KeyError(f'unresolved paintkit variable {name!r}')
            return variables[name], name
        return field.string, None

    def _expand_nodes(self, op_nodes, variables: Mapping[str, str], team: str) -> list[Node]:
        expanded: list[Node] = []
        var_desc = pb.CMsgVarField.DESCRIPTOR
        for op_node in op_nodes:
            which = op_node.WhichOneof('node')
            if which == 'operation_template':
                ref = op_node.operation_template
                target = self._defs.get((ref.type, ref.defindex))
                if target is None:
                    raise KeyError(f'missing operation template ({ref.type}, {ref.defindex})')
                expanded.extend(self._expand_nodes(target.operation_node, variables, team))
            elif which == 'stage':
                stage = op_node.stage
                op = stage.WhichOneof('stage')
                if op not in _SUPPORTED_OPS:
                    raise ValueError(f'unsupported paintkit stage operator: {op!r}')
                sub = getattr(stage, op)
                params: dict[str, str] = {}
                var_sources: dict[str, str] = {}
                children: tuple[Node, ...] = ()
                selects: list[int] = []
                stickers: list[Sticker] = []
                for field, value in sub.ListFields():
                    fname = field.name
                    if fname == 'operation_node':
                        children = tuple(self._expand_nodes(value, variables, team))
                    elif fname == 'select':
                        for item in value:
                            text, _ = self._resolve_var(item, variables)
                            for tok in text.split():
                                selects.append(int(tok))
                    elif fname == 'sticker':
                        for sm in value:
                            base = ''
                            spec = ''
                            weight = 1.0
                            has_spec = False
                            for sfield, sval in sm.ListFields():
                                stext, _ = self._resolve_var(sval, variables)
                                if sfield.name == 'base':
                                    base = stext
                                elif sfield.name == 'spec':
                                    spec = stext
                                    has_spec = True
                                elif sfield.name == 'weight':
                                    weight = float(stext) if stext.strip() else 1.0
                            if not has_spec:
                                candidate = _default_spec_path(base)
                                spec = candidate if candidate and self.has_asset(normalize_texture_path(candidate)) else ''
                            if base and not self.has_asset(normalize_texture_path(base)):
                                raise FileNotFoundError(f'missing sticker base texture: {base}')
                            if spec and not self.has_asset(normalize_texture_path(spec)):
                                raise FileNotFoundError(f'missing sticker spec texture: {spec}')
                            stickers.append(Sticker(base=base, spec=spec, weight=weight))
                    elif field.message_type == var_desc:
                        text, vname = self._resolve_var(value, variables)
                        params[fname] = text
                        if vname is not None:
                            var_sources[fname] = vname

                self._validate_stage_assets(op, params, team)
                expanded.append(Node(
                    op=op,
                    params=params,
                    var_sources=var_sources,
                    children=children,
                    select=tuple(selects),
                    stickers=tuple(stickers),
                    is_blood=_is_blood_stage(op, params, var_sources),
                ))
            else:
                raise ValueError(f'unknown operation node kind: {which!r}')
        return expanded

    def _validate_stage_assets(self, op: str, params: Mapping[str, str], team: str) -> None:
        if op == 'texture_lookup':
            chosen = self._active_texture(params, team)
            if not chosen:
                raise ValueError('texture_lookup stage has no texture path')
            vpk_path = normalize_texture_path(chosen)
            if not self.has_asset(vpk_path):
                raise FileNotFoundError(f'missing texture asset {chosen!r} ({vpk_path})')
        elif op == 'select':
            groups = params.get('groups', '')
            if not groups:
                raise ValueError('select stage has no groups texture')
            vpk_path = normalize_texture_path(groups)
            if not self.has_asset(vpk_path):
                raise FileNotFoundError(f'missing select groups asset {groups!r} ({vpk_path})')

    @staticmethod
    def _active_texture(params: Mapping[str, str], team: str) -> str:
        if team == 'blu' and params.get('texture_blue'):
            return params['texture_blue']
        if team == 'red' and params.get('texture_red'):
            return params['texture_red']
        return params.get('texture') or params.get('texture_red') or params.get('texture_blue') or ''

    def resolve(self, paint: int, wear: str, team: str = 'red') -> Graph:
        if wear not in WEARS:
            raise ValueError(f'unsupported wear grade {wear!r}; expected one of {WEARS}')
        if team not in TEAMS:
            raise ValueError(f'unsupported team {team!r}; expected one of {TEAMS}')
        key = (int(paint), wear, team)
        cached = self._graph_cache.get(key)
        if cached is not None:
            return cached

        kit = self._defs.get((pb.DEF_TYPE_PAINTKIT_DEFINITION, int(paint)))
        if kit is None:
            raise KeyError(f'unknown paint-kit ID: {paint}')
        entry = self._sniper_item_entry(kit)
        if entry is None:
            raise ValueError(f'paint-kit {paint} ({kit.header.name}) cannot be applied to Sniper Rifle')
        item_msg, item_def = entry

        wear_index = WEARS.index(wear)
        if not item_def.definition:
            raise ValueError(f'item template {item_def.header.name} has no wear definitions')
        clamped = min(max(wear_index, 0), len(item_def.definition) - 1)
        wear_def = item_def.definition[clamped]

        op_msg = None
        base_header = kit.header
        if kit.HasField('operation_template'):
            ref = kit.operation_template
            op_msg = self._defs.get((ref.type, ref.defindex))
        if wear_def.HasField('operation_template'):
            ref = wear_def.operation_template
            override_op = self._defs.get((ref.type, ref.defindex))
            if override_op is None:
                raise KeyError(f'missing wear operation template ({ref.type}, {ref.defindex})')
            op_msg = override_op
            base_header = override_op.header
        if op_msg is None:
            raise ValueError(f'paint-kit {paint} has no operation template')

        # Follow Valve's CPaintKitDefinition::GetItemPaintKitDefinitionKV override order:
        # 1. base_header.variables (with inherit flag controlling mutability)
        # 2. kit item data variables
        # 3. item template header variables
        # 4. wear definition variables
        var_values: dict[str, str] = {}
        can_override: dict[str, bool] = {}
        for var in base_header.variables:
            var_values[var.name] = var.value
            can_override[var.name] = bool(var.inherit)

        for vf in item_msg.data.variable:
            if vf.variable in var_values and can_override[vf.variable]:
                var_values[vf.variable] = vf.string
        for vd in item_def.header.variables:
            if vd.name in var_values and can_override[vd.name]:
                var_values[vd.name] = vd.value
        for vf in wear_def.variable:
            if vf.variable in var_values and can_override[vf.variable]:
                var_values[vf.variable] = vf.string

        roots = self._expand_nodes(op_msg.operation_node, var_values, team)
        if len(roots) != 1:
            raise ValueError(f'expected 1 root operation node for paint {paint} ({wear}), got {len(roots)}')

        material = item_msg.data.material_override.strip() or _DEFAULT_MATERIAL
        width, height = self._material_atlas_size(material)

        graph = Graph(
            paint=int(paint),
            name=kit.header.name,
            wear=wear,
            team=team,
            material=material,
            width=width,
            height=height,
            has_team_textures=bool(kit.has_team_textures),
            root=roots[0],
        )
        self._graph_cache[key] = graph
        return graph
