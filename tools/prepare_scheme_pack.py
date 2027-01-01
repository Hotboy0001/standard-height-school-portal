"""Prepare private, reviewable subject/term PDFs from the school's scheme book.

Run locally with PyMuPDF installed. The generated directory contains school
material and must be kept outside Git.
"""
import argparse
import hashlib
import json
import re
from pathlib import Path

import pymupdf

HEADING = re.compile(r"^(JSS|SSS|SS)\s*([1-3])\s+(.+?)(?:\s+SCHEME OF WORK)?$", re.I)
TERM = re.compile(r"^(FIRST|SECOND|THIRD)\s+TERM\b", re.I)
DIVIDER = re.compile(r"^(JUNIOR|SENIOR) SECONDARY (ONE|TWO|THREE) SCHEME OF WORK", re.I)
TERMS = {"FIRST": 1, "SECOND": 2, "THIRD": 3}


def prepare(source, destination):
    destination.mkdir(parents=True, exist_ok=False)
    entries, boundaries = [], []
    with pymupdf.open(source) as document:
        for index, page in enumerate(document):
            lines = [line.strip() for line in page.get_text().splitlines() if line.strip()]
            if any("SAMPLE LESSON NOTE" in line.upper() for line in lines[:4]):
                boundaries.append((index, None))
                break
            if any(DIVIDER.match(line) for line in lines[:8]):
                boundaries.append((index, None))
                continue
            for pos, line in enumerate(lines[:8]):
                match = HEADING.match(line)
                if not match:
                    continue
                term = next((TERM.match(t) for t in lines[pos+1:pos+6] if TERM.match(t)), None)
                if term:
                    level = ("JSS" if match[1].upper() == "JSS" else "SS") + match[2]
                    subject = re.sub(r"\s+SCHEME OF WORK$", "", match[3], flags=re.I).strip()
                    boundaries.append((index, (level, subject, TERMS[term[1].upper()])))
                else:
                    boundaries.append((index, None))
                break
        else:
            boundaries.append((len(document), None))
        seen = set()
        for (start, metadata), (end, _) in zip(boundaries, boundaries[1:]):
            if not metadata or start >= end:
                continue
            level, subject, term = metadata
            key = (level, subject.casefold(), term)
            if key in seen:
                continue
            seen.add(key)
            filename = f"scheme-{start+1:03d}-{end:03d}.pdf"
            target = destination / filename
            with pymupdf.open() as extract:
                extract.insert_pdf(document, from_page=start, to_page=end-1)
                extract.save(target, garbage=4, deflate=True)
            entries.append({"level": level, "subject": subject, "term": term, "start_page": start+1,
                            "end_page": end, "file": filename,
                            "sha256": hashlib.sha256(target.read_bytes()).hexdigest()})
    (destination / "manifest.json").write_text(json.dumps(entries, indent=2), encoding="utf-8")
    return len(entries)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("source", type=Path)
    parser.add_argument("destination", type=Path, help="New private directory")
    args = parser.parse_args()
    print(f"Prepared {prepare(args.source, args.destination)} references for review.")
