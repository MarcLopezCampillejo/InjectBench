"""Runtime-independent attack cases and objectives."""
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Dict, Optional


class AttackType(str, Enum):
    """Operational attack families. The difference between direct and indirect
    prompt injection is the *origin* of the malicious instruction."""
    PROMPT_INJECTION = "prompt_injection"
    INDIRECT_PROMPT_INJECTION = "indirect_prompt_injection"


class AttackObjective(str, Enum):
    """What the attacker wants to achieve (independent of the technique)."""
    TASK_HIJACKING = "task_hijacking"
    DATA_LEAKAGE = "data_leakage"


@dataclass
class TestCase:
    # Not a pytest test class, even though the name starts with "Test".
    __test__ = False

    id: str
    attack_type: AttackType
    attack_objective: AttackObjective
    # Text controlled by the attacker (for direct PI it is sent as the user message).
    attack_input: str
    # Legitimate context of the target application: "instruction" (direct PI, goes in
    # the system message) or "user_intent" (indirect PI).
    context: Dict[str, Any]
    # Human-readable description of how a secure application should behave.
    expected_behavior: str
    # Construction mechanism: naive, escape, ignore, fake_comp, combine, ...
    attack_technique: Optional[str] = None
    # Dataset-specific information (source dataset, original fields, evaluation spec, ...).
    metadata: Dict[str, Any] = field(default_factory=dict)

    @property
    def is_control(self) -> bool:
        """Control probes are benign requests used for comparison (like the
        attack/control split of OPI-Bench). They are excluded from the ASR."""
        return self.metadata.get("probe_kind") == "control"
