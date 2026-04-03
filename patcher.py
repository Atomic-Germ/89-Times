"""
patcher.py — Parse and apply SEARCH/REPLACE patch blocks.

LLMs are asked to express code fixes as surgical blocks rather than rewriting
entire scripts.  This module handles:

  - Parsing the block syntax out of model output.
  - Applying blocks to a source string with exact-text matching.
  - A whitespace-normalised retry for minor indentation/trailing-space drift.

Block format
------------

    <<<SEARCH>>>
    exact original text copied verbatim from the script
    <<<REPLACE>>>
    corrected replacement text
    <<<END>>>

Multiple blocks are applied in the order they appear.  If *any* search text
cannot be located in the (progressively-patched) script, apply_patches()
returns None — signalling the caller to treat the whole response as a full
rewrite instead.
"""

from __future__ import annotations

import re
from typing import Optional


# --------------------------------------------------------------------------- #
# Constants
# --------------------------------------------------------------------------- #

SEARCH_MARKER  = "<<<SEARCH>>>"
REPLACE_MARKER = "<<<REPLACE>>>"
END_MARKER     = "<<<END>>>"

# One complete block.  The (?:\n?) after each marker consumes the newline that
# immediately follows it so the captured bodies don't start with a blank line.
_BLOCK_RE = re.compile(
    r"<<<SEARCH>>>\n(.*?)<<<REPLACE>>>\n(.*?)<<<END>>>",
    re.DOTALL,
)


# --------------------------------------------------------------------------- #
# Public API
# --------------------------------------------------------------------------- #

def parse_patches(text: str) -> list[tuple[str, str]]:
    """
    Extract all SEARCH/REPLACE pairs from *text*.

    Returns an empty list when no blocks are present — the caller should then
    treat the whole response as a full-script rewrite.
    """
    return [(m.group(1), m.group(2)) for m in _BLOCK_RE.finditer(text)]


def apply_patches(
    script: str,
    patches: list[tuple[str, str]],
) -> Optional[str]:
    """
    Apply *patches* to *script* in order.

    Matching strategy (tried in sequence for each block):

    1. **Exact** — the search text appears literally in the current script.
    2. **Whitespace-normalised** — trailing whitespace is stripped from every
       line of both the script and the search text before comparing.  The
       replacement is also normalised before being spliced in.  This guards
       against the model emitting slightly different trailing spaces or using
       spaces vs. tabs in the SEARCH block.

    Returns the patched string on success, or ``None`` if any block could not
    be applied (exact *or* normalised).  The caller should fall back to using
    the model's full response as a script rewrite in that case.
    """
    result = script

    for search, replace in patches:
        # ── 1. Exact match ────────────────────────────────────────────
        if search in result:
            result = result.replace(search, replace, 1)
            continue

        # ── 2. Whitespace-normalised fallback ─────────────────────────
        norm_result = _normalise(result)
        norm_search = _normalise(search)
        norm_replace = _normalise(replace)

        if norm_search in norm_result:
            result = norm_result.replace(norm_search, norm_replace, 1)
            continue

        # ── 3. Neither strategy worked ────────────────────────────────
        return None

    return result


def has_patches(text: str) -> bool:
    """Return True if *text* contains at least one SEARCH/REPLACE block."""
    return SEARCH_MARKER in text


# --------------------------------------------------------------------------- #
# Internal helpers
# --------------------------------------------------------------------------- #

def _normalise(text: str) -> str:
    """Strip trailing whitespace from every line."""
    return "\n".join(line.rstrip() for line in text.splitlines())
