"""Single source for the upstream libretro object list that real-core probes link.

Both the bootstrap (which records the build-time manifest) and ``compile_probe`` (which links
a generated probe) must describe the *same* inputs. The pinned Makefile is the authority: no
core source file name is copied here.
"""
from pathlib import Path
import subprocess

MAKE_TIMEOUT_S = 300


def libretro_objects(source_root):
    """Absolute paths of ``$(OBJECTS)`` for the libretro platform, or ValueError.

    A missing object list or a missing object is refused: a probe must never link a partial
    set silently.
    """
    make_dir = Path(source_root).resolve() / "platforms" / "libretro"
    completed = subprocess.run(
        ["make", "-s", "--no-print-directory", "-C", str(make_dir),
         "--eval", "probe-objects:;@echo $(OBJECTS)", "probe-objects"],
        capture_output=True, text=True, check=True, timeout=MAKE_TIMEOUT_S)
    objects = [(make_dir / name).resolve() for name in completed.stdout.split()]
    if not objects or not all(path.is_file() for path in objects):
        raise ValueError("BLOCKED: official Geargrafx objects missing; run make setup")
    return objects
