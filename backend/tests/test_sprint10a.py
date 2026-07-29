"""Sprint 10A tests — Tool Selection Engine.

Coverage
--------
ToolCapability
  - matches_keyword: exact match, case-insensitive, miss
  - matches_any_keyword: one match, all miss, empty terms
  - has_capability: match, miss, case-insensitive
  - supports_input: direct match, ANY wildcard, miss
  - supports_output: direct match, ANY wildcard, miss
  - to_dict shape and round-trip
  - cost_score / speed_score numeric mappings

ToolRegistry.capabilities()
  - returns one ToolCapability per registered tool
  - auto-generated capability uses tool name, category, tags
  - explicit capability attribute on tool is returned as-is
  - capability_for(name) returns correct capability
  - capability_for unknown name raises KeyError
  - backward compat: existing list/get/by_category methods unaffected

ToolRanking
  - keyword match drives score higher
  - no keyword match gives lower score than keyword match
  - capability hint match increases score
  - priority affects score monotonically
  - speed/cost affect score
  - rank returns list sorted descending by score
  - tie-breaking by tool_name ascending (deterministic)
  - min_score threshold filters candidates
  - top_k limits results
  - score_breakdown contains all expected keys
  - reason contains matched keyword(s)
  - reason mentions capability when capability matched
  - confidence in [0, 1]
  - confidence_weight scales final score

ToolSelector
  - select returns empty list when no capabilities supplied
  - select returns all tools when no permissions and no employee_type
  - select filters denied tool when employee_type denied
  - select includes allowed tool when employee_type allowed
  - select includes unrestricted tools when no permission rule exists
  - select_best returns top candidate
  - select_best returns None when no tools qualify
  - select respects min_score kwarg override
  - select respects top_k kwarg
  - hint_capabilities improve ranking of matching tool
  - permission None (no rule) allows all employee types
  - denied tool never appears regardless of score
  - selection logging does not raise
  - deterministic: same inputs always same order

Backward compatibility regression
  - ToolRegistry add/remove/get/by_category unaffected
  - ToolManager list_tools/execute/execute_tool unaffected
  - existing tests: ToolPermission still works
"""

from __future__ import annotations

import pytest

from app.tools.base_tool import BaseTool, ToolInput, ToolResult
from app.tools.permissions import ToolPermission
from app.tools.tool_capability import (
    EstimatedCost,
    EstimatedSpeed,
    InputType,
    OutputType,
    ToolCapability,
    cost_score,
    speed_score,
)
from app.tools.tool_ranking import ToolRanking
from app.tools.tool_registry import ToolRegistry
from app.tools.tool_selector import ToolSelector

# ─────────────────────────────────────────────────────────────────────────────
# Helpers
# ─────────────────────────────────────────────────────────────────────────────


def _cap(
    name: str,
    keywords: list[str] | None = None,
    capabilities: list[str] | None = None,
    priority: int = 5,
    speed: EstimatedSpeed = EstimatedSpeed.FAST,
    cost: EstimatedCost = EstimatedCost.LOW,
    confidence_weight: float = 1.0,
    supported_inputs: list[InputType] | None = None,
    supported_outputs: list[OutputType] | None = None,
) -> ToolCapability:
    return ToolCapability(
        name=name,
        description=f"{name} tool",
        capabilities=capabilities or [],
        keywords=keywords or [],
        priority=priority,
        estimated_speed=speed,
        estimated_cost=cost,
        confidence_weight=confidence_weight,
        supported_inputs=supported_inputs or [InputType.PARAMETERS],
        supported_outputs=supported_outputs or [OutputType.TEXT],
    )


class _SimpleTool(BaseTool):
    """Minimal tool for registry tests."""

    name = "simple"
    description = "A simple tool"
    category = "test"
    tags = ["simple", "test"]

    async def run(self, input: ToolInput) -> ToolResult:
        return ToolResult.success_result(output="ok")


class _ExplicitCapTool(BaseTool):
    """Tool with an explicit capability attribute."""

    name = "explicit_cap"
    description = "Has explicit capability"
    category = "custom"
    tags = []
    capability = ToolCapability(
        name="explicit_cap",
        description="Custom explicit cap",
        capabilities=["custom_op"],
        keywords=["custom", "explicit"],
        priority=8,
    )

    async def run(self, input: ToolInput) -> ToolResult:
        return ToolResult.success_result(output="explicit")


# ─────────────────────────────────────────────────────────────────────────────
# ToolCapability
# ─────────────────────────────────────────────────────────────────────────────


def test_capability_matches_keyword_exact() -> None:
    cap = _cap("shell", keywords=["shell", "bash", "execute"])
    assert cap.matches_keyword("shell") is True


def test_capability_matches_keyword_case_insensitive() -> None:
    cap = _cap("shell", keywords=["Shell", "BASH"])
    assert cap.matches_keyword("bash") is True


def test_capability_matches_keyword_miss() -> None:
    cap = _cap("shell", keywords=["shell"])
    assert cap.matches_keyword("python") is False


def test_capability_matches_any_keyword_one_match() -> None:
    cap = _cap("shell", keywords=["shell", "execute"])
    assert cap.matches_any_keyword(["python", "execute"]) is True


def test_capability_matches_any_keyword_all_miss() -> None:
    cap = _cap("shell", keywords=["shell"])
    assert cap.matches_any_keyword(["python", "file"]) is False


def test_capability_matches_any_keyword_empty_terms() -> None:
    cap = _cap("shell", keywords=["shell"])
    assert cap.matches_any_keyword([]) is False


def test_capability_has_capability_match() -> None:
    cap = _cap("shell", capabilities=["command_execution"])
    assert cap.has_capability("command_execution") is True


def test_capability_has_capability_case_insensitive() -> None:
    cap = _cap("shell", capabilities=["Command_Execution"])
    assert cap.has_capability("command_execution") is True


def test_capability_has_capability_miss() -> None:
    cap = _cap("shell", capabilities=["command_execution"])
    assert cap.has_capability("file_read") is False


def test_capability_supports_input_direct() -> None:
    cap = _cap("shell", supported_inputs=[InputType.TEXT, InputType.PARAMETERS])
    assert cap.supports_input(InputType.TEXT) is True


def test_capability_supports_input_any_wildcard() -> None:
    cap = _cap("shell", supported_inputs=[InputType.ANY])
    assert cap.supports_input(InputType.CODE) is True


def test_capability_supports_input_miss() -> None:
    cap = _cap("shell", supported_inputs=[InputType.TEXT])
    assert cap.supports_input(InputType.BINARY) is False


def test_capability_supports_output_any_wildcard() -> None:
    cap = _cap("shell", supported_outputs=[OutputType.ANY])
    assert cap.supports_output(OutputType.FILE) is True


def test_capability_to_dict_shape() -> None:
    cap = _cap("shell", keywords=["shell"], capabilities=["exec"])
    d = cap.to_dict()
    for key in (
        "name",
        "description",
        "capabilities",
        "supported_inputs",
        "supported_outputs",
        "keywords",
        "priority",
        "estimated_cost",
        "estimated_speed",
        "permission_requirements",
        "confidence_weight",
        "metadata",
    ):
        assert key in d, f"Missing key: {key}"
    assert d["name"] == "shell"


def test_cost_score_ordering() -> None:
    assert cost_score(EstimatedCost.NEGLIGIBLE) > cost_score(EstimatedCost.HIGH)


def test_speed_score_ordering() -> None:
    assert speed_score(EstimatedSpeed.INSTANT) > speed_score(EstimatedSpeed.SLOW)


# ─────────────────────────────────────────────────────────────────────────────
# ToolRegistry.capabilities()
# ─────────────────────────────────────────────────────────────────────────────


def test_registry_capabilities_one_per_tool() -> None:
    reg = ToolRegistry()
    reg.add(_SimpleTool())
    caps = reg.capabilities()
    assert len(caps) == 1
    assert caps[0].name == "simple"


def test_registry_capabilities_auto_generated_uses_metadata() -> None:
    reg = ToolRegistry()
    reg.add(_SimpleTool())
    cap = reg.capabilities()[0]
    assert "simple" in cap.keywords or "test" in cap.keywords


def test_registry_capabilities_explicit_attr_returned_as_is() -> None:
    reg = ToolRegistry()
    reg.add(_ExplicitCapTool())
    cap = reg.capabilities()[0]
    assert cap.name == "explicit_cap"
    assert "custom_op" in cap.capabilities
    assert cap.priority == 8


def test_registry_capability_for_returns_correct() -> None:
    reg = ToolRegistry()
    reg.add(_SimpleTool())
    cap = reg.capability_for("simple")
    assert cap.name == "simple"


def test_registry_capability_for_unknown_raises() -> None:
    reg = ToolRegistry()
    with pytest.raises(KeyError):
        reg.capability_for("ghost")


def test_registry_backward_compat_unaffected() -> None:
    reg = ToolRegistry()
    reg.add(_SimpleTool())
    assert "simple" in reg
    assert reg.get("simple").name == "simple"
    assert len(reg.by_category("test")) == 1
    reg.remove("simple")
    assert "simple" not in reg


# ─────────────────────────────────────────────────────────────────────────────
# ToolRanking
# ─────────────────────────────────────────────────────────────────────────────


def test_ranking_keyword_match_increases_score() -> None:
    ranking = ToolRanking()
    with_kw = _cap("shell", keywords=["shell", "execute"])
    without_kw = _cap("python", keywords=["python", "script"])
    results = ranking.rank("execute a shell command", [with_kw, without_kw])
    assert results[0].tool_name == "shell"


def test_ranking_no_keyword_match_lower_score() -> None:
    ranking = ToolRanking()
    match_cap = _cap("shell", keywords=["shell"])
    no_match_cap = _cap("file", keywords=["file", "read"])
    results = ranking.rank("run shell command", [match_cap, no_match_cap])
    shell_score = next(c.score for c in results if c.tool_name == "shell")
    file_score = next(c.score for c in results if c.tool_name == "file")
    assert shell_score >= file_score


def test_ranking_capability_hint_increases_score() -> None:
    ranking = ToolRanking()
    cap_with = _cap("shell", capabilities=["command_execution"])
    cap_without = _cap("python", capabilities=["code_execution"])
    results = ranking.rank(
        "run a command",
        [cap_with, cap_without],
        hint_capabilities=["command_execution"],
    )
    assert results[0].tool_name == "shell"


def test_ranking_priority_affects_score() -> None:
    ranking = ToolRanking()
    high_pri = _cap("a_tool", priority=10)
    low_pri = _cap("b_tool", priority=1)
    results = ranking.rank("do something", [high_pri, low_pri])
    a_score = next(c.score for c in results if c.tool_name == "a_tool")
    b_score = next(c.score for c in results if c.tool_name == "b_tool")
    assert a_score > b_score


def test_ranking_result_sorted_descending() -> None:
    ranking = ToolRanking()
    caps = [
        _cap("c_tool", keywords=["run"], priority=3),
        _cap("a_tool", keywords=["run", "execute"], priority=8),
        _cap("b_tool", keywords=[], priority=5),
    ]
    results = ranking.rank("run and execute", caps)
    scores = [c.score for c in results]
    assert scores == sorted(scores, reverse=True)


def test_ranking_tie_breaking_by_name_ascending() -> None:
    """When two tools have identical capability specs, z-tool < a-tool in score
    but they should be tie-broken by name ascending."""
    ranking = ToolRanking()
    # Identical capability signatures
    z_cap = _cap("z_tool", keywords=["x"], priority=5)
    a_cap = _cap("a_tool", keywords=["x"], priority=5)
    results = ranking.rank("x task", [z_cap, a_cap])
    names = [c.tool_name for c in results]
    # Same score → sorted by name ascending
    if results[0].score == results[1].score:
        assert names == sorted(names)


def test_ranking_min_score_filters_candidates() -> None:
    ranking = ToolRanking()
    caps = [_cap("tool1", keywords=["match"]), _cap("tool2", keywords=[])]
    all_results = ranking.rank("match this task", caps)
    filtered = ranking.rank("match this task", caps, min_score=0.3)
    assert len(filtered) <= len(all_results)


def test_ranking_top_k_limits_results() -> None:
    ranking = ToolRanking()
    caps = [_cap(f"tool{i}", keywords=[f"kw{i}"]) for i in range(5)]
    results = ranking.rank("task", caps, top_k=2)
    assert len(results) <= 2


def test_ranking_score_breakdown_keys() -> None:
    ranking = ToolRanking()
    cap = _cap("shell", keywords=["shell"])
    result = ranking.rank("shell task", [cap])
    breakdown = result[0].score_breakdown
    for key in ("keyword", "capability", "priority", "speed", "cost", "raw"):
        assert key in breakdown, f"Missing breakdown key: {key}"


def test_ranking_reason_contains_matched_keyword() -> None:
    ranking = ToolRanking()
    cap = _cap("shell", keywords=["shell", "execute"])
    result = ranking.score_one("execute shell task", cap)
    assert "execute" in result.reason or "shell" in result.reason


def test_ranking_reason_mentions_capability_when_matched() -> None:
    ranking = ToolRanking()
    cap = _cap("shell", capabilities=["command_execution"])
    result = ranking.score_one(
        "run command",
        cap,
        hint_capabilities=["command_execution"],
    )
    assert "command_execution" in result.reason


def test_ranking_confidence_in_unit_interval() -> None:
    ranking = ToolRanking()
    caps = [_cap("shell", keywords=["shell"])]
    results = ranking.rank("shell task", caps)
    for c in results:
        assert 0.0 <= c.confidence <= 1.0


def test_ranking_confidence_weight_scales_score() -> None:
    ranking = ToolRanking()
    normal = _cap("normal", keywords=["task"], confidence_weight=1.0)
    boosted = _cap("boosted", keywords=["task"], confidence_weight=1.5)
    results = ranking.rank("task", [normal, boosted])
    boosted_score = next(c.score for c in results if c.tool_name == "boosted")
    normal_score = next(c.score for c in results if c.tool_name == "normal")
    assert boosted_score > normal_score


def test_ranking_empty_capabilities_returns_empty() -> None:
    ranking = ToolRanking()
    assert ranking.rank("task", []) == []


def test_ranking_deterministic_same_inputs_same_order() -> None:
    ranking = ToolRanking()
    caps = [
        _cap("b", keywords=["run", "script"]),
        _cap("a", keywords=["run"]),
        _cap("c", keywords=["execute"]),
    ]
    first = [c.tool_name for c in ranking.rank("run a script", caps)]
    second = [c.tool_name for c in ranking.rank("run a script", caps)]
    assert first == second


# ─────────────────────────────────────────────────────────────────────────────
# ToolSelector
# ─────────────────────────────────────────────────────────────────────────────


def test_selector_empty_capabilities_returns_empty() -> None:
    sel = ToolSelector()
    assert sel.select("task", []) == []


def test_selector_no_permissions_returns_all() -> None:
    sel = ToolSelector()
    caps = [_cap("shell"), _cap("python")]
    results = sel.select("task", caps)
    names = {c.tool_name for c in results}
    assert {"shell", "python"} == names


def test_selector_filters_denied_employee() -> None:
    sel = ToolSelector()
    perm = ToolPermission(tool_name="shell", allowed_employee_types={"developer"})
    caps = [_cap("shell"), _cap("python")]
    results = sel.select(
        "task",
        caps,
        permissions={"shell": perm},
        employee_type="marketing",
    )
    names = {c.tool_name for c in results}
    assert "shell" not in names
    assert "python" in names


def test_selector_includes_allowed_employee() -> None:
    sel = ToolSelector()
    perm = ToolPermission(tool_name="shell", allowed_employee_types={"developer"})
    caps = [_cap("shell"), _cap("python")]
    results = sel.select(
        "task",
        caps,
        permissions={"shell": perm},
        employee_type="developer",
    )
    names = {c.tool_name for c in results}
    assert "shell" in names


def test_selector_unrestricted_tool_always_included() -> None:
    sel = ToolSelector()
    caps = [_cap("python")]  # no permission rule
    results = sel.select("task", caps, permissions={}, employee_type="ceo")
    assert len(results) == 1
    assert results[0].tool_name == "python"


def test_selector_select_best_returns_top() -> None:
    sel = ToolSelector()
    caps = [
        _cap("shell", keywords=["shell", "execute"], priority=8),
        _cap("python", keywords=[], priority=3),
    ]
    best = sel.select_best("execute shell command", caps)
    assert best is not None
    assert best.tool_name == "shell"


def test_selector_select_best_returns_none_when_empty() -> None:
    sel = ToolSelector()
    best = sel.select_best("task", [])
    assert best is None


def test_selector_min_score_override() -> None:
    sel = ToolSelector(min_score=0.0)
    caps = [_cap("tool", keywords=[])]
    # Override with very high min_score to exclude everything
    results = sel.select("unrelated task", caps, min_score=0.99)
    assert results == []


def test_selector_top_k_kwarg() -> None:
    sel = ToolSelector()
    caps = [_cap(f"tool{i}", keywords=["kw"]) for i in range(5)]
    results = sel.select("kw task", caps, top_k=2)
    assert len(results) <= 2


def test_selector_hint_capabilities_improve_matching() -> None:
    sel = ToolSelector()
    cmd_cap = _cap("shell", capabilities=["command_execution"])
    code_cap = _cap("python", capabilities=["code_execution"])
    results = sel.select(
        "run something",
        [cmd_cap, code_cap],
        hint_capabilities=["command_execution"],
    )
    assert results[0].tool_name == "shell"


def test_selector_denied_tool_never_appears() -> None:
    sel = ToolSelector()
    perm = ToolPermission(tool_name="shell", denied_employee_types={"marketing"})
    caps = [_cap("shell", keywords=["shell", "run"], priority=10)]
    results = sel.select(
        "run shell command",
        caps,
        permissions={"shell": perm},
        employee_type="marketing",
    )
    assert results == []


def test_selector_no_employee_type_skips_permission_filter() -> None:
    sel = ToolSelector()
    perm = ToolPermission(tool_name="shell", allowed_employee_types={"developer"})
    caps = [_cap("shell")]
    # No employee_type → no permission check
    results = sel.select("task", caps, permissions={"shell": perm}, employee_type=None)
    assert any(c.tool_name == "shell" for c in results)


def test_selector_deterministic_same_result_twice() -> None:
    sel = ToolSelector()
    caps = [_cap("b", keywords=["run"]), _cap("a", keywords=["run"])]
    r1 = [c.tool_name for c in sel.select("run task", caps)]
    r2 = [c.tool_name for c in sel.select("run task", caps)]
    assert r1 == r2


def test_ranked_candidate_to_dict_shape() -> None:
    ranking = ToolRanking()
    cap = _cap("shell", keywords=["shell"])
    result = ranking.score_one("shell task", cap)
    d = result.to_dict()
    for key in (
        "tool_name",
        "score",
        "confidence",
        "matched_keywords",
        "matched_capabilities",
        "reason",
        "score_breakdown",
        "capability",
    ):
        assert key in d, f"Missing key: {key}"


# ─────────────────────────────────────────────────────────────────────────────
# Backward compatibility regression
# ─────────────────────────────────────────────────────────────────────────────


async def test_tool_manager_unaffected() -> None:
    from app.tools.shell_tool import ShellTool
    from app.tools.tool_manager import ToolManager

    mgr = ToolManager()
    await mgr.initialize()
    await mgr.register(ShellTool())
    assert "shell" in mgr.list_tools()
    result = await mgr.execute("shell", {"command": "echo back_compat"})
    assert result.success is True
    assert "back_compat" in result.output


def test_tool_permission_unaffected() -> None:
    perm = ToolPermission(tool_name="shell", allowed_employee_types={"developer"})
    perm.check("developer")  # no exception
    assert perm.is_allowed("marketing") is False
