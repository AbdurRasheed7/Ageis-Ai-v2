"""Trusted execution-boundary components."""

from .document_store import (
    DocumentOperationResult,
    FenceRegistration,
    MockDocumentStore,
    ResourceStoreError,
    ResourceStoreUnavailable,
)
from .gateway import ExecutionGateway, ExecutionRequest, ExecutionResult

__all__ = [
    "DocumentOperationResult",
    "ExecutionGateway",
    "ExecutionRequest",
    "ExecutionResult",
    "FenceRegistration",
    "MockDocumentStore",
    "ResourceStoreError",
    "ResourceStoreUnavailable",
]
