"""Invented demo data for local use, evaluation and tests. A production lake never loads this package."""

from context_demo.seeder import load_fixture_bundle, seed_store_from_fixtures

__all__ = ["load_fixture_bundle", "seed_store_from_fixtures"]
