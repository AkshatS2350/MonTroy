"""Bound generated-test cost in PRs; increase it for scheduled checks."""

import os

from hypothesis import settings


settings.register_profile("montroy-pr", max_examples=100, stateful_step_count=30,
                          deadline=None, derandomize=True)
settings.register_profile("montroy-nightly", max_examples=500, stateful_step_count=60,
                          deadline=None)
settings.load_profile(os.getenv("MONTROY_HYPOTHESIS_PROFILE", "montroy-pr"))
