"""Declarative UE4 font-binding patcher with upstream SHA-256 staleness gate.

Only player-name/guild-name Han-Viet FontObject references are patched on top
of stock widget blueprints from the current game build. No layout properties
are carried across game seasons.

Offline verification (`--verify`) requires only the committed manifest and
patched assets. Live PAK staleness checks (`--check-game-root`) accept an AES
key and Oodle DLL via CLI flags or environment variables so no game keys or
machine-local paths are stored in the repository.
"""
from __future__ import annotations

import argparse
import ctypes
import hashlib
import json
import os
import pathlib
import struct
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
MANIFEST_PATH = ROOT / "resources" / "ui-patches.manifest.json"
TEXTURE_MANIFEST_PATH = ROOT / "resources" / "ui-textures.manifest.json"
BUFF_PROOF_PATH = ROOT / "resources" / "player-name-buff-ui.source.json"
BASE_CONTENT_PREFIX = pathlib.Path("ZhuxianClient") / "Content" / "UI"
VI_BASE = ROOT / "assets" / "vi-base"
VI_HUD = ROOT / "assets" / "vi-hud"

# Exact UE4 FNameEntrySerialized hashes for constant injected FNames.
KNOWN_NAME_HASHES = {
    "WOJD_HV_PlayerName_Font": 0x3F1379E6,
    "/Game/UI/UI_Texture/UI_ziti/WOJD_HV_PlayerName_Font": 0xF555DC73,
    "ETextWrappingPolicy::DefaultWrapping": 0x4B11055C,
    "AutoWrapText": 0xAE3DCE36,
    "WrapTextAt": 0x4A02D6E2,
    "Justification": 0x836D61E3,
    "ETextJustify": 0xC441FA78,
    "ETextJustify::Center": 0x8A76E02D,
    "Play_LOGIN": 0xFA55121B,
    "/Game/WwiseAudio/SoundData/Events/Music/Music/LOGIN/Play_LOGIN": 0x577CCFE8,
}

BASE_ALLOWED_UASSETS = {
    "ZhuxianClient/Content/UI/UI_Texture/UI_ziti/WOJD_HV_PlayerName.uasset",
    "ZhuxianClient/Content/UI/UI_Texture/UI_ziti/WOJD_HV_PlayerName.uexp",
    "ZhuxianClient/Content/UI/UI_Texture/UI_ziti/WOJD_HV_PlayerName_Font.uasset",
    "ZhuxianClient/Content/UI/UI_Texture/UI_ziti/WOJD_HV_PlayerName_Font.uexp",
}

def _declared_texture_uassets() -> set[str]:
    if not TEXTURE_MANIFEST_PATH.exists():
        return set()
    tex_manifest = json.loads(TEXTURE_MANIFEST_PATH.read_bytes())
    return {
        f"{entry['asset_path']}{ext}"
        for entry in tex_manifest["textures"]
        for ext in (".uasset", ".uexp")
    }

DEFAULT_PATCH_SPECS = [
    {
        "rel_path": "UI_TiShi/WB_Tips_Buff_new",
        "pak_uasset": "pakchunk16-Windows.pak",
        "pak_uexp": "pakchunk16-Windows.pak",
        "target_font": "FZShengSKSJW_Zhong_Font",
        "bind_font": "WOJD_HV_PlayerName_Font",
        "bind_package": "/Game/UI/UI_Texture/UI_ziti/WOJD_HV_PlayerName_Font",
        "widgets": ["Txt_BuffSource_name"],
        "scalar_edits": [],
        "emit_hud": True,
    },
    {
        "rel_path": "UI_ZuDui/WB_TeamMember_Item",
        "pak_uasset": "pakchunk16-Windows.pak",
        "pak_uexp": "pakchunk16-Windows.pak",
        "target_font": "FZShengSKSJW_Zhong_Font",
        "bind_font": "WOJD_HV_PlayerName_Font",
        "bind_package": "/Game/UI/UI_Texture/UI_ziti/WOJD_HV_PlayerName_Font",
        "widgets": ["Txt_Name", "Txt_ResurrectName"],
        "scalar_edits": [],
        "emit_hud": True,
    },
    {
        "rel_path": "UI_ZuDui/UI_TuanDui/WB_TuanDuiPlayer_Item",
        "pak_uasset": "pakchunk16-Windows_0_P.pak",
        "pak_uexp": "pakchunk16-Windows_0_P.pak",
        "target_font": "FZShengSKSJW_Zhong_Font",
        "bind_font": "WOJD_HV_PlayerName_Font",
        "bind_package": "/Game/UI/UI_Texture/UI_ziti/WOJD_HV_PlayerName_Font",
        "widgets": ["Txt_Name", "Txt_ResurrectName"],
        "scalar_edits": [],
        "emit_hud": True,
    },
    {
        "rel_path": "UI_ActorAttached/WB_TargetInfo3D",
        "pak_uasset": "pakchunk16-Windows.pak",
        "pak_uexp": "pakchunk16-Windows_0_P.pak",
        "target_font": "FZShengSKSJW_Zhong_Font",
        "bind_font": "WOJD_HV_PlayerName_Font",
        "bind_package": "/Game/UI/UI_Texture/UI_ziti/WOJD_HV_PlayerName_Font",
        "widgets": ["Txt_Faction", "Txt_TgtName"],
        "scalar_edits": [],
        "emit_hud": True,
    },
    {
        "rel_path": "UI_Character/WB_CharacterMain",
        "pak_uasset": "pakchunk16-Windows.pak",
        "pak_uexp": "pakchunk16-Windows.pak",
        "target_font": "FZShengSKSJW_Zhong_Font",
        "bind_font": "WOJD_HV_PlayerName_Font",
        "bind_package": "/Game/UI/UI_Texture/UI_ziti/WOJD_HV_PlayerName_Font",
        "widgets": ["Txt_Name", "Txt_Faction"],
        "scalar_edits": [],
        "emit_hud": True,
    },
    {
        "rel_path": "UI_MainMenu/WB_LimitedTimeEventMenu_Item",
        "pak_uasset": "pakchunk16-Windows.pak",
        "pak_uexp": "pakchunk16-Windows_0_P.pak",
        "target_font": "FZShengSKSJW_Zhong_Font",
        "bind_font": "WOJD_HV_PlayerName_Font",
        "bind_package": "/Game/UI/UI_Texture/UI_ziti/WOJD_HV_PlayerName_Font",
        "widgets": [],
        "item_wrap_cell": True,
        "scalar_edits": [],
        "emit_hud": True,
    },
    {
        "rel_path": "UI_ZhanDou/WB_ExpBar",
        "pak_uasset": "pakchunk16-Windows.pak",
        "pak_uexp": "pakchunk16-Windows.pak",
        "target_font": "FZShengSKSJW_Zhong_Font",
        "bind_font": "WOJD_HV_PlayerName_Font",
        "bind_package": "/Game/UI/UI_Texture/UI_ziti/WOJD_HV_PlayerName_Font",
        "widgets": ["Txt_Name", "Txt_ServerName"],
        "scalar_edits": [],
        "emit_hud": True,
    },
    {
        "rel_path": "UI_ZhanDou/WB_TargetInfo",
        "pak_uasset": "pakchunk16-Windows.pak",
        "pak_uexp": "pakchunk16-Windows_0_P.pak",
        "target_font": "FZShengSKSJW_Zhong_Font",
        "bind_font": "WOJD_HV_PlayerName_Font",
        "bind_package": "/Game/UI/UI_Texture/UI_ziti/WOJD_HV_PlayerName_Font",
        "widgets": ["Txt_TgtName"],
        "scalar_edits": [],
        "emit_hud": True,
    },
    {
        "rel_path": "UI_ZhanDou/WB_SecondTarget",
        "pak_uasset": "pakchunk16-Windows.pak",
        "pak_uexp": "pakchunk16-Windows.pak",
        "target_font": "FZShengSKSJW_Zhong_Font",
        "bind_font": "WOJD_HV_PlayerName_Font",
        "bind_package": "/Game/UI/UI_Texture/UI_ziti/WOJD_HV_PlayerName_Font",
        "widgets": ["Txt_TgtName"],
        "scalar_edits": [],
        "emit_hud": True,
    },
    {
        "rel_path": "UI_ZhanDou/WB_LockTargetInfo",
        "pak_uasset": "pakchunk16-Windows.pak",
        "pak_uexp": "pakchunk16-Windows.pak",
        "target_font": "FZShengSKSJW_Zhong_Font",
        "bind_font": "WOJD_HV_PlayerName_Font",
        "bind_package": "/Game/UI/UI_Texture/UI_ziti/WOJD_HV_PlayerName_Font",
        "widgets": ["Txt_TgtName"],
        "scalar_edits": [],
        "emit_hud": True,
    },
    {
        "rel_path": "UI_Explore/WB_ExploreHandbook",
        "pak_uasset": "pakchunk16-Windows.pak",
        "pak_uexp": "pakchunk16-Windows_0_P.pak",
        "target_font": "FZShengSKSJW_Zhong_Font",
        "bind_font": "WOJD_HV_PlayerName_Font",
        "bind_package": "/Game/UI/UI_Texture/UI_ziti/WOJD_HV_PlayerName_Font",
        "widgets": [],
        "extra_names": ["ETextWrappingPolicy::DefaultWrapping"],
        "scalar_edits": [
            {"export": "Border_BJY_Keyword", "export_index": 20, "property": "ImageSize", "kind": "vector2d", "expected": [28.0, 60.0], "value": [76.0, 60.0]},
            {"export": "Border_BJY_Title", "export_index": 21, "property": "ImageSize", "kind": "vector2d", "expected": [40.0, 160.0], "value": [108.0, 160.0]},
            {"export": "Border_HYX_Keyword", "export_index": 22, "property": "ImageSize", "kind": "vector2d", "expected": [28.0, 66.0], "value": [76.0, 66.0]},
            {"export": "Border_HYX_Title", "export_index": 23, "property": "ImageSize", "kind": "vector2d", "expected": [40.0, 160.0], "value": [108.0, 160.0]},
            {"export": "Border_JNWW_Keyword", "export_index": 24, "property": "ImageSize", "kind": "vector2d", "expected": [28.0, 66.0], "value": [76.0, 66.0]},
            {"export": "Border_JNWW_Title", "export_index": 25, "property": "ImageSize", "kind": "vector2d", "expected": [40.0, 160.0], "value": [108.0, 160.0]},
            {"export": "Border_TYXF_Keyword", "export_index": 26, "property": "ImageSize", "kind": "vector2d", "expected": [28.0, 66.0], "value": [76.0, 66.0]},
            {"export": "Border_TYXF_Title", "export_index": 27, "property": "ImageSize", "kind": "vector2d", "expected": [40.0, 160.0], "value": [108.0, 160.0]},
            {"export": "Border_XSDQ_Keyword", "export_index": 28, "property": "ImageSize", "kind": "vector2d", "expected": [28.0, 66.0], "value": [76.0, 66.0]},
            {"export": "Border_XSDQ_Title", "export_index": 29, "property": "ImageSize", "kind": "vector2d", "expected": [40.0, 160.0], "value": [108.0, 160.0]},
            {"export": "Border_YRL_Keyword", "export_index": 30, "property": "ImageSize", "kind": "vector2d", "expected": [28.0, 66.0], "value": [76.0, 66.0]},
            {"export": "Border_YRL_Title", "export_index": 31, "property": "ImageSize", "kind": "vector2d", "expected": [40.0, 160.0], "value": [108.0, 160.0]},
            {"export": "Border_ZSBT_Keyword", "export_index": 32, "property": "ImageSize", "kind": "vector2d", "expected": [28.0, 66.0], "value": [76.0, 66.0]},
            {"export": "Border_ZSBT_Title", "export_index": 33, "property": "ImageSize", "kind": "vector2d", "expected": [40.0, 160.0], "value": [108.0, 160.0]},
            {"export": "HorizontalBoxSlot_2", "export_index": 233, "property": "Left", "kind": "float", "expected": -30.0, "value": 0.0},
            {"export": "HorizontalBoxSlot_2", "export_index": 233, "property": "Top", "kind": "float", "expected": -35.0, "value": 0.0},
            {"export": "HorizontalBoxSlot_3", "export_index": 234, "property": "Top", "kind": "float", "expected": -18.0, "value": 0.0},
            {"export": "HorizontalBoxSlot_2", "export_index": 236, "property": "Left", "kind": "float", "expected": -30.0, "value": 0.0},
            {"export": "HorizontalBoxSlot_3", "export_index": 237, "property": "Top", "kind": "float", "expected": 52.0, "value": 180.0},
            {"export": "HorizontalBoxSlot_2", "export_index": 239, "property": "Left", "kind": "float", "expected": -78.0, "value": 0.0},
            {"export": "HorizontalBoxSlot_2", "export_index": 239, "property": "Top", "kind": "float", "expected": -33.0, "value": 0.0},
            {"export": "HorizontalBoxSlot_3", "export_index": 240, "property": "Top", "kind": "float", "expected": -23.0, "value": 0.0},
            {"export": "HorizontalBoxSlot_0", "export_index": 241, "property": "Right", "kind": "float", "expected": -168.0, "value": 0.0},
            {"export": "HorizontalBoxSlot_1", "export_index": 244, "property": "Left", "kind": "float", "expected": -12.0, "value": 0.0},
            {"export": "HorizontalBoxSlot_1", "export_index": 248, "property": "Left", "kind": "float", "expected": -25.0, "value": 0.0},
            {"export": "HorizontalBoxSlot_1", "export_index": 248, "property": "Bottom", "kind": "float", "expected": -72.0, "value": 0.0},
            {"export": "SizeBox_18", "export_index": 891, "property": "WidthOverride", "kind": "float", "expected": 44.0, "value": 112.0},
            {"export": "SizeBox_19", "export_index": 892, "property": "WidthOverride", "kind": "float", "expected": 32.0, "value": 80.0},
            {"export": "SizeBox_20", "export_index": 894, "property": "WidthOverride", "kind": "float", "expected": 44.0, "value": 112.0},
            {"export": "SizeBox_21", "export_index": 895, "property": "WidthOverride", "kind": "float", "expected": 32.0, "value": 80.0},
            {"export": "SizeBox_24", "export_index": 897, "property": "WidthOverride", "kind": "float", "expected": 44.0, "value": 112.0},
            {"export": "SizeBox_25", "export_index": 898, "property": "WidthOverride", "kind": "float", "expected": 32.0, "value": 80.0},
            {"export": "SizeBox_28", "export_index": 901, "property": "WidthOverride", "kind": "float", "expected": 44.0, "value": 112.0},
            {"export": "SizeBox_29", "export_index": 902, "property": "WidthOverride", "kind": "float", "expected": 32.0, "value": 80.0},
            {"export": "SizeBox_32", "export_index": 906, "property": "WidthOverride", "kind": "float", "expected": 44.0, "value": 112.0},
            {"export": "SizeBox_33", "export_index": 907, "property": "WidthOverride", "kind": "float", "expected": 32.0, "value": 80.0},
            {"export": "SizeBox_36", "export_index": 910, "property": "WidthOverride", "kind": "float", "expected": 44.0, "value": 112.0},
            {"export": "SizeBox_37", "export_index": 911, "property": "WidthOverride", "kind": "float", "expected": 32.0, "value": 80.0},
            {"export": "SizeBox_40", "export_index": 913, "property": "WidthOverride", "kind": "float", "expected": 44.0, "value": 112.0},
            {"export": "SizeBox_41", "export_index": 914, "property": "WidthOverride", "kind": "float", "expected": 32.0, "value": 80.0},
            {"export": "Text_Level", "export_index": 988, "property": "Size", "kind": "int", "expected": 26, "value": 16},
            {"export": "Txt_Sublevel", "export_index": 1030, "property": "Size", "kind": "int", "expected": 12, "value": 10},
            {"export": "TextBlock_10", "export_index": 991, "property": "WrappingPolicy", "kind": "enum", "enum_type": "ETextWrappingPolicy", "expected": "ETextWrappingPolicy::AllowPerCharacterWrapping", "value": "ETextWrappingPolicy::DefaultWrapping"},
            {"export": "TextBlock_11", "export_index": 992, "property": "WrappingPolicy", "kind": "enum", "enum_type": "ETextWrappingPolicy", "expected": "ETextWrappingPolicy::AllowPerCharacterWrapping", "value": "ETextWrappingPolicy::DefaultWrapping"},
            {"export": "TextBlock_14", "export_index": 995, "property": "WrappingPolicy", "kind": "enum", "enum_type": "ETextWrappingPolicy", "expected": "ETextWrappingPolicy::AllowPerCharacterWrapping", "value": "ETextWrappingPolicy::DefaultWrapping"},
            {"export": "TextBlock_15", "export_index": 996, "property": "WrappingPolicy", "kind": "enum", "enum_type": "ETextWrappingPolicy", "expected": "ETextWrappingPolicy::AllowPerCharacterWrapping", "value": "ETextWrappingPolicy::DefaultWrapping"},
            {"export": "TextBlock_18", "export_index": 1000, "property": "WrappingPolicy", "kind": "enum", "enum_type": "ETextWrappingPolicy", "expected": "ETextWrappingPolicy::AllowPerCharacterWrapping", "value": "ETextWrappingPolicy::DefaultWrapping"},
            {"export": "TextBlock_19", "export_index": 1001, "property": "WrappingPolicy", "kind": "enum", "enum_type": "ETextWrappingPolicy", "expected": "ETextWrappingPolicy::AllowPerCharacterWrapping", "value": "ETextWrappingPolicy::DefaultWrapping"},
            {"export": "TextBlock_22", "export_index": 1002, "property": "WrappingPolicy", "kind": "enum", "enum_type": "ETextWrappingPolicy", "expected": "ETextWrappingPolicy::AllowPerCharacterWrapping", "value": "ETextWrappingPolicy::DefaultWrapping"},
            {"export": "TextBlock_23", "export_index": 1003, "property": "WrappingPolicy", "kind": "enum", "enum_type": "ETextWrappingPolicy", "expected": "ETextWrappingPolicy::AllowPerCharacterWrapping", "value": "ETextWrappingPolicy::DefaultWrapping"},
            {"export": "TextBlock_26", "export_index": 1004, "property": "WrappingPolicy", "kind": "enum", "enum_type": "ETextWrappingPolicy", "expected": "ETextWrappingPolicy::AllowPerCharacterWrapping", "value": "ETextWrappingPolicy::DefaultWrapping"},
            {"export": "TextBlock_27", "export_index": 1005, "property": "WrappingPolicy", "kind": "enum", "enum_type": "ETextWrappingPolicy", "expected": "ETextWrappingPolicy::AllowPerCharacterWrapping", "value": "ETextWrappingPolicy::DefaultWrapping"},
            {"export": "TextBlock_30", "export_index": 1007, "property": "WrappingPolicy", "kind": "enum", "enum_type": "ETextWrappingPolicy", "expected": "ETextWrappingPolicy::AllowPerCharacterWrapping", "value": "ETextWrappingPolicy::DefaultWrapping"},
            {"export": "TextBlock_31", "export_index": 1008, "property": "WrappingPolicy", "kind": "enum", "enum_type": "ETextWrappingPolicy", "expected": "ETextWrappingPolicy::AllowPerCharacterWrapping", "value": "ETextWrappingPolicy::DefaultWrapping"},
            {"export": "TextBlock_410", "export_index": 1009, "property": "WrappingPolicy", "kind": "enum", "enum_type": "ETextWrappingPolicy", "expected": "ETextWrappingPolicy::AllowPerCharacterWrapping", "value": "ETextWrappingPolicy::DefaultWrapping"},
            {"export": "TextBlock_547", "export_index": 1012, "property": "WrappingPolicy", "kind": "enum", "enum_type": "ETextWrappingPolicy", "expected": "ETextWrappingPolicy::AllowPerCharacterWrapping", "value": "ETextWrappingPolicy::DefaultWrapping"},
            {"export": "VerticalBoxSlot_1", "export_index": 1059, "property": "Top", "kind": "float", "expected": -37.0, "value": 0.0},
        ],
        "emit_hud": True,
    },
    {
        "rel_path": "UI_RenWu/UI_NewRenWu/WB_RenWuRiZhi_Detail",
        "pak_uasset": "pakchunk16-Windows.pak",
        "pak_uexp": "pakchunk16-Windows_0_P.pak",
        "target_font": "FZShengSKSJW_Zhong_Font",
        "bind_font": "WOJD_HV_PlayerName_Font",
        "bind_package": "/Game/UI/UI_Texture/UI_ziti/WOJD_HV_PlayerName_Font",
        "widgets": [],
        "scalar_edits": [
            {"export": "Txt_RenWuTitle", "property": "Size", "kind": "int", "expected": 18, "value": 13},
        ],
        "emit_hud": True,
    },
    {
        "rel_path": "UI_ZhanDou/UI_NewZhanDou/WB_NormalFunction_Item",
        "pak_uasset": "pakchunk16-Windows.pak",
        "pak_uexp": "pakchunk16-Windows.pak",
        "target_font": "FZShengSKSJW_Zhong_Font",
        "bind_font": "WOJD_HV_PlayerName_Font",
        "bind_package": "/Game/UI/UI_Texture/UI_ziti/WOJD_HV_PlayerName_Font",
        "widgets": [],
        "scalar_edits": [
            {"export": "Txt_SetName", "property": "Size", "kind": "int", "expected": 12, "value": 9},
        ],
        "emit_hud": True,
    },
    {
        "rel_path": "UI_EscMenu/WB_EscMenu_Main",
        "pak_uasset": "pakchunk16-Windows.pak",
        "pak_uexp": "pakchunk16-Windows.pak",
        "target_font": "FZShengSKSJW_Zhong_Font",
        "bind_font": "WOJD_HV_PlayerName_Font",
        "bind_package": "/Game/UI/UI_Texture/UI_ziti/WOJD_HV_PlayerName_Font",
        "widgets": [],
        "scalar_edits": [
            {"export": "Image", "property": "ImageSize", "kind": "vector2d", "expected": [110.0, 24.0], "value": [152.0, 24.0]},
            {"export": "Image_1", "property": "ImageSize", "kind": "vector2d", "expected": [110.0, 24.0], "value": [152.0, 24.0]},
            {"export": "Image_19", "property": "ImageSize", "kind": "vector2d", "expected": [110.0, 24.0], "value": [152.0, 24.0]},
            {"export": "Image_2", "property": "ImageSize", "kind": "vector2d", "expected": [110.0, 24.0], "value": [152.0, 24.0]},
            {"export": "Image_3", "property": "ImageSize", "kind": "vector2d", "expected": [110.0, 24.0], "value": [152.0, 24.0]},
            {"export": "Image_4", "property": "ImageSize", "kind": "vector2d", "expected": [110.0, 24.0], "value": [152.0, 24.0]},
            {"export": "Image_7", "property": "ImageSize", "kind": "vector2d", "expected": [40.0, 24.0], "value": [96.0, 24.0]},
            {"export": "Image_104", "property": "ImageSize", "kind": "vector2d", "expected": [40.0, 24.0], "value": [96.0, 24.0]},
            {"export": "Image_190", "property": "ImageSize", "kind": "vector2d", "expected": [40.0, 24.0], "value": [96.0, 24.0]},
            {"export": "Image_287", "property": "ImageSize", "kind": "vector2d", "expected": [40.0, 24.0], "value": [96.0, 24.0]},
            {"export": "Image_381", "property": "ImageSize", "kind": "vector2d", "expected": [40.0, 24.0], "value": [96.0, 24.0]},
            {"export": "Image_493", "property": "ImageSize", "kind": "vector2d", "expected": [40.0, 24.0], "value": [96.0, 24.0]},
        ],
        "emit_hud": True,
    },
    {
        "rel_path": "UI_TiShi/WB_Tips_Skill_new",
        "pak_uasset": "pakchunk16-Windows.pak",
        "pak_uexp": "pakchunk16-Windows.pak",
        "target_font": "FZShengSKSJW_Zhong_Font",
        "bind_font": "WOJD_HV_PlayerName_Font",
        "bind_package": "/Game/UI/UI_Texture/UI_ziti/WOJD_HV_PlayerName_Font",
        "widgets": [],
        "scalar_edits": [
            {"export": "SBox_Label_1", "property": "WidthOverride", "kind": "float", "expected": 21.0, "value": 46.0},
            {"export": "SBox_Label_2", "property": "WidthOverride", "kind": "float", "expected": 21.0, "value": 46.0},
            {"export": "SBox_Label_3", "property": "WidthOverride", "kind": "float", "expected": 21.0, "value": 46.0},
            {"export": "Txt_label_1", "property": "Size", "kind": "int", "expected": 11, "value": 9},
            {"export": "Txt_Label_2", "property": "Size", "kind": "int", "expected": 11, "value": 9},
            {"export": "Txt_Label_3", "property": "Size", "kind": "int", "expected": 11, "value": 9},
        ],
        "emit_hud": True,
    },
    {
        "rel_path": "UI_TiShi/WB_Tips_ZhuangBeiItem_Attributes_Item",
        "pak_uasset": "pakchunk16-Windows.pak",
        "pak_uexp": "pakchunk16-Windows.pak",
        "target_font": "FZShengSKSJW_Zhong_Font",
        "bind_font": "WOJD_HV_PlayerName_Font",
        "bind_package": "/Game/UI/UI_Texture/UI_ziti/WOJD_HV_PlayerName_Font",
        "widgets": [],
        "scalar_edits": [
            {"export": "SizeBox_0", "property": "WidthOverride", "kind": "float", "expected": 70.0, "value": 138.0},
            {"export": "SizeBox_1", "property": "WidthOverride", "kind": "float", "expected": 40.0, "value": 64.0},
            {"export": "HorizontalBoxSlot_2", "property": "Left", "kind": "float", "expected": 4.0, "value": 8.0},
        ],
        "emit_hud": True,
    },
    {
        "rel_path": "UI_TiShi/WB_Tips_ZhuangBeiItem_Instance",
        "pak_uasset": "pakchunk16-Windows.pak",
        "pak_uexp": "pakchunk16-Windows.pak",
        "target_font": "FZShengSKSJW_Zhong_Font",
        "bind_font": "WOJD_HV_PlayerName_Font",
        "bind_package": "/Game/UI/UI_Texture/UI_ziti/WOJD_HV_PlayerName_Font",
        "widgets": [],
        "scalar_edits": [
            {"export": "Txt_ItemName", "property": "WrapTextAt", "kind": "float", "expected": 232.0, "value": 268.0},
        ],
        "emit_hud": True,
    },
    {
        "rel_path": "UI_TiShi/WB_Tips_BaoGuoItem",
        "pak_uasset": "pakchunk16-Windows_0_P.pak",
        "pak_uexp": "pakchunk16-Windows_0_P.pak",
        "target_font": "FZShengSKSJW_Zhong_Font",
        "bind_font": "WOJD_HV_PlayerName_Font",
        "bind_package": "/Game/UI/UI_Texture/UI_ziti/WOJD_HV_PlayerName_Font",
        "widgets": [],
        "scalar_edits": [
            {"export": "Txt_ItemName", "property": "WrapTextAt", "kind": "float", "expected": 203.981, "value": 260.0},
        ],
        "emit_hud": True,
    },
    {
        "rel_path": "UI_DengLu/WB_AccountLogin",
        "pak_uasset": "pakchunk16-Windows.pak",
        "pak_uexp": "pakchunk16-Windows_0_P.pak",
        "target_font": ["FZLanTYJW_Font", "FZShengSKSJW_Zhong_Font"],
        "bind_font": "WOJD_HV_PlayerName_Font",
        "bind_package": "/Game/UI/UI_Texture/UI_ziti/WOJD_HV_PlayerName_Font",
        "widgets": ["Txt_ServerName", "EdiTxt_Server"],
        "scalar_edits": [],
        "emit_hud": True,
    },
    {
        "rel_path": "UI_DengLu/WB_ServerList",
        "pak_uasset": "pakchunk16-Windows.pak",
        "pak_uexp": "pakchunk16-Windows.pak",
        "target_font": "FZShengSKSJW_Zhong_Font",
        "bind_font": "WOJD_HV_PlayerName_Font",
        "bind_package": "/Game/UI/UI_Texture/UI_ziti/WOJD_HV_PlayerName_Font",
        "widgets": ["Txt_ServerName", "Txt_ServerName_1", "Txt_ServerName_2", "Txt_ServerName_3"],
        "scalar_edits": [],
        "emit_hud": True,
    },
    {
        "rel_path": "UI_DengLu/WB_ServerList_Item",
        "pak_uasset": "pakchunk16-Windows.pak",
        "pak_uexp": "pakchunk16-Windows.pak",
        "target_font": "FZShengSKSJW_Zhong_Font",
        "bind_font": "WOJD_HV_PlayerName_Font",
        "bind_package": "/Game/UI/UI_Texture/UI_ziti/WOJD_HV_PlayerName_Font",
        "widgets": ["Txt_ServerName"],
        "scalar_edits": [],
        "emit_hud": True,
    },
    {
        "rel_path": "UI_DengLu/WB_ServerList_Group_Item",
        "pak_uasset": "pakchunk16-Windows.pak",
        "pak_uexp": "pakchunk16-Windows.pak",
        "target_font": "FZShengSKSJW_Zhong_Font",
        "bind_font": "WOJD_HV_PlayerName_Font",
        "bind_package": "/Game/UI/UI_Texture/UI_ziti/WOJD_HV_PlayerName_Font",
        "widgets": ["Txt_ServerGroupName"],
        "scalar_edits": [],
        "emit_hud": True,
    },
    {
        "rel_path": "UI_DengLu/WB_XuanZeJueSe",
        "pak_uasset": "pakchunk16-Windows.pak",
        "pak_uexp": "pakchunk16-Windows_0_P.pak",
        "login_back_audio_sync": True,
        "widgets": ["Btn_QuitGame"],
        "emit_hud": True,
    },
    {
        "rel_path": "UI_DengLu/WB_XuanZeJueSeItem",
        "pak_uasset": "pakchunk16-Windows.pak",
        "pak_uexp": "pakchunk16-Windows.pak",
        "target_font": "FZShengSKSJW_Zhong_Font",
        "bind_font": "WOJD_HV_PlayerName_Font",
        "bind_package": "/Game/UI/UI_Texture/UI_ziti/WOJD_HV_PlayerName_Font",
        "widgets": ["Txt_PlayerName"],
        "scalar_edits": [],
        "emit_hud": True,
    },
    {
        "rel_path": "UI_DengLu/WB_JueSeList_Item",
        "pak_uasset": "pakchunk16-Windows.pak",
        "pak_uexp": "pakchunk16-Windows.pak",
        "target_font": "FZLanTYJW_Font",
        "bind_font": "WOJD_HV_PlayerName_Font",
        "bind_package": "/Game/UI/UI_Texture/UI_ziti/WOJD_HV_PlayerName_Font",
        "widgets": ["Txt_PlayerName"],
        "scalar_edits": [],
        "emit_hud": True,
    },
    {
        "rel_path": "UI_DengLu/CharacterManager/WB_CharacterManagerList_Group",
        "pak_uasset": "pakchunk16-Windows.pak",
        "pak_uexp": "pakchunk16-Windows.pak",
        "target_font": "FZShengSKSJW_Zhong_Font",
        "bind_font": "WOJD_HV_PlayerName_Font",
        "bind_package": "/Game/UI/UI_Texture/UI_ziti/WOJD_HV_PlayerName_Font",
        "widgets": ["Txt_OriginalServer"],
        "scalar_edits": [],
        "emit_hud": True,
    },
    {
        "rel_path": "UI_DengLu/CharacterManager/WB_CharacterManagerList_Item",
        "pak_uasset": "pakchunk16-Windows.pak",
        "pak_uexp": "pakchunk16-Windows.pak",
        "target_font": "FZShengSKSJW_Zhong_Font",
        "bind_font": "WOJD_HV_PlayerName_Font",
        "bind_package": "/Game/UI/UI_Texture/UI_ziti/WOJD_HV_PlayerName_Font",
        "widgets": ["Txt_CharacterName"],
        "scalar_edits": [],
        "emit_hud": True,
    },
    {
        "rel_path": "UI_Entertainment/WB_XiuXian_DaTing",
        "pak_uasset": "pakchunk16-Windows.pak",
        "pak_uexp": "pakchunk16-Windows.pak",
        "target_font": "FZShengSKSJW_Zhong_Font",
        "bind_font": "WOJD_HV_PlayerName_Font",
        "bind_package": "/Game/UI/UI_Texture/UI_ziti/WOJD_HV_PlayerName_Font",
        "widgets": ["Text_Name"],
        "scalar_edits": [],
        "emit_hud": True,
    },
    {
        "rel_path": "UI_PaiHangBang/WB_PaiHangBang",
        "pak_uasset": "pakchunk16-Windows_0_P.pak",
        "pak_uexp": "pakchunk16-Windows_0_P.pak",
        "target_font": "FZShengSKSJW_Zhong_Font",
        "bind_font": "WOJD_HV_PlayerName_Font",
        "bind_package": "/Game/UI/UI_Texture/UI_ziti/WOJD_HV_PlayerName_Font",
        "widgets": ["Txt_Name", "Txt_BangPaiName"],
        "scalar_edits": [],
        "emit_hud": True,
    },
    {
        "rel_path": "UI_PaiHangBang/WB_PaiHangBang_Detail_Item_4",
        "pak_uasset": "pakchunk16-Windows.pak",
        "pak_uexp": "pakchunk16-Windows.pak",
        "target_font": "FZShengSKSJW_Zhong_Font",
        "bind_font": "WOJD_HV_PlayerName_Font",
        "bind_package": "/Game/UI/UI_Texture/UI_ziti/WOJD_HV_PlayerName_Font",
        "widgets": ["Txt_Detail", "Txt_Detail_1"],
        "scalar_edits": [],
        "emit_hud": True,
    },
    {
        "rel_path": "UI_PaiHangBang/WB_PaiHangBang_Detail_Item_5",
        "pak_uasset": "pakchunk16-Windows.pak",
        "pak_uexp": "pakchunk16-Windows.pak",
        "target_font": "FZShengSKSJW_Zhong_Font",
        "bind_font": "WOJD_HV_PlayerName_Font",
        "bind_package": "/Game/UI/UI_Texture/UI_ziti/WOJD_HV_PlayerName_Font",
        "widgets": [f"Txt_Name_{i}" for i in range(1, 6)],
        "scalar_edits": [],
        "emit_hud": True,
    },
    {
        "rel_path": "UI_PaiHangBang/WB_PaiHangBang_Detail_Item_7",
        "pak_uasset": "pakchunk16-Windows.pak",
        "pak_uexp": "pakchunk16-Windows.pak",
        "target_font": "FZShengSKSJW_Zhong_Font",
        "bind_font": "WOJD_HV_PlayerName_Font",
        "bind_package": "/Game/UI/UI_Texture/UI_ziti/WOJD_HV_PlayerName_Font",
        "widgets": ["Txt_Detail"],
        "scalar_edits": [],
        "emit_hud": True,
    },
    {
        "rel_path": "UI_PaiHangBang/WB_PaiHangBang_Detail_Item_8",
        "pak_uasset": "pakchunk16-Windows.pak",
        "pak_uexp": "pakchunk16-Windows.pak",
        "target_font": "FZShengSKSJW_Zhong_Font",
        "bind_font": "WOJD_HV_PlayerName_Font",
        "bind_package": "/Game/UI/UI_Texture/UI_ziti/WOJD_HV_PlayerName_Font",
        "widgets": [f"Txt_Name_{i}" for i in range(1, 26)],
        "scalar_edits": [],
        "emit_hud": True,
    },
    {
        "rel_path": "UI_PaiHangBang/WB_PaiHangBang_Detail_Item_Content",
        "pak_uasset": "pakchunk16-Windows.pak",
        "pak_uexp": "pakchunk16-Windows.pak",
        "target_font": "FZShengSKSJW_Zhong_Font",
        "bind_font": "WOJD_HV_PlayerName_Font",
        "bind_package": "/Game/UI/UI_Texture/UI_ziti/WOJD_HV_PlayerName_Font",
        "widgets": ["Txt_Name_1"],
        "scalar_edits": [],
        "emit_hud": True,
    },
    {
        "rel_path": "UI_Common/WB_SeasonLabel_Detailed",
        "pak_uasset": "pakchunk16-Windows.pak",
        "pak_uexp": "pakchunk16-Windows.pak",
        "target_font": "FZShengSKSJW_Zhong_Font",
        "bind_font": "WOJD_HV_PlayerName_Font",
        "bind_package": "/Game/UI/UI_Texture/UI_ziti/WOJD_HV_PlayerName_Font",
        "widgets": [],
        "scalar_edits": [
            {"export": "OverlaySlot_0", "export_index": 6, "property": "Left", "kind": "float", "expected": 70.0, "value": 48.0},
            {"export": "Txt_SeasonName", "export_index": 11, "property": "Size", "kind": "int", "expected": 12, "value": 10},
        ],
        "emit_hud": True,
    },
    {
        "rel_path": "UI_Common/WB_SeasonComboBox",
        "pak_uasset": "pakchunk16-Windows.pak",
        "pak_uexp": "pakchunk16-Windows.pak",
        "target_font": "FZShengSKSJW_Zhong_Font",
        "bind_font": "WOJD_HV_PlayerName_Font",
        "bind_package": "/Game/UI/UI_Texture/UI_ziti/WOJD_HV_PlayerName_Font",
        "widgets": [],
        "scalar_edits": [
            {"export": "Txt_SeasonName", "export_index": 17, "property": "Size", "kind": "int", "expected": 12, "value": 10},
        ],
        "emit_hud": True,
    },
    {
        "rel_path": "UI_Common/WB_SeasonComboBox_Menu_Item",
        "pak_uasset": "pakchunk16-Windows.pak",
        "pak_uexp": "pakchunk16-Windows.pak",
        "target_font": "FZShengSKSJW_Zhong_Font",
        "bind_font": "WOJD_HV_PlayerName_Font",
        "bind_package": "/Game/UI/UI_Texture/UI_ziti/WOJD_HV_PlayerName_Font",
        "widgets": [],
        "scalar_edits": [
            {"export": "Txt_SeasonName", "export_index": 9, "property": "Size", "kind": "int", "expected": 12, "value": 10},
        ],
        "emit_hud": True,
    },
    # --- Phase 3: 10 new UI widget blueprints ---
    {
        "rel_path": "UI_BaoGuo/WB_BaoGuo_Resourse_Item",
        "pak_uasset": "pakchunk16-Windows.pak",
        "pak_uexp": "pakchunk16-Windows.pak",
        "target_font": "FZShengSKSJW_Zhong_Font",
        "bind_font": "WOJD_HV_PlayerName_Font",
        "bind_package": "/Game/UI/UI_Texture/UI_ziti/WOJD_HV_PlayerName_Font",
        "widgets": [],
        "resourse_item_wrap": True,
        "extra_names": ["AutoWrapText", "WrapTextAt", "Justification", "ETextJustify", "ETextJustify::Center"],
        "scalar_edits": [],
        "emit_hud": True,
    },
    {
        "rel_path": "UI_FeaturedEvent/WB_NewVersionPreview_Item_S5",
        "pak_uasset": "pakchunk16-Windows.pak",
        "pak_uexp": "pakchunk16-Windows.pak",
        "target_font": "FZBWK",
        "bind_font": "WOJD_HV_PlayerName_Font",
        "bind_package": "/Game/UI/UI_Texture/UI_ziti/WOJD_HV_PlayerName_Font",
        "widgets": [],
        "scalar_edits": [
            {"export": "CanvasPanelSlot_12", "export_index": 10, "property": "Top", "kind": "float", "expected": 430.0, "value": 418.0},
            {"export": "Txt_Title", "export_index": 61, "property": "Size", "kind": "int", "expected": 20, "value": 15},
            {"export": "Txt_TtileSub", "export_index": 63, "property": "Size", "kind": "int", "expected": 12, "value": 11},
        ],
        "emit_hud": True,
    },
    {
        "rel_path": "UI_ChapterReview/WB_ChapterReview_Item_1",
        "pak_uasset": "pakchunk16-Windows.pak",
        "pak_uexp": "pakchunk16-Windows.pak",
        "target_font": "FZShengSKSJW_Zhong_Font",
        "bind_font": "WOJD_HV_PlayerName_Font",
        "bind_package": "/Game/UI/UI_Texture/UI_ziti/WOJD_HV_PlayerName_Font",
        "widgets": [],
        "scalar_edits": [
            {"export": "OverlaySlot_1", "export_index": 71, "property": "Left", "kind": "float", "expected": -6.0, "value": -18.0},
            {"export": "SizeBox_107", "export_index": 79, "property": "WidthOverride", "kind": "float", "expected": 48.0, "value": 76.0},
            {"export": "Txt_Chapter", "export_index": 89, "property": "Size", "kind": "int", "expected": 14, "value": 11},
            {"export": "Txt_Chapter", "export_index": 89, "property": "WrapTextAt", "kind": "float", "expected": 30.0, "value": 72.0},
            {"export": "Txt_Name", "export_index": 90, "property": "Size", "kind": "int", "expected": 28, "value": 17},
            {"export": "Txt_Name", "export_index": 90, "property": "WrapTextAt", "kind": "float", "expected": 50.0, "value": 96.0},
        ],
        "emit_hud": True,
    },
    {
        "rel_path": "UI_ChapterReview/WB_ChapterReview_Item_2",
        "pak_uasset": "pakchunk16-Windows.pak",
        "pak_uexp": "pakchunk16-Windows.pak",
        "target_font": "FZShengSKSJW_Zhong_Font",
        "bind_font": "WOJD_HV_PlayerName_Font",
        "bind_package": "/Game/UI/UI_Texture/UI_ziti/WOJD_HV_PlayerName_Font",
        "widgets": [],
        "scalar_edits": [
            {"export": "OverlaySlot_14", "export_index": 17, "property": "Left", "kind": "float", "expected": 24.0, "value": 4.0},
            {"export": "Txt_Name", "export_index": 29, "property": "Size", "kind": "int", "expected": 18, "value": 12},
            {"export": "Txt_Name", "export_index": 29, "property": "WrapTextAt", "kind": "float", "expected": 30.0, "value": 72.0},
        ],
        "emit_hud": True,
    },
    {
        "rel_path": "UI_ChapterReview/WB_ChapterReview_Item_3",
        "pak_uasset": "pakchunk16-Windows.pak",
        "pak_uexp": "pakchunk16-Windows.pak",
        "target_font": "FZShengSKSJW_Zhong_Font",
        "bind_font": "WOJD_HV_PlayerName_Font",
        "bind_package": "/Game/UI/UI_Texture/UI_ziti/WOJD_HV_PlayerName_Font",
        "widgets": [],
        "scalar_edits": [
            {"export": "OverlaySlot_1", "export_index": 31, "property": "Left", "kind": "float", "expected": -6.0, "value": -18.0},
            {"export": "SizeBox_107", "export_index": 43, "property": "WidthOverride", "kind": "float", "expected": 48.0, "value": 76.0},
            {"export": "Txt_Chapter", "export_index": 54, "property": "Size", "kind": "int", "expected": 16, "value": 11},
            {"export": "Txt_Chapter", "export_index": 54, "property": "WrapTextAt", "kind": "float", "expected": 30.0, "value": 72.0},
            {"export": "Txt_Name_1", "export_index": 56, "property": "Size", "kind": "int", "expected": 28, "value": 17},
            {"export": "Txt_Name_1", "export_index": 56, "property": "WrapTextAt", "kind": "float", "expected": 50.0, "value": 96.0},
        ],
        "emit_hud": True,
    },
    {
        "rel_path": "UI_RenWu/WB_RenWuZhuiZong",
        "pak_uasset": "pakchunk16-Windows_0_P.pak",
        "pak_uexp": "pakchunk16-Windows_0_P.pak",
        "target_font": "FZShengSKSJW_Zhong_Font",
        "bind_font": "WOJD_HV_PlayerName_Font",
        "bind_package": "/Game/UI/UI_Texture/UI_ziti/WOJD_HV_PlayerName_Font",
        "widgets": [],
        "scalar_edits": [
            {"export": "VerticalBoxSlot_1", "export_index": 184, "property": "Right", "kind": "float", "expected": 45.0, "value": 12.0},
        ],
        "emit_hud": True,
    },
    {
        "rel_path": "UI_DengLu/ShapeRole/WB_Verdict",
        "pak_uasset": "pakchunk16-Windows.pak",
        "pak_uexp": "pakchunk16-Windows.pak",
        "target_font": "FZXKJW_Font",
        "bind_font": "WOJD_HV_PlayerName_Font",
        "bind_package": "/Game/UI/UI_Texture/UI_ziti/WOJD_HV_PlayerName_Font",
        "widgets": [
            "Txt_Face_Juechen", "Txt_Face_Yibing", "Txt_Face_Zhuojue",
            "Txt_Innate_Juechen", "Txt_Innate_Yibing", "Txt_Innate_Zhuojue",
            "Txt_title_gengu", "Txt_title_gengu_1", "Txt_title_gengu_2",
            "Txt_title_mianxiang", "Txt_title_mianxiang_1", "Txt_title_mianxiang_2",
        ],
        "scalar_edits": [
            *[
                edit
                for idx, nm in (
                    (249, "Txt_Face_Juechen"), (250, "Txt_Face_Yibing"), (251, "Txt_Face_Zhuojue"),
                    (252, "Txt_Innate_Juechen"), (253, "Txt_Innate_Yibing"), (254, "Txt_Innate_Zhuojue"),
                    (255, "Txt_title_gengu"), (256, "Txt_title_gengu_1"), (257, "Txt_title_gengu_2"),
                    (258, "Txt_title_mianxiang"), (259, "Txt_title_mianxiang_1"), (260, "Txt_title_mianxiang_2"),
                )
                for edit in (
                    {"export": nm, "export_index": idx, "property": "Size", "kind": "int", "expected": 20, "value": 13},
                    {"export": nm, "export_index": idx, "property": "WrapTextAt", "kind": "float", "expected": 1.0, "value": 116.0},
                )
            ],
            {"export": "Img_bing", "export_index": 53, "property": "ImageSize", "kind": "vector2d", "expected": [100.0, 160.0], "value": [180.0, 160.0]},
            {"export": "Img_chen", "export_index": 54, "property": "ImageSize", "kind": "vector2d", "expected": [120.0, 120.0], "value": [180.0, 120.0]},
            {"export": "Img_jue", "export_index": 55, "property": "ImageSize", "kind": "vector2d", "expected": [160.0, 160.0], "value": [210.0, 160.0]},
            {"export": "Img_jue1", "export_index": 56, "property": "ImageSize", "kind": "vector2d", "expected": [120.0, 120.0], "value": [196.0, 120.0]},
            {"export": "Img_yi", "export_index": 58, "property": "ImageSize", "kind": "vector2d", "expected": [148.0, 250.0], "value": [160.0, 250.0]},
            {"export": "Img_zhuo", "export_index": 60, "property": "ImageSize", "kind": "vector2d", "expected": [120.0, 200.0], "value": [186.0, 200.0]},
            {"export": "CanvasPanelSlot_2", "export_index": 25, "property": "Left", "kind": "float", "expected": 78.0, "value": 48.0},
            {"export": "CanvasPanelSlot_4", "export_index": 27, "property": "Left", "kind": "float", "expected": 21.0, "value": -4.0},
            {"export": "CanvasPanelSlot_2", "export_index": 28, "property": "Left", "kind": "float", "expected": 90.0, "value": 50.0},
            {"export": "CanvasPanelSlot_2", "export_index": 31, "property": "Left", "kind": "float", "expected": 78.0, "value": 40.0},
            {"export": "CanvasPanelSlot_4", "export_index": 33, "property": "Left", "kind": "float", "expected": 26.0, "value": -7.0},
        ],
        "emit_hud": True,
    },
    {
        "rel_path": "UI_DengLu/ShapeRole/WB_Naming",
        "pak_uasset": "pakchunk16-Windows.pak",
        "pak_uexp": "pakchunk16-Windows.pak",
        "target_font": "FZShengSKSJW_Zhong_Font",
        "bind_font": "WOJD_HV_PlayerName_Font",
        "bind_package": "/Game/UI/UI_Texture/UI_ziti/WOJD_HV_PlayerName_Font",
        "widgets": ["EdiTxt_MainName", "EdiTxt_SubName", "Text_Name", "Text_Name_1"],
        "scalar_edits": [],
        "emit_hud": True,
    },
    {
        "rel_path": "UI_DengLu/ShapeRole/WB_NamingVerdict",
        "pak_uasset": "pakchunk16-Windows.pak",
        "pak_uexp": "pakchunk16-Windows.pak",
        "target_font": ["FZLanTYJW_Font", "FZShengSKSJW_Zhong_Font"],
        "bind_font": "WOJD_HV_PlayerName_Font",
        "bind_package": "/Game/UI/UI_Texture/UI_ziti/WOJD_HV_PlayerName_Font",
        "widgets": ["TextBlock_41", "Txt_banji", "Txt_daji", "Txt_shenhou", "Txt_xiaoji", "Txt_zhongji"],
        "scalar_edits": [],
        "emit_hud": True,
    },
    {
        "rel_path": "UI_DengLu/TianRenWuWen/WB_TianRenWuWen_New",
        "pak_uasset": "pakchunk16-Windows.pak",
        "pak_uexp": "pakchunk16-Windows.pak",
        "target_font": "FZShengSKSJW_Zhong_Font",
        "bind_font": "WOJD_HV_PlayerName_Font",
        "bind_package": "/Game/UI/UI_Texture/UI_ziti/WOJD_HV_PlayerName_Font",
        "widgets": [],
        "scalar_edits": [
            {"export": "CanvasPanelSlot_1", "export_index": 3, "property": "Left", "kind": "float", "expected": -108.0, "value": -158.0},
            {"export": "CanvasPanelSlot_1", "export_index": 3, "property": "Top", "kind": "float", "expected": -380.0, "value": -210.0},
            {"export": "CanvasPanelSlot_1", "export_index": 3, "property": "Right", "kind": "float", "expected": 183.42857, "value": 312.0},
            {"export": "VerticalBoxSlot_1", "export_index": 143, "property": "Top", "kind": "float", "expected": 5.0, "value": 0.0},
            {"export": "Image_1", "export_index": 18, "property": "ImageSize", "kind": "vector2d", "expected": [47.0, 180.0], "value": [300.0, 44.0]},
            {"export": "Image_2", "export_index": 19, "property": "ImageSize", "kind": "vector2d", "expected": [47.0, 43.0], "value": [300.0, 82.0]},
            {"export": "Image_3", "export_index": 20, "property": "ImageSize", "kind": "vector2d", "expected": [47.0, 110.0], "value": [300.0, 82.0]},
            {"export": "Image_4", "export_index": 21, "property": "ImageSize", "kind": "vector2d", "expected": [47.0, 141.0], "value": [300.0, 82.0]},
            {"export": "Image_5", "export_index": 22, "property": "ImageSize", "kind": "vector2d", "expected": [47.0, 40.0], "value": [300.0, 44.0]},
            {"export": "ZCMatAnim_Q", "export_index": 156, "property": "ImageSize", "kind": "vector2d", "expected": [47.0, 559.0], "value": [300.0, 334.0]},
        ],
        "emit_hud": True,
    },
    # --- Step 4A/4B/4C: S5 inline FText, FullScreenBG Title GUID remaps, and 6 layout fixes ---
    {
        "rel_path": "UI_FeaturedEvent/WB_NewVersionPreview_S5",
        "pak_uasset": "pakchunk16-Windows_0_P.pak",
        "pak_uexp": "pakchunk16-Windows_0_P.pak",
        "target_font": "FZShengSKSJW_Zhong_Font",
        "bind_font": "WOJD_HV_PlayerName_Font",
        "bind_package": "/Game/UI/UI_Texture/UI_ziti/WOJD_HV_PlayerName_Font",
        "widgets": [],
        "inline_ftext_replacements": [
            {
                "old_text": "*新赛季更多信息仙友可访问官方网站查看。",
                "new_text": "*Xem thêm thông tin mùa giải mới tại trang chủ chính thức.",
            },
        ],
        "scalar_edits": [],
        "emit_hud": True,
    },
    {
        "rel_path": "UI_TongYongTuJian/WB_TongYongTuJian_Main",
        "pak_uasset": "pakchunk16-Windows.pak",
        "pak_uexp": "pakchunk16-Windows_0_P.pak",
        "target_font": "FZShengSKSJW_Zhong_Font",
        "bind_font": "WOJD_HV_PlayerName_Font",
        "bind_package": "/Game/UI/UI_Texture/UI_ziti/WOJD_HV_PlayerName_Font",
        "widgets": [],
        "guid_remaps": [
            {"old": "A2D7CB824D50543A5E718FBCEE9CB02E", "new": "A2D7CB824D50543A5E718FBCEE9CB02F"},
        ],
        "scalar_edits": [],
        "emit_hud": True,
    },
    {
        "rel_path": "UI_XunBao/WB_XunBao_Main",
        "pak_uasset": "pakchunk16-Windows.pak",
        "pak_uexp": "pakchunk16-Windows_0_P.pak",
        "target_font": "FZShengSKSJW_Zhong_Font",
        "bind_font": "WOJD_HV_PlayerName_Font",
        "bind_package": "/Game/UI/UI_Texture/UI_ziti/WOJD_HV_PlayerName_Font",
        "widgets": [],
        "guid_remaps": [
            {"old": "A2D7CB824D50543A5E718FBCEE9CB02E", "new": "A2D7CB824D50543A5E718FBCEE9CB030"},
        ],
        "scalar_edits": [],
        "emit_hud": True,
    },
    {
        "rel_path": "UI_RenWu/UI_RenWu_Memory/WB_Memory_Node_Scene_Item",
        "pak_uasset": "pakchunk16-Windows.pak",
        "pak_uexp": "pakchunk16-Windows.pak",
        "target_font": "FZShengSKSJW_Zhong_Font",
        "bind_font": "WOJD_HV_PlayerName_Font",
        "bind_package": "/Game/UI/UI_Texture/UI_ziti/WOJD_HV_PlayerName_Font",
        "widgets": [],
        "scalar_edits": [
            {"export": "SizeBox_26", "export_index": 49, "property": "WidthOverride", "kind": "float", "expected": 53.67875, "value": 118.0},
            {"export": "Txt_NodeName", "export_index": 57, "property": "Size", "kind": "int", "expected": 12, "value": 10},
        ],
        "emit_hud": True,
    },
    {
        "rel_path": "UI_TongYongTuJian/WB_TuJian_YiJiXiaoRukou_item1",
        "pak_uasset": "pakchunk16-Windows.pak",
        "pak_uexp": "pakchunk16-Windows.pak",
        "target_font": "FZShengSKSJW_Zhong_Font",
        "bind_font": "WOJD_HV_PlayerName_Font",
        "bind_package": "/Game/UI/UI_Texture/UI_ziti/WOJD_HV_PlayerName_Font",
        "widgets": [],
        "scalar_edits": [
            {"export": "Txt_ShangMingZi", "export_index": 145, "property": "Size", "kind": "int", "expected": 18, "value": 13},
            {"export": "Txt_XiaMingZi", "export_index": 146, "property": "Size", "kind": "int", "expected": 18, "value": 13},
            {"export": "Txt_YouShangMingZi", "export_index": 147, "property": "Size", "kind": "int", "expected": 18, "value": 13},
            {"export": "Txt_YouXiaMingZi", "export_index": 148, "property": "Size", "kind": "int", "expected": 18, "value": 13},
            {"export": "Txt_ZuoShangMingZi", "export_index": 149, "property": "Size", "kind": "int", "expected": 18, "value": 13},
            {"export": "Txt_ZuoXiaMingZi", "export_index": 150, "property": "Size", "kind": "int", "expected": 18, "value": 13},
        ],
        "emit_hud": True,
    },
    {
        "rel_path": "UI_PlayCenter/WB_PlayCenter_Main",
        "pak_uasset": "pakchunk16-Windows.pak",
        "pak_uexp": "pakchunk16-Windows_0_P.pak",
        "target_font": "FZShengSKSJW_Zhong_Font",
        "bind_font": "WOJD_HV_PlayerName_Font",
        "bind_package": "/Game/UI/UI_Texture/UI_ziti/WOJD_HV_PlayerName_Font",
        "widgets": [],
        "scalar_edits": [
            {"export": "SizeBox", "export_index": 169, "property": "WidthOverride", "kind": "float", "expected": 144.0, "value": 184.0},
            {"export": "SizeBox_1", "export_index": 170, "property": "WidthOverride", "kind": "float", "expected": 144.0, "value": 184.0},
            {"export": "SizeBox_5", "export_index": 171, "property": "WidthOverride", "kind": "float", "expected": 144.0, "value": 184.0},
            {"export": "SizeBox_6", "export_index": 172, "property": "WidthOverride", "kind": "float", "expected": 144.0, "value": 184.0},
            {"export": "SizeBox_8", "export_index": 173, "property": "WidthOverride", "kind": "float", "expected": 144.0, "value": 184.0},
        ],
        "emit_hud": True,
    },
    {
        "rel_path": "UI_Activity/WB_Activity_Table1_Item",
        "pak_uasset": "pakchunk16-Windows.pak",
        "pak_uexp": "pakchunk16-Windows.pak",
        "target_font": "FZShengSKSJW_Zhong_Font",
        "bind_font": "WOJD_HV_PlayerName_Font",
        "bind_package": "/Game/UI/UI_Texture/UI_ziti/WOJD_HV_PlayerName_Font",
        "widgets": [],
        "scalar_edits": [
            {"export": "SizeBox_9", "export_index": 6, "property": "WidthOverride", "kind": "float", "expected": 102.0, "value": 134.0},
            {"export": "Txt_Table1", "export_index": 8, "property": "Size", "kind": "int", "expected": 14, "value": 11},
        ],
        "emit_hud": True,
    },
    {
        "rel_path": "UI_Gacha/WB_Gacha_Main",
        "pak_uasset": "pakchunk16-Windows_0_P.pak",
        "pak_uexp": "pakchunk16-Windows_0_P.pak",
        "target_font": "FZShengSKSJW_Zhong_Font",
        "bind_font": "WOJD_HV_PlayerName_Font",
        "bind_package": "/Game/UI/UI_Texture/UI_ziti/WOJD_HV_PlayerName_Font",
        "widgets": [],
        "scalar_edits": [
            {"export": "Txt_JackpotRemain_GuYu", "export_index": 444, "property": "Size", "kind": "int", "expected": 32, "value": 28},
            {"export": "Txt_JackpotRemain_Timed", "export_index": 447, "property": "Size", "kind": "int", "expected": 32, "value": 28},
            {"export": "Txt_JackpotRemain_YunShang", "export_index": 448, "property": "Size", "kind": "int", "expected": 32, "value": 28},
            {"export": "Txt_PrizeName_Tail", "export_index": 451, "property": "Size", "kind": "int", "expected": 14, "value": 11},
            {"export": "Txt_Tips", "export_index": 456, "property": "Size", "kind": "int", "expected": 12, "value": 10},
        ],
        "emit_hud": True,
    },
    {
        "rel_path": "UI_Map/MapChapter/WB_MapChapter_Item",
        "pak_uasset": "pakchunk16-Windows.pak",
        "pak_uexp": "pakchunk16-Windows.pak",
        "target_font": "FZShengSKSJW_Zhong_Font",
        "bind_font": "WOJD_HV_PlayerName_Font",
        "bind_package": "/Game/UI/UI_Texture/UI_ziti/WOJD_HV_PlayerName_Font",
        "widgets": [],
        "scalar_edits": [
            {"export": "SizeBox_36", "export_index": 27, "property": "WidthOverride", "kind": "float", "expected": 240.0, "value": 268.0},
            {"export": "Txt_MapName", "export_index": 32, "property": "Size", "kind": "int", "expected": 12, "value": 10},
            {"export": "Txt_UnlockLv", "export_index": 34, "property": "Size", "kind": "int", "expected": 10, "value": 8},
        ],
        "emit_hud": True,
    },
    {
        "rel_path": "UI_Map/MapChapter/WB_MapChapter_Content_Item",
        "pak_uasset": "pakchunk16-Windows.pak",
        "pak_uexp": "pakchunk16-Windows.pak",
        "target_font": "FZShengSKSJW_Zhong_Font",
        "bind_font": "WOJD_HV_PlayerName_Font",
        "bind_package": "/Game/UI/UI_Texture/UI_ziti/WOJD_HV_PlayerName_Font",
        "widgets": [],
        "scalar_edits": [
            {"export": "Txt_Content", "export_index": 60, "property": "Size", "kind": "int", "expected": 12, "value": 10},
            {"export": "Txt_Content", "export_index": 60, "property": "WrapTextAt", "kind": "float", "expected": 300.0, "value": 215.0},
        ],
        "emit_hud": True,
    },
    {
        "rel_path": "UI_HuiLiu/WB_HuiLiu_Main",
        "pak_uasset": "pakchunk16-Windows.pak",
        "pak_uexp": "pakchunk16-Windows_0_P.pak",
        "target_font": "FZShengSKSJW_Zhong_Font",
        "bind_font": "WOJD_HV_PlayerName_Font",
        "bind_package": "/Game/UI/UI_Texture/UI_ziti/WOJD_HV_PlayerName_Font",
        "widgets": [],
        "scalar_edits": [
            {"export": "Txt_HuiLiuDes_5", "export_index": 258, "property": "Size", "kind": "int", "expected": 12, "value": 10},
            {"export": "Txt_HuiLiuDes_6", "export_index": 259, "property": "Size", "kind": "int", "expected": 12, "value": 9},
            {"export": "Txt_TimeTitle", "export_index": 269, "property": "Size", "kind": "int", "expected": 10, "value": 9},
            {"export": "Txt_TimeTitle2", "export_index": 270, "property": "Size", "kind": "int", "expected": 10, "value": 8},
        ],
        "emit_hud": True,
    },
]


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: pathlib.Path) -> str:
    return sha256_bytes(path.read_bytes())


def serialize_fname_entry(text: str, hash_value: int) -> bytes:
    encoded = text.encode("utf-8") + b"\x00"
    return struct.pack("<i", len(encoded)) + encoded + struct.pack("<I", hash_value)


def parse_summary(ua: bytes) -> dict:
    if len(ua) < 40:
        raise ValueError("uasset buffer too short")
    tag = struct.unpack_from("<I", ua, 0)[0]
    if tag != 0x9E2A83C1:
        raise ValueError(f"Unexpected uasset magic: {hex(tag)}")
    cust_cnt = struct.unpack_from("<i", ua, 24)[0]
    th_off = 28 + cust_cnt * 20
    tot_hdr = struct.unpack_from("<i", ua, th_off)[0]
    flen = struct.unpack_from("<i", ua, th_off + 4)[0]
    fend = th_off + 8 + (flen if flen >= 0 else -flen * 2)
    _, name_cnt, name_off, gather_cnt, gather_off = struct.unpack_from("<Iiiii", ua, fend)
    exp_cnt, exp_off, imp_cnt, imp_off, depends_off = struct.unpack_from("<5i", ua, fend + 28)
    gen_cnt = struct.unpack_from("<i", ua, fend + 80)[0]
    off = fend + 84 + gen_cnt * 8
    for _ in range(2):
        off += 10
        slen = struct.unpack_from("<i", ua, off)[0]
        off += 4 + (slen if slen >= 0 else -slen * 2)
    off += 12  # CompressionFlags, CompressedChunksCount, PackageSource
    ap_cnt = struct.unpack_from("<i", ua, off)[0]
    off += 4 + ap_cnt * 4
    ar_off_pos = off
    ar_off = struct.unpack_from("<i", ua, off)[0]
    off += 4
    bulk_pos = off
    bulk_off = struct.unpack_from("<q", ua, off)[0]
    off += 8
    off += 4  # WorldTileInfoDataOffset
    chk_cnt = struct.unpack_from("<i", ua, off)[0]
    off += 4 + chk_cnt * 4
    pre_cnt_pos = off
    pre_cnt, pre_off = struct.unpack_from("<ii", ua, off)

    names: list[tuple[str, int]] = []
    noff = name_off
    for _ in range(name_cnt):
        slen = struct.unpack_from("<i", ua, noff)[0]
        noff += 4
        if slen >= 0:
            s = ua[noff : noff + slen - 1].decode("utf-8", errors="replace")
            noff += slen
        else:
            s = ua[noff : noff + (-slen) * 2 - 2].decode("utf-16-le", errors="replace")
            noff += (-slen) * 2
        h = struct.unpack_from("<I", ua, noff)[0]
        noff += 4
        names.append((s, h))

    imports: list[dict] = []
    for i in range(imp_cnt):
        io = imp_off + i * 32
        cp, _, c, _, outer, obj, objn, _ = struct.unpack_from("<8i", ua, io)
        imports.append(
            {
                "idx": -i - 1,
                "cls_pkg": names[cp][0],
                "cls": names[c][0],
                "outer": outer,
                "obj": names[obj][0],
                "obj_idx": obj,
                "obj_num": objn,
            }
        )

    exports: list[dict] = []
    for i in range(exp_cnt):
        eo = exp_off + i * 96
        vals = struct.unpack_from("<24i", ua, eo)
        ser_size, ser_off = struct.unpack_from("<qq", ua, eo + 28)
        fd, sbs, cbs, sbc, cbc = struct.unpack_from("<5i", ua, eo + 76)
        ename = names[vals[4]][0]
        if vals[5] > 0:
            ename = f"{ename}_{vals[5] - 1}"
        exports.append(
            {
                "idx": i + 1,
                "rec_off": eo,
                "name": ename,
                "ser_size": ser_size,
                "ser_off": ser_off,
                "uexp_off": ser_off - tot_hdr,
                "fd": fd,
                "sbs": sbs,
                "cbs": cbs,
                "sbc": sbc,
                "cbc": cbc,
            }
        )

    return {
        "th_off": th_off,
        "tot_hdr": tot_hdr,
        "fend": fend,
        "name_cnt": name_cnt,
        "name_off": name_off,
        "name_end": noff,
        "gather_cnt": gather_cnt,
        "gather_off": gather_off,
        "exp_cnt": exp_cnt,
        "exp_off": exp_off,
        "imp_cnt": imp_cnt,
        "imp_off": imp_off,
        "depends_off": depends_off,
        "ar_off_pos": ar_off_pos,
        "ar_off": ar_off,
        "bulk_pos": bulk_pos,
        "bulk_off": bulk_off,
        "pre_cnt_pos": pre_cnt_pos,
        "pre_cnt": pre_cnt,
        "pre_off": pre_off,
        "names": names,
        "imports": imports,
        "exports": exports,
    }


def verify_invariants(ua: bytes, ue: bytes, label: str) -> dict:
    pkg = parse_summary(ua)
    if pkg["tot_hdr"] != len(ua):
        raise ValueError(f"{label}: TotalHeaderSize {pkg['tot_hdr']} != len(uasset) {len(ua)}")
    expected_bulk = len(ua) + len(ue) - 4
    if pkg["bulk_off"] != expected_bulk:
        raise ValueError(f"{label}: BulkDataStartOffset {pkg['bulk_off']} != {expected_bulk}")
    if pkg["name_end"] != pkg["imp_off"]:
        raise ValueError(f"{label}: name_end {pkg['name_end']} != imp_off {pkg['imp_off']}")
    if pkg["imp_off"] + pkg["imp_cnt"] * 32 != pkg["exp_off"]:
        raise ValueError(f"{label}: ImportMap does not end at ExportOffset")
    if pkg["exp_off"] + pkg["exp_cnt"] * 96 != pkg["depends_off"]:
        raise ValueError(f"{label}: ExportMap does not end at DependsOffset")
    return pkg


def apply_item_wrap_cell(ua: bytes, ue: bytes, label: str = "") -> tuple[bytes, bytes, dict]:
    """Apply dense monotonic ordered-splice wrap layout to WB_LimitedTimeEventMenu_Item."""
    pkg = verify_invariants(ua, ue, label or "item_wrap_cell")
    es = pkg["exports"]
    if len(es) != 101:
        raise ValueError(f"{label}: expected 101 exports, got {len(es)}")
    if es[0]["uexp_off"] != 0 or es[-1]["uexp_off"] + es[-1]["ser_size"] != len(ue) - 4:
        raise ValueError(f"{label}: stock exports are not contiguous to uexp footer")
    for a, b in zip(es, es[1:]):
        if a["uexp_off"] + a["ser_size"] != b["uexp_off"]:
            raise ValueError(f"{label}: non-contiguous stock export gap between {a['idx']} and {b['idx']}")

    name_to_idx = {name: i for i, (name, _) in enumerate(pkg["names"])}
    for req in (
        "LayoutData", "Offsets", "Top", "Right", "Bottom", "Alignment", "bAutoSize",
        "WrapTextAt", "Justification", "ETextJustify", "ETextJustify::Center",
        "FloatProperty", "IntProperty", "BoolProperty", "ByteProperty", "StructProperty",
        "Vector2D", "Size", "None",
    ):
        if req not in name_to_idx:
            raise ValueError(f"{label}: missing FName {req!r}")

    def ptag_float(pname: str, val: float) -> bytes:
        return struct.pack("<iiiiiiBf", name_to_idx[pname], 0, name_to_idx["FloatProperty"], 0, 4, 0, 0, float(val))

    def ptag_bool(pname: str, val: bool) -> bytes:
        return struct.pack("<iiiiiiBB", name_to_idx[pname], 0, name_to_idx["BoolProperty"], 0, 0, 0, 1 if val else 0, 0)

    def ptag_enum_byte(pname: str, etype: str, eval_name: str) -> bytes:
        return struct.pack(
            "<iiiiiiiiBii",
            name_to_idx[pname], 0, name_to_idx["ByteProperty"], 0, 8, 0,
            name_to_idx[etype], 0, 0, name_to_idx[eval_name], 0,
        )

    none_tail = struct.pack("<ii", name_to_idx["None"], 0)
    float_tag = struct.pack("<iiiiiiB", name_to_idx["Right"], 0, name_to_idx["FloatProperty"], 0, 4, 0, 0)
    top_tag = struct.pack("<iiiiiiB", name_to_idx["Top"], 0, name_to_idx["FloatProperty"], 0, 4, 0, 0)
    bot_tag = struct.pack("<iiiiiiB", name_to_idx["Bottom"], 0, name_to_idx["FloatProperty"], 0, 4, 0, 0)
    size_tag = struct.pack("<iiiiiiB", name_to_idx["Size"], 0, name_to_idx["IntProperty"], 0, 4, 0, 0)
    align_tag = struct.pack(
        "<iiiiiiii16sB",
        name_to_idx["Alignment"], 0, name_to_idx["StructProperty"], 0, 16, 0,
        name_to_idx["Vector2D"], 0, b"\x00" * 16, 0,
    )

    new_ua = bytearray(ua)
    new_ue = bytearray()
    changed_exports = []

    for exp in es:
        body = bytearray(ue[exp["uexp_off"] : exp["uexp_off"] + exp["ser_size"]])
        orig_len = len(body)
        idx = exp["idx"]
        if idx == 15 and exp["name"] == "CanvasPanelSlot_18":
            p_r = body.find(float_tag)
            p_a = body.find(align_tag)
            if p_r == -1 or p_a == -1:
                raise ValueError(f"{label}: CanvasPanelSlot_18 missing Right/Alignment")
            cur_r = struct.unpack_from("<f", body, p_r + len(float_tag))[0]
            cur_ax, cur_ay = struct.unpack_from("<dd", body, p_a + len(align_tag))
            if abs(cur_r - 0.0) > 1e-2 or abs(cur_ax - 0.5) > 1e-3 or abs(cur_ay - 0.0) > 1e-3:
                raise ValueError(f"{label}: CanvasPanelSlot_18 unexpected baseline r={cur_r} align=({cur_ax},{cur_ay})")
            struct.pack_into("<f", body, p_r + len(float_tag), 56.0)
            struct.pack_into("<dd", body, p_a + len(align_tag), 0.0, 0.0)
            changed_exports.append(idx)
        elif idx == 17 and exp["name"] == "CanvasPanelSlot_5":
            # Verify LayoutData / Offsets sizes and Top=38, Right=36 before inserting Bottom=56 & bAutoSize=True.
            ld_hdr = struct.pack("<ii", name_to_idx["LayoutData"], 0) + struct.pack("<ii", name_to_idx["StructProperty"], 0)
            of_hdr = struct.pack("<ii", name_to_idx["Offsets"], 0) + struct.pack("<ii", name_to_idx["StructProperty"], 0)
            p_ld = body.find(ld_hdr)
            p_of = body.find(of_hdr)
            p_top = body.find(top_tag)
            p_r = body.find(float_tag)
            if -1 in (p_ld, p_of, p_top, p_r):
                raise ValueError(f"{label}: CanvasPanelSlot_5 missing expected property tags")
            ld_sz = struct.unpack_from("<i", body, p_ld + 16)[0]
            of_sz = struct.unpack_from("<i", body, p_of + 16)[0]
            cur_top = struct.unpack_from("<f", body, p_top + len(top_tag))[0]
            cur_r = struct.unpack_from("<f", body, p_r + len(float_tag))[0]
            if ld_sz != 375 or of_sz != 66 or abs(cur_top - 38.0) > 1e-2 or abs(cur_r - 36.0) > 1e-2:
                raise ValueError(f"{label}: CanvasPanelSlot_5 unexpected baseline ld={ld_sz} of={of_sz} top={cur_top} r={cur_r}")
            struct.pack_into("<i", body, p_ld + 16, ld_sz + 29)
            struct.pack_into("<i", body, p_of + 16, of_sz + 29)
            struct.pack_into("<f", body, p_top + len(top_tag), 40.0)
            struct.pack_into("<f", body, p_r + len(float_tag), 56.0)
            insert_bot = p_r + len(float_tag) + 4
            body[insert_bot:insert_bot] = ptag_float("Bottom", 56.0)
            if body[-12:-4] != none_tail:
                raise ValueError(f"{label}: CanvasPanelSlot_5 unexpected trailing None marker")
            body[-12:-12] = ptag_bool("bAutoSize", True)
            changed_exports.append(idx)
        elif idx == 83 and exp["name"] == "Txt_ButtonName":
            p_sz = body.find(size_tag)
            if p_sz == -1 or body[-12:-4] != none_tail:
                raise ValueError(f"{label}: Txt_ButtonName missing Size or trailing None")
            cur_sz = struct.unpack_from("<i", body, p_sz + len(size_tag))[0]
            if cur_sz != 11:
                raise ValueError(f"{label}: Txt_ButtonName unexpected Size={cur_sz}")
            struct.pack_into("<i", body, p_sz + len(size_tag), 9)
            body[-12:-12] = ptag_float("WrapTextAt", 54.0) + ptag_enum_byte(
                "Justification", "ETextJustify", "ETextJustify::Center"
            )
            changed_exports.append(idx)
        elif idx == 85 and exp["name"] == "VerticalBoxSlot_0":
            p_top = body.find(top_tag)
            if p_top == -1:
                raise ValueError(f"{label}: VerticalBoxSlot_0 missing Top")
            cur_top = struct.unpack_from("<f", body, p_top + len(top_tag))[0]
            if abs(cur_top - (-2.0)) > 1e-2:
                raise ValueError(f"{label}: VerticalBoxSlot_0 unexpected Top={cur_top}")
            struct.pack_into("<f", body, p_top + len(top_tag), 0.0)
            changed_exports.append(idx)
        elif idx == 87 and exp["name"] == "VerticalBoxSlot_3":
            p_bot = body.find(bot_tag)
            if p_bot == -1:
                raise ValueError(f"{label}: VerticalBoxSlot_3 missing Bottom")
            cur_bot = struct.unpack_from("<f", body, p_bot + len(bot_tag))[0]
            if abs(cur_bot - (-4.0)) > 1e-2:
                raise ValueError(f"{label}: VerticalBoxSlot_3 unexpected Bottom={cur_bot}")
            struct.pack_into("<f", body, p_bot + len(bot_tag), 0.0)
            changed_exports.append(idx)

        new_ser_off = len(ua) + len(new_ue)
        new_ue.extend(body)
        struct.pack_into("<q", new_ua, exp["rec_off"] + 28, len(body))
        struct.pack_into("<q", new_ua, exp["rec_off"] + 36, new_ser_off)
        if len(body) != orig_len and idx not in (17, 83):
            raise ValueError(f"{label}: unexpected size change in export {idx}")

    if changed_exports != [15, 17, 83, 85, 87]:
        raise ValueError(f"{label}: expected changed exports [15,17,83,85,87], got {changed_exports}")
    new_ue.extend(ue[-4:])
    if len(new_ue) != len(ue) + 125:
        raise ValueError(f"{label}: expected +125 bytes, got {len(new_ue) - len(ue)}")
    struct.pack_into("<q", new_ua, pkg["bulk_pos"], len(new_ua) + len(new_ue) - 4)

    out_ua, out_ue = bytes(new_ua), bytes(new_ue)
    after = verify_invariants(out_ua, out_ue, f"{label} (wrap-cell)")
    aes = after["exports"]
    if aes[0]["uexp_off"] != 0 or aes[-1]["uexp_off"] + aes[-1]["ser_size"] != len(out_ue) - 4:
        raise ValueError(f"{label}: patched exports are not contiguous to footer")
    for a, b in zip(aes, aes[1:]):
        if a["uexp_off"] + a["ser_size"] != b["uexp_off"]:
            raise ValueError(f"{label}: patched export gap between {a['idx']} and {b['idx']}")
    return out_ua, out_ue, {
        "header_delta": 0,
        "added_names": 0,
        "added_imports": 0,
        "source_font_refs": [],
        "bound_font_ref": None,
        "changes": [],
        "scalar_changes": [],
        "ordered_splice_exports": changed_exports,
        "payload_delta": 125,
    }


def apply_resourse_item_wrap(ua: bytes, ue: bytes, extra_names: list[str], label: str = "") -> tuple[bytes, bytes, dict]:
    """Append wrap FNames and apply 2-line centered wrapping to WB_BaoGuo_Resourse_Item."""
    pkg = verify_invariants(ua, ue, label or "resourse_item_wrap")
    es = pkg["exports"]
    if len(es) != 22:
        raise ValueError(f"{label}: expected 22 exports, got {len(es)}")
    if es[0]["uexp_off"] != 0 or es[-1]["uexp_off"] + es[-1]["ser_size"] != len(ue) - 4:
        raise ValueError(f"{label}: stock exports are not contiguous to uexp footer")
    for a, b in zip(es, es[1:]):
        if a["uexp_off"] + a["ser_size"] != b["uexp_off"]:
            raise ValueError(f"{label}: non-contiguous stock export gap between {a['idx']} and {b['idx']}")

    name_to_idx = {name: i for i, (name, _) in enumerate(pkg["names"])}
    new_names_list: list[str] = []
    for en in extra_names:
        if en not in KNOWN_NAME_HASHES:
            raise ValueError(f"{label}: missing verified FName hash for {en!r}")
        if en in name_to_idx:
            raise ValueError(f"{label}: package already contains FName {en!r}")
        name_to_idx[en] = pkg["name_cnt"] + len(new_names_list)
        new_names_list.append(en)
    for req in (
        "WidthOverride", "Size", "Top", "AutoWrapText", "WrapTextAt", "Justification",
        "ETextJustify", "ETextJustify::Center", "FloatProperty", "IntProperty",
        "BoolProperty", "ByteProperty", "None",
    ):
        if req not in name_to_idx:
            raise ValueError(f"{label}: missing FName {req!r}")

    def ptag_bool(pname: str, val: bool) -> bytes:
        return struct.pack("<iiiiiiBB", name_to_idx[pname], 0, name_to_idx["BoolProperty"], 0, 0, 0, 1 if val else 0, 0)

    def ptag_float(pname: str, val: float) -> bytes:
        return struct.pack("<iiiiiiBf", name_to_idx[pname], 0, name_to_idx["FloatProperty"], 0, 4, 0, 0, float(val))

    def ptag_enum_byte(pname: str, etype: str, eval_name: str) -> bytes:
        return struct.pack(
            "<iiiiiiiiBii",
            name_to_idx[pname], 0, name_to_idx["ByteProperty"], 0, 8, 0,
            name_to_idx[etype], 0, 0, name_to_idx[eval_name], 0,
        )

    none_tail = struct.pack("<ii", name_to_idx["None"], 0)
    width_tag = struct.pack("<iiiiiiB", name_to_idx["WidthOverride"], 0, name_to_idx["FloatProperty"], 0, 4, 0, 0)
    size_tag = struct.pack("<iiiiiiB", name_to_idx["Size"], 0, name_to_idx["IntProperty"], 0, 4, 0, 0)
    top_tag = struct.pack("<iiiiiiB", name_to_idx["Top"], 0, name_to_idx["FloatProperty"], 0, 4, 0, 0)

    new_names_blob = b"".join(serialize_fname_entry(n, KNOWN_NAME_HASHES[n]) for n in new_names_list)
    name_delta = len(new_names_blob)
    hdr_delta = name_delta

    prefix = bytearray(ua[: pkg["name_end"]])
    fend = pkg["fend"]
    struct.pack_into("<i", prefix, pkg["th_off"], pkg["tot_hdr"] + hdr_delta)
    struct.pack_into("<i", prefix, fend + 4, pkg["name_cnt"] + len(new_names_list))
    if pkg["gather_off"] >= pkg["name_end"]:
        struct.pack_into("<i", prefix, fend + 16, pkg["gather_off"] + name_delta)
    struct.pack_into("<i", prefix, fend + 32, pkg["exp_off"] + hdr_delta)
    struct.pack_into("<i", prefix, fend + 40, pkg["imp_off"] + name_delta)
    struct.pack_into("<i", prefix, fend + 44, pkg["depends_off"] + hdr_delta)
    struct.pack_into("<i", prefix, pkg["ar_off_pos"], pkg["ar_off"] + hdr_delta)
    struct.pack_into("<i", prefix, pkg["pre_cnt_pos"] + 4, pkg["pre_off"] + hdr_delta)

    imp_bytes = ua[pkg["imp_off"] : pkg["exp_off"]]
    exp_bytes = bytearray(ua[pkg["exp_off"] : pkg["depends_off"]])
    tail = ua[pkg["depends_off"] :]

    new_hdr_len = pkg["tot_hdr"] + hdr_delta
    new_ue = bytearray()
    changed_exports = []

    for i, exp in enumerate(es):
        body = bytearray(ue[exp["uexp_off"] : exp["uexp_off"] + exp["ser_size"]])
        orig_len = len(body)
        idx = exp["idx"]
        if idx == 8 and exp["name"] == "SizeBox_0":
            p_w = body.find(width_tag)
            if p_w == -1:
                raise ValueError(f"{label}: SizeBox_0 missing WidthOverride")
            cur_w = struct.unpack_from("<f", body, p_w + len(width_tag))[0]
            if abs(cur_w - 80.0) > 1e-2:
                raise ValueError(f"{label}: SizeBox_0 unexpected WidthOverride={cur_w}")
            struct.pack_into("<f", body, p_w + len(width_tag), 122.0)
            changed_exports.append(idx)
        elif idx == 11 and exp["name"] == "Txt_DaiBiMingCheng":
            p_sz = body.find(size_tag)
            if p_sz == -1 or body[-12:-4] != none_tail:
                raise ValueError(f"{label}: Txt_DaiBiMingCheng missing Size or trailing None")
            cur_sz = struct.unpack_from("<i", body, p_sz + len(size_tag))[0]
            if cur_sz != 12:
                raise ValueError(f"{label}: Txt_DaiBiMingCheng unexpected Size={cur_sz}")
            struct.pack_into("<i", body, p_sz + len(size_tag), 10)
            splice = (
                ptag_bool("AutoWrapText", True)
                + ptag_float("WrapTextAt", 118.0)
                + ptag_enum_byte("Justification", "ETextJustify", "ETextJustify::Center")
            )
            body[-12:-12] = splice
            changed_exports.append(idx)
        elif idx == 12 and exp["name"] == "Txt_Period":
            p_sz = body.find(size_tag)
            if p_sz == -1:
                raise ValueError(f"{label}: Txt_Period missing Size")
            cur_sz = struct.unpack_from("<i", body, p_sz + len(size_tag))[0]
            if cur_sz != 12:
                raise ValueError(f"{label}: Txt_Period unexpected Size={cur_sz}")
            struct.pack_into("<i", body, p_sz + len(size_tag), 10)
            changed_exports.append(idx)
        elif idx in (16, 17) and exp["name"] in ("VerticalBoxSlot_1", "VerticalBoxSlot_7"):
            p_top = body.find(top_tag)
            if p_top == -1:
                raise ValueError(f"{label}: {exp['name']} missing Top")
            cur_top = struct.unpack_from("<f", body, p_top + len(top_tag))[0]
            if abs(cur_top - 14.0) > 1e-2:
                raise ValueError(f"{label}: {exp['name']} unexpected Top={cur_top}")
            struct.pack_into("<f", body, p_top + len(top_tag), 6.0)
            changed_exports.append(idx)

        if len(body) != orig_len and idx != 11:
            raise ValueError(f"{label}: unexpected size change in export {idx}")
        new_ser_off = new_hdr_len + len(new_ue)
        new_ue.extend(body)
        struct.pack_into("<q", exp_bytes, i * 96 + 28, len(body))
        struct.pack_into("<q", exp_bytes, i * 96 + 36, new_ser_off)

    if changed_exports != [8, 11, 12, 16, 17]:
        raise ValueError(f"{label}: expected changed exports [8,11,12,16,17], got {changed_exports}")
    new_ue.extend(ue[-4:])
    payload_delta = len(new_ue) - len(ue)
    struct.pack_into("<q", prefix, pkg["bulk_pos"], new_hdr_len + len(new_ue) - 4)

    out_ua = bytes(prefix) + new_names_blob + imp_bytes + bytes(exp_bytes) + tail
    out_ue = bytes(new_ue)
    after = verify_invariants(out_ua, out_ue, f"{label} (resourse-item-wrap)")
    aes = after["exports"]
    if aes[0]["uexp_off"] != 0 or aes[-1]["uexp_off"] + aes[-1]["ser_size"] != len(out_ue) - 4:
        raise ValueError(f"{label}: patched exports are not contiguous to footer")
    for a, b in zip(aes, aes[1:]):
        if a["uexp_off"] + a["ser_size"] != b["uexp_off"]:
            raise ValueError(f"{label}: patched export gap between {a['idx']} and {b['idx']}")
    return out_ua, out_ue, {
        "header_delta": hdr_delta,
        "added_names": len(new_names_list),
        "added_imports": 0,
        "source_font_refs": [],
        "bound_font_ref": None,
        "changes": [],
        "scalar_changes": [],
        "ordered_splice_exports": changed_exports,
        "payload_delta": payload_delta,
    }


def apply_scalar_edits(
    pkg: dict,
    out_ue: bytearray,
    scalar_edits: list[dict],
    label: str = "",
) -> list[dict]:
    name_to_idx = {name: i for i, (name, _) in enumerate(pkg["names"])}
    applied = []
    for edit in scalar_edits:
        exp_name = edit["export"]
        exp_index_filter = edit.get("export_index")
        prop_name = edit["property"]
        kind = edit["kind"]
        expected = edit["expected"]
        value = edit["value"]
        if prop_name not in name_to_idx:
            raise ValueError(f"{label}: property {prop_name!r} missing from NameMap")
        if kind == "float":
            tag = struct.pack("<iiiiiiB", name_to_idx[prop_name], 0, name_to_idx["FloatProperty"], 0, 4, 0, 0)
        elif kind == "int":
            tag = struct.pack("<iiiiiiB", name_to_idx[prop_name], 0, name_to_idx["IntProperty"], 0, 4, 0, 0)
        elif kind == "vector2d":
            tag = struct.pack(
                "<iiiiiiii16sB",
                name_to_idx[prop_name], 0,
                name_to_idx["StructProperty"], 0,
                16, 0,
                name_to_idx["Vector2D"], 0,
                b"\x00" * 16,
                0,
            )
        elif kind == "enum":
            etype = edit["enum_type"]
            if etype not in name_to_idx or expected not in name_to_idx or value not in name_to_idx:
                raise ValueError(f"{label}: enum names missing for {exp_name}.{prop_name}: {etype}, {expected}, {value}")
            tag = struct.pack(
                "<iiiiiiiiB",
                name_to_idx[prop_name], 0,
                name_to_idx["EnumProperty"], 0,
                8, 0,
                name_to_idx[etype], 0,
                0,
            )
        else:
            raise ValueError(f"{label}: unsupported scalar edit kind {kind!r}")

        matches = []
        for exp in pkg["exports"]:
            if exp["name"] != exp_name:
                continue
            if exp_index_filter is not None and exp["idx"] != int(exp_index_filter):
                continue
            blob = bytes(out_ue[exp["uexp_off"] : exp["uexp_off"] + exp["ser_size"]])
            pos = 0
            while True:
                idx = blob.find(tag, pos)
                if idx == -1:
                    break
                val_off = exp["uexp_off"] + idx + len(tag)
                if kind == "float":
                    cur = struct.unpack_from("<f", out_ue, val_off)[0]
                    if abs(cur - float(expected)) <= 1e-2:
                        matches.append((exp["idx"], val_off, cur))
                elif kind == "int":
                    cur = struct.unpack_from("<i", out_ue, val_off)[0]
                    if cur == int(expected):
                        matches.append((exp["idx"], val_off, cur))
                elif kind == "vector2d":
                    cur_x, cur_y = struct.unpack_from("<dd", out_ue, val_off)
                    if abs(cur_x - float(expected[0])) <= 1e-3 and abs(cur_y - float(expected[1])) <= 1e-3:
                        matches.append((exp["idx"], val_off, [cur_x, cur_y]))
                elif kind == "enum":
                    cur_idx, cur_num = struct.unpack_from("<ii", out_ue, val_off)
                    if cur_idx == name_to_idx[expected] and cur_num == 0:
                        matches.append((exp["idx"], val_off, expected))
                pos = idx + 1
        if len(matches) != 1:
            raise ValueError(
                f"{label}: scalar edit {exp_name}[{exp_index_filter}].{prop_name} ({kind}, expected={expected}) matched {len(matches)} sites"
            )
        exp_idx, val_off, cur = matches[0]
        if kind == "float":
            struct.pack_into("<f", out_ue, val_off, float(value))
        elif kind == "int":
            struct.pack_into("<i", out_ue, val_off, int(value))
        elif kind == "vector2d":
            struct.pack_into("<dd", out_ue, val_off, float(value[0]), float(value[1]))
        elif kind == "enum":
            struct.pack_into("<ii", out_ue, val_off, name_to_idx[value], 0)
        applied.append(
            {
                "export": exp_name,
                "export_index": exp_idx,
                "property": prop_name,
                "kind": kind,
                "value_offset": val_off,
                "expected": expected,
                "value": value,
                **({"enum_type": edit["enum_type"]} if kind == "enum" else {}),
            }
        )
    return applied


def patch_font_bindings(
    uasset: bytes,
    uexp: bytes,
    widgets: list[str],
    target_font: str | list[str] = "FZShengSKSJW_Zhong_Font",
    bind_font: str = "WOJD_HV_PlayerName_Font",
    bind_package: str = "/Game/UI/UI_Texture/UI_ziti/WOJD_HV_PlayerName_Font",
    scalar_edits: list[dict] | None = None,
    extra_names: list[str] | None = None,
    label: str = "",
) -> tuple[bytes, bytes, dict]:
    pkg = verify_invariants(uasset, uexp, label or "input")
    out_ue = bytearray(uexp)
    extra_names = list(extra_names or [])

    if not widgets and not extra_names:
        applied_scalars = apply_scalar_edits(pkg, out_ue, scalar_edits or [], label=label)
        out_ue_bytes = bytes(out_ue)
        verify_invariants(uasset, out_ue_bytes, f"{label} (scalar-patched)")
        return (
            uasset,
            out_ue_bytes,
            {
                "header_delta": 0,
                "added_names": 0,
                "added_imports": 0,
                "source_font_refs": [],
                "bound_font_ref": None,
                "changes": [],
                "scalar_changes": applied_scalars,
            },
        )

    name_to_idx = {name: i for i, (name, _) in enumerate(pkg["names"])}
    new_names_list: list[str] = []
    for en in extra_names:
        if en not in KNOWN_NAME_HASHES:
            raise ValueError(f"{label}: missing verified FName hash for {en!r}")
        if en in name_to_idx:
            raise ValueError(f"{label}: package already contains FName {en!r}")
        new_names_list.append(en)

    if widgets:
        if bind_font not in KNOWN_NAME_HASHES or bind_package not in KNOWN_NAME_HASHES:
            raise ValueError(f"Missing verified FName hash for {bind_font!r} / {bind_package!r}")
        if bind_font in name_to_idx or bind_package in name_to_idx:
            raise ValueError(f"{label}: package already contains {bind_font!r} or {bind_package!r}")
        for req in ("/Script/Engine", "Font", "/Script/CoreUObject", "Package", "FontObject", "ObjectProperty"):
            if req not in name_to_idx:
                raise ValueError(f"{label}: required FName {req!r} missing from stock asset")
        target_fonts = [target_font] if isinstance(target_font, str) else list(target_font)
        target_refs = []
        for tf in target_fonts:
            refs = [im["idx"] for im in pkg["imports"] if im["cls"] == "Font" and im["obj"] == tf]
            if not refs:
                raise ValueError(f"{label}: stock asset does not import Font {tf!r}")
            for r in refs:
                if r not in target_refs:
                    target_refs.append(r)
        new_font_name_idx = pkg["name_cnt"] + len(new_names_list)
        new_pkg_name_idx = new_font_name_idx + 1
        new_names_list.extend([bind_font, bind_package])
        new_font_ref = -(pkg["imp_cnt"] + 1)
        new_pkg_ref = -(pkg["imp_cnt"] + 2)
        new_imports_blob = struct.pack(
            "<8i",
            name_to_idx["/Script/Engine"], 0,
            name_to_idx["Font"], 0,
            new_pkg_ref,
            new_font_name_idx, 0,
            0,
        ) + struct.pack(
            "<8i",
            name_to_idx["/Script/CoreUObject"], 0,
            name_to_idx["Package"], 0,
            0,
            new_pkg_name_idx, 0,
            0,
        )
        added_imports = 2
    else:
        target_refs = []
        new_font_ref = None
        new_imports_blob = b""
        added_imports = 0

    # Allow scalar_edits to reference newly appended extra_names (e.g., enum value names).
    aug_pkg = dict(pkg)
    aug_names = list(pkg["names"])
    for en in new_names_list:
        aug_names.append((en, KNOWN_NAME_HASHES[en]))
    aug_pkg["names"] = aug_names
    applied_scalars = apply_scalar_edits(aug_pkg, out_ue, scalar_edits or [], label=label)

    new_names_blob = b"".join(serialize_fname_entry(n, KNOWN_NAME_HASHES[n]) for n in new_names_list)
    name_delta = len(new_names_blob)
    hdr_delta = name_delta + len(new_imports_blob)

    changes = []
    pre_edits: list[tuple[int, int]] = []
    if widgets:
        prop_pat = struct.pack("<iiiiiiB", name_to_idx["FontObject"], 0, name_to_idx["ObjectProperty"], 0, 4, 0, 0)
        for wname in widgets:
            matches = [e for e in pkg["exports"] if e["name"] == wname]
            if len(matches) != 1:
                raise ValueError(f"{label}: widget {wname!r} matched {len(matches)} exports (expected 1)")
            exp = matches[0]
            blob = uexp[exp["uexp_off"] : exp["uexp_off"] + exp["ser_size"]]
            found_uexp = []
            pos = 0
            while True:
                idx = blob.find(prop_pat, pos)
                if idx == -1:
                    break
                val_off = idx + len(prop_pat)
                ref = struct.unpack_from("<i", blob, val_off)[0]
                found_uexp.append((exp["uexp_off"] + val_off, ref))
                pos = idx + 1
            if len(found_uexp) != 1:
                raise ValueError(f"{label}: {wname!r} FontObject matched {len(found_uexp)} sites (expected 1)")
            prop_off, old_ref = found_uexp[0]
            if old_ref not in target_refs:
                raise ValueError(f"{label}: {wname!r} uses Font ref {old_ref}, expected one of {target_refs}")
            struct.pack_into("<i", out_ue, prop_off, new_font_ref)

            dep_total = exp["sbs"] + exp["cbs"] + exp["sbc"] + exp["cbc"]
            if exp["fd"] < 0 or exp["fd"] + dep_total > pkg["pre_cnt"]:
                raise ValueError(f"{label}: {wname!r} has invalid preload dependency slice")
            dep_matches = []
            for k in range(dep_total):
                doff = pkg["pre_off"] + (exp["fd"] + k) * 4
                val = struct.unpack_from("<i", uasset, doff)[0]
                if val == old_ref:
                    dep_matches.append(doff)
            if not dep_matches:
                raise ValueError(f"{label}: {wname!r} missing preload dependency for Font ref {old_ref}")
            for doff in dep_matches:
                pre_edits.append((doff, old_ref))
            changes.append(
                {
                    "widget": wname,
                    "export_index": exp["idx"],
                    "source_font_ref": old_ref,
                    "bound_font_ref": new_font_ref,
                    "property_offset": prop_off,
                    "dependency_offsets": dep_matches,
                }
            )

    prefix = bytearray(uasset[: pkg["name_end"]])
    fend = pkg["fend"]
    struct.pack_into("<i", prefix, pkg["th_off"], pkg["tot_hdr"] + hdr_delta)
    struct.pack_into("<i", prefix, fend + 4, pkg["name_cnt"] + len(new_names_list))
    if pkg["gather_off"] >= pkg["name_end"]:
        struct.pack_into("<i", prefix, fend + 16, pkg["gather_off"] + name_delta)
    struct.pack_into("<i", prefix, fend + 32, pkg["exp_off"] + hdr_delta)
    struct.pack_into("<i", prefix, fend + 36, pkg["imp_cnt"] + added_imports)
    struct.pack_into("<i", prefix, fend + 40, pkg["imp_off"] + name_delta)
    struct.pack_into("<i", prefix, fend + 44, pkg["depends_off"] + hdr_delta)
    struct.pack_into("<i", prefix, pkg["ar_off_pos"], pkg["ar_off"] + hdr_delta)
    struct.pack_into("<q", prefix, pkg["bulk_pos"], pkg["bulk_off"] + hdr_delta)
    struct.pack_into("<i", prefix, pkg["pre_cnt_pos"] + 4, pkg["pre_off"] + hdr_delta)

    imp_bytes = uasset[pkg["imp_off"] : pkg["exp_off"]]
    exp_bytes = bytearray(uasset[pkg["exp_off"] : pkg["depends_off"]])
    for i in range(pkg["exp_cnt"]):
        eo = i * 96 + 36
        ser_off = struct.unpack_from("<q", exp_bytes, eo)[0]
        struct.pack_into("<q", exp_bytes, eo, ser_off + hdr_delta)

    tail = bytearray(uasset[pkg["depends_off"] :])
    for orig_off, _ in pre_edits:
        struct.pack_into("<i", tail, orig_off - pkg["depends_off"], new_font_ref)

    out_ua = bytes(prefix) + new_names_blob + imp_bytes + new_imports_blob + bytes(exp_bytes) + bytes(tail)
    out_ue_bytes = bytes(out_ue)
    verify_invariants(out_ua, out_ue_bytes, f"{label} (patched)")
    meta = {
        "header_delta": hdr_delta,
        "added_names": len(new_names_list),
        "added_imports": added_imports,
        "source_font_refs": target_refs,
        "bound_font_ref": new_font_ref,
        "changes": changes,
        "scalar_changes": applied_scalars,
    }
    return out_ua, out_ue_bytes, meta


def apply_guid_remaps(
    uasset: bytes,
    uexp: bytes,
    remaps: list[dict],
    label: str = "",
) -> tuple[bytes, bytes, dict]:
    """Zero-delta 32-byte ASCII FText key GUID remaps inside .uexp."""
    verify_invariants(uasset, uexp, label)
    out_ue = bytearray(uexp)
    applied = []
    for rm in remaps:
        old_g = rm["old"].encode("ascii")
        new_g = rm["new"].encode("ascii")
        if len(old_g) != 32 or len(new_g) != 32:
            raise ValueError(f"{label}: GUID remap must be 32 ASCII bytes")
        cnt = out_ue.count(old_g)
        if cnt != 1:
            raise ValueError(f"{label}: expected 1 occurrence of GUID {rm['old']}, got {cnt}")
        pos = out_ue.index(old_g)
        out_ue[pos : pos + 32] = new_g
        applied.append({"old": rm["old"], "new": rm["new"], "offset": pos})
    out_ue_bytes = bytes(out_ue)
    verify_invariants(uasset, out_ue_bytes, f"{label} (guid_remaps)")
    return uasset, out_ue_bytes, {"header_delta": 0, "guid_remaps_applied": applied}


def apply_inline_ftext_replace(
    uasset: bytes,
    uexp: bytes,
    replacements: list[dict],
    label: str = "",
) -> tuple[bytes, bytes, dict]:
    """Replace inline TextHistoryType=0xFF UTF-16LE FString(s) updating SerialSize/SerialOffset/BulkDataStartOffset."""
    pkg = verify_invariants(uasset, uexp, label)
    out_ua = bytearray(uasset)
    out_ue = bytearray(uexp)
    applied = []
    for rp in replacements:
        old_s = rp["old_text"]
        new_s = rp["new_text"]
        old_fstr = struct.pack("<i", -(len(old_s) + 1)) + old_s.encode("utf-16-le") + b"\x00\x00"
        new_fstr = struct.pack("<i", -(len(new_s) + 1)) + new_s.encode("utf-16-le") + b"\x00\x00"
        pos = out_ue.find(old_fstr)
        if pos == -1:
            raise ValueError(f"{label}: inline FString not found for {old_s!r}")
        if out_ue.find(old_fstr, pos + 1) != -1:
            raise ValueError(f"{label}: inline FString matched >1 times for {old_s!r}")
        # Locate enclosing export
        pkg = parse_summary(bytes(out_ua))
        owner = [e for e in pkg["exports"] if e["uexp_off"] <= pos and pos + len(old_fstr) <= e["uexp_off"] + e["ser_size"]]
        if len(owner) != 1:
            raise ValueError(f"{label}: expected 1 enclosing export for pos={pos}, got {len(owner)}")
        ex = owner[0]
        rec_off = ex["rec_off"]
        if struct.unpack_from("<q", out_ua, rec_off + 28)[0] != ex["ser_size"]:
            raise ValueError(f"{label}: SerialSize field mismatch at export {ex['idx']}")
        delta = len(new_fstr) - len(old_fstr)
        out_ue[pos : pos + len(old_fstr)] = new_fstr
        # Update owning export SerialSize (+28) and shift all exports with ser_off > ex.ser_off (+36)
        struct.pack_into("<q", out_ua, rec_off + 28, ex["ser_size"] + delta)
        for other in pkg["exports"]:
            if other["ser_off"] > ex["ser_off"]:
                struct.pack_into("<q", out_ua, other["rec_off"] + 36, other["ser_off"] + delta)
        # Update BulkDataStartOffset
        cur_bulk = struct.unpack_from("<q", out_ua, pkg["bulk_pos"])[0]
        struct.pack_into("<q", out_ua, pkg["bulk_pos"], cur_bulk + delta)
        applied.append({"export": ex["name"], "export_index": ex["idx"], "uexp_off": pos, "delta": delta})
    out_ua_b, out_ue_b = bytes(out_ua), bytes(out_ue)
    verify_invariants(out_ua_b, out_ue_b, f"{label} (inline_ftext_replace)")
    return out_ua_b, out_ue_b, {"header_delta": 0, "inline_ftext_applied": applied}


def apply_login_back_audio_sync(
    uasset: bytes,
    uexp: bytes,
    label: str = "UI_DengLu/WB_XuanZeJueSe",
) -> tuple[bytes, bytes, dict]:
    """Repoint Btn_QuitGame (Back to Login) PressedSlateSound.WwiseEventObject to Play_LOGIN."""
    pkg = verify_invariants(uasset, uexp, label)
    name_to_idx = {name: i for i, (name, _) in enumerate(pkg["names"])}
    evt_name = "Play_LOGIN"
    pkg_name = "/Game/WwiseAudio/SoundData/Events/Music/Music/LOGIN/Play_LOGIN"
    for req in ("/Script/CoreUObject", "Package", "/Script/AkAudio", "AkAudioEvent", "PressedSlateSound", "WwiseEventObject"):
        if req not in name_to_idx:
            raise ValueError(f"{label}: missing required FName {req!r}")

    matches = [e for e in pkg["exports"] if e["name"] == "Btn_QuitGame"]
    if len(matches) != 1:
        raise ValueError(f"{label}: expected 1 Btn_QuitGame export, got {len(matches)}")
    ex = matches[0]
    prop_off = ex["uexp_off"] + 891
    old_ref = struct.unpack_from("<i", uexp, prop_off)[0]
    if old_ref != -1:
        raise ValueError(f"{label}: expected Btn_QuitGame WwiseEventObject==-1 at uexp+{prop_off}, got {old_ref}")
    # Also verify WwiseEventObject FName immediately precedes this ObjectProperty value (891 - 25 = 866)
    wo_ni, wo_num = struct.unpack_from("<II", uexp, ex["uexp_off"] + 866)
    if wo_ni != name_to_idx["WwiseEventObject"] or wo_num != 0:
        raise ValueError(f"{label}: expected WwiseEventObject FName at eb+866")

    new_names_list: list[str] = []
    if pkg_name not in name_to_idx:
        pkg_name_idx = pkg["name_cnt"] + len(new_names_list)
        new_names_list.append(pkg_name)
    else:
        pkg_name_idx = name_to_idx[pkg_name]
    if evt_name not in name_to_idx:
        evt_name_idx = pkg["name_cnt"] + len(new_names_list)
        new_names_list.append(evt_name)
    else:
        evt_name_idx = name_to_idx[evt_name]

    idx_pkg = -(pkg["imp_cnt"] + 1)
    idx_evt = -(pkg["imp_cnt"] + 2)
    new_imports_blob = struct.pack(
        "<8i",
        name_to_idx["/Script/CoreUObject"], 0,
        name_to_idx["Package"], 0,
        0,
        pkg_name_idx, 0,
        0,
    ) + struct.pack(
        "<8i",
        name_to_idx["/Script/AkAudio"], 0,
        name_to_idx["AkAudioEvent"], 0,
        idx_pkg,
        evt_name_idx, 0,
        0,
    )

    new_names_blob = b"".join(serialize_fname_entry(n, KNOWN_NAME_HASHES[n]) for n in new_names_list)
    name_delta = len(new_names_blob)
    hdr_delta = name_delta + len(new_imports_blob)

    dep_off = pkg["pre_off"] + (ex["fd"] + 4) * 4
    dep_old = struct.unpack_from("<i", uasset, dep_off)[0]
    if dep_old != -1:
        raise ValueError(f"{label}: expected PreloadDependencies[{ex['fd']+4}]==-1, got {dep_old}")

    out_ue = bytearray(uexp)
    struct.pack_into("<i", out_ue, prop_off, idx_evt)

    prefix = bytearray(uasset[: pkg["name_end"]])
    fend = pkg["fend"]
    struct.pack_into("<i", prefix, pkg["th_off"], pkg["tot_hdr"] + hdr_delta)
    struct.pack_into("<i", prefix, fend + 4, pkg["name_cnt"] + len(new_names_list))
    if struct.unpack_from("<i", prefix, fend + 88)[0] == pkg["name_cnt"]:
        struct.pack_into("<i", prefix, fend + 88, pkg["name_cnt"] + len(new_names_list))
    if pkg["gather_off"] >= pkg["name_end"]:
        struct.pack_into("<i", prefix, fend + 16, pkg["gather_off"] + name_delta)
    struct.pack_into("<i", prefix, fend + 32, pkg["exp_off"] + hdr_delta)
    struct.pack_into("<i", prefix, fend + 36, pkg["imp_cnt"] + 2)
    struct.pack_into("<i", prefix, fend + 40, pkg["imp_off"] + name_delta)
    struct.pack_into("<i", prefix, fend + 44, pkg["depends_off"] + hdr_delta)
    struct.pack_into("<i", prefix, pkg["ar_off_pos"], pkg["ar_off"] + hdr_delta)
    struct.pack_into("<q", prefix, pkg["bulk_pos"], pkg["bulk_off"] + hdr_delta)
    struct.pack_into("<i", prefix, pkg["pre_cnt_pos"] + 4, pkg["pre_off"] + hdr_delta)

    imp_bytes = uasset[pkg["imp_off"] : pkg["exp_off"]]
    exp_bytes = bytearray(uasset[pkg["exp_off"] : pkg["depends_off"]])
    for i in range(pkg["exp_cnt"]):
        eo = i * 96 + 36
        ser_off = struct.unpack_from("<q", exp_bytes, eo)[0]
        struct.pack_into("<q", exp_bytes, eo, ser_off + hdr_delta)

    tail = bytearray(uasset[pkg["depends_off"] :])
    struct.pack_into("<i", tail, dep_off - pkg["depends_off"], idx_evt)

    out_ua = bytes(prefix) + new_names_blob + imp_bytes + new_imports_blob + bytes(exp_bytes) + bytes(tail)
    out_ue_bytes = bytes(out_ue)
    verify_invariants(out_ua, out_ue_bytes, f"{label} (login_back_audio_sync)")
    return out_ua, out_ue_bytes, {
        "header_delta": hdr_delta,
        "added_names": len(new_names_list),
        "added_imports": 2,
        "bound_event_ref": idx_evt,
        "property_offset": prop_off,
        "dependency_offset": dep_off,
    }


def _load_pak_reader(aes_key_hex: str, oodle_dll: str):
    key = bytes.fromhex(aes_key_hex)
    bcrypt = ctypes.WinDLL("bcrypt.dll")
    h_alg = ctypes.c_void_p()
    if bcrypt.BCryptOpenAlgorithmProvider(ctypes.byref(h_alg), ctypes.c_wchar_p("AES"), None, 0) != 0:
        raise RuntimeError("BCryptOpenAlgorithmProvider failed")
    mode = "ChainingModeECB\x00".encode("utf-16-le")
    if bcrypt.BCryptSetProperty(h_alg, ctypes.c_wchar_p("ChainingMode"), mode, len(mode), 0) != 0:
        raise RuntimeError("BCryptSetProperty failed")
    h_key = ctypes.c_void_p()
    if bcrypt.BCryptGenerateSymmetricKey(h_alg, ctypes.byref(h_key), None, 0, key, len(key), 0) != 0:
        raise RuntimeError("BCryptGenerateSymmetricKey failed")

    oo2 = ctypes.WinDLL(oodle_dll)
    decompress = oo2.OodleLZ_Decompress
    decompress.argtypes = [
        ctypes.c_char_p, ctypes.c_ssize_t, ctypes.c_char_p, ctypes.c_ssize_t,
        ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_void_p, ctypes.c_ssize_t,
        ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_ssize_t, ctypes.c_int,
    ]
    decompress.restype = ctypes.c_ssize_t

    def decrypt_ecb(data: bytes) -> bytes:
        out = ctypes.create_string_buffer(len(data))
        cb = ctypes.c_ulong()
        if bcrypt.BCryptDecrypt(h_key, data, len(data), None, None, 0, out, len(data), ctypes.byref(cb), 0) != 0:
            raise RuntimeError("BCryptDecrypt failed")
        return out.raw[: cb.value]

    def read_fstring(buf: bytes, off: int) -> tuple[str, int]:
        slen = struct.unpack_from("<i", buf, off)[0]
        off += 4
        if slen == 0:
            return "", off
        if slen > 0:
            return buf[off : off + slen - 1].decode("utf-8", errors="replace"), off + slen
        return buf[off : off + (-slen) * 2 - 2].decode("utf-16-le", errors="replace"), off + (-slen) * 2

    def read_entries(pak_path: pathlib.Path, want: set[str]) -> dict[str, bytes]:
        found: dict[str, bytes] = {}
        with pak_path.open("rb") as f:
            f.seek(-256, 2)
            tail = f.read(256)
            pos = tail.find(b"\xe1\x12\x6f\x5a")
            if pos == -1:
                raise RuntimeError(f"PAK magic not found in {pak_path}")
            enc_flag = tail[pos - 1]
            _, idx_off, idx_size = struct.unpack("<IQQ", tail[pos + 4 : pos + 24])
            idx_sha1 = tail[pos + 24 : pos + 44]
            f.seek(idx_off)
            raw_idx = f.read(idx_size)
            dec = decrypt_ecb(raw_idx) if enc_flag else raw_idx
            if hashlib.sha1(dec).digest() != idx_sha1:
                raise RuntimeError(f"Index SHA1 mismatch for {pak_path}")
            off = 0
            _, off = read_fstring(dec, off)
            off += 12  # num_entries + path_hash_seed
            has_ph = struct.unpack_from("<i", dec, off)[0]
            off += 4 + (36 if has_ph else 0)
            has_fi = struct.unpack_from("<i", dec, off)[0]
            off += 4
            if not has_fi:
                raise RuntimeError(f"PAK missing full directory index: {pak_path}")
            fi_off, fi_size = struct.unpack_from("<QQ", dec, off)
            off += 16
            fi_sha1 = dec[off : off + 20]
            off += 20
            enc_size = struct.unpack_from("<i", dec, off)[0]
            off += 4
            encoded_entries = dec[off : off + enc_size]
            f.seek(fi_off)
            raw_fi = f.read(fi_size)
            fi_dec = decrypt_ecb(raw_fi) if enc_flag else raw_fi
            if hashlib.sha1(fi_dec).digest() != fi_sha1:
                raise RuntimeError(f"FullDirectoryIndex SHA1 mismatch for {pak_path}")
            fo = 0
            dir_cnt = struct.unpack_from("<i", fi_dec, fo)[0]
            fo += 4
            offsets: dict[str, int] = {}
            for _ in range(dir_cnt):
                dname, fo = read_fstring(fi_dec, fo)
                fcnt = struct.unpack_from("<i", fi_dec, fo)[0]
                fo += 4
                for _ in range(fcnt):
                    fname, fo = read_fstring(fi_dec, fo)
                    eoff = struct.unpack_from("<i", fi_dec, fo)[0]
                    fo += 4
                    rel = (dname + fname).lstrip("/")
                    if rel in want:
                        bit = struct.unpack_from("<I", encoded_entries, eoff)[0]
                        if (bit & 0x80000000) != 0:
                            pkg_off = struct.unpack_from("<I", encoded_entries, eoff + 4)[0]
                        else:
                            pkg_off = struct.unpack_from("<Q", encoded_entries, eoff + 4)[0]
                        offsets[rel] = pkg_off
            for rel, pkg_off in offsets.items():
                f.seek(pkg_off)
                hdr = f.read(56)
                _, _, uncomp_sz, comp_method = struct.unpack_from("<QQQI", hdr, 0)
                if comp_method == 0:
                    enc, _ = struct.unpack_from("<BI", hdr, 48)
                    f.seek(pkg_off + 53)
                    raw = f.read((uncomp_sz + 15) & ~15 if enc else uncomp_sz)
                    found[rel] = decrypt_ecb(raw)[:uncomp_sz] if enc else raw
                elif comp_method == 1:
                    bcount = struct.unpack_from("<I", hdr, 48)[0]
                    f.seek(pkg_off + 52)
                    bdata = f.read(bcount * 16 + 5)
                    blocks = [struct.unpack_from("<QQ", bdata, i * 16) for i in range(bcount)]
                    enc, max_blk = struct.unpack_from("<BI", bdata, bcount * 16)
                    out = bytearray()
                    rem = uncomp_sz
                    for bs, be in blocks:
                        actual_start = bs if bs >= pkg_off else pkg_off + bs
                        csize = be - bs
                        f.seek(actual_start)
                        chunk = f.read((csize + 15) & ~15 if enc else csize)
                        if enc:
                            chunk = decrypt_ecb(chunk)[:csize]
                        usize = min(rem, max_blk if max_blk > 0 else rem)
                        dst = ctypes.create_string_buffer(usize)
                        got = decompress(chunk, len(chunk), dst, usize, 0, 0, 0, None, 0, None, None, None, 0, 3)
                        if got != usize:
                            raise RuntimeError(f"Oodle decompress failed for {rel}: {got} != {usize}")
                        out.extend(dst.raw[:got])
                        rem -= got
                    found[rel] = bytes(out)
                else:
                    raise RuntimeError(f"Unsupported comp_method={comp_method} for {rel}")
        return found

    return read_entries


def resolve_paks_dir(game_root: pathlib.Path) -> pathlib.Path:
    for rel in (
        pathlib.Path("ZXSJ") / "Game" / "ZhuxianClient" / "Content" / "Paks",
        pathlib.Path("ZhuxianClient") / "Content" / "Paks",
        pathlib.Path("Content") / "Paks",
    ):
        cand = game_root / rel
        if cand.is_dir():
            return cand
    if game_root.is_dir() and any(game_root.glob("*.pak")):
        return game_root
    raise FileNotFoundError(f"Could not find PAK directory under {game_root}")


def self_test(stock_dir: pathlib.Path) -> None:
    proof = json.loads(BUFF_PROOF_PATH.read_bytes())
    ua = (stock_dir / "UI_TiShi/WB_Tips_Buff_new.uasset").read_bytes()
    ue = (stock_dir / "UI_TiShi/WB_Tips_Buff_new.uexp").read_bytes()
    if sha256_bytes(ua) != proof["source_header_sha256"] or sha256_bytes(ue) != proof["source_payload_sha256"]:
        raise ValueError("Stock WB_Tips_Buff_new does not match player-name-buff-ui.source.json baseline")
    out_ua, out_ue, meta = patch_font_bindings(
        ua, ue, ["Txt_BuffSource_name"], label="WB_Tips_Buff_new(self-test)"
    )
    if sha256_bytes(out_ua) != proof["header_sha256"]:
        raise ValueError(f"Self-test uasset SHA mismatch: {sha256_bytes(out_ua)} != {proof['header_sha256']}")
    if sha256_bytes(out_ue) != proof["payload_sha256"]:
        raise ValueError(f"Self-test uexp SHA mismatch: {sha256_bytes(out_ue)} != {proof['payload_sha256']}")
    if meta["header_delta"] != proof["header_delta"]:
        raise ValueError(f"Self-test header_delta mismatch: {meta['header_delta']} != {proof['header_delta']}")
    print("SELF-TEST PASS: WB_Tips_Buff_new matches pinned baseline byte-for-byte.")


def apply_from_stock(stock_dir: pathlib.Path) -> None:
    entries = []
    tex_allowed = _declared_texture_uassets()
    # Clean target directories of old widget uasset/uexp before writing (preserve declared textures).
    for path in list(VI_BASE.rglob("*")):
        if path.is_file() and path.suffix in (".uasset", ".uexp"):
            rel = path.relative_to(VI_BASE).as_posix()
            if rel not in BASE_ALLOWED_UASSETS and rel not in tex_allowed:
                path.unlink()
    if VI_HUD.exists():
        for path in list(VI_HUD.rglob("*")):
            if path.is_file() and path.suffix in (".uasset", ".uexp"):
                rel = path.relative_to(VI_HUD).as_posix()
                if rel not in tex_allowed:
                    path.unlink()
    # Remove empty dirs left behind in vi-base/vi-hud.
    for root in (VI_BASE, VI_HUD):
        if root.exists():
            for d in sorted((p for p in root.rglob("*") if p.is_dir()), reverse=True):
                if not any(d.iterdir()):
                    d.rmdir()

    for spec in DEFAULT_PATCH_SPECS:
        rel_path = spec["rel_path"]
        ua = (stock_dir / (rel_path + ".uasset")).read_bytes()
        ue = (stock_dir / (rel_path + ".uexp")).read_bytes()
        if spec.get("item_wrap_cell"):
            out_ua, out_ue, meta = apply_item_wrap_cell(ua, ue, label=rel_path)
        elif spec.get("resourse_item_wrap"):
            out_ua, out_ue, meta = apply_resourse_item_wrap(ua, ue, spec.get("extra_names", []), label=rel_path)
        elif spec.get("login_back_audio_sync"):
            out_ua, out_ue, meta = apply_login_back_audio_sync(ua, ue, label=rel_path)
        elif spec.get("guid_remaps"):
            out_ua, out_ue, meta = apply_guid_remaps(ua, ue, spec["guid_remaps"], label=rel_path)
        elif spec.get("inline_ftext_replacements"):
            out_ua, out_ue, meta = apply_inline_ftext_replace(ua, ue, spec["inline_ftext_replacements"], label=rel_path)
        else:
            out_ua, out_ue, meta = patch_font_bindings(
                ua,
                ue,
                spec["widgets"],
                target_font=spec["target_font"],
                bind_font=spec["bind_font"],
                bind_package=spec["bind_package"],
                scalar_edits=spec.get("scalar_edits", []),
                extra_names=spec.get("extra_names", []),
                label=rel_path,
            )
        asset_rel = (BASE_CONTENT_PREFIX / rel_path).as_posix()
        for root, enabled in ((VI_BASE, True), (VI_HUD, spec["emit_hud"])):
            if not enabled:
                continue
            dst_ua = root / (asset_rel + ".uasset")
            dst_ue = root / (asset_rel + ".uexp")
            dst_ua.parent.mkdir(parents=True, exist_ok=True)
            dst_ua.write_bytes(out_ua)
            dst_ue.write_bytes(out_ue)
        entries.append(
            {
                **spec,
                "asset_path": asset_rel,
                "source_uasset_bytes": len(ua),
                "source_uasset_sha256": sha256_bytes(ua),
                "source_uexp_bytes": len(ue),
                "source_uexp_sha256": sha256_bytes(ue),
                "output_uasset_bytes": len(out_ua),
                "output_uasset_sha256": sha256_bytes(out_ua),
                "output_uexp_bytes": len(out_ue),
                "output_uexp_sha256": sha256_bytes(out_ue),
                **meta,
            }
        )
        print(f"PATCHED {rel_path}: widgets={spec['widgets']} hdr+={meta['header_delta']} ua={len(out_ua)} ue={len(out_ue)}")

    manifest = {
        "format_version": 1,
        "policy": "font-bindings-and-scalar-uexp-only",
        "base_allowed_uassets": sorted(BASE_ALLOWED_UASSETS),
        "patches": entries,
    }
    MANIFEST_PATH.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"Wrote {MANIFEST_PATH} with {len(entries)} declarative widget patches.")


def verify_offline() -> None:
    manifest = json.loads(MANIFEST_PATH.read_bytes())
    allowed_base = set(manifest["base_allowed_uassets"])
    allowed_hud = set()
    if TEXTURE_MANIFEST_PATH.exists():
        tex_manifest = json.loads(TEXTURE_MANIFEST_PATH.read_bytes())
        for tentry in tex_manifest["textures"]:
            ap = tentry["asset_path"]
            for ext in (".uasset", ".uexp"):
                allowed_base.add(ap + ext)
                if tentry["emit_hud"]:
                    allowed_hud.add(ap + ext)
            tua = (VI_BASE / (ap + ".uasset")).read_bytes()
            tue = (VI_BASE / (ap + ".uexp")).read_bytes()
            if sha256_bytes(tua) != tentry["output_uasset_sha256"] or len(tua) != tentry["output_uasset_bytes"]:
                raise ValueError(f"vi-base texture mismatch for {ap}.uasset")
            if sha256_bytes(tue) != tentry["output_uexp_sha256"] or len(tue) != tentry["output_uexp_bytes"]:
                raise ValueError(f"vi-base texture mismatch for {ap}.uexp")
            if tentry["emit_hud"]:
                hua = (VI_HUD / (ap + ".uasset")).read_bytes()
                hue = (VI_HUD / (ap + ".uexp")).read_bytes()
                if hua != tua or hue != tue:
                    raise ValueError(f"vi-hud texture diverges from vi-base for {ap}")
    for entry in manifest["patches"]:
        ap = entry["asset_path"]
        for ext in (".uasset", ".uexp"):
            allowed_base.add(ap + ext)
            if entry["emit_hud"]:
                allowed_hud.add(ap + ext)
        ua = (VI_BASE / (ap + ".uasset")).read_bytes()
        ue = (VI_BASE / (ap + ".uexp")).read_bytes()
        verify_invariants(ua, ue, ap)
        if sha256_bytes(ua) != entry["output_uasset_sha256"] or len(ua) != entry["output_uasset_bytes"]:
            raise ValueError(f"vi-base mismatch for {ap}.uasset")
        if sha256_bytes(ue) != entry["output_uexp_sha256"] or len(ue) != entry["output_uexp_bytes"]:
            raise ValueError(f"vi-base mismatch for {ap}.uexp")
        if entry["emit_hud"]:
            hua = (VI_HUD / (ap + ".uasset")).read_bytes()
            hue = (VI_HUD / (ap + ".uexp")).read_bytes()
            if hua != ua or hue != ue:
                raise ValueError(f"vi-hud diverges from vi-base for {ap}")

    actual_base = {
        p.relative_to(VI_BASE).as_posix()
        for p in VI_BASE.rglob("*")
        if p.is_file() and p.suffix in (".uasset", ".uexp")
    }
    actual_hud = {
        p.relative_to(VI_HUD).as_posix()
        for p in VI_HUD.rglob("*")
        if p.is_file() and p.suffix in (".uasset", ".uexp")
    }
    if actual_base != allowed_base:
        extra = sorted(actual_base - allowed_base)
        missing = sorted(allowed_base - actual_base)
        raise ValueError(f"vi-base uasset/uexp set drift: extra={extra} missing={missing}")
    if actual_hud != allowed_hud:
        extra = sorted(actual_hud - allowed_hud)
        missing = sorted(allowed_hud - actual_hud)
        raise ValueError(f"vi-hud uasset/uexp set drift: extra={extra} missing={missing}")
    print(f"UI PATCH VERIFY PASS: {len(manifest['patches'])} widgets, base={len(actual_base)}, hud={len(actual_hud)}.")


def check_game_root(game_root: pathlib.Path, aes_key: str, oodle_dll: str, stock_dir: pathlib.Path | None) -> None:
    manifest = json.loads(MANIFEST_PATH.read_bytes())
    stale = []
    if stock_dir is not None:
        for entry in manifest["patches"]:
            rel = entry["rel_path"]
            ua_sha = sha256_file(stock_dir / (rel + ".uasset"))
            ue_sha = sha256_file(stock_dir / (rel + ".uexp"))
            if ua_sha != entry["source_uasset_sha256"] or ue_sha != entry["source_uexp_sha256"]:
                stale.append((rel, ua_sha, ue_sha))
    else:
        if not aes_key or not oodle_dll:
            raise ValueError("Provide --aes-key / WOJD_PAK_AES_KEY and --oodle-dll / WOJD_OODLE_DLL (or --stock-dir)")
        paks_dir = resolve_paks_dir(game_root)
        read_entries = _load_pak_reader(aes_key, oodle_dll)
        want = set()
        for entry in manifest["patches"]:
            want.add(entry["rel_path"] + ".uasset")
            want.add(entry["rel_path"] + ".uexp")
        effective: dict[str, tuple[str, bytes]] = {}
        for pak_name in ("pakchunk16-Windows.pak", "pakchunk16-Windows_0_P.pak", "pakchunklast-Windows.pak"):
            pak_path = paks_dir / pak_name
            if not pak_path.exists():
                continue
            for rel, data in read_entries(pak_path, want).items():
                effective[rel] = (pak_name, data)
        for entry in manifest["patches"]:
            rel = entry["rel_path"]
            for ext, pak_field, sha_field in (
                (".uasset", "pak_uasset", "source_uasset_sha256"),
                (".uexp", "pak_uexp", "source_uexp_sha256"),
            ):
                key = rel + ext
                if key not in effective:
                    stale.append((key, "MISSING", entry[sha_field]))
                    continue
                pak_name, data = effective[key]
                sha = sha256_bytes(data)
                if sha != entry[sha_field] or pak_name != entry[pak_field]:
                    stale.append((key, f"{pak_name}:{sha}", f"{entry[pak_field]}:{entry[sha_field]}"))
    if stale:
        for item in stale:
            print(f"STALE: {item}", file=sys.stderr)
        raise SystemExit(2)
    print(f"UPSTREAM CHECK PASS: all {len(manifest['patches'])} widgets match pinned game sources.")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--self-test", type=pathlib.Path, help="Verify byte-exact reproduction on WB_Tips_Buff_new")
    parser.add_argument("--stock-dir", type=pathlib.Path, help="Directory of extracted stock UI widget pairs")
    parser.add_argument("--apply", action="store_true", help="Purge stale blobs and regenerate all patched widgets")
    parser.add_argument("--verify", action="store_true", help="Verify committed outputs and allowlists offline")
    parser.add_argument("--check-game-root", type=pathlib.Path, help="Check live game PAKs for upstream staleness")
    parser.add_argument("--aes-key", default=os.environ.get("WOJD_PAK_AES_KEY", ""))
    parser.add_argument("--oodle-dll", default=os.environ.get("WOJD_OODLE_DLL", ""))
    args = parser.parse_args()

    if args.self_test:
        self_test(args.self_test)
    if args.apply:
        if not args.stock_dir:
            parser.error("--apply requires --stock-dir")
        apply_from_stock(args.stock_dir)
    if args.verify:
        verify_offline()
    if args.check_game_root:
        check_game_root(args.check_game_root, args.aes_key, args.oodle_dll, args.stock_dir)
    if not any((args.self_test, args.apply, args.verify, args.check_game_root)):
        parser.print_help()


if __name__ == "__main__":
    main()
