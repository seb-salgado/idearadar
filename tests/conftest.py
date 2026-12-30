import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

# agent imports dotenv at collection time. Tests supply all their own settings.
import dotenv

dotenv.load_dotenv = lambda *args, **kwargs: False

import subprocess
import pytest


@pytest.fixture(autouse=True)
def no_real_agent(monkeypatch):
    popen = subprocess.Popen
    caught = []    # A test that expects launches puts a list's append here.

    def guarded(command, *args, **kwargs):
        if "backend.agent" in command:
            if caught:
                return caught[-1](command)
            pytest.fail("A test tried to launch a real worker")
        return popen(command, *args, **kwargs)
    monkeypatch.setattr(subprocess, "Popen", guarded)
    return caught
