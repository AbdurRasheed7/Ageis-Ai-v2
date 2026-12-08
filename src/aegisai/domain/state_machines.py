from __future__ import annotations

from enum import Enum
from collections.abc import Mapping
from typing import TypeVar

from .enums import (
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


class InvalidTransitionError(ValueError):
    """Raised when a lifecycle transition is not allowed by the domain contract."""


TState = TypeVar("TState", bound=Enum)
TEvent = TypeVar("TEvent", bound=Enum)


_ACTION_TRANSITIONS: dict[tuple[ActionState, ActionEvent], ActionState] = {
    (ActionState.PROPOSED, ActionEvent.EVALUATE): ActionState.EVALUATED,
    (ActionState.EVALUATED, ActionEvent.DENY): ActionState.DENIED,
    (ActionState.EVALUATED, ActionEvent.DEFER): ActionState.DEFERRED,
    (ActionState.EVALUATED, ActionEvent.REQUIRE_APPROVAL): ActionState.PENDING_APPROVAL,
    (ActionState.EVALUATED, ActionEvent.AUTHORIZE): ActionState.AUTHORIZED,
    (ActionState.DEFERRED, ActionEvent.CLARIFY): ActionState.PROPOSED,
    (ActionState.DEFERRED, ActionEvent.RE_EVALUATE): ActionState.EVALUATED,
    (ActionState.DEFERRED, ActionEvent.CANCEL): ActionState.CANCELLED,
    (ActionState.DEFERRED, ActionEvent.EXPIRE): ActionState.EXPIRED,
    (ActionState.PENDING_APPROVAL, ActionEvent.CANCEL): ActionState.CANCELLED,
    (ActionState.PENDING_APPROVAL, ActionEvent.EXPIRE): ActionState.EXPIRED,
    (ActionState.PENDING_APPROVAL, ActionEvent.INVALIDATE): ActionState.INVALIDATED,
    (ActionState.PENDING_APPROVAL, ActionEvent.AUTHORIZE): ActionState.AUTHORIZED,
    (ActionState.AUTHORIZED, ActionEvent.CREATE_EXECUTION_ATTEMPT): ActionState.EXECUTION_PENDING,
    (ActionState.EXECUTION_PENDING, ActionEvent.CLAIM_EXECUTION): ActionState.EXECUTING,
    (ActionState.EXECUTING, ActionEvent.COMPLETE_SUCCESS): ActionState.SUCCEEDED,
    (ActionState.EXECUTING, ActionEvent.COMPLETE_FAILURE): ActionState.FAILED,
    (ActionState.EXECUTING, ActionEvent.COMPLETE_UNKNOWN): ActionState.OUTCOME_UNKNOWN,
}

_DECISION_TRANSITIONS: dict[tuple[DecisionApplicability, DecisionEvent], DecisionApplicability] = {
    (DecisionApplicability.CREATED, DecisionEvent.MAKE_APPLICABLE): DecisionApplicability.APPLICABLE,
    (DecisionApplicability.APPLICABLE, DecisionEvent.CONSUME): DecisionApplicability.CONSUMED,
    (DecisionApplicability.APPLICABLE, DecisionEvent.EXPIRE): DecisionApplicability.EXPIRED,
    (DecisionApplicability.APPLICABLE, DecisionEvent.INVALIDATE): DecisionApplicability.INVALIDATED,
    (DecisionApplicability.APPLICABLE, DecisionEvent.SUPERSEDE): DecisionApplicability.SUPERSEDED,
}

_APPROVAL_TRANSITIONS: dict[tuple[ApprovalState, ApprovalEvent], ApprovalState] = {
    (ApprovalState.PENDING, ApprovalEvent.APPROVE): ApprovalState.APPROVED,
    (ApprovalState.PENDING, ApprovalEvent.DENY): ApprovalState.DENIED,
    (ApprovalState.PENDING, ApprovalEvent.EXPIRE): ApprovalState.EXPIRED,
    (ApprovalState.PENDING, ApprovalEvent.CANCEL): ApprovalState.CANCELLED,
    (ApprovalState.PENDING, ApprovalEvent.INVALIDATE): ApprovalState.INVALIDATED,
}

_EXECUTION_TRANSITIONS: dict[tuple[ExecutionState, ExecutionEvent], ExecutionState] = {
    (ExecutionState.NOT_STARTED, ExecutionEvent.CLAIM): ExecutionState.EXECUTING,
    (ExecutionState.EXECUTING, ExecutionEvent.SUCCEED): ExecutionState.SUCCEEDED,
    (ExecutionState.EXECUTING, ExecutionEvent.FAIL): ExecutionState.FAILED,
    (ExecutionState.EXECUTING, ExecutionEvent.UNKNOWN): ExecutionState.OUTCOME_UNKNOWN,
    (ExecutionState.OUTCOME_UNKNOWN, ExecutionEvent.RECONCILE_SUCCEEDED): ExecutionState.SUCCEEDED,
    (ExecutionState.OUTCOME_UNKNOWN, ExecutionEvent.RECONCILE_FAILED): ExecutionState.FAILED,
}

_TASK_TRANSITIONS: dict[tuple[TaskState, TaskEvent], TaskState] = {
    (TaskState.ACTIVE, TaskEvent.EXPIRE): TaskState.EXPIRED,
    (TaskState.ACTIVE, TaskEvent.CANCEL): TaskState.CANCELLED,
    (TaskState.ACTIVE, TaskEvent.COMPLETE): TaskState.COMPLETED,
}


def _transition(
    transitions: Mapping[tuple[TState, TEvent], TState], state: TState, event: TEvent
) -> TState:
    try:
        return transitions[(state, event)]
    except KeyError as error:
        raise InvalidTransitionError(f"invalid transition: {state} + {event}") from error


def transition_action(state: ActionState, event: ActionEvent) -> ActionState:
    return _transition(_ACTION_TRANSITIONS, state, event)


def transition_decision(
    state: DecisionApplicability, event: DecisionEvent
) -> DecisionApplicability:
    return _transition(_DECISION_TRANSITIONS, state, event)


def transition_approval(state: ApprovalState, event: ApprovalEvent) -> ApprovalState:
    return _transition(_APPROVAL_TRANSITIONS, state, event)


def transition_execution(state: ExecutionState, event: ExecutionEvent) -> ExecutionState:
    return _transition(_EXECUTION_TRANSITIONS, state, event)


def transition_task(state: TaskState, event: TaskEvent) -> TaskState:
    return _transition(_TASK_TRANSITIONS, state, event)
