"""Verify declarative UI font-binding patches and absence of stale layouts."""
import importlib.util
import json
import pathlib
import struct
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]


def load_sync():
    spec = importlib.util.spec_from_file_location("sync_ui_patches", ROOT / "scripts" / "sync_ui_patches.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class UiPatchesTests(unittest.TestCase):
    def test_offline_manifest_and_allowlists_match(self):
        sync = load_sync()
        sync.verify_offline()

    def test_all_manifest_patches_bind_only_declared_widgets(self):
        sync = load_sync()
        manifest = json.loads((ROOT / "resources" / "ui-patches.manifest.json").read_bytes())
        self.assertEqual(manifest["policy"], "font-bindings-and-scalar-uexp-only")
        for entry in manifest["patches"]:
            ap = entry["asset_path"]
            ua = (ROOT / "assets" / "vi-base" / (ap + ".uasset")).read_bytes()
            ue = (ROOT / "assets" / "vi-base" / (ap + ".uexp")).read_bytes()
            pkg = sync.verify_invariants(ua, ue, ap)
            if entry.get("login_back_audio_sync"):
                self.assertGreater(entry["header_delta"], 0, ap)
                ev_refs = [
                    im["idx"]
                    for im in pkg["imports"]
                    if im["cls"] == "AkAudioEvent" and im["obj"] == "Play_LOGIN"
                ]
                self.assertEqual(len(ev_refs), 1, ap)
                ev_ref = ev_refs[0]
                self.assertEqual(ev_ref, entry["bound_event_ref"], ap)
                self.assertEqual(struct.unpack_from("<i", ue, entry["property_offset"])[0], ev_ref, ap)
                self.assertEqual(
                    struct.unpack_from("<i", ua, entry["dependency_offset"] + entry["header_delta"])[0],
                    ev_ref,
                    ap,
                )
            elif entry.get("guid_remaps"):
                self.assertEqual(entry["header_delta"], 0, ap)
                self.assertEqual(entry["source_uasset_sha256"], entry["output_uasset_sha256"], ap)
                self.assertEqual(entry["source_uexp_bytes"], entry["output_uexp_bytes"], ap)
                for rm in entry["guid_remaps_applied"]:
                    nb = rm["new"].encode("ascii")
                    self.assertEqual(ue[rm["offset"] : rm["offset"] + len(nb)], nb, ap)
            elif entry.get("inline_ftext_replacements"):
                self.assertEqual(entry["header_delta"], 0, ap)
                self.assertEqual(entry["source_uasset_bytes"], entry["output_uasset_bytes"], ap)
                es = pkg["exports"]
                self.assertEqual(es[0]["uexp_off"], 0, ap)
                self.assertEqual(es[-1]["uexp_off"] + es[-1]["ser_size"], len(ue) - 4, ap)
                for a, b in zip(es, es[1:]):
                    self.assertEqual(a["uexp_off"] + a["ser_size"], b["uexp_off"], ap)
                for rp in entry["inline_ftext_replacements"]:
                    self.assertNotIn(rp["old_text"].encode("utf-16-le"), ue, ap)
                    self.assertIn(rp["new_text"].encode("utf-16-le"), ue, ap)
            elif entry["widgets"]:
                hv_refs = [
                    im["idx"]
                    for im in pkg["imports"]
                    if im["cls"] == "Font" and im["obj"] == entry["bind_font"]
                ]
                self.assertEqual(len(hv_refs), 1, ap)
                hv_ref = hv_refs[0]
                self.assertEqual(hv_ref, entry["bound_font_ref"], ap)
                self.assertEqual(sorted(c["widget"] for c in entry["changes"]), sorted(entry["widgets"]), ap)
                for change in entry["changes"]:
                    self.assertEqual(struct.unpack_from("<i", ue, change["property_offset"])[0], hv_ref, ap)
                    for doff in change["dependency_offsets"]:
                        shifted = doff + entry["header_delta"]
                        self.assertEqual(struct.unpack_from("<i", ua, shifted)[0], hv_ref, ap)
            elif entry.get("extra_names"):
                self.assertGreater(entry["header_delta"], 0, ap)
                self.assertEqual(entry["changes"], [], ap)
                name_set = {n for n, _ in pkg["names"]}
                for en in entry["extra_names"]:
                    self.assertIn(en, name_set, ap)
            elif entry.get("item_wrap_cell"):
                self.assertEqual(entry["header_delta"], 0, ap)
                self.assertEqual(entry["source_uasset_bytes"], entry["output_uasset_bytes"], ap)
                self.assertEqual(entry["changes"], [], ap)
            else:
                self.assertEqual(entry["header_delta"], 0, ap)
                self.assertEqual(entry["source_uasset_sha256"], entry["output_uasset_sha256"], ap)
                self.assertEqual(entry["changes"], [], ap)
            if entry.get("item_wrap_cell") or entry.get("resourse_item_wrap"):
                es = pkg["exports"]
                self.assertEqual(es[0]["uexp_off"], 0, ap)
                self.assertEqual(es[-1]["uexp_off"] + es[-1]["ser_size"], len(ue) - 4, ap)
                for a, b in zip(es, es[1:]):
                    self.assertEqual(a["uexp_off"] + a["ser_size"], b["uexp_off"], ap)
            name_to_idx = {n: i for i, (n, _) in enumerate(pkg["names"])}
            for sc in entry.get("scalar_changes", []):
                off = sc["value_offset"]
                if sc["kind"] == "float":
                    self.assertAlmostEqual(struct.unpack_from("<f", ue, off)[0], float(sc["value"]), places=3, msg=ap)
                elif sc["kind"] == "int":
                    self.assertEqual(struct.unpack_from("<i", ue, off)[0], int(sc["value"]), ap)
                elif sc["kind"] == "vector2d":
                    x, y = struct.unpack_from("<dd", ue, off)
                    self.assertAlmostEqual(x, float(sc["value"][0]), places=3, msg=ap)
                    self.assertAlmostEqual(y, float(sc["value"][1]), places=3, msg=ap)
                elif sc["kind"] == "enum":
                    v_idx, v_num = struct.unpack_from("<ii", ue, off)
                    self.assertEqual(v_idx, name_to_idx[sc["value"]], ap)
                    self.assertEqual(v_num, 0, ap)

    def test_texture_resize_updates_mip_sizey_and_xor_sizex(self):
        spec = importlib.util.spec_from_file_location("sync_ui_textures", ROOT / "scripts" / "sync_ui_textures.py")
        tex_mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(tex_mod)
        sync = load_sync()
        from PIL import Image

        # Use an already-patched wuwen_question asset (300x334) and resize both width and height (e.g. 300x334 -> 180x210)
        ap = "ZhuxianClient/Content/UI/UI_Texture/UI_DengLu/UI_TianRenWuWen_New/UI_W_wendao"
        ua = (ROOT / "assets" / "vi-base" / (ap + ".uasset")).read_bytes()
        ue = (ROOT / "assets" / "vi-base" / (ap + ".uexp")).read_bytes()
        new_img = Image.new("RGBA", (180, 210), (12, 34, 56, 255))
        out_ua, out_ue, _ = tex_mod.patch_texture_pair(ua, ue, new_img, (300, 334), (180, 210), label=ap)
        pkg = sync.verify_invariants(out_ua, out_ue, ap)
        names = [n[0] for n in pkg["names"]]
        pnone = out_ue.find(struct.pack("<II", names.index("None"), 0))
        ecnt = struct.unpack_from("<i", out_ue, pnone + 92)[0]
        off = struct.unpack_from("<q", out_ue, pnone + 100)[0] - len(out_ua)
        xor_sx, mip_sy = struct.unpack_from("<II", out_ue, off + ecnt)
        self.assertEqual(xor_sx ^ tex_mod.MIP_SIZEX_XOR, 180)
        self.assertEqual(mip_sy, 210)

    def test_no_stale_layout_widgets_remain_in_assets(self):
        for stale in (
            "assets/vi-hud/ZhuxianClient/Content/UI/MainUI_Layout.uasset",
            "assets/vi-base/ZhuxianClient/Content/UI/MainUI_Layout.uasset",
            "assets/vi-base/ZhuxianClient/Content/UI/UI_ExpBar/WB_ExpBar.uasset",
            "assets/vi-hud/ZhuxianClient/Content/UI/UI_MainMenu/WB_LimitedTimeEventMenu.uasset",
            "assets/vi-base/ZhuxianClient/Content/UI/UI_MainMenu/WB_LimitedTimeEventMenu.uasset",
        ):
            self.assertFalse((ROOT / stale).exists(), stale)


if __name__ == "__main__":
    unittest.main()
