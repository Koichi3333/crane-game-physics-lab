from pathlib import Path

import pytest

from crane_sim.scenario import Scenario

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def bridge() -> Scenario:
    return Scenario.load(ROOT / "scenarios/bridge.yaml")


@pytest.fixture
def flat() -> Scenario:
    return Scenario.load(ROOT / "scenarios/flat_grasp.yaml")


@pytest.fixture
def plush_stage() -> Scenario:
    return Scenario.load(ROOT / "scenarios/plush.yaml")
