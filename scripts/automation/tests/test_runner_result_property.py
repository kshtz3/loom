"""Randomized property test for the host runner result composition (Requirements 20.2, 30.2)."""
# Feature: conductor-rebuild, Property 8: Runner result text has no duplicates of the final report
import random
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from conductor_runner import compose_result, result_parts  # noqa: E402

WORDS = ["done", "step", "one", "two", "tests", "pass", "fixed", "bug", "note", "ok"]
PADDING = ["", " ", "\n", "\t", "  \n"]
CASES = 300


def random_phrase(rng: random.Random) -> str:
    return " ".join(rng.choice(WORDS) for _ in range(rng.randint(1, 5)))


def random_final(rng: random.Random) -> str:
    roll = rng.random()
    if roll < 0.15:
        return ""
    if roll < 0.25:
        return rng.choice(PADDING)
    return rng.choice(PADDING) + random_phrase(rng) + rng.choice(PADDING)


def random_text(rng: random.Random, final: str, earlier: list[str]) -> str:
    core = final.strip()
    roll = rng.random()
    if roll < 0.2 and core:
        text = core
    elif roll < 0.35 and core:
        start = rng.randint(0, len(core) - 1)
        text = core[start:rng.randint(start + 1, len(core))]
    elif roll < 0.5 and core:
        text = f"{random_phrase(rng)} {core} {random_phrase(rng)}"
    elif roll < 0.65 and earlier:
        text = rng.choice(earlier)
    elif roll < 0.75:
        text = ""
    else:
        text = random_phrase(rng)
    return rng.choice(PADDING) + text + rng.choice(PADDING)


def random_texts(rng: random.Random, final: str) -> list[str]:
    texts: list[str] = []
    for _ in range(rng.randint(0, 10)):
        texts.append(random_text(rng, final, texts))
    return texts


def is_subsequence(parts: list[str], items: list[str]) -> bool:
    remaining = iter(items)
    return all(any(part == item for item in remaining) for part in parts)


class ResultPartsPropertyTests(unittest.TestCase):
    def check_case(self, final: str, texts: list[str], keep: int) -> None:
        parts = result_parts(final, texts, keep)
        core = final.strip()
        later = parts[1:] if core else parts
        if core:
            self.assertEqual(parts[0], core)
        self.assertLessEqual(len(later), keep)
        self.assertEqual(len(later), len(set(later)))
        for part in later:
            self.assertTrue(part)
            self.assertNotEqual(part, core)
            if core:
                self.assertNotIn(part, core)
        self.assertTrue(is_subsequence(later, [text.strip() for text in texts]))
        self.assertEqual(compose_result(final, texts, keep), "\n\n".join(parts).strip())

    def test_result_parts_property(self) -> None:
        rng = random.Random(20261121)
        for case in range(CASES):
            final = random_final(rng)
            texts = random_texts(rng, final)
            keep = rng.choice([1, 2, 3, 3, 3, 4, 5])
            with self.subTest(case=case, final=final, texts=texts, keep=keep):
                self.check_case(final, texts, keep)


if __name__ == "__main__":
    unittest.main()
