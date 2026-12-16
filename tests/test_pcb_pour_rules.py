"""Tests for the pour rule resolver (copperfox.pcb.pour.rules).

Rules are plain stand-in objects with the attributes altium-monkey's rule records have, so
no design data is needed. One test reads the rules of an altium-monkey document.
"""

from __future__ import annotations

import unittest
from types import SimpleNamespace

import altium_monkey as am

from copperfox.pcb.pour.rules import PourRules, RuleError, RuleObject, parse_length

MIL = 10000
GND, VCC, SIG = 0, 1, 2
SIGNAL = {1, 2, 3, 32}
PLANES = {39}


def rule(kind: str, name: str, priority: int, s1: str = "All", s2: str = "All", **extra):
    """A stand-in rule record."""
    values = dict(
        rule_kind=kind,
        name=name,
        priority=priority,
        enabled=True,
        net_scope="DifferentNets",
        layer_kind="SameLayer",
        scope1_expression=s1,
        scope2_expression=s2,
        gap="",
        generic_clearance="",
        object_clearance_pairs=[],
        connect_settings={},
        minimum_width="",
    )
    values.update(extra)
    return SimpleNamespace(**values)


def connect(style="Relief", air="10mil", conductor="10mil", entries="4", angle="90 Angle"):
    """A stand-in PolygonConnect settings entry."""
    return SimpleNamespace(
        connect_style=style,
        air_gap_width=air,
        relief_air_gap="",
        relief_conductor_width=conductor,
        relief_entries=entries,
        relief_angle=angle,
    )


def make(rules: list, net_classes=None, layer_classes=None) -> PourRules:
    """PourRules over three nets and a four-layer stack with one plane."""
    names = {"Top Layer": {1}, "Mid-Layer 1": {2}, "Mid-Layer 2": {3}, "Bottom Layer": {32}}
    return PourRules(
        rules,
        ["GND", "VCC", "SIG"],
        net_classes or {},
        names,
        layer_classes or {},
        SIGNAL,
        PLANES,
    )


POUR = RuleObject("Poly", 1, GND, in_polygon=True, polygon="GND_TOP")


class ParseLengthTest(unittest.TestCase):
    """Rule values with units."""

    def test_units(self):
        """mil, mm, um and plain numbers (mil)."""
        self.assertEqual(parse_length("5.9055mil"), 59055)
        self.assertEqual(parse_length("0.254mm"), 100000)
        self.assertEqual(parse_length("254um"), 100000)
        self.assertEqual(parse_length("10"), 100000)

    def test_garbage(self):
        """A value that is no length raises RuleError."""
        with self.assertRaises(RuleError):
            parse_length("wide")


class ClearanceTest(unittest.TestCase):
    """Clearance resolution: priority, scopes either way round, subscopes."""

    def test_priority_order_first_match_wins(self):
        """The rule with the lowest priority number that matches wins."""
        rules = make(
            [
                rule("Clearance", "General", 2, gap="4mil"),
                rule("Clearance", "Polygon", 1, "InPolygon", "All", gap="6mil"),
            ]
        )
        track = RuleObject("Track", 1, VCC)
        self.assertEqual(rules.clearance(POUR, track), 6 * MIL)

    def test_either_way_round(self):
        """Scope 1 may match the other object and scope 2 the pour."""
        rules = make(
            [
                rule("Clearance", "ViaPoly", 1, "IsVia", "InPolygon", gap="8mil"),
                rule("Clearance", "General", 2, gap="4mil"),
            ]
        )
        self.assertEqual(rules.clearance(POUR, RuleObject("Via", 74, VCC)), 8 * MIL)
        self.assertEqual(rules.clearance(POUR, RuleObject("Track", 1, VCC)), 4 * MIL)

    def test_disabled_rule_ignored(self):
        """Disabled rules do not apply."""
        rules = make(
            [
                rule("Clearance", "Off", 1, gap="20mil", enabled=False),
                rule("Clearance", "On", 2, gap="4mil"),
            ]
        )
        self.assertEqual(rules.clearance(POUR, RuleObject("Track", 1, VCC)), 4 * MIL)

    def test_net_scope(self):
        """DifferentNets does not apply to the same net; ignore_net evaluates as different."""
        rules = make([rule("Clearance", "Diff", 1, gap="4mil")])
        same = RuleObject("Track", 1, GND)
        with self.assertRaises(RuleError):
            rules.clearance(POUR, same)
        self.assertEqual(rules.clearance(POUR, same, ignore_net=True), 4 * MIL)

    def test_same_net_scope(self):
        """SameNet rules only apply to objects of the pour's net."""
        rules = make(
            [
                rule("Clearance", "Same", 1, gap="2mil", net_scope="SameNet"),
                rule("Clearance", "Diff", 2, gap="4mil"),
            ]
        )
        self.assertEqual(rules.clearance(POUR, RuleObject("Track", 1, GND)), 2 * MIL)
        self.assertEqual(rules.clearance(POUR, RuleObject("Track", 1, VCC)), 4 * MIL)

    def test_no_rule_raises(self):
        """No clearance rule for a foreign pair: RuleError, never a silent default."""
        rules = make([rule("Clearance", "OnlyVias", 1, "IsVia", "All", gap="4mil")])
        with self.assertRaises(RuleError):
            rules.clearance(POUR, RuleObject("Track", 1, VCC))

    def test_unevaluable_rule_before_match_raises(self):
        """A rule with an unknown predicate that outranks the match raises RuleError."""
        rules = make(
            [
                rule("Clearance", "Odd", 1, "IsDiffPair", "All", gap="9mil"),
                rule("Clearance", "General", 2, gap="4mil"),
            ]
        )
        with self.assertRaises(RuleError):
            rules.clearance(POUR, RuleObject("Track", 1, VCC))

    def test_unevaluable_rule_after_match_is_harmless(self):
        """A rule that cannot be evaluated but stands after the match does not matter."""
        rules = make(
            [
                rule("Clearance", "General", 1, gap="4mil"),
                rule("Clearance", "Odd", 2, "IsDiffPair", "All", gap="9mil"),
            ]
        )
        self.assertEqual(rules.clearance(POUR, RuleObject("Track", 1, VCC)), 4 * MIL)

    def test_three_valued_or(self):
        """'X Or IsVia' is true for a via even when X cannot be evaluated."""
        rules = make(
            [
                rule("Clearance", "R", 1, "IsDiffPair Or IsVia", "All", gap="7mil"),
                rule("Clearance", "General", 2, gap="4mil"),
            ]
        )
        self.assertEqual(rules.clearance(POUR, RuleObject("Via", 74, VCC)), 7 * MIL)

    def test_unknown_layer_kind_raises(self):
        """Only SameLayer is evaluated; other layer kinds raise when they could apply."""
        rules = make([rule("Clearance", "Adj", 1, gap="4mil", layer_kind="AdjacentLayers")])
        with self.assertRaises(RuleError):
            rules.clearance(POUR, RuleObject("Track", 1, VCC))

    def test_electrical_layers_exclude_multi_layer(self):
        """Built-in 'Electrical Layers' holds signal and plane layers, not Multi-Layer."""
        scope = "InLayerClass('Electrical Layers')"
        rules = make(
            [
                rule("Clearance", "Routing", 1, scope, scope, gap="4mil"),
                rule("Clearance", "Rest", 2, gap="9mil"),
            ]
        )
        self.assertEqual(rules.clearance(POUR, RuleObject("Track", 1, VCC)), 4 * MIL)
        self.assertEqual(rules.clearance(POUR, RuleObject("Via", 74, VCC)), 9 * MIL)
        self.assertEqual(rules.layer_class("Electrical Layers"), SIGNAL | PLANES)

    def test_signal_layers_exclude_multi_layer(self):
        """Built-in 'Signal Layers' holds the signal layers only, not Multi-Layer (vias)."""
        scope = "InLayerClass('Signal Layers')"
        rules = make(
            [
                rule("Clearance", "Routing", 1, scope, scope, gap="4mil"),
                rule("Clearance", "Rest", 2, gap="9mil"),
            ]
        )
        self.assertEqual(rules.clearance(POUR, RuleObject("Track", 1, VCC)), 4 * MIL)
        self.assertEqual(rules.clearance(POUR, RuleObject("Via", 74, VCC)), 9 * MIL)
        self.assertEqual(rules.layer_class("Signal Layers"), SIGNAL)

    def test_no_net_pair_is_not_the_same_net(self):
        """A net-less pour and a net-less object count as different nets (DifferentNets)."""
        rules = make(
            [
                rule("Clearance", "Different", 1, gap="4mil"),
                rule("Clearance", "Any", 2, gap="9mil", net_scope="AnyNet"),
            ]
        )
        pour = RuleObject("Poly", 1, None, in_polygon=True, polygon="NONET_TOP")
        self.assertEqual(rules.clearance(pour, RuleObject("Track", 1, None)), 4 * MIL)
        same = make([rule("Clearance", "Same", 1, gap="4mil", net_scope="SameNet")])
        with self.assertRaises(RuleError):
            same.clearance(pour, RuleObject("Track", 1, None))

    def test_scope_predicates(self):
        """OnLayer, InNet, InNetClass, InNamedPolygon, IsKeepOut, Not."""
        rules = make(
            [
                rule("Clearance", "Layer", 1, "OnLayer('Bottom Layer')", "All", gap="1mil"),
                rule("Clearance", "Net", 2, "InNet('VCC')", "All", gap="2mil"),
                rule("Clearance", "Class", 3, "InNetClass('Signals')", "All", gap="3mil"),
                rule("Clearance", "Keep", 4, "IsKeepOut", "All", gap="5mil"),
                rule("Clearance", "Named", 5, "Not InNamedPolygon('GND_TOP')", "All", gap="6mil"),
                rule("Clearance", "Rest", 6, gap="9mil"),
            ],
            net_classes={"Signals": {"sig"}},
        )
        bottom_pour = RuleObject("Poly", 32, GND, in_polygon=True, polygon="GND_BOT")
        self.assertEqual(rules.clearance(bottom_pour, RuleObject("Track", 32, None)), 1 * MIL)
        self.assertEqual(rules.clearance(POUR, RuleObject("Track", 1, VCC)), 2 * MIL)
        self.assertEqual(rules.clearance(POUR, RuleObject("Track", 1, SIG)), 3 * MIL)
        self.assertEqual(rules.clearance(POUR, RuleObject("Track", 1, None, keepout=True)), 5 * MIL)
        self.assertEqual(rules.clearance(POUR, RuleObject("Track", 1, None)), 6 * MIL)

    def test_object_clearances_override(self):
        """An OBJECTCLEARANCES Poly-Via entry overrides the gap for vias only."""
        pair = SimpleNamespace(object_a_kind="Via", object_b_kind="Poly", clearance="12mil")
        rules = make([rule("Clearance", "General", 1, gap="4mil", object_clearance_pairs=[pair])])
        self.assertEqual(rules.clearance(POUR, RuleObject("Via", 74, VCC)), 12 * MIL)
        self.assertEqual(rules.clearance(POUR, RuleObject("Track", 1, VCC)), 4 * MIL)


class DescribeTest(unittest.TestCase):
    """Refusal messages name nets and layers (regression G8)."""

    def test_no_rule_names_net_and_layer(self):
        """The RuleError says 'net VCC' and 'Top Layer (layer 1)', not net indexes."""
        rules = make([rule("Clearance", "OnlyVias", 1, "IsVia", "InPolygon", gap="8mil")])
        with self.assertRaises(RuleError) as caught:
            rules.clearance(POUR, RuleObject("Pad", 74, VCC))
        text = str(caught.exception)
        self.assertIn("Poly 'GND_TOP' on Top Layer (layer 1) (net GND)", text)
        self.assertIn("Pad on layer 74 (net VCC)", text)

    def test_describe_without_rules(self):
        """Without the rules the indexes stay (used where no rules are at hand)."""
        self.assertEqual(RuleObject("Via", 74, 3).describe(), "Via on layer 74 (net 3)")


class BoardOutlineTest(unittest.TestCase):
    """BoardOutlineClearance rules."""

    def test_absent(self):
        """Without a rule the clearance is None (the pour may reach the edge)."""
        self.assertIsNone(make([]).board_outline_clearance(POUR))

    def test_present(self):
        """A matching rule gives its gap."""
        rules = make([rule("BoardOutlineClearance", "Edge", 1, gap="8mil")])
        self.assertEqual(rules.board_outline_clearance(POUR), 8 * MIL)

    def test_unevaluable_rule_raises(self):
        """A rule whose scope cfx cannot evaluate raises instead of being skipped (E24)."""
        rules = make(
            [
                rule("BoardOutlineClearance", "Odd", 1, "InLayerClass('Unknown')", gap="3mil"),
                rule("BoardOutlineClearance", "Edge", 2, gap="8mil"),
            ]
        )
        with self.assertRaises(RuleError):
            rules.board_outline_clearance(POUR)


class PolygonConnectTest(unittest.TestCase):
    """PolygonConnect resolution with per-kind overrides."""

    def test_relief_with_via_override(self):
        """VIA. settings override the default for vias only."""
        settings = {"DEFAULT": connect(), "VIA": connect(style="Direct", air="", conductor="")}
        rules = make(
            [rule("PolygonConnect", "PC", 1, connect_settings=settings, net_scope="AnyNet")]
        )
        pad = rules.polygon_connect(RuleObject("Pad", 74, GND, pad_type="TH"), POUR)
        self.assertEqual(
            (pad.style, pad.air_gap, pad.conductor, pad.entries, pad.angle),
            ("Relief", 10 * MIL, 10 * MIL, 4, 0.0),
        )
        via = rules.polygon_connect(RuleObject("Via", 74, GND), POUR)
        self.assertEqual(via.style, "Direct")

    def test_smd_override_and_45_degrees(self):
        """SMDPAD. override with two entries at 45 degrees."""
        settings = {
            "DEFAULT": connect(),
            "SMDPAD": connect(entries="2", angle="45 Angle", conductor="8mil"),
        }
        rules = make(
            [rule("PolygonConnect", "PC", 1, connect_settings=settings, net_scope="AnyNet")]
        )
        smd = rules.polygon_connect(RuleObject("Pad", 1, GND, pad_type="SMD"), POUR)
        self.assertEqual((smd.entries, smd.angle, smd.conductor), (2, 45.0, 8 * MIL))

    def test_no_rule_raises(self):
        """No PolygonConnect rule: RuleError."""
        with self.assertRaises(RuleError):
            make([]).polygon_connect(RuleObject("Via", 74, GND), POUR)


class WidthTest(unittest.TestCase):
    """Width rule minimum (neck width from rule)."""

    def test_first_matching_width_rule(self):
        """The first Width rule whose scope matches the polygon gives the minimum."""
        rules = make(
            [
                rule("Width", "Gnd", 1, "InNet('GND')", minimum_width="9.8425mil"),
                rule("Width", "All", 2, minimum_width="4mil"),
            ]
        )
        self.assertEqual(rules.width_minimum(POUR), 98425)
        vcc_pour = RuleObject("Poly", 1, VCC, in_polygon=True, polygon="VCC_TOP")
        self.assertEqual(rules.width_minimum(vcc_pour), 4 * MIL)

    def test_none(self):
        """No matching Width rule: None."""
        rules = make([rule("Width", "Bottom", 1, "OnLayer('Bottom Layer')", minimum_width="5mil")])
        self.assertIsNone(rules.width_minimum(POUR))


class FromDocTest(unittest.TestCase):
    """Building PourRules from an altium-monkey document."""

    def test_layers_and_nets(self):
        """Signal layers and net names come from the document."""
        doc = am.AltiumPcbDoc()
        doc.set_outline_rectangle_mils(0, 0, 100, 100)
        doc.add_net("GND")
        doc.add_track((10, 10), (90, 10), width_mils=10, layer="Top Layer", net="GND")
        rules = PourRules.from_doc(doc)
        self.assertIn(1, rules.signal_layers)
        self.assertIn(32, rules.signal_layers)
        self.assertEqual(rules.net_name(0), "GND")
        self.assertEqual(rules.layer_ids("Top Layer"), {1})


if __name__ == "__main__":
    unittest.main()
