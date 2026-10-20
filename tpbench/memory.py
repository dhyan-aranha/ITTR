"""Find child processes and read RAM usage on Linux."""
from __future__ import annotations

from pathlib import Path


def process_tree(pid: int) -> list[int]:
    """Return this process ID and the IDs of all its children and descendants."""
    seen = set()
    todo = [pid]
    while todo:
        current = todo.pop()
        if current in seen:
            continue
        seen.add(current)
        try:
            children = Path(f"/proc/{current}/task/{current}/children").read_text()
            todo.extend(int(child) for child in children.split())
        except (OSError, ValueError):
            pass
    return list(seen)


def rss_bytes(pids: list[int]) -> int | None:
    """Sum the RAM currently used by these processes, in bytes.

    Return None if no process could be measured. Shared memory may be counted
    more than once when it is used by several processes.
    """
    total = 0
    measured = False
    for pid in pids:
        try:
            for line in Path(f"/proc/{pid}/status").read_text().splitlines():
                if line.startswith("VmRSS:"):
                    total += int(line.split()[1]) * 1024
                    measured = True
                    break
        except (OSError, ValueError, IndexError):
            pass
    return total if measured else None

