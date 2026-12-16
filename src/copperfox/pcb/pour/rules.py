"""Minimal design-rule resolver for the pour (E24 point 5; rules finding R14 as corrected).

What it resolves:

- ``Clearance`` between the pour and another object: the enabled Clearance rules in
  ascending PRIORITY (1 first); the first rule whose NETSCOPE and LAYERKIND subscopes hold
  and whose scopes match the pair either way round wins: (S1(a) and S2(b)) or (S1(b) and
  S2(a)). An OBJECTCLEARANCES entry for ``Poly-<kind>`` overrides the gap for that kind of
  object. A rule that cannot be evaluated for the pair (unknown predicate, operator or
  subscope) and stands before the match raises ``RuleError``: never skip it silently, it
  might be the one that applies. No rule for a foreign copper pair also raises.
- ``BoardOutlineClearance``: the first enabled rule whose first scope matches the pour.
- ``PolygonConnect`` for a same-net pad or via: the first matching rule; THPAD., SMDPAD. and
  VIA. settings override the default ones field by field.
- ``Width``: the minimum width of the first rule that matches the polygon (used as the neck
  width when NECKWIDTHFROMRULE is TRUE).

Scope predicates evaluated (three-valued: true, false, unknown; unknown only matters where
it could change the result, so ``InLayerClass('X') Or IsVia`` is true for a via):
All, InPolygon, InPoly, IsPolygon, IsVia, IsPad, IsTrack, IsArc, IsFill, IsRegion, IsText,
IsKeepOut, OnCopper, InAnyNet, OnLayer(name), InNet(name), InNetClass(name),
InNamedPolygon(name), IsNamedPolygon(name), InLayerClass(name), True, False, Not, And/&&,
Or/||, Xor. Built-in layer classes are derived from the layer stack because Classes6 stores
them without members: 'All Layers' (every layer), 'Signal Layers' (signal layers),
'Electrical Layers' (signal and plane layers), 'Component Layers' (Top and Bottom Layer).
Multi-Layer objects (through pads, vias) are NOT members of 'Signal Layers', 'Electrical
Layers' or 'Component Layers': inferred from a user's edit of a routing clearance rule on a
reference board (scope extended by 'Or IsVia Or IsPad'), not observed directly.

The pour itself is an object of kind ``Poly`` (InPolygon, IsPolygon, IsNamedPolygon and
InNamedPolygon true for its name; IsRegion false). Copper of another polygon used as an
obstacle is a ``Poly`` object of that polygon.

Private altium-monkey import (documented, may change with the package): the scope parser
``altium_monkey.altium_pcb_rule_scope_expression._parse_scope_expression`` and its node
classes; the package exports nothing from that module.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from functools import lru_cache

from altium_monkey.altium_pcb_rule_scope_expression import (  # private (see docstring)
    _parse_scope_expression,
    _ScopeBinary,
    _ScopeBoolean,
    _ScopeCall,
    _ScopeExpressionSyntaxError,
    _ScopeName,
    _ScopeString,
    _ScopeUnary,
)

IU_PER_MIL = 10000
_UNITS = {"mil": 1.0e4, "mm": 1.0e4 / 0.0254, "um": 10.0 / 0.0254, "in": 1.0e7}
MULTI_LAYER = 74
KEEPOUT_LAYER = 56

# The object kinds Altium's OBJECTCLEARANCES names (ClearanceObj_<kind>).
_CLEARANCE_KIND = {
    "Track": "Track",
    "Arc": "Arc",
    "Via": "Via",
    "Fill": "Fill",
    "Region": "Region",
    "Text": "Text",
    "Poly": "Poly",
}


class RuleError(Exception):
    """A rule cannot be evaluated before the match, or no rule applies to a needed pair.

    The command refuses with exit 2 (E24).
    """


@dataclass(frozen=True)
class RuleObject:
    """What the rule scopes see of one object.

    ``kind`` is one of Track, Arc, Via, Pad, Fill, Region, Text, Poly; ``layer`` the legacy
    layer id (74 Multi-Layer, 56 Keep-Out); ``net`` the net index or None; ``polygon`` the
    name of the polygon the object belongs to (or is, for kind Poly).
    """

    kind: str
    layer: int
    net: int | None = None
    keepout: bool = False
    in_polygon: bool = False
    polygon: str | None = None
    pad_type: str | None = None  # "TH" or "SMD" for pads

    @property
    def clearance_kind(self) -> str:
        """The OBJECTCLEARANCES name of this object's kind."""
        if self.kind == "Pad":
            return "THPad" if self.pad_type == "TH" else "SMDPad"
        return _CLEARANCE_KIND.get(self.kind, self.kind)

    def describe(self, rules: PourRules | None = None) -> str:
        """Short English description for messages; with ``rules`` net and layer by name."""
        if self.net is None:
            net = "no net"
        elif rules is not None and rules.net_name(self.net):
            net = f"net {rules.net_name(self.net)}"
        else:
            net = f"net {self.net}"
        layer = rules.layer_display(self.layer) if rules is not None else f"layer {self.layer}"
        extra = " keep-out" if self.keepout else ""
        name = f" '{self.polygon}'" if self.kind == "Poly" and self.polygon else ""
        return f"{self.kind}{name}{extra} on {layer} ({net})"


@dataclass(frozen=True)
class ConnectStyle:
    """Resolved PolygonConnect settings for one pad or via (lengths in IU)."""

    style: str  # "Relief", "Direct" or "NoConnect"
    air_gap: int
    conductor: int
    entries: int
    angle: float  # direction of the first spoke in the pad frame, degrees
    rule: str


def parse_length(text: str) -> int:
    """A rule length such as '5.9055mil' or '0.15mm' in IU (rounded)."""
    value = str(text or "").strip()
    match = re.fullmatch(r"([-+]?[0-9]*\.?[0-9]+(?:[eE][-+]?[0-9]+)?)\s*([a-zA-Z]*)", value)
    if not match:
        raise RuleError(f"rule value {text!r} is not a length")
    unit = match.group(2).lower() or "mil"
    if unit not in _UNITS:
        raise RuleError(f"rule value {text!r} has an unknown unit")
    return round(float(match.group(1)) * _UNITS[unit])


def _fold(text: str) -> str:
    """Altium compares names folding only A-Z."""
    return str(text).translate(
        str.maketrans("ABCDEFGHIJKLMNOPQRSTUVWXYZ", "abcdefghijklmnopqrstuvwxyz")
    )


@lru_cache(maxsize=1024)
def _parse(text: str):
    """Parsed scope tree of an expression (cached); a syntax error is kept as the result."""
    source = str(text or "").strip() or "All"
    try:
        return _parse_scope_expression(source)
    except _ScopeExpressionSyntaxError as error:
        return error


class _Scope:
    """Evaluates parsed scope trees against RuleObjects (three-valued)."""

    def __init__(self, owner: PourRules):
        self.owner = owner

    def evaluate(self, text: str, obj: RuleObject, reasons: list[str]) -> bool | None:
        """True, False or None (cannot be evaluated; the reason is appended)."""
        tree = _parse(text)
        if isinstance(tree, _ScopeExpressionSyntaxError):
            reasons.append(f"scope {text!r} does not parse: {tree.detail}")
            return None
        return self._node(tree, obj, reasons)

    def _node(self, node, obj: RuleObject, reasons: list[str]) -> bool | None:
        """Evaluate one node."""
        match node:
            case _ScopeBoolean():
                return node.value
            case _ScopeUnary(operator="not"):
                value = self._node(node.operand, obj, reasons)
                return None if value is None else not value
            case _ScopeBinary(operator=("and" | "&&")):
                left = self._node(node.left, obj, reasons)
                if left is False:
                    return False
                right = self._node(node.right, obj, reasons)
                if right is False:
                    return False
                return True if (left and right) else None
            case _ScopeBinary(operator=("or" | "||")):
                left = self._node(node.left, obj, reasons)
                if left is True:
                    return True
                right = self._node(node.right, obj, reasons)
                if right is True:
                    return True
                return False if (left is False and right is False) else None
            case _ScopeBinary(operator="xor"):
                left = self._node(node.left, obj, reasons)
                right = self._node(node.right, obj, reasons)
                return None if left is None or right is None else left != right
            case _ScopeName():
                return self._bare(node.name, obj, reasons, node.source_text)
            case _ScopeCall():
                return self._call(node, obj, reasons)
        reasons.append(f"'{getattr(node, 'source_text', '?')}' is not evaluated")
        return None

    def _bare(self, name: str, obj: RuleObject, reasons: list[str], source: str) -> bool | None:
        """A bare keyword such as IsVia."""
        kinds = {
            "isvia": "Via",
            "ispad": "Pad",
            "istrack": "Track",
            "isarc": "Arc",
            "isfill": "Fill",
            "isregion": "Region",
            "istext": "Text",
            "ispolygon": "Poly",
        }
        name = _fold(name)
        if name == "all":
            return True
        if name in kinds:
            return obj.kind == kinds[name]
        if name in ("inpolygon", "inpoly"):
            return obj.in_polygon
        if name == "iskeepout":
            return obj.keepout
        if name == "oncopper":
            return obj.layer in self.owner.copper_layers or obj.layer == MULTI_LAYER
        if name == "inanynet":
            return obj.net is not None
        reasons.append(f"predicate {name!r} is not evaluated")
        return None

    def _call(self, node: _ScopeCall, obj: RuleObject, reasons: list[str]) -> bool | None:
        """A call such as InNet('GND')."""
        name = node.name
        if len(node.arguments) != 1 or not isinstance(node.arguments[0], _ScopeString):
            reasons.append(f"{name} with these arguments is not evaluated")
            return None
        arg = node.arguments[0].value
        owner = self.owner
        match name:
            case "onlayer":
                ids = owner.layer_ids(arg)
                if ids is None:
                    reasons.append(f"layer {arg!r} is not in the layer stack")
                    return None
                return obj.layer in ids
            case "innet":
                return obj.net is not None and _fold(owner.net_name(obj.net)) == _fold(arg)
            case "innetclass":
                members = owner.net_class(arg)
                if members is None:
                    reasons.append(f"net class {arg!r} is unknown")
                    return None
                if members == "ALL":
                    return obj.net is not None
                return obj.net is not None and _fold(owner.net_name(obj.net)) in members
            case "innamedpolygon":
                return (
                    obj.in_polygon and obj.polygon is not None and _fold(obj.polygon) == _fold(arg)
                )
            case "isnamedpolygon":
                return (
                    obj.kind == "Poly"
                    and obj.polygon is not None
                    and _fold(obj.polygon) == _fold(arg)
                )
            case "inlayerclass":
                members = owner.layer_class(arg)
                if members is None:
                    reasons.append(f"layer class {arg!r} is unknown")
                    return None
                return obj.layer in members
        reasons.append(f"predicate {name!r} is not evaluated")
        return None


class PourRules:
    """The pour-relevant rules of one PcbDoc with the resolution described in the module."""

    def __init__(
        self,
        rules: list,
        net_names: list[str],
        net_classes: dict[str, set[str] | str],
        layer_names: dict[str, set[int]],
        layer_classes: dict[str, set[int]],
        signal_layers: set[int],
        plane_layers: set[int],
    ):
        self._nets = net_names
        self._net_classes = {_fold(k): v for k, v in net_classes.items()}
        self._layer_names = {_fold(k): v for k, v in layer_names.items()}
        self._layer_display: dict[int, str] = {}
        for key, ids in layer_names.items():
            for lid in ids:
                self._layer_display.setdefault(lid, str(key))
        self.signal_layers = set(signal_layers)
        self.plane_layers = set(plane_layers)
        self.copper_layers = self.signal_layers | self.plane_layers
        everything = set(range(1, 83)) | {MULTI_LAYER}
        builtin = {
            "all layers": everything,
            "signal layers": set(self.signal_layers),
            "electrical layers": self.signal_layers | self.plane_layers,
            "component layers": {1, 32} & self.signal_layers,
        }
        self._layer_classes = {**builtin, **{_fold(k): v for k, v in layer_classes.items()}}
        self._scope = _Scope(self)

        def ordered(kind: str) -> list:
            """Enabled rules of one kind by ascending priority."""
            found = [r for r in rules if r.rule_kind == kind and r.enabled is not False]
            return sorted(found, key=lambda r: r.priority if r.priority is not None else 1 << 30)

        self.clearance_rules = ordered("Clearance")
        self.outline_rules = ordered("BoardOutlineClearance")
        self.connect_rules = ordered("PolygonConnect")
        self.width_rules = ordered("Width")
        self._cache: dict = {}

    @classmethod
    def from_doc(cls, doc) -> PourRules:
        """Rules, nets, classes and layer names of an altium-monkey AltiumPcbDoc."""
        net_names = [str(n.name) for n in doc.nets]
        layer_names: dict[str, set[int]] = {}
        signal: set[int] = set()
        plane: set[int] = set()
        for layer in doc.layers().layers:
            legacy = layer.ref.legacy_layer
            if legacy is None:
                continue
            lid = int(legacy)
            for key in (layer.name, layer.token):
                if key:
                    layer_names.setdefault(str(key), set()).add(lid)
            kind = str(getattr(layer.kind, "value", layer.kind))
            if kind == "copper" and 1 <= lid <= 32:
                signal.add(lid)
            elif kind == "plane":
                plane.add(lid)
        layer_names.setdefault("Multi-Layer", set()).add(MULTI_LAYER)
        layer_names.setdefault("MultiLayer", set()).add(MULTI_LAYER)
        net_classes: dict[str, set[str] | str] = {}
        layer_classes: dict[str, set[int]] = {}
        for item in doc.net_classes:
            name = str(item.name)
            members = [str(m) for m in (item.members or [])]
            if item.kind == 0:
                if name == "All Nets" and not members:
                    net_classes[name] = "ALL"
                else:
                    net_classes[name] = {_fold(m) for m in members}
            elif item.kind == 4 and members:
                ids: set[int] = set()
                for member in members:
                    ids |= layer_names.get(member, set())
                layer_classes[name] = ids
        return cls(
            list(doc.rules), net_names, net_classes, layer_names, layer_classes, signal, plane
        )

    # lookups used by the scope evaluator -------------------------------------------------------

    def net_name(self, net: int) -> str:
        """Name of a net index ('' if out of range)."""
        return self._nets[net] if 0 <= net < len(self._nets) else ""

    def net_class(self, name: str) -> set[str] | str | None:
        """Folded member net names of a net class, 'ALL' for All Nets, None if unknown."""
        return self._net_classes.get(_fold(name))

    def layer_ids(self, name: str) -> set[int] | None:
        """Legacy ids a layer name or token stands for, None if unknown."""
        return self._layer_names.get(_fold(name))

    def layer_display(self, layer: int) -> str:
        """Display name of a legacy layer id ('layer N' if the stack does not name it)."""
        name = self._layer_display.get(layer)
        return f"{name} (layer {layer})" if name else f"layer {layer}"

    def layer_class(self, name: str) -> set[int] | None:
        """Legacy layer ids of a layer class, None if unknown."""
        return self._layer_classes.get(_fold(name))

    # resolution ---------------------------------------------------------------------------------

    def _pair(self, rule, a: RuleObject, b: RuleObject, ignore_net: bool) -> bool | None:
        """Whether a binary rule applies to (a, b) either way round; None with reasons kept."""
        reasons: list[str] = []
        scope = _fold(rule.net_scope or "anynet")
        if not ignore_net:
            same = a.net is not None and a.net == b.net
            if scope == "differentnets" and same:
                return False
            if scope == "samenet" and not same:
                return False
            if scope not in ("differentnets", "samenet", "anynet"):
                raise RuleError(
                    f"rule '{rule.name}' (priority {rule.priority}) has net scope "
                    f"{rule.net_scope!r}, which cfx cannot evaluate"
                )
        if _fold(rule.layer_kind or "samelayer") != "samelayer":
            raise RuleError(
                f"rule '{rule.name}' (priority {rule.priority}) has layer kind "
                f"{rule.layer_kind!r}, which cfx cannot evaluate"
            )
        s1, s2 = rule.scope1_expression, rule.scope2_expression
        ev = self._scope.evaluate
        forward = _and(ev(s1, a, reasons), lambda: ev(s2, b, reasons))
        if forward is True:
            return True
        backward = _and(ev(s1, b, reasons), lambda: ev(s2, a, reasons))
        if backward is True:
            return True
        if forward is False and backward is False:
            return False
        raise RuleError(
            f"rule '{rule.name}' (priority {rule.priority}) cannot be evaluated for "
            f"{a.describe(self)} against {b.describe(self)}: {'; '.join(dict.fromkeys(reasons))}"
        )

    def clearance(self, pour: RuleObject, other: RuleObject, ignore_net: bool = False) -> int:
        """Gap in IU between the pour and another object (see module docstring).

        ``ignore_net`` evaluates the rules as if the nets differed: used for same-net objects
        the pour is held back from (pour-over style 2, No Connect); assumed, Altium's choice
        of rule for these is not documented.
        """
        key = ("clearance", pour, other, ignore_net)
        if key in self._cache:
            return self._cache[key]
        for rule in self.clearance_rules:
            if self._pair(rule, pour, other, ignore_net):
                gap = self._object_gap(rule, pour, other)
                self._cache[key] = gap
                return gap
        raise RuleError(
            f"no clearance rule applies to {pour.describe(self)} against {other.describe(self)}"
        )

    def _object_gap(self, rule, pour: RuleObject, other: RuleObject) -> int:
        """The rule's gap, or its OBJECTCLEARANCES entry for this pair of object kinds."""
        a, b = pour.clearance_kind, other.clearance_kind
        for pair in getattr(rule, "object_clearance_pairs", []) or []:
            if {pair.object_a_kind, pair.object_b_kind} == {a, b} or (
                a == b and pair.object_a_kind == a and pair.object_b_kind == b
            ):
                value = parse_length(pair.clearance)
                if value == 0:
                    raise RuleError(
                        f"rule '{rule.name}' gives {a}-{b} clearance 0, whose meaning is unknown"
                    )
                return value
        return parse_length(rule.gap or rule.generic_clearance)

    def board_outline_clearance(self, pour: RuleObject) -> int | None:
        """Gap to the board outline from the first matching BoardOutlineClearance rule."""
        for rule in self.outline_rules:
            reasons: list[str] = []
            value = self._scope.evaluate(rule.scope1_expression, pour, reasons)
            if value is None:
                raise RuleError(
                    f"rule '{rule.name}' (priority {rule.priority}) cannot be evaluated for "
                    f"{pour.describe(self)}: {'; '.join(reasons)}"
                )
            if value:
                return parse_length(rule.gap or rule.generic_clearance)
        return None

    def polygon_connect(self, obj: RuleObject, pour: RuleObject) -> ConnectStyle:
        """PolygonConnect settings for a same-net pad or via."""
        key = ("connect", obj, pour)
        if key in self._cache:
            return self._cache[key]
        for rule in self.connect_rules:
            if not self._pair(rule, obj, pour, ignore_net=False):
                continue
            settings = rule.connect_settings or {}
            base = settings.get("DEFAULT")
            prefix = "VIA" if obj.kind == "Via" else ("THPAD" if obj.pad_type == "TH" else "SMDPAD")
            special = settings.get(prefix)

            def value(attr: str, fallback: str = "", special=special, base=base) -> str:
                """Override value if set, else the default one."""
                for source in (special, base):
                    text = getattr(source, attr, "") if source is not None else ""
                    if text:
                        return str(text)
                return fallback

            style_text = _fold(value("connect_style", "Relief")).replace(" ", "")
            if style_text.startswith("relief"):
                style = "Relief"
            elif style_text.startswith("direct"):
                style = "Direct"
            elif style_text.startswith("noconnect") or style_text == "none":
                style = "NoConnect"
            else:
                raise RuleError(f"rule '{rule.name}': connect style {style_text!r} is unknown")
            air = value("air_gap_width") or value("relief_air_gap")
            conductor = value("relief_conductor_width")
            if style == "Relief" and (not air or not conductor):
                raise RuleError(f"rule '{rule.name}': relief without air gap or conductor width")
            angle_text = value("relief_angle", "90 Angle")
            result = ConnectStyle(
                style=style,
                air_gap=parse_length(air) if air else 0,
                conductor=parse_length(conductor) if conductor else 0,
                entries=int(float(value("relief_entries", "4"))),
                angle=45.0 if angle_text.strip().startswith("45") else 0.0,
                rule=str(rule.name),
            )
            self._cache[key] = result
            return result
        raise RuleError(f"no PolygonConnect rule applies to {obj.describe(self)}")

    def width_minimum(self, pour: RuleObject) -> int | None:
        """Minimum width of the first Width rule that matches the polygon, or None."""
        for rule in self.width_rules:
            reasons: list[str] = []
            value = self._scope.evaluate(rule.scope1_expression, pour, reasons)
            if value is None:
                raise RuleError(
                    f"width rule '{rule.name}' (priority {rule.priority}) cannot be evaluated "
                    f"for {pour.describe(self)}: {'; '.join(reasons)}"
                )
            if value and rule.minimum_width:
                return parse_length(rule.minimum_width)
        return None


def _and(left: bool | None, right) -> bool | None:
    """Three-valued and; ``right`` is evaluated only if ``left`` is not False."""
    if left is False:
        return False
    value = right()
    if value is False:
        return False
    return True if (left and value) else None
