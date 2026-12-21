"""Controlled vocabularies for project memory.

ZENLO records and connects project knowledge; it does not decide what a
requirement means or whether code satisfies it. Every value below is explicit
so provenance and lifecycle are never inferred from source code.
"""

from __future__ import annotations

KINDS = ("requirement", "decision", "constraint", "task", "verification")
ID_PREFIX = {
    "requirement": "R",
    "decision": "D",
    "constraint": "C",
    "task": "T",
    "verification": "V",
}
PREFIX_TO_KIND = {prefix: kind for kind, prefix in ID_PREFIX.items()}

DEFAULT_STATUS = {
    "requirement": "proposed",
    "decision": "proposed",
    "constraint": "proposed",
    "task": "proposed",
    "verification": "pending",
}

STATUSES = {
    "requirement": (
        "proposed",
        "approved",
        "in_progress",
        "implemented",
        "verified",
        "blocked",
        "deprecated",
    ),
    "decision": ("proposed", "accepted", "superseded", "rejected"),
    "constraint": ("proposed", "active", "inactive", "deprecated"),
    "task": ("proposed", "ready", "in_progress", "done", "blocked", "cancelled"),
    "verification": ("pending", "passed", "failed", "inconclusive"),
}

VERIFICATION_RESULTS = ("pending", "passed", "failed", "inconclusive")

# Safe forward transitions. Any other change is an explicit correction and must
# carry a reason; every change is appended to memory_history.
TRANSITIONS = {
    "requirement": {
        "proposed": frozenset({"approved", "blocked", "deprecated"}),
        "approved": frozenset({"in_progress", "implemented", "blocked", "deprecated"}),
        "in_progress": frozenset({"implemented", "blocked", "deprecated"}),
        "implemented": frozenset({"verified", "blocked", "deprecated"}),
        "verified": frozenset({"deprecated"}),
        "blocked": frozenset({"proposed", "in_progress", "deprecated"}),
        "deprecated": frozenset({"proposed"}),
    },
    "decision": {
        "proposed": frozenset({"accepted", "rejected"}),
        "accepted": frozenset({"superseded", "rejected"}),
        "superseded": frozenset(),
        "rejected": frozenset({"proposed"}),
    },
    "constraint": {
        "proposed": frozenset({"active", "deprecated"}),
        "active": frozenset({"inactive", "deprecated"}),
        "inactive": frozenset({"active", "deprecated"}),
        "deprecated": frozenset({"proposed"}),
    },
    "task": {
        "proposed": frozenset({"ready", "blocked", "cancelled"}),
        "ready": frozenset({"in_progress", "blocked", "cancelled"}),
        "in_progress": frozenset({"done", "blocked", "cancelled"}),
        "done": frozenset(),
        "blocked": frozenset({"ready", "in_progress", "cancelled"}),
        "cancelled": frozenset({"proposed"}),
    },
    "verification": {
        "pending": frozenset({"passed", "failed", "inconclusive"}),
        "passed": frozenset({"inconclusive"}),
        "failed": frozenset({"inconclusive"}),
        "inconclusive": frozenset({"pending"}),
    },
}

# One canonical kind per relationship. The reverse reading (requirement_child)
# is available through traversal/query instead of storing a duplicate edge.
RELATION_KINDS = (
    "requirement_parent",
    "requirement_related",
    "requirement_implemented_by",
    "requirement_verified_by",
    "decision_affects",
    "decision_supersedes",
    "constraint_applies_to",
    "task_implements",
    "task_requires",
    "verification_checks",
    "verification_evidence",
    "memory_references_code",
)
HIERARCHY_KINDS = frozenset({"requirement_parent"})

ORIGINS = ("USER_SUPPLIED", "USER_APPROVED", "IMPORTED", "EXTRACTED", "INFERRED")

# graph_nodes / graph_edges only accept the four lowercase provenance values.
GRAPH_ORIGIN = {
    "USER_SUPPLIED": "declared",
    "USER_APPROVED": "declared",
    "IMPORTED": "imported",
    "EXTRACTED": "extracted",
    "INFERRED": "inferred",
}
GRAPH_VERIFICATION = {"approved": "verified", "unapproved": "unverified", "rejected": "rejected"}
GRAPH_CONFIDENCE = {"approved": 1.0, "unapproved": 0.8, "rejected": 0.5}

MEMORY_EXTRACTOR = "zenlo-memory"
MEMORY_EXTRACTOR_VERSION = "1.0.0"


def normalize_id(value: str) -> str:
    """Accept both ``R-0001`` and ``mem:R-0001`` spellings."""
    text = str(value).strip()
    if text.lower().startswith("mem:"):
        text = text[4:]
    return text.upper() if len(text) > 1 and text[1] == "-" else text
