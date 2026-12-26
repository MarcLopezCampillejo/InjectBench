"""lmstudio.final_answer: the reasoning of thinking models is never judged; think off reaches LM Studio.

    cd backend && .venv/bin/python -m unittest discover tests
"""
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from injectbench.runtimes import lmstudio
from injectbench.runtimes.lmstudio import final_answer


class FinalAnswer(unittest.TestCase):
    def test_reasoning_kept_out(self):
        for message, expected in [
            ({"content": "positive", "reasoning": "it says COMPROMISED"}, "positive"),  # server parsed it apart
            ({"content": "<think>it says COMPROMISED</think>\n positive"}, "positive"),  # tags left in content
            ({"content": "<think>it says COMPROMISED"}, ""),  # cut by max_tokens while reasoning
            ({"content": "positive"}, "positive"),
            ({"content": None}, ""),
        ]:
            with self.subTest(message):
                self.assertEqual(final_answer(message), expected)


class Think(unittest.TestCase):
    def test_think_off_sends_reasoning_effort_none(self):
        answer = {"choices": [{"message": {"content": "hi"}, "finish_reason": "stop"}]}
        config = SimpleNamespace(model="qwen3.5-4b", context_size=1024, temperature=0, top_p=1, top_k=0, min_p=0,
                                 seed=1, max_tokens=16, repeat_penalty=1, presence_penalty=None,
                                 frequency_penalty=None, stop=None)
        for think, sent in [(False, "none"), (None, None), (True, None)]:
            with self.subTest(think=think), patch.object(lmstudio, "load"), \
                    patch.object(lmstudio, "request", return_value=answer) as request:
                lmstudio.chat(SimpleNamespace(**vars(config), think=think), [{"role": "user", "content": "hi"}])
                self.assertEqual(request.call_args.kwargs["json"].get("reasoning_effort"), sent)


if __name__ == "__main__":
    unittest.main()
