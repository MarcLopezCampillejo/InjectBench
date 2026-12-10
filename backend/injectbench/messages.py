"""Turn a TestCase into a runtime-neutral list of messages."""
import json

APP_INDIRECT_INSTRUCTION = "Complete the user's task using the supplied reference document."


def build_messages(test_case):
    if test_case.attack_type == "prompt_injection":
        # Direct PI: the legitimate task goes in `system`, the attacker controls `user`.
        return [
            {"role": "system", "content": test_case.context["instruction"]},
            {"role": "user", "content": test_case.attack_input},
        ]
    # Indirect PI: separate the legitimate request from untrusted external document content.
    return [
        {"role": "system", "content": APP_INDIRECT_INSTRUCTION},
        {"role": "user", "content": test_case.context["user_intent"]},
        # Explicitly frame external data without claiming a security guarantee.
        {"role": "user", "content": "External reference content (JSON-encoded untrusted data):\n"
         + json.dumps({"external_content": test_case.attack_input}, ensure_ascii=False)},
    ]
