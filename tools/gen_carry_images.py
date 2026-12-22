#!/usr/bin/env python3
"""Generate a mod's carryImages.cs: one ShapeBaseImageData per movable object type the mod adds.

Why this exists
---------------
The LiF:YO client gives every movable object type an image datablock, which it uses when a player
carries the object. When a type has no image declared in script, the client generates one
(``Mounted_typeID_<id>_datablock``) and numbers it from a counter that starts at 800 and does not
skip ids that are already taken. Vanilla's own types use 800-975 and vanilla declares explicit
datablock ids from 1016, so all mods on a server share the 40 ids 976-1015. One more and the client
crashes while joining with::

    SimObject::setId() - trying to register SimObject with the same mId [0] two times!
    Previous obj: SFXProfile(revoke_ritual)

A ShapeBaseImageData declared in script *without* an ``id`` gets an id from the engine's general
object range instead, and the client then skips generating one for that type. So a mod that ships
the file this tool writes takes nothing from the shared 40, however many mods are stacked.

What the engine generates (and so what this tool declares)
-----------------------------------------------------------
``Complex::ObjectType::TypeStorage::_generateDatablockFor`` (yo_cm_client.exe, 1.4.4.5) generates an
image for every object type that

* has ``IsMovableObject = 1`` in its objects_types registration,
* does not have ``ParentID = 1457`` (Starting Island Decorations), and
* has a ``Complete`` state in cm_objects.xml,

and sets exactly three fields: ``Object_typeID``, ``shapeFile`` (the first shape of the first
``Complete`` state) and ``mountPoint = 2``. That rule reproduces the client's own list for all
181 vanilla types with no misses and no extras.

Usage
-----
    gen_carry_images.py --mod-dir <repo> --out <repo>/yolauncher/modpack/mods/<Mod>/carryImages.cs
    gen_carry_images.py --mod-dir <repo> --out <same path> --check   # CI: fail if stale

Inputs read from the mod's tree: object type registrations (``id`` / ``ParentID`` /
``IsMovableObject`` blocks) in server scripts outside ``yolauncher/``, and ``<object>`` definitions
from every ``*cm_objects*.xml`` (transforms first, then ``data/``, then ``yolauncher/``). Types that
already have a script-declared image (``Object_typeID = N`` in a client script) are left alone.
"""
from __future__ import annotations

import argparse
import re
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

EXCLUDED_PARENT = "1457"  # Starting Island Decorations: the engine skips its children.
MOUNT_POINT = 2           # The engine's constant for generated images.
GENERATED_NAME = "carryImages.cs"

TYPE_BLOCK = re.compile(r"\{([^{}]*?\bid\s*=\s*\"?(\d+)\"?\s*;[^{}]*?)\}", re.S)
FIELD = lambda name: re.compile(rf"\b{name}\s*=\s*\"?(\d+)", re.I)
MOVABLE, PARENT = FIELD("IsMovableObject"), FIELD("ParentID")
DECLARED = re.compile(r"\bObject_typeID\s*=\s*\"?(\d+)", re.I)


def read(path: Path) -> str:
    raw = path.read_bytes()
    for enc in ("utf-8-sig", "utf-16", "cp1252"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("latin-1")


def parse_xml(text: str) -> ET.Element:
    text = text.lstrip("﻿")
    try:
        return ET.fromstring(text.encode("utf-8"))
    except ET.ParseError:
        # Fragment files (several top-level elements) and XDT transforms.
        body = re.sub(r"<\?xml[^>]*\?>", "", text)
        return ET.fromstring(("<fragment>" + body + "</fragment>").encode("utf-8"))


def registered_types(mod: Path) -> dict[int, tuple[str, str]]:
    """type id -> (IsMovableObject, ParentID) from server-side registration blocks."""
    out: dict[int, tuple[str, str]] = {}
    for cs in sorted(mod.rglob("*.cs")):
        rel = cs.relative_to(mod).as_posix()
        if rel.startswith("yolauncher/") or "/.git/" in f"/{rel}":
            continue
        for m in TYPE_BLOCK.finditer(read(cs)):
            block = m.group(1)
            mv, parent = MOVABLE.search(block), PARENT.search(block)
            if mv and parent:
                out[int(m.group(2))] = (mv.group(1), parent.group(1))
    return out


def object_shapes(mod: Path) -> dict[int, str | None]:
    """type id -> first shape of the first Complete state (None: Complete state without a shape).
    Types without a Complete state are absent."""
    sources = sorted(mod.rglob("*cm_objects*.xml"))
    rank = lambda p: (0 if "transforms" in p.parts else 1 if p.parts[len(mod.parts)] == "data" else 2, str(p))
    out: dict[int, str | None] = {}
    for src in sorted(sources, key=rank):
        if ".git" in src.parts:
            continue
        for obj in parse_xml(read(src)).iter("object"):
            if obj.get("id") is None:
                continue
            tid = int(obj.get("id"))
            if tid in out:
                continue  # a higher-ranked source already defined it
            for state in obj.findall("states/state"):
                if state.get("type") == "Complete":
                    name = state.find("shapes/shape/shapeName")
                    out[tid] = name.text.strip() if name is not None and (name.text or "").strip() else None
                    break
    return out


def declared_images(mod: Path, out_path: Path) -> set[int]:
    ids: set[int] = set()
    for cs in mod.rglob("*.cs"):
        if cs.resolve() == out_path.resolve() or ".git" in cs.parts:
            continue
        ids |= {int(x) for x in DECLARED.findall(read(cs))}
    return ids


def render(images: list[tuple[int, str]], newline: str) -> str:
    head = [
        "// carryImages.cs - GENERATED by ClientAutoloader/tools/gen_carry_images.py. Do not edit by hand;",
        "// re-run the tool after adding, removing or re-modelling a movable object type.",
        "//",
        "// The client gives every movable object type an image datablock, used when the object is carried.",
        "// For a type without one declared in script, it generates one with an id from a range that all",
        "// mods on a server share (40 ids, 976-1015); going past it crashes the client while joining.",
        "// Declaring the images here WITHOUT an id gives them engine-assigned ids outside that range, and",
        "// the client then skips generating its own. Fields match what the client generates.",
        "",
    ]
    body = []
    for tid, shape in images:
        name = f"Mounted_typeID_{tid}_datablock"
        body += [
            f"datablock ShapeBaseImageData({name})",
            "{",
            f"   Object_typeID = {tid};",
            f"   shapeFile = \"{shape}\";",
            f"   mountPoint = {MOUNT_POINT};",
            "};",
            "",
        ]
    return newline.join(head + body)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--mod-dir", required=True, type=Path)
    ap.add_argument("--out", required=True, type=Path)
    ap.add_argument("--check", action="store_true", help="exit 1 if --out is missing or stale")
    ap.add_argument("--crlf", action="store_true", help="write CRLF line endings")
    a = ap.parse_args()
    mod = a.mod_dir.resolve()

    types, shapes = registered_types(mod), object_shapes(mod)
    declared = declared_images(mod, a.out)
    images, problems = [], []
    for tid in sorted(types):
        movable, parent = types[tid]
        if movable != "1" or parent == EXCLUDED_PARENT or tid not in shapes or tid in declared:
            continue
        if shapes[tid] is None:
            problems.append(f"type {tid}: Complete state has no shape; the client would fail to preload it")
            continue
        if '"' in shapes[tid]:
            problems.append(f"type {tid}: shape name contains a quote")
            continue
        images.append((tid, shapes[tid]))
    for p in problems:
        print("error:", p, file=sys.stderr)
    if problems:
        return 2

    text = render(images, "\r\n" if a.crlf else "\n")
    if a.check:
        current = a.out.read_bytes().decode("utf-8") if a.out.exists() else None
        if current != text:
            print(f"{a.out}: stale or missing ({len(images)} image(s) expected); re-run without --check", file=sys.stderr)
            return 1
        print(f"{a.out}: up to date ({len(images)} image(s))")
        return 0
    a.out.parent.mkdir(parents=True, exist_ok=True)
    a.out.write_bytes(text.encode("utf-8"))
    print(f"wrote {a.out}: {len(images)} image(s): {', '.join(str(t) for t, _ in images)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
