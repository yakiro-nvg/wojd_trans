"""Pack, unpack, and verify large NDJSON catalogs as deterministic <35 MB Git shards.

Eliminates Git LFS dependency while keeping every tracked blob well under
GitHub's 50 MB warning and 100 MB hard limits. Splits strictly on newline
boundaries so every shard remains valid NDJSON.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
SHARDS_ROOT = ROOT / "resources" / "ndjson-shards"
MANIFEST_PATH = SHARDS_ROOT / "manifest.json"
MAX_SHARD_BYTES = 35_000_000

SHARDED_TARGETS: tuple[tuple[str, str], ...] = (
    ("translations-vi-residual", "translations/vi.residual.ndjson"),
    ("translations-vi-quality", "translations/vi.quality.ndjson"),
    ("translations-vi-native", "translations/vi.native.ndjson"),
    ("translations-legacy-vi", "translations/legacy/vi.ndjson"),
    ("translations-legacy-en", "translations/legacy/en.ndjson"),
    ("legacy-locres-overrides", "resources/legacy-locres/overrides.ndjson"),
    ("locres-gamedata", "resources/locres/gamedata.ndjson"),
    ("locres-content", "resources/locres/content.ndjson"),
)

LFS_PREFIX = b"version https://git-lfs"


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: pathlib.Path) -> tuple[int, str]:
    h = hashlib.sha256()
    size = 0
    with path.open("rb") as fh:
        while chunk := fh.read(4 * 1024 * 1024):
            h.update(chunk)
            size += len(chunk)
    return size, h.hexdigest()


def split_lines_bounded(data: bytes, max_bytes: int) -> list[bytes]:
    if not data:
        return [b""]
    parts: list[bytes] = []
    start = 0
    total = len(data)
    while start < total:
        end = start + max_bytes
        if end >= total:
            parts.append(data[start:])
            break
        nl = data.rfind(b"\n", start, end)
        if nl < start:
            raise ValueError(f"Single NDJSON line exceeds max_bytes={max_bytes} at offset {start}")
        parts.append(data[start : nl + 1])
        start = nl + 1
    return parts


def pack_all(
    root: pathlib.Path = ROOT,
    shards_root: pathlib.Path = SHARDS_ROOT,
    manifest_path: pathlib.Path = MANIFEST_PATH,
    targets: tuple[tuple[str, str], ...] = SHARDED_TARGETS,
    max_bytes: int = MAX_SHARD_BYTES,
) -> dict:
    shards_root.mkdir(parents=True, exist_ok=True)
    entries = []
    for slug, rel_path in targets:
        src = root / rel_path
        if not src.is_file():
            raise ValueError(f"Missing target NDJSON for sharding: {src}")
        data = src.read_bytes()
        if data.startswith(LFS_PREFIX):
            raise ValueError(f"Refusing to shard unfetched Git LFS pointer: {src}")
        src_sha = sha256_bytes(data)
        chunks = split_lines_bounded(data, max_bytes)

        slug_dir = shards_root / slug
        slug_dir.mkdir(parents=True, exist_ok=True)
        expected_names = set()
        parts_meta = []
        for idx, chunk in enumerate(chunks):
            name = f"part-{idx:02d}.ndjson"
            expected_names.add(name)
            part_path = slug_dir / name
            part_path.write_bytes(chunk)
            rel_part = part_path.relative_to(root).as_posix()
            parts_meta.append({
                "path": rel_part,
                "bytes": len(chunk),
                "sha256": sha256_bytes(chunk),
            })

        for stale in list(slug_dir.iterdir()):
            if stale.is_file() and stale.name not in expected_names:
                stale.unlink()

        entries.append({
            "slug": slug,
            "path": rel_path,
            "bytes": len(data),
            "sha256": src_sha,
            "parts": parts_meta,
        })

    manifest = {
        "format_version": 1,
        "max_shard_bytes": max_bytes,
        "targets": entries,
    }
    manifest_path.parent.mkdir(parents=True, exist_ok=True)
    manifest_path.write_bytes((json.dumps(manifest, indent=2, ensure_ascii=False) + "\n").encode("utf-8"))
    return manifest


def unpack_all(
    root: pathlib.Path = ROOT,
    manifest_path: pathlib.Path = MANIFEST_PATH,
) -> dict:
    if not manifest_path.is_file():
        raise ValueError(f"Missing shard manifest: {manifest_path}")
    manifest = json.loads(manifest_path.read_bytes())
    if manifest.get("format_version") != 1:
        raise ValueError("Unsupported shard manifest format_version")

    restored = 0
    skipped = 0
    for entry in manifest["targets"]:
        target_path = root / entry["path"]
        parts = entry["parts"]
        for part in parts:
            p = root / part["path"]
            if not p.is_file():
                raise ValueError(f"Missing shard file: {p}")
            sz, sha = sha256_file(p)
            if sz != part["bytes"] or sha != part["sha256"]:
                raise ValueError(f"Shard integrity mismatch for {part['path']}")
            with p.open("rb") as fh:
                if fh.read(len(LFS_PREFIX)) == LFS_PREFIX:
                    raise ValueError(f"Shard is a Git LFS pointer: {part['path']}")

        if target_path.is_file():
            cur_sz, cur_sha = sha256_file(target_path)
            if cur_sz == entry["bytes"] and cur_sha == entry["sha256"]:
                skipped += 1
                continue

        target_path.parent.mkdir(parents=True, exist_ok=True)
        tmp_path = target_path.with_name(target_path.name + ".hydrate-tmp")
        try:
            h = hashlib.sha256()
            written = 0
            with tmp_path.open("wb") as out:
                for part in parts:
                    raw = (root / part["path"]).read_bytes()
                    out.write(raw)
                    h.update(raw)
                    written += len(raw)
            if written != entry["bytes"] or h.hexdigest() != entry["sha256"]:
                raise ValueError(f"Reconstructed file mismatch for {entry['path']}")
            tmp_path.replace(target_path)
            restored += 1
        finally:
            if tmp_path.exists():
                tmp_path.unlink()

    return {"restored": restored, "skipped": skipped, "targets": len(manifest["targets"])}


def verify_all(
    root: pathlib.Path = ROOT,
    manifest_path: pathlib.Path = MANIFEST_PATH,
    max_bytes: int = MAX_SHARD_BYTES,
) -> dict:
    if not manifest_path.is_file():
        raise ValueError(f"Missing shard manifest: {manifest_path}")
    manifest = json.loads(manifest_path.read_bytes())
    if manifest.get("format_version") != 1:
        raise ValueError("Unsupported shard manifest format_version")

    shard_count = 0
    for entry in manifest["targets"]:
        size_sum = 0
        for part in entry["parts"]:
            p = root / part["path"]
            if not p.is_file():
                raise ValueError(f"Missing shard file: {p}")
            sz, sha = sha256_file(p)
            if sz > max_bytes:
                raise ValueError(f"Shard exceeds {max_bytes} bytes: {part['path']} ({sz})")
            if sz != part["bytes"] or sha != part["sha256"]:
                raise ValueError(f"Shard mismatch: {part['path']}")
            with p.open("rb") as fh:
                if fh.read(len(LFS_PREFIX)) == LFS_PREFIX:
                    raise ValueError(f"Shard is a Git LFS pointer: {part['path']}")
            size_sum += sz
            shard_count += 1
        if size_sum != entry["bytes"]:
            raise ValueError(f"Shard byte sum mismatch for {entry['path']}")

        target_path = root / entry["path"]
        if not target_path.is_file():
            raise ValueError(f"Missing reconstructed target: {target_path}")
        t_sz, t_sha = sha256_file(target_path)
        if t_sz != entry["bytes"] or t_sha != entry["sha256"]:
            raise ValueError(f"Target mismatch: {entry['path']}")

    return {"targets": len(manifest["targets"]), "shards": shard_count}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Manage deterministic <35 MB NDJSON Git shards")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--pack", action="store_true", help="Split tracked large NDJSON files into shards")
    group.add_argument("--unpack", action="store_true", help="Reconstruct large NDJSON files from shards")
    group.add_argument("--verify", action="store_true", help="Verify all shards and reconstructed files")
    args = parser.parse_args(argv)

    if args.pack:
        manifest = pack_all()
        total_shards = sum(len(t["parts"]) for t in manifest["targets"])
        print(json.dumps({"action": "pack", "targets": len(manifest["targets"]), "shards": total_shards}))
    elif args.unpack:
        res = unpack_all()
        print(json.dumps({"action": "unpack", **res}))
    else:
        res = verify_all()
        print(json.dumps({"action": "verify", **res}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
