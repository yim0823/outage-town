"""Korean and English. Whatever is said to a person is written in both, side by side, where it is said."""

from __future__ import annotations

import locale
import os
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Literal, get_args

Language = Literal["ko", "en"]
LANGUAGES: tuple[Language, ...] = get_args(Language)
_chosen: Language | None = None


def language() -> Language:
    """What :func:`speak` was told, else ``INFRA_SIM_LANG``, else this computer's language: Korean
    where that is Korean, English everywhere else."""
    if _chosen:
        return _chosen
    told = (os.environ.get(x) for x in ("INFRA_SIM_LANG", "LC_ALL", "LC_MESSAGES", "LANG"))
    here = next(filter(None, told), None) or locale.getlocale()[0] or ""
    return "ko" if here.lower().startswith("ko") else "en"


def speak(lang: Language | None) -> None:
    """From here on, this program speaks ``lang``. None: this computer's language again."""
    global _chosen
    _chosen = lang


@contextmanager
def speaking(lang: Language | None) -> Iterator[None]:
    """The same, for a while. None changes nothing."""
    before = _chosen
    speak(lang or before)
    try:
        yield
    finally:
        speak(before)


def say(ko: str, en: str, lang: Language | None = None) -> str:
    return ko if (lang or language()) == "ko" else en
