"""Who does the work that needs a model: four roles, each a gateway task the owner gives a model to.

    analyst   the one loop: frames, runs, answers           chat.turn
    reader    reads papers, pages and long tables           chat.reading
    scout     words surprises and what to look at next      chat.ideas
    reviewer  reads a conclusion before it is final         chat.critic

The analyst decides what to do next, and what a result means. Code checks what can be checked (numbers, provenance, what
ran); the reviewer questions the science (`review`), and the analyst answers by going on. Every role but the analyst works
from what it is handed, never from the conversation; its instructions are `role_texts/<role>.md`.
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

#: role -> the task it is called as, `module.task` (`plexora/ai/tasks.yaml`).
TASKS = {"analyst": "chat.turn", "reader": "chat.reading", "scout": "chat.ideas", "reviewer": "chat.critic"}
ROLES = tuple(TASKS)
_FOLDER = Path(__file__).parent / "role_texts"


def task_for(role: str, product: str = "plexora") -> str:
    """The task `role` is called as, named as the gateway knows it: `plexora.chat.critic`."""
    if role not in TASKS:
        raise ValueError(f"a role is one of {list(ROLES)}, not {role!r}")
    return f"{product}.{TASKS[role]}"


@lru_cache(maxsize=None)
def instructions(role: str) -> str:
    """What `role` is told before its material. The analyst's are its host's."""
    if role not in TASKS or role == "analyst":
        raise ValueError(f"{role!r} has no instructions here")
    return (_FOLDER / f"{role}.md").read_text(encoding="utf-8").strip()
