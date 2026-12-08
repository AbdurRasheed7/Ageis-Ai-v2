from __future__ import annotations

import pytest

from aegisai.domain.enums import (
    ActionEvent,
    ActionState,
    ApprovalEvent,
    ApprovalState,
    DecisionApplicability,
    DecisionEvent,
    ExecutionEvent,
    ExecutionState,
    TaskEvent,
    TaskState,
)
from aegisai.domain.state_machines import (
    InvalidTransitionError,
    transition_action,
    transition_approval,
    transition_decision,
    transition_execution,
    transition_task,
)


def test_authorized_action_reaches_success() -> None:
    state = transition_action(ActionState.PROPOSED, ActionEvent.EVALUATE)
    state = transition_action(state, ActionEvent.AUTHORIZE)
    state = transition_action(state, ActionEvent.CREATE_EXECUTION_ATTEMPT)
    state = transition_action(state, ActionEvent.CLAIM_EXECUTION)
    assert transition_action(state, ActionEvent.COMPLETE_SUCCESS) == ActionState.SUCCEEDED


def test_deferred_action_is_explicit_and_not_executable() -> None:
    state = transition_action(ActionState.PROPOSED, ActionEvent.EVALUATE)
    assert transition_action(state, ActionEvent.DEFER) == ActionState.DEFERRED
    with pytest.raises(InvalidTransitionError):
        transition_action(ActionState.DEFERRED, ActionEvent.CREATE_EXECUTION_ATTEMPT)
    assert transition_action(ActionState.DEFERRED, ActionEvent.CLARIFY) == ActionState.PROPOSED
    assert transition_action(ActionState.DEFERRED, ActionEvent.RE_EVALUATE) == ActionState.EVALUATED
    assert transition_action(ActionState.DEFERRED, ActionEvent.CANCEL) == ActionState.CANCELLED
    assert transition_action(ActionState.DEFERRED, ActionEvent.EXPIRE) == ActionState.EXPIRED


def test_approval_has_one_terminal_decision() -> None:
    state = transition_approval(ApprovalState.PENDING, ApprovalEvent.APPROVE)
    assert state == ApprovalState.APPROVED
    with pytest.raises(InvalidTransitionError):
        transition_approval(state, ApprovalEvent.DENY)


def test_decision_is_consumed_once_and_cannot_be_reused() -> None:
    state = transition_decision(DecisionApplicability.CREATED, DecisionEvent.MAKE_APPLICABLE)
    state = transition_decision(state, DecisionEvent.CONSUME)
    assert state == DecisionApplicability.CONSUMED
    with pytest.raises(InvalidTransitionError):
        transition_decision(state, DecisionEvent.CONSUME)


def test_unknown_execution_can_only_be_resolved_by_reconciliation() -> None:
    state = transition_execution(ExecutionState.NOT_STARTED, ExecutionEvent.CLAIM)
    state = transition_execution(state, ExecutionEvent.UNKNOWN)
    assert state == ExecutionState.OUTCOME_UNKNOWN
    assert transition_execution(state, ExecutionEvent.RECONCILE_SUCCEEDED) == ExecutionState.SUCCEEDED
    with pytest.raises(InvalidTransitionError):
        transition_execution(ExecutionState.OUTCOME_UNKNOWN, ExecutionEvent.CLAIM)


def test_terminal_action_states_cannot_be_reopened() -> None:
    terminal_states = (
        ActionState.DENIED,
        ActionState.CANCELLED,
        ActionState.EXPIRED,
        ActionState.INVALIDATED,
        ActionState.SUCCEEDED,
        ActionState.FAILED,
        ActionState.OUTCOME_UNKNOWN,
    )
    for state in terminal_states:
        with pytest.raises(InvalidTransitionError):
            transition_action(state, ActionEvent.CLAIM_EXECUTION)


def test_task_terminal_states_cannot_be_reactivated() -> None:
    for event, terminal in (
        (TaskEvent.EXPIRE, TaskState.EXPIRED),
        (TaskEvent.CANCEL, TaskState.CANCELLED),
        (TaskEvent.COMPLETE, TaskState.COMPLETED),
    ):
        assert transition_task(TaskState.ACTIVE, event) == terminal
        with pytest.raises(InvalidTransitionError):
            transition_task(terminal, event)
