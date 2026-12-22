"""Acceptance tests for T-004 that need no packages: files, pins and README."""
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


class Setup(unittest.TestCase):
    def read(self, name):
        path = ROOT / name
        self.assertTrue(path.is_file(), f"missing {name}")
        return path.read_text(encoding="utf-8")

    def test_the_redis_limiter_is_the_only_module_that_imports_redis(self):
        self.read("python/redis_token_bucket.py")
        importing = [
            path.name
            for path in sorted((ROOT / "python").glob("*.py"))
            # "._name.py" is binary macOS metadata, not a module.
            if not path.name.startswith("._")
            and re.search(r"^\s*(import|from)\s+redis\b", path.read_text(encoding="utf-8"), re.M)
        ]
        self.assertEqual(importing, ["redis_token_bucket.py"])

    def test_redis_requirement_is_pinned(self):
        self.assertIn("redis==7.0.1", self.read("requirements-redis.txt").split())

    def test_development_requirements_are_pinned(self):
        text = self.read("requirements-dev.txt")
        self.assertIn("-r requirements-redis.txt", text)
        for name in ("fakeredis", "lupa", "sortedcontainers"):
            with self.subTest(name):
                self.assertRegex(text, rf"(?m)^{name}==\d")

    def test_readme_covers_use_failure_and_the_real_test(self):
        text = self.read("README.md")
        for needed in (
            "RedisTokenBucket",
            "connect(",
            "fail_open",
            "requirements-redis.txt",
            "RATE_LIMITER_REDIS_URL",
            "Redis 5",
        ):
            with self.subTest(needed):
                self.assertTrue(needed in text, f"README.md does not mention {needed!r}")
        self.assertRegex(text.lower(), r"not (yet )?been run|not (yet )?run")


if __name__ == "__main__":
    unittest.main()
