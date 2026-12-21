"""Structured project memory: requirements, decisions, constraints, tasks, verification.

This package stores human-supplied or explicitly imported project knowledge and
connects it to the existing authoritative code graph. It never interprets
requirements, never declares compliance, and never creates or approves records
on its own.
"""

from zenlo.core.memory.store import MemoryStore, rebuild_memory_graph

__all__ = ["MemoryStore", "rebuild_memory_graph"]
