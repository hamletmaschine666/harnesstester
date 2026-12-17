"""Design §5.3: every op is idempotent and replaying ops is deterministic (hypothesis)."""

from __future__ import annotations

from hypothesis import given
from hypothesis import strategies as st

from harnesstester.tui.core.frozen import FrozenDict
from harnesstester.tui.core.model import AgentDraft, Draft, EvaluatorDraft
from harnesstester.tui.core.ops import (
    SCALAR_FIELDS,
    LoadDraft,
    Op,
    SetAgents,
    SetEvaluators,
    SetEvaluatorSettings,
    SetField,
    apply,
    apply_all,
)

words = st.text("abcxyz-", min_size=1, max_size=6)
settings = st.dictionaries(words, st.one_of(words, st.integers(0, 9)), max_size=3).map(FrozenDict)
agents = st.builds(AgentDraft, words, words, settings, st.tuples(words))
evaluators = st.builds(
    EvaluatorDraft,
    st.sampled_from(["build_test", "arch_judge", "fake"]),
    st.one_of(st.none(), words),
    settings,
)
text_fields = sorted(SCALAR_FIELDS - {"repeats", "concurrency", "timeout_minutes"})
set_text = st.builds(SetField, st.sampled_from(text_fields), st.one_of(st.none(), words))
set_count = st.builds(
    SetField,
    st.sampled_from(["repeats", "concurrency", "timeout_minutes"]),
    st.one_of(st.none(), st.integers(1, 9)),
)
drafts = st.builds(
    Draft,
    name=st.one_of(st.none(), words),
    agents=st.lists(agents, max_size=3).map(tuple),
    repeats=st.one_of(st.none(), st.integers(1, 5)),
    evaluators=st.lists(evaluators, max_size=3).map(tuple),
)
ops: st.SearchStrategy[Op] = st.one_of(
    set_text,
    set_count,
    st.builds(SetAgents, st.lists(agents, max_size=3).map(tuple)),
    st.builds(SetEvaluators, st.lists(evaluators, max_size=3).map(tuple)),
    st.builds(
        SetEvaluatorSettings, st.sampled_from(["build_test", "arch_judge", "fake", "x"]), settings
    ),
    st.builds(LoadDraft, drafts),
)


@given(drafts, ops)
def test_every_op_is_idempotent(draft: Draft, op: Op) -> None:
    once = apply(draft, op)
    assert apply(once, op) == once


@given(drafts, st.lists(ops, max_size=8))
def test_replaying_ops_is_deterministic(draft: Draft, sequence: list[Op]) -> None:
    assert apply_all(draft, tuple(sequence)) == apply_all(draft, tuple(sequence))


@given(drafts, ops)
def test_ops_never_change_their_input(draft: Draft, op: Op) -> None:
    before = repr(draft)
    apply(draft, op)
    assert repr(draft) == before
