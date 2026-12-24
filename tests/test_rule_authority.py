"""Auto-merged change sets only gain steward authority from rules that explicitly grant it."""

from context_core.change_service import _rule_authority
from context_core.models import Principal
from context_core.versioning import ChangeItem, ChangeSet, load_rules

RULES = load_rules()
ANALYST = Principal(user_id="analyst@example.test", display_name="Analyst", email="analyst@example.test",
                    groups=frozenset({"unit:meridian-dl"}))


def _cs(*rule_ids: str) -> ChangeSet:
    items = [ChangeItem.model_construct(rule_id=r, steward_groups=["unit:meridian-dl:stewards"]) for r in rule_ids]
    return ChangeSet.model_construct(items=items, rule_ids=list(rule_ids), approval="auto")


def test_corroborated_team_fact_is_applied_with_team_steward_authority():
    merged_as = _rule_authority(ANALYST, _cs("harness-team-corroborated"), RULES)
    assert "unit:meridian-dl:stewards" in merged_as.groups


def test_low_risk_agent_proposal_runs_as_the_author():
    merged_as = _rule_authority(ANALYST, _cs("agent-proposal-low-risk"), RULES)
    assert merged_as.groups == ANALYST.groups


def test_mixed_change_set_with_a_non_granting_item_runs_as_the_author():
    merged_as = _rule_authority(ANALYST, _cs("harness-team-corroborated", "low-risk-claim"), RULES)
    assert merged_as.groups == ANALYST.groups


def test_unknown_rule_never_grants():
    assert _rule_authority(ANALYST, _cs("no-such-rule"), RULES).groups == ANALYST.groups
