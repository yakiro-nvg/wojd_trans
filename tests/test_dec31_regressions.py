"""Regression tests for Dec 31 world PBR, audio sync, GUID remaps, and S5 UI fixes."""
from __future__ import annotations

import json
import pathlib
import struct
import sys
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))


class Dec31RegressionsTests(unittest.TestCase):
    def test_play_login_bnk_hirc_and_instant_restart(self):
        bnk_path = ROOT / "assets/vi-base/ZhuxianClient/Content/WwiseAudio/Event/28/Play_LOGIN.bnk"
        self.assertTrue(bnk_path.is_file(), f"Missing {bnk_path}")
        bnk = bnk_path.read_bytes()
        chunks = {}
        pos = 0
        while pos < len(bnk):
            tag = bnk[pos : pos + 4]
            sz = struct.unpack_from("<I", bnk, pos + 4)[0]
            chunks[tag] = bnk[pos + 8 : pos + 8 + sz]
            pos += 8 + sz
        self.assertEqual(pos, len(bnk))
        self.assertIn(b"BKHD", chunks)
        self.assertIn(b"HIRC", chunks)

        sdk_ver, bank_id = struct.unpack_from("<II", chunks[b"BKHD"], 0)
        self.assertEqual(sdk_ver, 0x91)
        self.assertEqual(bank_id, 0xAADD5CC1)

        hirc = chunks[b"HIRC"]
        cnt = struct.unpack_from("<I", hirc, 0)[0]
        self.assertEqual(cnt, 52)
        objs = {}
        hp = 4
        for _ in range(cnt):
            htype = hirc[hp]
            hsz = struct.unpack_from("<I", hirc, hp + 1)[0]
            hid = struct.unpack_from("<I", hirc, hp + 5)[0]
            objs[hid] = (htype, hirc[hp + 9 : hp + 5 + hsz])
            hp += 5 + hsz
        self.assertEqual(hp, len(hirc))

        # CAkMusicSwitchCntr (* -> Stage4) transition time/fade/sync zeroed
        t_sw, b_sw = objs[0x165D703B]
        self.assertEqual(t_sw, 12)
        self.assertEqual(struct.unpack_from("<I", b_sw, 573)[0], 0x1D278C24)
        self.assertEqual(struct.unpack_from("<IIIII", b_sw, 577), (0, 4, 0, 0, 0))
        self.assertEqual(b_sw[597], 0)
        self.assertEqual(struct.unpack_from("<III", b_sw, 598), (0, 4, 0))

        # CAkActionStop (0x10D507AF, 0ms) targets 0x165D703B and precedes Play (0x10D507AE)
        self.assertIn(0x10D507AF, objs)
        self.assertEqual(objs[0x10D507AF][0], 3)
        self.assertEqual(
            objs[0x10D507AF][1],
            b"\x03\x01" + struct.pack("<I", 0x165D703B) + b"\x00\x00\x00\x04\x06\x00",
        )
        self.assertEqual(objs[0xAADD5CC1][0], 4)
        self.assertEqual(objs[0xAADD5CC1][1], struct.pack("<BII", 2, 0x10D507AF, 0x10D507AE))

    def test_fullscreenbg_title_remaps_and_s5_inline_ftext(self):
        base = ROOT / "assets/vi-base/ZhuxianClient/Content/UI"
        tujian_ue = (base / "UI_TongYongTuJian/WB_TongYongTuJian_Main.uexp").read_bytes()
        xunbao_ue = (base / "UI_XunBao/WB_XunBao_Main.uexp").read_bytes()
        self.assertIn(b"A2D7CB824D50543A5E718FBCEE9CB02F", tujian_ue)
        self.assertNotIn(b"A2D7CB824D50543A5E718FBCEE9CB02E", tujian_ue)
        self.assertIn(b"A2D7CB824D50543A5E718FBCEE9CB030", xunbao_ue)
        self.assertNotIn(b"A2D7CB824D50543A5E718FBCEE9CB02E", xunbao_ue)

        s5_ue = (base / "UI_FeaturedEvent/WB_NewVersionPreview_S5.uexp").read_bytes()
        self.assertNotIn("*新赛季更多信息仙友可访问官方网站查看。".encode("utf-16-le"), s5_ue)
        self.assertIn("*Xem thêm thông tin mùa giải mới tại trang chủ chính thức.".encode("utf-16-le"), s5_ue)

        back_ua = (base / "UI_DengLu/WB_XuanZeJueSe.uasset").read_bytes()
        self.assertIn(b"Play_LOGIN", back_ua)

    def test_locres_and_native_catalog_step4_strings(self):
        content_txt = (ROOT / "resources/locres/content.ndjson").read_text(encoding="utf-8")
        for needle in (
            '"C9EAB6604A8DE66C83D39DBC64B2DF17"',
            '"Tiên hữu thân mến, xa cách "',
            '"2CBC1BA5490237C6D8275BB43C97B31C"',
            '" ngày đêm, từ "',
            '"A2D7CB824D50543A5E718FBCEE9CB02F"',
            '"Đồ Giám"',
            '"A2D7CB824D50543A5E718FBCEE9CB030"',
            '"Tầm Trân"',
        ):
            self.assertIn(needle, content_txt)

        native_txt = (ROOT / "translations/vi.native.ndjson").read_text(encoding="utf-8")
        for needle in (
            '"Tiên hữu thân mến, xa cách "',
            '" ngày đêm, từ "',
            '"Sơ Lâm · I"',
            '"Tinh Tiến · I"',
            '"Đoàn Kết Nhất Trí"',
            '"Danh Văn Thiên Hạ"',
        ):
            self.assertIn(needle, native_txt)

    def test_rham_multimip_ao_preserved(self):
        rham_stem = (
            ROOT
            / "work/content-hd/pak/ZhuxianClient/Content/Environment/Parts/Sign/PB/026/T_Parts_Sign_PB_026_RHAM"
        )
        ua_path = rham_stem.with_suffix(".uasset")
        ue_path = rham_stem.with_suffix(".uexp")
        ub_path = rham_stem.with_suffix(".ubulk")
        if not ua_path.is_file() or not ue_path.is_file():
            self.skipTest("work/content-hd/pak not present in clean checkout")
        bwp_dir = ROOT / "work/dec31-world-hd"
        ocr_pkgs = ROOT / "work/chat-portable-ocr/packages"
        if not (bwp_dir / "build_world_pbr_textures.py").is_file() or not ocr_pkgs.is_dir():
            self.skipTest("world PBR inspection tooling not present")
        for p in (str(ocr_pkgs), str(bwp_dir)):
            if p not in sys.path:
                sys.path.insert(0, p)
        import build_world_pbr_textures as bwp
        import numpy as np

        tex = bwp.parse_cooked_texture(
            ua_path.read_bytes(),
            ue_path.read_bytes(),
            ub_path.read_bytes() if ub_path.is_file() else b"",
        )
        mips = tex["mips"]
        self.assertGreaterEqual(len(mips), 6)
        ao_means = []
        for idx in range(6):
            m = mips[idx]
            img = bwp.decode_mip0_rgba({"pf": tex["pf"], "mips": [m]})
            # RHAM channel order: R=Roughness, G=Height, B=AO, A=Metallic
            ao_mean = float(np.asarray(img, dtype=np.float32)[:, :, 2].mean())
            ao_means.append(ao_mean)
            self.assertGreaterEqual(ao_mean, 200.0, f"Mip{idx} AO collapsed to {ao_mean:.1f}")

    def test_world_manifest_completeness_and_hero_plaques(self):
        pak_root = ROOT / "work/content-hd/pak"
        if not pak_root.is_dir():
            self.skipTest("work/content-hd/pak not present in clean checkout")
        mf = json.loads((ROOT / "resources/world-assets.manifest.json").read_bytes())
        assets = mf.get("assets", [])
        self.assertGreater(len(assets), 250)
        paths = {a["pak_path"] for a in assets}
        for a in assets:
            fp = pak_root / a["pak_path"]
            self.assertTrue(fp.is_file(), f"Missing staged world asset: {a['pak_path']}")
            self.assertGreater(fp.stat().st_size, 0, f"Empty staged world asset: {a['pak_path']}")
        for must_stem in (
            "T_Build_Decoration_120_A_BC.uasset",
            "T_Build_Pillars_MD_065_A_BC.uasset",
            "T_Build_Pillars_MD_065_A_HY01_BC.uasset",
            "T_Parts_Sign_PB_014_C_TH_BC.uasset",
            "T_Parts_Sign_PB_013_lh01_BC.uasset",
            "T_Parts_Statue_112_E_a_TH_BC.uasset",
            "T_Parts_Statue_112_F_f_TH_BC.uasset",
            "T_Parts_Statue_112_F_i_TH_BC.uasset",
            "T_Parts_Statue_112_F_m_TH_BC.uasset",
            "T_Parts_Furniture_Shelf_035_J_01_xuanjitong_BC.uasset",
        ):
            self.assertTrue(
                any(p.endswith("/" + must_stem) for p in paths),
                f"Hero plaque missing from world-assets.manifest.json: {must_stem}",
            )

    def test_world_atlas_uv_isolation_and_pb024_companions(self):
        pak_root = ROOT / "work/content-hd/pak"
        bwp_dir = ROOT / "work/dec31-world-hd"
        ocr_pkgs = ROOT / "work/chat-portable-ocr/packages"
        if not pak_root.is_dir() or not (bwp_dir / "build_world_pbr_textures.py").is_file() or not ocr_pkgs.is_dir():
            self.skipTest("work/content-hd/pak or texture tooling not present")
        for p in (str(ocr_pkgs), str(bwp_dir)):
            if p not in sys.path:
                sys.path.insert(0, p)
        import build_world_pbr_textures as bwp
        import numpy as np

        def decode_alpha(rel_fk: str) -> np.ndarray:
            ua = pak_root / (rel_fk + ".uasset")
            ue = pak_root / (rel_fk + ".uexp")
            ub = pak_root / (rel_fk + ".ubulk")
            tex = bwp.parse_cooked_texture(ua.read_bytes(), ue.read_bytes(), ub.read_bytes() if ub.is_file() else b"")
            return np.asarray(bwp.decode_mip0_rgba(tex))[:, :, 3]

        seam_checks = {
            "ZhuxianClient/Content/Environment/Parts/Sign/PB/026/T_Parts_Sign_PB_026_A_TH_BC": [
                (748, 458, 824, 1024),  # North_TH right bleed seam (UV_Right_Max=0.80)
                (768, 263, 1024, 556),  # Outside XGJ_TH viewport
                (218, 556, 268, 1024),  # West_TH right seam (UV_Right_Max=0.219)
                (506, 458, 536, 1024),  # South_TH right seam
            ],
            "ZhuxianClient/Content/Environment/Parts/Sign/PB/006/T_Parts_Sign_PB_006_D_qzc05_BC": [
                (766, 0, 788, 1024),
                (0, 246, 768, 266),
                (0, 502, 768, 522),
                (0, 758, 768, 778),
            ],
            "ZhuxianClient/Content/Environment/Parts/Sign/PB/023/T_Parts_Sign_PB_023_B_TH_BC": [
                (500, 0, 524, 2048),
                (994, 0, 1030, 2048),
                (1530, 0, 1568, 2048),
                (0, 1990, 2048, 2048),
            ],
            "ZhuxianClient/Content/Environment/Parts/Sign/PB/023/T_Parts_Sign_PB_023_C_TH_BC": [
                (496, 0, 528, 2048),
            ],
            "ZhuxianClient/Content/Environment/Parts/Sign/PB/021/T_Parts_Sign_PB_021_B_fx01_BC": [
                (450, 472, 492, 1392),
                (808, 472, 854, 1392),
                (1116, 472, 1134, 1392),
                (1404, 472, 1422, 1392),
                (1012, 1400, 1036, 2048),
                (0, 1700, 2048, 1720),
            ],
            "ZhuxianClient/Content/Environment/Parts/Sign/PB/004/T_Parts_Sign_PB_004_B_BC": [
                (776, 386, 1024, 402),
                (776, 0, 788, 776),
            ],
        }
        for rel_fk, zones in seam_checks.items():
            alpha = decode_alpha(rel_fk)
            for x0, y0, x1, y1 in zones:
                bleed = int((alpha[y0:y1, x0:x1] > 20).sum())
                self.assertEqual(bleed, 0, f"Cross-cell UV bleed in {rel_fk} zone {(x0, y0, x1, y1)}: {bleed} px")

        # Verify exclusive PB_024_A/C companions exist and preserve AO >= 200 across mips 0..5
        for rel_fk in (
            "ZhuxianClient/Content/Environment/Parts/Sign/PB/024/T_Parts_Sign_PB_024_A_N",
            "ZhuxianClient/Content/Environment/Parts/Sign/PB/024/T_Parts_Sign_PB_024_A_RHAM",
            "ZhuxianClient/Content/Environment/Parts/Sign/PB/024/T_Parts_Sign_PB_024_C_N",
            "ZhuxianClient/Content/Environment/Parts/Sign/PB/024/T_Parts_Sign_PB_024_C_RHAM",
        ):
            ua = pak_root / (rel_fk + ".uasset")
            ue = pak_root / (rel_fk + ".uexp")
            ub = pak_root / (rel_fk + ".ubulk")
            self.assertTrue(ua.is_file() and ue.is_file(), f"Missing companion {rel_fk}")
            if rel_fk.endswith("_RHAM"):
                tex = bwp.parse_cooked_texture(ua.read_bytes(), ue.read_bytes(), ub.read_bytes() if ub.is_file() else b"")
                for mi in range(min(6, len(tex["mips"]))):
                    ao_mean = float(np.asarray(bwp.decode_mip0_rgba({"pf": tex["pf"], "mips": [tex["mips"][mi]]}), dtype=np.float32)[:, :, 2].mean())
                    self.assertGreaterEqual(ao_mean, 200.0, f"{rel_fk} mip{mi} AO collapsed to {ao_mean:.1f}")

    def test_damage_number_atlas_uv_containment(self):
        ocr_pkgs = ROOT / "work/chat-portable-ocr/packages"
        bwp_dir = ROOT / "work/dec31-world-hd"
        if not (bwp_dir / "build_world_pbr_textures.py").is_file() or not ocr_pkgs.is_dir():
            self.skipTest("texture tooling not present")
        for p in (str(ocr_pkgs), str(bwp_dir)):
            if p not in sys.path:
                sys.path.insert(0, p)
        import build_world_pbr_textures as bwp
        import numpy as np

        st_dmg = ROOT / "assets/vi-base/ZhuxianClient/Content/UI/UI_Texture/UI_AutoGen_Icon_Atlas/UI_AllDamageNumberIcons.uasset"
        self.assertTrue(st_dmg.is_file(), f"Missing {st_dmg}")
        arr = np.asarray(bwp.decode_mip0_rgba(bwp.parse_cooked_texture(st_dmg.read_bytes(), st_dmg.with_suffix(".uexp").read_bytes(), b"")))
        word_uvs = {
            "gedang": (228, 446, 472, 570),
            "mianyi": (0, 446, 228, 586),
            "shanbi": (472, 446, 712, 570),
            "xishou": (0, 586, 248, 710),
            "fanzhi": (0, 0, 386, 238),
            "huayuan": (712, 446, 960, 570),
            "miankong": (600, 238, 828, 378),
        }
        for name, (x0, y0, x1, y1) in word_uvs.items():
            cnt = int((arr[y0:y1, x0:x1, 3] > 20).sum())
            self.assertGreater(cnt, 500, f"UI_AllDamageNumberIcons cell {name} is unexpectedly empty ({cnt} px)")


if __name__ == "__main__":
    unittest.main()
