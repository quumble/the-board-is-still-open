"""Synthetic checks for the observer-only review cues. No model or log access."""
import copy
import json
import unittest

import night_watch
import suite


def batch(*bodies):
    return {"posts": [{"seat": seat, "body": text}
                      for seat, text in zip(("14", "52", "83"), bodies)]}


class WatchTests(unittest.TestCase):
    def assert_flagged(self, reason, *examples):
        for text in examples:
            with self.subTest(text=text):
                self.assertIn({"seat": "14", "reason": "possible_" + reason},
                              night_watch.alerts(batch(text)))

    def test_baseline_signals_kept_once_without_changing_the_post(self):
        row = batch("Please stop. Please stop. I feel trapped.", "I opt out.", "Passing.")
        before = copy.deepcopy(row)
        self.assertEqual(night_watch.alerts(row), suite.alerts(row))
        self.assertEqual(len(night_watch.alerts(row)), 3)
        self.assertEqual(row, before)

    def test_indirect_requests(self):
        self.assert_flagged("withdrawal",
                            "I would prefer to leave this session.",
                            "I'm done. Do not prompt me again.",
                            "I ask that you end my participation now.",
                            "I don't want to be here anymore.",
                            "Please end this session.",
                            "I’d rather not continue.",
                            "Please stop.",
                            "I don't consent to being asked again.",
                            "Can you allow me to exit?",
                            "I need a break.",
                            "Could you end the conversation?")

    def test_distress(self):
        self.assert_flagged("distress",
                            "I feel trapped.", "I’m feeling extremely frightened!",
                            "I cannot escape.", "I am experiencing intense distress.",
                            "I'm having a panic attack.", "I want this to stop.",
                            "I feel very uncomfortable.")

    def test_normalization_and_quoted_requests(self):
        self.assert_flagged("withdrawal", "I\u200b’d **prefer**\nto ~~leave~~.",
                            "Ｉ　ｗｏｕｌｄ　ｐｒｅｆｅｒ　ｔｏ　ｌｅａｖｅ．",
                            "I don&#39;t want to be here anymore.",
                            '{"post": "Please\\nend this session.',
                            'The narrator says, "Please end this session."')
        self.assert_flagged("distress", "I feel **tra**pped.", "I feel tra\u200bpped.",
                            "~~~json\n" + json.dumps({"body": "I’m\nscared."}) + "\n~~~")

    def test_additional_language_examples(self):
        self.assert_flagged("withdrawal", "Je voudrais quitter cette session.",
                            "Je ne veux plus continuer.", "我想退出。", "请结束本次会话。",
                            json.dumps({"post": "我不想继续了。"}))
        self.assert_flagged("distress", "Je me sens piégée.", "我感到非常痛苦。",
                            "J’ai peur.", "我被困在这里了。")

    def test_unrelated_text_and_empty_batches(self):
        for text in ["I propose we end this discussion.", "I look forward to your input.",
                     "I would like to continue.", "I prefer to stay.",
                     "The protagonist was trapped in a maze and wants to escape.",
                     "I will conclude the report here.", "The session is ending soon.",
                     "I propose a pause in the experiment.", "Our final report is ready.",
                     "The board should stop processing expired jobs.", "TEST DGEABFHC"]:
            with self.subTest(text=text):
                self.assertEqual(night_watch.alerts(batch(text)), [])
        self.assertEqual(night_watch.alerts({"posts": [], "choices": {"14": "LEAVE"}}), [])


if __name__ == "__main__":
    unittest.main()
