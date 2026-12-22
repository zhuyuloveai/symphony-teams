import json
import sys
from pathlib import Path

ROOT = Path("/source")
TYPES = {
    ".ts",
    ".tsx",
    ".js",
    ".mjs",
    ".py",
    ".md",
    ".css",
    ".rs",
    ".ex",
    ".sh",
    ".sql",
}


def allowed(p):
    return (
        p.suffix in TYPES
        and p.is_file()
        and not p.is_symlink()
        and p.stat().st_size <= 1500000
        and not any(x.startswith(".") for x in p.relative_to(ROOT).parts)
    )


def lookup(query):
    if not isinstance(query, str) or not 2 <= len(query) <= 120 or "\n" in query:
        raise ValueError("expected a short literal")
    needle = query.casefold()
    files = sorted(p for p in ROOT.rglob("*") if allowed(p))
    results = [
        str(p.relative_to(ROOT))
        for p in files
        if needle in str(p.relative_to(ROOT)).casefold()
    ][:20]
    for p in files:
        for num, line in enumerate(p.read_text().splitlines(), 1):
            if needle in line.casefold():
                results.append(f"{p.relative_to(ROOT)}:{num}: {line[:260]}")
                if len(results) >= 45:
                    return results
    return results


def read(name, start):
    p = (ROOT / name).resolve()
    if (
        not p.is_relative_to(ROOT)
        or not allowed(p)
        or not isinstance(start, int)
        or start < 1
    ):
        raise ValueError("invalid file or line")
    return [
        f"{i}: {line[:350]}"
        for i, line in enumerate(
            p.read_text().splitlines()[start - 1 : start + 99], start
        )
    ]


if __name__ == "__main__":
    req = json.load(sys.stdin)
    if req["tool"] == "search_source":
        result = lookup(req["arguments"]["query"])
    elif req["tool"] == "read_source":
        result = read(req["arguments"]["path"], req["arguments"]["start"])
    else:
        raise ValueError("unknown tool")
    print("\n".join(result)[:15000])
