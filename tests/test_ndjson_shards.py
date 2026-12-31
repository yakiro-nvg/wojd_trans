"""Verify deterministic NDJSON sharding replaces Git LFS safely."""
import json
import pathlib
import sys
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import sync_ndjson_shards as shards


class NdjsonShardsTests(unittest.TestCase):
    def test_repo_manifest_and_shards_valid(self):
        self.assertTrue(shards.MANIFEST_PATH.is_file(), f"Missing {shards.MANIFEST_PATH}")
        manifest = json.loads(shards.MANIFEST_PATH.read_bytes())
        expected_paths = {rel for _, rel in shards.SHARDED_TARGETS}
        actual_paths = {t["path"] for t in manifest["targets"]}
        self.assertEqual(actual_paths, expected_paths)
        for entry in manifest["targets"]:
            byte_sum = 0
            for part in entry["parts"]:
                p = ROOT / part["path"]
                self.assertTrue(p.is_file(), f"Missing shard {part['path']}")
                sz = p.stat().st_size
                self.assertLessEqual(sz, shards.MAX_SHARD_BYTES, part["path"])
                self.assertEqual(sz, part["bytes"], part["path"])
                head = p.read_bytes()[:32]
                self.assertFalse(head.startswith(shards.LFS_PREFIX), part["path"])
                byte_sum += sz
            self.assertEqual(byte_sum, entry["bytes"], entry["path"])

    def test_pack_unpack_roundtrip_and_tamper_detection(self):
        with tempfile.TemporaryDirectory() as td:
            root = pathlib.Path(td)
            src = root / "data" / "sample.ndjson"
            src.parent.mkdir(parents=True)
            lines = [f'{{"i":{i},"t":"Tiếng Việt dòng {i}"}}\n'.encode("utf-8") for i in range(400)]
            raw = b"".join(lines)
            src.write_bytes(raw)

            sroot = root / "shards"
            mpath = sroot / "manifest.json"
            manifest = shards.pack_all(
                root=root,
                shards_root=sroot,
                manifest_path=mpath,
                targets=(("sample", "data/sample.ndjson"),),
                max_bytes=2000,
            )
            self.assertGreater(len(manifest["targets"][0]["parts"]), 1)

            src.unlink()
            res = shards.unpack_all(root=root, manifest_path=mpath)
            self.assertEqual(res["restored"], 1)
            self.assertEqual(src.read_bytes(), raw)

            # Idempotent second unpack skips identical file
            res2 = shards.unpack_all(root=root, manifest_path=mpath)
            self.assertEqual(res2["skipped"], 1)

            # 1-byte tamper must raise ValueError
            first_part = root / manifest["targets"][0]["parts"][0]["path"]
            data = bytearray(first_part.read_bytes())
            data[0] ^= 0x01
            first_part.write_bytes(bytes(data))
            with self.assertRaises(ValueError):
                shards.unpack_all(root=root, manifest_path=mpath)


if __name__ == "__main__":
    unittest.main()
