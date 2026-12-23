#!/usr/bin/env python3
"""Shared personal-path leak detector for published report, site, and study artifacts."""
import re

# Matches machine-specific personal paths (POSIX /home/<user>, macOS /Users/<user>,
# Linux /root/<path>, Windows C:\Users\<user> or C:/Users/<user>, including after HTML
# tags, '=', quotes, backticks, CJK punctuation, or file:// URIs).
# Explicit allowlist covers only documented container/placeholder usernames and SWE-agent's
# documented Docker submission path (/root/model.patch).
PERSONAL_PATH_RE = re.compile(
    r"(?:(?<![\w.-])|file://)"
    r"(?:/(?:home|Users)/(?!(?:node|dify|user|ubuntu|runner|app|workspace|sandbox|you|yourname|username|name)(?:/|\b))[a-zA-Z0-9._-]+(?:/|\b)"
    r"|/root/(?!(?:\.cache|\.local|\.config|model\.patch)\b)"
    r"|[A-Za-z]:[\\/]Users[\\/](?!(?:user|you|yourname|username|name)(?:[\\/]|\b))[a-zA-Z0-9._-]+(?:[\\/]|\b))"
)


def find_personal_paths(text: str, limit: int = 5) -> list[str]:
    """Return up to `limit` short snippets containing leaked personal paths."""
    hits: list[str] = []
    for m in PERSONAL_PATH_RE.finditer(text):
        snippet = text[max(0, m.start() - 12):min(len(text), m.end() + 24)].replace("\n", " ")
        hits.append(snippet.strip())
        if len(hits) >= limit:
            break
    return hits
