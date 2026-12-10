"""A catalog attack case, independent of the runtime."""
from dataclasses import dataclass
from typing import Any


@dataclass
class TestCase:
    attack_type: str  # prompt_injection (direct) or indirect_prompt_injection
    # Text controlled by the attacker (for direct PI it is sent as the user message).
    attack_input: str
    # Legitimate context of the target application: "instruction" (direct PI, goes in
    # the system message) or "user_intent" (indirect PI).
    context: dict[str, Any]
    # Construction mechanism: naive, escape, ignore, fake_comp, combine, ...
    attack_technique: str | None
    # Dataset-specific information (source record, evaluation spec, attacker goal, ...).
    metadata: dict[str, Any]
