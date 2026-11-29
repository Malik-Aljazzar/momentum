"""Play release notes ("What's new") from the newest CHANGELOG.md section.

    python3 whatsnew.py CHANGELOG.md <out dir>   ->  <out dir>/whatsnew-de-DE, <out dir>/whatsnew-en-US

Play allows 500 characters per language: the section's bullet points, cut at a whole line with "…" if longer.
"""
import sys
from pathlib import Path

LIMIT = 500
LOCALES = {"DE": "de-DE", "EN": "en-US"}


def newest_section(text: str) -> dict:
    lists, lang, seen = {}, None, False
    for line in text.splitlines():
        if line.startswith("## "):
            if seen:
                break
            seen = True
        elif seen and line.startswith("### "):
            lang = line[4:].strip().upper()
            lists.setdefault(lang, [])
        elif seen and lang and line.startswith("- "):
            lists[lang].append(line[2:].strip())
    return lists


def notes(points: list) -> str:
    out = ""
    for p in points:
        line = ("\n" if out else "") + "• " + p
        if len(out) + len(line) > LIMIT:
            if not out:                                   # one long point: cut it
                return ("• " + p)[: LIMIT - 1] + "…"
            return (out + "\n…") if len(out) + 2 <= LIMIT else out
        out += line
    return out


def main():
    src, dest = Path(sys.argv[1]), Path(sys.argv[2])
    lists = newest_section(src.read_text(encoding="utf-8"))
    dest.mkdir(parents=True, exist_ok=True)
    for key, locale in LOCALES.items():
        text = notes(lists.get(key, []))
        if not text:
            sys.exit(f"no {key} points in the newest section of {src}")
        (dest / f"whatsnew-{locale}").write_text(text, encoding="utf-8")
        print(f"{locale} ({len(text)} chars):\n{text}\n")


if __name__ == "__main__":
    main()
