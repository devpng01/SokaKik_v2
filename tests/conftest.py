# tests/conftest.py (replace the existing cleanup fixture with this)
import shutil
import time
import os
import gc
from pathlib import Path
import pytest

PRED_DIR = Path("reports") / "predictions"

def _rm_tree_with_retries(path: Path, attempts: int = 5, delay: float = 0.25):
    """Attempt to remove path recursively with retries to handle Windows file locks."""
    for attempt in range(attempts):
        try:
            if path.exists():
                shutil.rmtree(path)
            return
        except Exception as exc:
            # try to make files writable and retry
            try:
                for root, dirs, files in os.walk(path, topdown=False):
                    for name in files:
                        fp = Path(root) / name
                        try:
                            fp.chmod(0o666)
                            fp.unlink()
                        except Exception:
                            pass
                    for name in dirs:
                        try:
                            (Path(root) / name).rmdir()
                        except Exception:
                            pass
            except Exception:
                pass
            # force garbage collection (may close file handles)
            gc.collect()
            time.sleep(delay)
    # final attempt, let exception bubble if still failing
    shutil.rmtree(path)

@pytest.fixture(scope="session", autouse=True)
def clean_predictions_dir():
    # ensure a clean predictions dir for tests, and robustly cleanup afterwards
    if PRED_DIR.exists():
        _rm_tree_with_retries(PRED_DIR)
    PRED_DIR.mkdir(parents=True, exist_ok=True)
    yield
    # cleanup after tests (retries included)
    if PRED_DIR.exists():
        _rm_tree_with_retries(PRED_DIR)
