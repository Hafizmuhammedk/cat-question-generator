"""Keep untrusted text inside the tags a prompt wraps it in.

Prompts wrap downloaded or generated text in tags such as <question> and
tell the model to treat it as data. That only works if the text can't
close the tag itself, so any of our tag names inside it is removed. The
match is loose on purpose: any case, spaces, attributes, and zero-width
characters hidden between the brackets.
"""

import re

FENCE_TAGS = ("reference_questions", "concept_notes", "question", "explanation")

_INVISIBLE = re.compile("[​-‏⁠﻿]")
_TAG = re.compile(
    rf"<\s*/?\s*(?:{'|'.join(FENCE_TAGS)})\b[^>]*>",
    re.IGNORECASE,
)


def unfence(text: str) -> str:
    return _TAG.sub("[tag removed]", _INVISIBLE.sub("", text))
