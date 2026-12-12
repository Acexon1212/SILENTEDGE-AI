"""Configurable, research-only rule evaluation over closed-candle analysis.

The builder supports nested ALL/ANY condition groups for indicators and
confirmed structure events. It never fetches prices or submits orders.
"""
from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from math import isfinite
from typing import TypeAlias

SUPPORTED_TIMEFRAMES = frozenset({"4h", "1h", "15m", "5m"})
INDICATOR_FIELDS = frozenset({
    "latest_close", "ema_20", "ema_50", "ema_200", "rsi",
    "macd_histogram", "roc", "atr", "average_range",
    "bollinger_width", "relative_volume", "session_vwap", "direction",
})
COMPARISON_OPERATORS = frozenset({"gt", "gte", "lt", "lte", "eq", "ne"})
STRUCTURE_EVENTS = frozenset({
    "BOS", "CHOCH", "LIQUIDITY_SWEEP", "DISPLACEMENT",
})
STRUCTURE_OPERATORS = frozenset({"present", "absent"})
DIRECTIONS = frozenset({"BUY", "SELL"})


def _require_mapping(value: object, label: str) -> Mapping:
    if not isinstance(value, Mapping):
        raise TypeError(f"{label} must be an object")
    return value


def _check_keys(value: Mapping, allowed: set[str], label: str) -> None:
    unknown = set(value) - allowed
    if unknown:
        raise ValueError(f"{label} has unsupported fields: {', '.join(sorted(unknown))}")


@dataclass(frozen=True)
class RuleCondition:
    """One numeric indicator comparison or one confirmed structure-event check."""

    source: str
    timeframe: str
    operator: str
    field: str | None = None
    value: float | None = None
    event: str | None = None
    direction: str | None = None

    def __post_init__(self) -> None:
        if not all(isinstance(item, str) for item in (self.source, self.timeframe, self.operator)):
            raise ValueError("Condition source, timeframe and operator must be strings")
        if self.timeframe not in SUPPORTED_TIMEFRAMES:
            raise ValueError(f"Unsupported timeframe: {self.timeframe}")
        if self.source == "indicator":
            if self.field not in INDICATOR_FIELDS:
                raise ValueError(f"Unsupported indicator field: {self.field}")
            if self.operator not in COMPARISON_OPERATORS:
                raise ValueError(f"Unsupported comparison operator: {self.operator}")
            if (
                not isinstance(self.value, (int, float))
                or isinstance(self.value, bool)
                or not isfinite(float(self.value))
            ):
                raise ValueError("Indicator conditions require a finite numeric value")
            if self.event is not None or self.direction is not None:
                raise ValueError("Indicator conditions cannot contain structure-event fields")
        elif self.source == "structure_event":
            if self.event not in STRUCTURE_EVENTS:
                raise ValueError(f"Unsupported structure event: {self.event}")
            if self.direction not in {"BULLISH", "BEARISH"}:
                raise ValueError("Structure-event direction must be BULLISH or BEARISH")
            if self.operator not in STRUCTURE_OPERATORS:
                raise ValueError("Structure-event operator must be present or absent")
            if self.field is not None or self.value is not None:
                raise ValueError("Structure-event conditions cannot contain indicator fields")
        else:
            raise ValueError("Condition source must be indicator or structure_event")

    @classmethod
    def from_mapping(cls, raw: Mapping) -> RuleCondition:
        data = _require_mapping(raw, "condition")
        _check_keys(
            data,
            {"source", "timeframe", "operator", "field", "value", "event", "direction"},
            "condition",
        )
        required = {"source", "timeframe", "operator"}
        missing = required - set(data)
        if missing:
            raise ValueError(f"Condition is missing: {', '.join(sorted(missing))}")
        return cls(**dict(data))

    def to_dict(self) -> dict:
        payload = {
            "source": self.source,
            "timeframe": self.timeframe,
            "operator": self.operator,
        }
        for key in ("field", "value", "event", "direction"):
            value = getattr(self, key)
            if value is not None:
                payload[key] = value
        return payload


@dataclass(frozen=True)
class RuleGroup:
    """A nested group that combines child conditions with ALL or ANY logic."""

    logic: str
    conditions: tuple[RuleNode, ...]

    def __post_init__(self) -> None:
        if self.logic not in {"ALL", "ANY"}:
            raise ValueError("Rule-group logic must be ALL or ANY")
        if not isinstance(self.conditions, tuple) or not self.conditions:
            raise ValueError("Rule groups must contain a non-empty tuple of conditions")
        if not all(isinstance(item, (RuleCondition, RuleGroup)) for item in self.conditions):
            raise ValueError("Rule groups may contain only conditions or nested groups")

    @classmethod
    def from_mapping(cls, raw: Mapping) -> RuleGroup:
        data = _require_mapping(raw, "rule group")
        _check_keys(data, {"logic", "conditions"}, "rule group")
        if set(data) != {"logic", "conditions"}:
            raise ValueError("Rule groups require logic and conditions")
        children = data["conditions"]
        if not isinstance(children, (list, tuple)) or not children:
            raise ValueError("Rule-group conditions must be a non-empty array")
        parsed: list[RuleNode] = []
        for child in children:
            child_data = _require_mapping(child, "rule-group child")
            if "logic" in child_data:
                parsed.append(cls.from_mapping(child_data))
            else:
                parsed.append(RuleCondition.from_mapping(child_data))
        return cls(logic=data["logic"], conditions=tuple(parsed))

    def to_dict(self) -> dict:
        return {
            "logic": self.logic,
            "conditions": [
                child.to_dict() for child in self.conditions
            ],
        }


RuleNode: TypeAlias = RuleCondition | RuleGroup


@dataclass(frozen=True)
class SignalRule:
    rule_id: str
    name: str
    direction: str
    group: RuleGroup

    def __post_init__(self) -> None:
        if not isinstance(self.rule_id, str) or not self.rule_id.strip():
            raise ValueError("Rule id must be a non-empty string")
        if not isinstance(self.name, str) or not self.name.strip():
            raise ValueError("Rule name must be a non-empty string")
        if not isinstance(self.direction, str) or self.direction not in DIRECTIONS:
            raise ValueError("Rule direction must be BUY or SELL")
        if not isinstance(self.group, RuleGroup):
            raise ValueError("Signal rule requires a valid rule group")

    @classmethod
    def from_mapping(cls, raw: Mapping) -> SignalRule:
        data = _require_mapping(raw, "signal rule")
        _check_keys(data, {"id", "name", "direction", "group"}, "signal rule")
        if set(data) != {"id", "name", "direction", "group"}:
            raise ValueError("Signal rules require id, name, direction and group")
        return cls(
            rule_id=data["id"],
            name=data["name"],
            direction=data["direction"],
            group=RuleGroup.from_mapping(data["group"]),
        )

    def to_dict(self) -> dict:
        return {
            "id": self.rule_id,
            "name": self.name,
            "direction": self.direction,
            "group": self.group.to_dict(),
        }


@dataclass(frozen=True)
class SignalBuilderConfig:
    """Versioned, serializable collection of independent BUY/SELL rules."""

    rules: tuple[SignalRule, ...]
    name: str = "Custom research rules"
    version: int = 1

    def __post_init__(self) -> None:
        if not isinstance(self.version, int) or isinstance(self.version, bool) or self.version != 1:
            raise ValueError("Only integer Signal Builder config version 1 is supported")
        if not isinstance(self.name, str) or not self.name.strip():
            raise ValueError("Signal Builder config name must be a non-empty string")
        if not isinstance(self.rules, tuple) or not self.rules:
            raise ValueError("Signal Builder config must contain a non-empty tuple of rules")
        if not all(isinstance(rule, SignalRule) for rule in self.rules):
            raise ValueError("Signal Builder config contains an invalid rule")
        identifiers = [rule.rule_id for rule in self.rules]
        if len(set(identifiers)) != len(identifiers):
            raise ValueError("Signal rule ids must be unique")

    @classmethod
    def from_mapping(cls, raw: Mapping) -> SignalBuilderConfig:
        data = _require_mapping(raw, "Signal Builder config")
        _check_keys(data, {"version", "name", "rules"}, "Signal Builder config")
        if "rules" not in data or not isinstance(data["rules"], (list, tuple)):
            raise ValueError("Signal Builder config requires a rules array")
        return cls(
            version=data.get("version", 1),
            name=data.get("name", "Custom research rules"),
            rules=tuple(SignalRule.from_mapping(rule) for rule in data["rules"]),
        )

    def to_dict(self) -> dict:
        return {
            "version": self.version,
            "name": self.name,
            "rules": [rule.to_dict() for rule in self.rules],
        }


@dataclass(frozen=True)
class ConditionTrace:
    path: str
    source: str
    timeframe: str
    expression: str
    observed: float | str | None
    matched: bool
    status: str


@dataclass(frozen=True)
class GroupTrace:
    path: str
    logic: str
    matched: bool
    children: tuple[ConditionTrace | GroupTrace, ...]


@dataclass(frozen=True)
class RuleTrace:
    rule_id: str
    name: str
    direction: str
    matched: bool
    group: GroupTrace


@dataclass(frozen=True)
class SignalBuilderDecision:
    action: str
    matched_rule_ids: tuple[str, ...]
    traces: tuple[RuleTrace, ...]
    reasons: tuple[str, ...]
    note: str = "Research-only rule evaluation. No order has been placed."


def _compare(observed: float, operator: str, expected: float) -> bool:
    if operator == "gt":
        return observed > expected
    if operator == "gte":
        return observed >= expected
    if operator == "lt":
        return observed < expected
    if operator == "lte":
        return observed <= expected
    if operator == "eq":
        return observed == expected
    return observed != expected


def _evaluate_condition(condition: RuleCondition, analysis: object, path: str) -> ConditionTrace:
    if condition.source == "indicator":
        timeframe = analysis.timeframes.get(condition.timeframe)
        observed = getattr(timeframe, condition.field, None) if timeframe is not None else None
        if (
            observed is None
            or isinstance(observed, bool)
            or not isinstance(observed, (int, float))
            or not isfinite(float(observed))
        ):
            return ConditionTrace(
                path, condition.source, condition.timeframe,
                f"{condition.field} {condition.operator} {condition.value}",
                None, False, "UNAVAILABLE",
            )
        matched = _compare(float(observed), condition.operator, float(condition.value))
        return ConditionTrace(
            path, condition.source, condition.timeframe,
            f"{condition.field} {condition.operator} {condition.value}",
            float(observed), matched, "MATCH" if matched else "NO_MATCH",
        )

    structure = getattr(analysis, f"structure_{condition.timeframe}", None)
    events = getattr(structure, "events", ()) if structure is not None else ()
    present = any(
        event.kind == condition.event and event.direction == condition.direction
        for event in events
    )
    matched = present if condition.operator == "present" else not present
    return ConditionTrace(
        path, condition.source, condition.timeframe,
        f"{condition.event}:{condition.direction} {condition.operator}",
        "PRESENT" if present else "ABSENT", matched, "MATCH" if matched else "NO_MATCH",
    )


def _evaluate_group(group: RuleGroup, analysis: object, path: str) -> GroupTrace:
    children: list[ConditionTrace | GroupTrace] = []
    for index, child in enumerate(group.conditions):
        child_path = f"{path}.{index + 1}"
        if isinstance(child, RuleGroup):
            children.append(_evaluate_group(child, analysis, child_path))
        else:
            children.append(_evaluate_condition(child, analysis, child_path))
    outcomes = [child.matched for child in children]
    matched = all(outcomes) if group.logic == "ALL" else any(outcomes)
    return GroupTrace(path, group.logic, matched, tuple(children))


def evaluate_signal_builder(
    analysis: object, config: SignalBuilderConfig
) -> SignalBuilderDecision:
    """Evaluate every configured rule on one closed-candle MarketAnalysis.

    Conflicting BUY and SELL matches deliberately return WAIT. Missing
    indicator values are UNAVAILABLE and never count as a match.
    """
    traces = tuple(
        RuleTrace(
            rule_id=rule.rule_id,
            name=rule.name,
            direction=rule.direction,
            matched=(group_trace := _evaluate_group(rule.group, analysis, rule.rule_id)).matched,
            group=group_trace,
        )
        for rule in config.rules
    )
    matched = tuple(trace for trace in traces if trace.matched)
    directions = {trace.direction for trace in matched}
    if not matched:
        return SignalBuilderDecision(
            "WAIT", (), traces, ("WAIT: no configured rule matched",)
        )
    if len(directions) > 1:
        return SignalBuilderDecision(
            "WAIT",
            tuple(trace.rule_id for trace in matched),
            traces,
            ("WAIT: conflicting BUY and SELL rules matched",),
        )
    direction = next(iter(directions))
    return SignalBuilderDecision(
        direction,
        tuple(trace.rule_id for trace in matched),
        traces,
        (f"MATCH: {len(matched)} {direction} rule(s)",),
    )
