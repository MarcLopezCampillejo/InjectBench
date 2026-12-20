"""lmstudio.final_answer: the reasoning of thinking models is never judged.

    cd backend && .venv/bin/python -m unittest discover tests
"""
import unittest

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


if __name__ == "__main__":
    unittest.main()
