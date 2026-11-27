"""Prepare independent translation jobs and merge their Markdown in source order.

    translation_batches.py prepare checked.md parts
    translation_batches.py merge checked.md parts -o draft.md

The host translates part-NN.md into part-NN.zh.md, keeping the header and
paragraph markers. This script does not call a model or send data anywhere.
"""
import argparse
from bisect import bisect_left
import hashlib
from itertools import accumulate
import math
from pathlib import Path
import re
import sys

from inline_images import image_spans
from insert_figures import DISPLAY_START, split_chunks

MARKER = re.compile(r"^<!-- p(\d+) -->$", re.M)
KEEP = "<!-- 不翻译 -->"
ANCHOR = re.compile(r"^\[\[FIG (\d+) -> ([^\n]+)\]\]$")
CAPTION = re.compile(r"^\*\*CAPTION Fig (\d+)\*\* ")
PAGE = re.compile(r"^===== PAGE \d+ =====$")


def plan(source):
    raw = source.read_bytes()
    text = raw.decode("utf-8-sig")
    if MARKER.search(text):
        raise ValueError("source already contains translation job markers")
    records = split_chunks(text)
    anchors = {}
    for block in records:
        if match := ANCHOR.fullmatch(block):
            if match[1] in anchors:
                raise ValueError(f"resolve duplicate figure anchor {match[1]} before translation")
            anchors[match[1]] = match[2]
    blocks, active = [], []
    for block in records:
        if ANCHOR.fullmatch(block) or PAGE.fullmatch(block):
            continue
        if block.startswith("[[FIG "):
            raise ValueError(f"resolve the figure anchor before translation: {block[:100]}")
        if cap := CAPTION.match(block):
            path = anchors.pop(cap[1], None)
            if not path:
                raise ValueError(f"missing figure anchor for caption {cap[1]}")
            block = f"![{block[cap.end():]}]({path})"
        if block.rstrip().endswith(KEEP):
            block = block.rstrip().removesuffix(KEEP).rstrip()
        elif not DISPLAY_START.match(block):
            active.append(len(blocks))
        blocks.append(block)
    if anchors:
        raise ValueError(f"missing caption for figure(s): {', '.join(anchors)}")
    if not active:
        raise ValueError("no text to translate")

    ends = list(accumulate(len(blocks[i]) for i in active))
    size = ends[-1]
    # Avoid paying for extra agents on short texts; queue more jobs for very long papers.
    count = min(len(active), max(1, min(3, size // 6000), math.ceil(size / 12000)))
    groups, start = [], 0
    for n in range(1, count):
        target = size * n / count
        pos = bisect_left(ends, target)
        stop = min((pos, min(pos + 1, len(ends))),
                   key=lambda k: abs((ends[k - 1] if k else 0) - target))
        stop = max(start + 1, min(stop, len(active) - (count - n)))
        if stop > start + 1 and blocks[active[stop - 1]].startswith("#"):
            stop -= 1
        groups.append(active[start:stop])
        start = stop
    groups.append(active[start:])
    return hashlib.sha256(raw).hexdigest()[:16], blocks, groups


def image_targets(block):
    return [line[start:end] for line in block.splitlines() for start, end in image_spans(line)]


def run(args):
    digest, blocks, groups = plan(args.source)
    if args.command == "prepare":
        args.parts.mkdir(parents=True, exist_ok=False)
    for n, ids in enumerate(groups, 1):
        name = f"part-{n:02d}"
        header = f"<!-- paper {digest} {name} -->"
        if args.command == "prepare":
            path = args.parts / f"{name}.md"
            body = "\n\n".join(f"<!-- p{i + 1} -->\n{blocks[i]}" for i in ids)
            path.write_text(f"{header}\n\n{body}\n", encoding="utf-8", newline="\n")
            print(f"{name}: {len(ids)} records, {sum(len(blocks[i]) for i in ids)} chars")
            continue
        path = args.parts / f"{name}.zh.md"
        first, _, body = path.read_text(encoding="utf-8-sig").partition("\n")
        prefix, *pairs = MARKER.split(body)
        actual = [int(i) - 1 for i in pairs[::2]]
        if first != header or prefix.strip() or actual != ids:
            raise ValueError(f"{path.name}: wrong source, missing, duplicate or out-of-order paragraph IDs")
        for i, translated in zip(ids, pairs[1::2]):
            if not translated.strip():
                raise ValueError(f"{path.name}: empty translation for p{i + 1}")
            if image_targets(translated) != image_targets(blocks[i]):
                raise ValueError(f"{path.name}: changed or missing image path in p{i + 1}")
            blocks[i] = translated.strip("\n")
    if args.command == "merge":
        # Validate every job before creating a file; never overwrite the source or an earlier draft.
        with args.out.open("x", encoding="utf-8", newline="\n") as f:
            f.write("\n\n".join(blocks) + "\n")
    print(f"{args.command}: {len(groups)} job(s), {sum(map(len, groups))} translatable records")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    for cmd in ("prepare", "merge"):
        p = sub.add_parser(cmd)
        p.add_argument("source", type=Path, help="reviewed UTF-8 content.md or page-marked text.txt")
        p.add_argument("parts", type=Path, help="job directory (must be new for prepare)")
        if cmd == "merge":
            p.add_argument("-o", "--out", type=Path, required=True)
    try:
        run(parser.parse_args())
    except (OSError, ValueError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
