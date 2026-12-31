"""Declarative UTexture2D patcher for artistic Vietnamese Esc headers and artworks.

Supports three clean PF_B8G8R8A8 single-mip modes with pinned upstream SHA-256 checks:
  - `plate_9slice`: seamlessly extends the Esc menu gold brush plate (110x24 -> 152x24).
  - `gold_decal`: renders 4x-supersampled metallic gold Charm-Bold headers (40x24 -> 96x24).
  - `artwork_overlay`: composites a compact pre-rendered RGBA overlay PNG onto the stock
    texture at [x0, y0], preserving all surrounding original pixels bit-for-bit.

Live PAK staleness checks (`--check-game-root`) accept an AES key and Oodle DLL via CLI
flags or environment variables so no game keys or machine-local paths are stored in git.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import pathlib
import re
import struct
import sys

from PIL import Image, ImageDraw, ImageFilter, ImageFont
import statistics

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import sync_ui_patches as sup

FONT_CHARM = ROOT / "resources" / "fonts" / "Charm-Bold.ttf"
FONT_CORM = ROOT / "resources" / "fonts" / "CormorantUpright-Bold.ttf"
FONT_WBRUSH = ROOT / "resources" / "fonts" / "WaterBrush-Regular.ttf"
FONT_NOTO = ROOT / "resources" / "fonts" / "NotoSans-UI-source.ttf"
OVERLAY_DIR = ROOT / "resources" / "artwork-overlays"
CHENGHAO_TITLES_PATH = ROOT / "resources" / "chenghao-titles.json"
MANIFEST_PATH = ROOT / "resources" / "ui-textures.manifest.json"
VI_BASE = ROOT / "assets" / "vi-base"
VI_HUD = ROOT / "assets" / "vi-hud"
CONTENT_PREFIX = pathlib.Path("ZhuxianClient") / "Content" / "UI"

# ZhuxianClient XOR-obfuscates the trailing Mip.SizeX field with this constant.
MIP_SIZEX_XOR = 0xA537EA93
SUPERSAMPLE = 4

DEFAULT_TEXTURE_SPECS = [
    {
        "rel_path": "UI_Texture/0_UI_EscMenu/Esc2D/UI_Img_menuback",
        "mode": "plate_9slice",
        "old_size": [110, 24],
        "new_size": [152, 24],
        "pak_uasset": "pakchunk16-Windows.pak",
        "pak_uexp": "pakchunk16-Windows.pak",
        "emit_hud": True,
    },
    {
        "rel_path": "UI_Texture/0_UI_EscMenu/Esc2D/UI_Img_menuback_cy",
        "mode": "gold_decal",
        "cn": "常用",
        "vi": "Thường dùng",
        "old_size": [40, 24],
        "new_size": [96, 24],
        "pak_uasset": "pakchunk16-Windows.pak",
        "pak_uexp": "pakchunk16-Windows.pak",
        "emit_hud": True,
    },
    {
        "rel_path": "UI_Texture/0_UI_EscMenu/Esc2D/UI_Img_menuback_xl",
        "mode": "gold_decal",
        "cn": "修炼",
        "vi": "Tu luyện",
        "old_size": [40, 24],
        "new_size": [96, 24],
        "pak_uasset": "pakchunk16-Windows.pak",
        "pak_uexp": "pakchunk16-Windows.pak",
        "emit_hud": True,
    },
    {
        "rel_path": "UI_Texture/0_UI_EscMenu/Esc2D/UI_Img_menuback_tz",
        "mode": "gold_decal",
        "cn": "挑战",
        "vi": "Khiêu chiến",
        "old_size": [40, 24],
        "new_size": [96, 24],
        "pak_uasset": "pakchunk16-Windows.pak",
        "pak_uexp": "pakchunk16-Windows.pak",
        "emit_hud": True,
    },
    {
        "rel_path": "UI_Texture/0_UI_EscMenu/Esc2D/UI_Img_menuback_xx",
        "mode": "gold_decal",
        "cn": "休闲",
        "vi": "Giải trí",
        "old_size": [40, 24],
        "new_size": [96, 24],
        "pak_uasset": "pakchunk16-Windows.pak",
        "pak_uexp": "pakchunk16-Windows.pak",
        "emit_hud": True,
    },
    {
        "rel_path": "UI_Texture/0_UI_EscMenu/Esc2D/UI_Img_menuback_sj",
        "mode": "gold_decal",
        "cn": "社交",
        "vi": "Xã giao",
        "old_size": [40, 24],
        "new_size": [96, 24],
        "pak_uasset": "pakchunk16-Windows.pak",
        "pak_uexp": "pakchunk16-Windows.pak",
        "emit_hud": True,
    },
    {
        "rel_path": "UI_Texture/0_UI_EscMenu/Esc2D/UI_Img_menuback_yw",
        "mode": "gold_decal",
        "cn": "异闻",
        "vi": "Dị văn",
        "old_size": [40, 24],
        "new_size": [96, 24],
        "pak_uasset": "pakchunk16-Windows.pak",
        "pak_uexp": "pakchunk16-Windows.pak",
        "emit_hud": True,
    },
    {
        "rel_path": "UI_Texture/0_UI_JiaYuan/GuangGao/UI_img_banner_liuboxianfu",
        "mode": "artwork_overlay",
        "cn": "流波仙府",
        "vi": "Lưu Ba Tiên Phủ",
        "overlay": "liuboxianfu_patch.png",
        "overlay_pos": [264, 6],
        "old_size": [552, 132],
        "new_size": [552, 132],
        "pak_uasset": "pakchunk16-Windows.pak",
        "pak_uexp": "pakchunk16-Windows.pak",
        "emit_hud": True,
    },
    {
        "rel_path": "UI_Texture/0_UI_ChengHao/Standard/UI_Img_chenghao_jinyan",
        "mode": "artwork_overlay",
        "cn": "金焰巡天御八方",
        "vi": "Kim Diễm Tuần Thiên Ngự Bát Phương",
        "overlay": "chenghao_jinyan_patch.png",
        "overlay_pos": [64, 19],
        "old_size": [240, 64],
        "new_size": [240, 64],
        "pak_uasset": "pakchunk16-Windows.pak",
        "pak_uexp": "pakchunk16-Windows.pak",
        "emit_hud": True,
    },
    {
        "rel_path": "UI_Texture/0_UI_Explore/ExploreHandbook/Main/UI_title_fushiquanlanjuan",
        "mode": "artwork_overlay",
        "cn": "浮世全览卷",
        "vi": "Phù Thế Toàn Lãm Quyển",
        "overlay": "explore_title_patch.png",
        "overlay_pos": [0, 0],
        "old_size": [76, 360],
        "new_size": [76, 360],
        "pak_uasset": "pakchunk16-Windows.pak",
        "pak_uexp": "pakchunk16-Windows.pak",
        "emit_hud": True,
    },
    {
        "rel_path": "UI_Texture/0_UI_Explore/ExploreHandbook/Main/UI_Img_tansuowenben",
        "mode": "artwork_overlay",
        "cn": "芳踪寻不见…",
        "vi": "Hương tung tìm chẳng thấy…",
        "overlay": "explore_poem_patch.png",
        "overlay_pos": [0, 0],
        "old_size": [184, 256],
        "new_size": [184, 256],
        "pak_uasset": "pakchunk16-Windows.pak",
        "pak_uexp": "pakchunk16-Windows.pak",
        "emit_hud": True,
    },
    # --- Login & Cancel Login ornamental buttons (648x236 PF_B8G8R8A8) ---
    *[
        {
            "rel_path": f"UI_Texture/0_UI_DengLu/UI_enter_{st}",
            "mode": "denglu_button",
            "cn": "进入游戏",
            "vi": "Vào Trò Chơi",
            "state": st,
            "is_cancel": False,
            "old_size": [648, 236],
            "new_size": [648, 236],
            "pak_uasset": "pakchunk16-Windows.pak",
            "pak_uexp": "pakchunk16-Windows.pak",
            "emit_hud": True,
        }
        for st in ("Normal", "Hovered", "Pressed")
    ],
    *[
        {
            "rel_path": f"UI_Texture/0_UI_DengLu/UI_cancellogin_{st}",
            "mode": "denglu_button",
            "cn": "取消登录",
            "vi": "Hủy Đăng Nhập",
            "state": st,
            "is_cancel": True,
            "old_size": [648, 236],
            "new_size": [648, 236],
            "pak_uasset": "pakchunk16-Windows.pak",
            "pak_uexp": "pakchunk16-Windows.pak",
            "emit_hud": True,
        }
        for st in ("Normal", "Hovered", "Pressed")
    ],
    {
        "rel_path": "UI_Texture/0_UI_DengLu/UI_Btn_DengLu_AgeLabeling_Normal",
        "mode": "denglu_age_badge",
        "cn": "适龄提示",
        "vi": "Độ tuổi",
        "old_size": [82, 106],
        "new_size": [82, 106],
        "pak_uasset": "pakchunk16-Windows.pak",
        "pak_uexp": "pakchunk16-Windows.pak",
        "emit_hud": True,
    },
    # --- Create-Character gender buttons (16 x 64x64 PF_B8G8R8A8) ---
    *[
        {
            "rel_path": f"UI_Texture/0_UI_DengLu/SelectOccupation/UI_CB_XingBie_{g}_{st}",
            "mode": "denglu_gender_btn",
            "cn": cn_lbl,
            "vi": vi_lbl,
            "state": st,
            "old_size": [64, 64],
            "new_size": [64, 64],
            "pak_uasset": "pakchunk16-Windows.pak",
            "pak_uexp": "pakchunk16-Windows.pak",
            "emit_hud": True,
        }
        for g, cn_lbl, vi_lbl in (
            ("Nan", "男", "Nam"),
            ("Nv", "女", "Nữ"),
            ("NvHai", "女孩", "Bé gái"),
            ("ShaoNv", "少女", "Thiếu nữ"),
        )
        for st in ("Check", "Disabled", "Hovered", "Normal")
    ],
    # --- 7-Sect Create-Character brush calligraphy logos (360x360) & role couplets (400x80) ---
    *[
        {
            "rel_path": f"UI_Texture/0_UI_DengLu/SelectOccupation/UI_Img_{sect}_1",
            "mode": "denglu_sect_logo",
            "cn": cn_s,
            "vi_lines": vi_lines,
            "seal": seal_txt,
            "old_size": [360, 360],
            "new_size": [360, 360],
            "pak_uasset": "pakchunk16-Windows.pak",
            "pak_uexp": "pakchunk16-Windows.pak",
            "emit_hud": True,
        }
        for sect, cn_s, vi_lines, seal_txt in (
            ("QingYun", "青云", ["Thanh", "Vân"], "TV"),
            ("GuiWang", "鬼王", ["Quỷ", "Vương"], "QV"),
            ("HeHuan", "合欢", ["Hợp", "Hoan"], "HH"),
            ("LingXi", "灵汐", ["Linh", "Tịch"], "LT"),
            ("FenXiang", "焚香", ["Phần", "Hương"], "PH"),
            ("TianYin", "天音", ["Thiên", "Âm"], "TÂ"),
            ("QingQiu", "青丘", ["Thanh", "Khâu"], "TK"),
        )
    ],
    *[
        {
            "rel_path": f"UI_Texture/0_UI_DengLu/SelectOccupation/UI_Img_{sect}_2",
            "mode": "denglu_sect_couplet",
            "cn": cn_c,
            "vi_title": vi_t,
            "vi_couplet": vi_p,
            "old_size": [400, 80],
            "new_size": [400, 80],
            "pak_uasset": "pakchunk16-Windows.pak",
            "pak_uexp": "pakchunk16-Windows.pak",
            "emit_hud": True,
        }
        for sect, cn_c, vi_t, vi_p in (
            ("QingYun", "剑修·决胜千里", "Kiếm Tu · Quyết Thắng Thiên Lý", "Kiếm triệt trường thiên ánh thu thủy  Phiên phiên bạch y vân trung quân"),
            ("GuiWang", "体修·御守天下", "Thể Tu · Ngự Thủ Thiên Hạ", "Trảm đoạn hỗn độn lưỡng phân giới  Tịch khai u minh nhất tuyến thiên"),
            ("HeHuan", "影修·翩若惊鸿", "Ảnh Tu · Phiên Nhược Kinh Hồng", "Niêm hoa khinh tiếu phong lộng ảnh  Cúc thủy tại thủ nguyệt lưu huy"),
            ("LingXi", "医修·春暖琅嬛", "Y Tu · Xuân Noãn Lang Hoàn", "Ký bạn triêu vân hành tố vấn  Diệc tùy mộ vũ hí ngư tường"),
            ("FenXiang", "法修·劫火燎原", "Pháp Tu · Kiếp Hỏa Liêu Nguyên", "Thiên sơn trục trần hỏa như yên  Vạn lý long ngâm nhất kiếm lai"),
            ("TianYin", "佛修·伏魔镇厄", "Phật Tu · Phục Ma Trấn Ách", "Lôi âm sạ khởi kinh lục đạo  Pháp tướng thiên trọng trấn thập phương"),
            ("QingQiu", "灵修·狐鸣千山", "Linh Tu · Hồ Minh Thiên Sơn", "Hồ bộ thiên sơn phong tùy ảnh  Nhất vĩ phần tận cửu tiêu hàn"),
        )
    ],
    # --- Phase 2: Esc carousel banners (artwork_overlay) ---
    *[
        {
            "rel_path": f"UI_Texture/0_UI_EscMenu/CarouselItem/Banner/{nm}",
            "mode": "artwork_overlay",
            "cn": cn_lbl,
            "vi": vi_lbl,
            "overlay": ov_fn,
            "overlay_pos": pos,
            "old_size": [552, 132],
            "new_size": [552, 132],
            "pak_uasset": "pakchunk16-Windows.pak",
            "pak_uexp": "pakchunk16-Windows.pak",
            "emit_hud": True,
        }
        for nm, cn_lbl, vi_lbl, ov_fn, pos in (
            ("UI_Img_EscBanner_WorldBoss", "飞廉法相降临", "Phi Liêm Pháp Tướng Giáng Lâm", "p2_esc_worldboss.png", [194, 0]),
            ("UI_Img_EscBanner_BattlePass", "当乘蛟龙破九霄", "Đương Thừa Giao Long Phá Cửu Tiêu", "p2_esc_battlepass.png", [204, 0]),
            ("UI_Img_EscBanner_CosSale_S1", "启程特惠", "Ưu Đãi Khởi Hành", "p2_esc_cossale.png", [252, 0]),
            ("UI_Img_EscBanner_Gacha", "华裳之轮", "Hoa Thường Chi Luân", "p2_esc_gacha.png", [352, 0]),
            ("UI_Img_EscBanner_Rebate", "大黄的赠礼", "Lễ Vật Của Đại Hoàng", "p2_esc_rebate.png", [254, 0]),
            ("UI_Img_EscBanner_SpeedDungeon", "凌云斩道", "Lăng Vân Trảm Đạo", "p2_esc_speeddungeon.png", [284, 0]),
        )
    ],
    # --- Phase 2: Featured Event standalone transparent calligraphy titles ---
    *[
        {
            "rel_path": f"UI_Texture/0_UI_FeaturedEvents/Banner/{nm}",
            "mode": "banner_title",
            "cn": cn_lbl,
            "vi_lines": lines,
            "old_size": sz,
            "new_size": sz,
            "pak_uasset": "pakchunk16-Windows.pak",
            "pak_uexp": "pakchunk16-Windows.pak",
            "emit_hud": True,
        }
        for nm, cn_lbl, lines, sz in (
            ("UI_Img_FeaturedEvent_BannerTitle_WorldBoss", "飞廉法相降临", ["Phi Liêm", "Pháp Tướng Giáng Lâm"], [584, 216]),
            ("UI_Img_FeaturedEvent_BannerTitle_BattlePass", "当乘蛟龙破九霄", ["Đương Thừa Giao Long", "Phá Cửu Tiêu"], [524, 248]),
            ("UI_Img_FeaturedEvent_BannerTitle_Gacha", "华裳之轮", ["Hoa Thường", "Chi Luân"], [488, 216]),
            ("UI_Img_FeaturedEvent_BannerTitle_Rebate", "大黄的赠礼", ["Lễ Vật", "Của Đại Hoàng"], [600, 216]),
            ("UI_Img_FeaturedEvent_BannerTitle_SpeedDungeon", "凌云斩道", ["Lăng Vân", "Trảm Đạo"], [524, 224]),
            ("UI_Img_FeaturedEvent_BannerTitle_StoreSalesS1", "启程特惠", ["Ưu Đãi Khởi Hành"], [392, 120]),
        )
    ],
    # --- Phase 2: YinGuoCe vertical banner, mini stamps & green 机缘 seals ---
    {
        "rel_path": "UI_Texture/0_UI_Explore/YinGuoCe/UI_title_Jianlai_ygc",
        "mode": "ygc_title",
        "cn": "因果册",
        "vi": "Nhân Quả Sách",
        "old_size": [144, 440],
        "new_size": [144, 440],
        "pak_uasset": "pakchunk16-Windows.pak",
        "pak_uexp": "pakchunk16-Windows.pak",
        "emit_hud": True,
    },
    *[
        {
            "rel_path": f"UI_Texture/0_UI_Explore/YinGuoCe/{nm}",
            "mode": "mini_stamp",
            "cn": cn_lbl,
            "vi": vi_lbl,
            "style": st,
            "old_size": [64, 28],
            "new_size": [64, 28],
            "pak_uasset": "pakchunk16-Windows.pak",
            "pak_uexp": "pakchunk16-Windows.pak",
            "emit_hud": True,
        }
        for nm, cn_lbl, vi_lbl, st in (
            ("UI_Img_Jianlai_yg_daitansuo", "待探索", "Chờ mở", "stone"),
            ("UI_Img_Jianlai_yg_jinxingzhong", "进行中", "Đang làm", "amber"),
            ("UI_Img_Jianlai_yg_yiwancheng", "已完成", "Đã xong", "crimson"),
        )
    ],
    *[
        {
            "rel_path": f"UI_Texture/0_UI_Explore/YinGuoCe/{nm}",
            "mode": "yinguo_jiyuan_seal",
            "cn": "机缘",
            "vi": "Cơ Duyên",
            "old_size": [456, 204],
            "new_size": [456, 204],
            "pak_uasset": "pakchunk16-Windows.pak",
            "pak_uexp": "pakchunk16-Windows.pak",
            "emit_hud": True,
        }
        for nm in ("UI_Bg_Jianlai_jy_daitansuo", "UI_Bg_Jianlai_jy_jinxingzhong", "UI_Bg_Jianlai_jy_yiwancheng")
    ],
    # --- Phase 2: Entertainment Lobby (Mahjong & Coming Soon — Nano Banana artwork overlays) ---
    {
        "rel_path": "UI_Texture/UI_Entertainment/UI_MaJiang/UI_MaJiang_Btn/UI_Btn_majiangrukou_bg",
        "mode": "artwork_overlay",
        "cn": "血流麻将",
        "vi": "Mạt Chược Huyết Lưu",
        "overlay": "p2_majiang_card.png",
        "overlay_pos": [16, 336],
        "old_size": [310, 482],
        "new_size": [310, 482],
        "pak_uasset": "pakchunk16-Windows.pak",
        "pak_uexp": "pakchunk16-Windows.pak",
        "emit_hud": True,
    },
    {
        "rel_path": "UI_Texture/UI_Entertainment/UI_MaJiang/UI_MaJiang_Btn/UI_Img_jingqingqidai",
        "mode": "artwork_overlay",
        "cn": "敬请期待",
        "vi": "Hãy Đón Chờ",
        "overlay": "p2_jingqingqidai.png",
        "overlay_pos": [16, 174],
        "old_size": [320, 482],
        "new_size": [320, 482],
        "pak_uasset": "pakchunk16-Windows.pak",
        "pak_uexp": "pakchunk16-Windows.pak",
        "emit_hud": True,
    },
    # --- Phase 2: NPC Scroll (绘卷 + 4 characters x 3 states + labels) ---
    {
        "rel_path": "UI_Texture/0_UI_NPC_HuiJuan/UI_bg_juanzhou2",
        "mode": "huijuan_scroll_title",
        "cn": "绘卷",
        "vi_lines": ["Hội", "Quyển"],
        "old_size": [146, 567],
        "new_size": [146, 567],
        "pak_uasset": "pakchunk16-Windows.pak",
        "pak_uexp": "pakchunk16-Windows.pak",
        "emit_hud": True,
    },
    {
        "rel_path": "UI_Texture/0_UI_NPC_HuiJuan/UI_Image_huashi",
        "mode": "tiny_label",
        "cn": "画师：",
        "vi": "Họa sư:",
        "old_size": [45, 15],
        "new_size": [45, 15],
        "pak_uasset": "pakchunk16-Windows.pak",
        "pak_uexp": "pakchunk16-Windows.pak",
        "emit_hud": True,
    },
    {
        "rel_path": "UI_Texture/0_UI_NPC_HuiJuan/UI_Image_shengyou",
        "mode": "tiny_label",
        "cn": "声优：",
        "vi": "CV:",
        "old_size": [45, 15],
        "new_size": [45, 15],
        "pak_uasset": "pakchunk16-Windows.pak",
        "pak_uexp": "pakchunk16-Windows.pak",
        "emit_hud": True,
    },
    *[
        {
            "rel_path": f"UI_Texture/0_UI_NPC_HuiJuan/{nm}",
            "mode": "huijuan_name_tag",
            "cn": cn_lbl,
            "vi_lines": vi_lines,
            "tag_box": tag_box,
            "is_locked": is_locked,
            "old_size": [312, 300],
            "new_size": [312, 300],
            "pak_uasset": "pakchunk16-Windows.pak",
            "pak_uexp": "pakchunk16-Windows.pak",
            "emit_hud": True,
        }
        for nm, cn_lbl, vi_lines, tag_box, is_locked in (
            ("cijing_zhengchang", "辞镜", ["Từ", "Kính"], [62, 17, 88, 99], False),
            ("cijing_xuanzhong", "辞镜", ["Từ", "Kính"], [61, 16, 88, 99], False),
            ("cijing_weijiesuo", "辞镜", ["Từ", "Kính"], [62, 17, 88, 99], True),
            ("zengshushu_zhengchang", "曾书书", ["Tăng", "Thư", "Thư"], [23, 17, 52, 99], False),
            ("zengshushu_xuanzhong", "曾书书", ["Tăng", "Thư", "Thư"], [21, 16, 53, 99], False),
            ("zengshushu_weijiesuo", "曾书书", ["Tăng", "Thư", "Thư"], [23, 16, 52, 99], True),
            ("mengchenying_zhengchang", "孟尘缨", ["Mạnh", "Trần", "Anh"], [64, 22, 91, 108], False),
            ("mengchenying_xuanzhong", "孟尘缨", ["Mạnh", "Trần", "Anh"], [63, 21, 91, 108], False),
            ("mengchenying_weijiesuo", "孟尘缨", ["Mạnh", "Trần", "Anh"], [64, 22, 91, 108], True),
            ("UI_Img_GongLueScroll_Protrait_JinPinger_Noraml", "金瓶儿", ["Kim", "Bình", "Nhi"], [80, 18, 107, 103], False),
            ("UI_Img_GongLueScroll_Protrait_JinPinger_Checked", "金瓶儿", ["Kim", "Bình", "Nhi"], [79, 16, 107, 103], False),
            ("UI_Img_GongLueScroll_Protrait_JinPinger_Locked", "金瓶儿", ["Kim", "Bình", "Nhi"], [80, 18, 107, 103], True),
        )
    ],
    # --- Phase 2: Global Badges, Stamps, Damage Word & Experience Orbs ---
    {
        "rel_path": "UI_Texture/UI_TuJian/UI_Img_New",
        "mode": "new_badge",
        "cn": "新!",
        "vi": "Mới!",
        "old_size": [36, 36],
        "new_size": [36, 36],
        "pak_uasset": "pakchunk16-Windows.pak",
        "pak_uexp": "pakchunk16-Windows.pak",
        "emit_hud": True,
    },
    {
        "rel_path": "UI_Texture/0_UI_EscMenu/Esc2D/UI_Btn_ESCcommon_Lock1",
        "mode": "esc_unopened",
        "cn": "未开启",
        "vi_lines": ["Chưa", "Mở"],
        "old_size": [48, 48],
        "new_size": [48, 48],
        "pak_uasset": "pakchunk16-Windows.pak",
        "pak_uexp": "pakchunk16-Windows.pak",
        "emit_hud": True,
    },
    {
        "rel_path": "UI_Texture/0_UI_Explore/ExploreHandbook/Level/UI_Img_yilingqu",
        "mode": "wax_seal_stamp",
        "cn": "已领取",
        "vi": "Đã nhận",
        "old_size": [56, 56],
        "new_size": [56, 56],
        "pak_uasset": "pakchunk16-Windows.pak",
        "pak_uexp": "pakchunk16-Windows.pak",
        "emit_hud": True,
    },
    {
        "rel_path": "UI_Texture/0_UI_Activity/FreeRideCollection/UI_Img_SaleTags_XunQiLu_YHD",
        "mode": "gold_tag_badge",
        "cn": "已获得",
        "vi": "Đã có",
        "old_size": [48, 48],
        "new_size": [48, 48],
        "pak_uasset": "pakchunk16-Windows_0_P.pak",
        "pak_uexp": "pakchunk16-Windows_0_P.pak",
        "emit_hud": True,
    },
    {
        "rel_path": "UI_Texture/UI_ZhanDou/UI_DamageNumber/UI_Image_miankong",
        "mode": "damage_word",
        "cn": "免控",
        "vi_lines": ["Miễn", "Khống"],
        "old_size": [228, 140],
        "new_size": [228, 140],
        "pak_uasset": "pakchunk16-Windows_0_P.pak",
        "pak_uexp": "pakchunk16-Windows_0_P.pak",
        "emit_hud": True,
    },
    *[
        {
            "rel_path": rel,
            "mode": "exp_orb",
            "cn": cn_lbl,
            "vi_lines": vi_lines,
            "orb_kind": kind,
            "old_size": [sz, sz],
            "new_size": [128, 128],
            "pak_uasset": "pakchunk16-Windows.pak",
            "pak_uexp": "pakchunk16-Windows.pak",
            "emit_hud": True,
        }
        for rel, cn_lbl, vi_lines, kind, sz in (
            ("UI_Texture/UI_Icon/UI_Icon_Item/UI_Icon_Token/UI_Icon_Token_Big/UI_Icon_Item_TongYong_JingYanJiangLi", "经验", ["EXP"], "amber", 64),
            ("UI_Texture/UI_Icon/UI_Icon_Item/UI_Icon_Token/UI_Icon_Token_Small/UI_Icon_Item_TongYong_JingYanJiangLi_small", "经验", ["EXP"], "amber", 32),
            ("UI_Texture/UI_Icon/UI_Icon_Item/UI_Icon_Token/UI_Icon_Token_Small/UI_Icon_Item_TongYong_HomeJingYanJiangLi", "家园", ["Gia", "Viên"], "violet", 64),
            ("UI_Texture/UI_Icon/UI_Icon_Item/UI_Icon_Token/UI_Icon_Token_Small/UI_Icon_Item_TongYong_HomeJingYanJiangLi_128", "家园", ["Gia", "Viên"], "violet", 128),
        )
    ],
    # --- Phase 3: S5 logo (1), Khâm Thiên Ty red seals (3), CharCreate verdict/naming/confirm (16), Thiên Nhân Ngũ Vấn (70) ---
    {
        "rel_path": "UI_Texture/0_UI_FeaturedEvents/NewVersionPreviewS5/UI_bg_DLC04_bg5_logo",
        "mode": "s5_logo",
        "cn": "诛仙世界 雾隐长生",
        "vi": "Tru Tiên Thế Giới · Vụ Ẩn Trường Sinh",
        "old_size": [494, 276],
        "new_size": [494, 276],
        "pak_uasset": "pakchunk16-Windows.pak",
        "pak_uexp": "pakchunk16-Windows.pak",
        "emit_hud": True,
    },
    *[
        {
            "rel_path": f"UI_Texture/0_UI_BillBoard/UI_Img_gfgg_{i}",
            "mode": "gfgg_seal",
            "cn": "钦天",
            "vi_lines": ["Khâm", "Thiên"],
            "old_size": [533, 704],
            "new_size": [533, 704],
            "pak_uasset": "pakchunk16-Windows.pak",
            "pak_uexp": "pakchunk16-Windows.pak",
            "emit_hud": True,
        }
        for i in (1, 2, 3)
    ],
    *[
        {
            "rel_path": f"UI_Texture/UI_DengLu/UI_ZiDingYi/ZiDingYiNew/Comment/{nm}",
            "mode": "verdict_glyph",
            "cn": cn_lbl,
            "vi": vi_lbl,
            "old_size": old_sz,
            "new_size": new_sz,
            "pak_uasset": "pakchunk16-Windows.pak",
            "pak_uexp": "pakchunk16-Windows.pak",
            "emit_hud": True,
        }
        for nm, cn_lbl, vi_lbl, old_sz, new_sz in (
            ("UI_Image_ZiDingYi_Coment_jue", "绝", "Tuyệt", [160, 160], [210, 160]),
            ("UI_Image_ZiDingYi_Coment_chen", "尘", "Trần", [120, 120], [180, 120]),
            ("UI_Image_ZiDingYi_Coment_yi", "异", "Dị", [148, 250], [160, 250]),
            ("UI_Image_ZiDingYi_Coment_bing", "禀", "Bẩm", [100, 160], [180, 160]),
            ("UI_Image_ZiDingYi_Coment_zhuo", "卓", "Trác", [120, 200], [186, 200]),
            ("UI_Image_ZiDingYi_Coment_jue2", "绝", "Tuyệt", [120, 120], [196, 120]),
        )
    ],
    {
        "rel_path": "UI_Texture/UI_DengLu/UI_ZiDingYi/ZiDingYiNew/Comment/UI_Image_ZiDingYi_Coment_yinzhang",
        "mode": "verdict_seal",
        "cn": "印",
        "vi": "Ấn",
        "old_size": [30, 30],
        "new_size": [30, 30],
        "pak_uasset": "pakchunk16-Windows.pak",
        "pak_uexp": "pakchunk16-Windows.pak",
        "emit_hud": True,
    },
    *[
        {
            "rel_path": f"UI_Texture/UI_DengLu/UI_ZiDingYi/ZiDingYiNew/{nm}",
            "mode": "verdict_combo",
            "cn": cn_lbl,
            "vi_lines": vi_lines,
            "old_size": [193, 208],
            "new_size": [193, 208],
            "pak_uasset": "pakchunk16-Windows.pak",
            "pak_uexp": "pakchunk16-Windows.pak",
            "emit_hud": True,
        }
        for nm, cn_lbl, vi_lines in (
            ("UI_Image_ZiDingYi_Coment_juechen", "绝尘", ["Tuyệt", "Trần"]),
            ("UI_Image_ZiDingYi_Comment_yibing", "异禀", ["Dị", "Bẩm"]),
            ("UI_Image_ZiDingYi_Comment_zhuojue", "卓绝", ["Trác", "Tuyệt"]),
        )
    ],
    *[
        {
            "rel_path": f"UI_Texture/UI_DengLu/UI_TianRenWuWen/Naming/UI_Image_NamingComment_{nm}",
            "mode": "naming_comment",
            "cn": cn_lbl,
            "vi_lines": vi_lines,
            "old_size": [337, 722],
            "new_size": [337, 722],
            "pak_uasset": "pakchunk16-Windows.pak",
            "pak_uexp": "pakchunk16-Windows.pak",
            "emit_hud": True,
        }
        for nm, cn_lbl, vi_lines in (
            ("daji", "大吉", ["Đại", "Cát"]),
            ("zhongji", "中吉", ["Trung", "Cát"]),
            ("xiaoji", "小吉", ["Tiểu", "Cát"]),
            ("banji", "半吉", ["Bán", "Cát"]),
            ("shenhou", "神后", ["Thần", "Hậu"]),
        )
    ],
    {
        "rel_path": "UI_Texture/UI_DengLu/UI_TianRenWuWen/confirm/定",
        "mode": "confirm_ding",
        "cn": "定",
        "vi": "Định",
        "old_size": [517, 517],
        "new_size": [517, 517],
        "pak_uasset": "pakchunk16-Windows.pak",
        "pak_uexp": "pakchunk16-Windows.pak",
        "emit_hud": True,
    },
    *[
        spec
        for key, old_w, total_h, old_slices, slices in (
            (
                "wendao", 47, 514, [180, 43, 110, 141, 40],
                [
                    (44, ["__ORN_TOP__"]),
                    (82, ["Đại đạo ba ngàn,"]),
                    (82, ["theo như ngươi thấy,"]),
                    (82, ["Thiên đạo ở nơi đâu?"]),
                    (44, ["__ORN_BOT__"]),
                ],
            ),
            (
                "wenfa", 47, 546, [108, 182, 116, 36, 104],
                [
                    (44, ["__ORN_TOP__"]),
                    (82, ["Muốn cầu đại đạo,"]),
                    (82, ["trước phải tầm pháp,"]),
                    (82, ["ngươi lấy gì ngộ pháp?"]),
                    (44, ["__ORN_BOT__"]),
                ],
            ),
            (
                "wenming", 46, 513, [108, 42, 140, 118, 105],
                [
                    (44, ["__ORN_TOP__"]),
                    (82, ["Mệnh có định số,"]),
                    (82, ["thời vận đổi dời,"]),
                    (82, ["thế nào là mệnh số?"]),
                    (44, ["__ORN_BOT__"]),
                ],
            ),
            (
                "wenqing", 47, 545, [74, 148, 36, 148, 139],
                [
                    (44, ["__ORN_TOP__"]),
                    (82, ["Chữ Tình thế gian,"]),
                    (82, ["vì tình sinh diệt,"]),
                    (82, ["tình ngươi gửi về đâu?"]),
                    (44, ["__ORN_BOT__"]),
                ],
            ),
            (
                "wenzhi", 46, 546, [180, 48, 134, 78, 106],
                [
                    (44, ["__ORN_TOP__"]),
                    (82, ["Hồng trần ngàn trượng,"]),
                    (82, ["trọn kiếp mong cầu,"]),
                    (82, ["chí hướng gửi phương nào?"]),
                    (44, ["__ORN_BOT__"]),
                ],
            ),
        )
        for spec in (
            {
                "rel_path": f"UI_Texture/UI_DengLu/UI_TianRenWuWen_New/UI_W_{key}",
                "mode": "wuwen_question",
                "q_key": key,
                "slice_idx": 0,
                "slices": slices,
                "old_size": [old_w, total_h],
                "new_size": [300, 334],
                "pak_uasset": "pakchunk16-Windows.pak",
                "pak_uexp": "pakchunk16-Windows.pak",
                "emit_hud": True,
            },
            *[
                {
                    "rel_path": f"UI_Texture/UI_DengLu/UI_TianRenWuWen_New/UI_W_{key}_{idx}",
                    "mode": "wuwen_question",
                    "q_key": key,
                    "slice_idx": idx,
                    "slices": slices,
                    "old_size": [old_w, old_sh],
                    "new_size": [300, sh],
                    "pak_uasset": "pakchunk16-Windows.pak",
                    "pak_uexp": "pakchunk16-Windows.pak",
                    "emit_hud": True,
                }
                for idx, (old_sh, (sh, _)) in enumerate(zip(old_slices, slices), start=1)
            ],
        )
    ],
    *[
        {
            "rel_path": f"UI_Texture/UI_DengLu/UI_TianRenWuWen_New/UI_{key}_Xuanxiang{opt}_{st}",
            "mode": "wuwen_option",
            "cn": cn_opt,
            "vi": vi_opt,
            "is_check": (st == "Check"),
            "old_size": [old_w, 49],
            "new_size": [new_w, 49],
            "pak_uasset": "pakchunk16-Windows.pak",
            "pak_uexp": "pakchunk16-Windows.pak",
            "emit_hud": True,
        }
        for key, opt, cn_opt, vi_opt, old_w, new_w in (
            ("wendao", "A", "无为", "Vô vi", 68, 128),
            ("wendao", "B", "情", "Tình", 48, 128),
            ("wendao", "C", "罚", "Phạt", 48, 128),
            ("wendao", "D", "我", "Ta", 48, 128),
            ("wenfa", "A", "抱元守一，玄妙自悟", "Giữ tâm thủ nhất, tự ngộ huyền cơ", 225, 316),
            ("wenfa", "B", "红尘入世，体察众生", "Nhập thế hồng trần, thấu hiểu chúng sinh", 225, 316),
            ("wenfa", "C", "以武入道，超凡入圣", "Lấy võ nhập đạo, siêu phàm nhập thánh", 225, 316),
            ("wenfa", "D", "访师问友，指点迷津", "Tầm sư hỏi bạn, chỉ lối mê tân", 225, 316),
            ("wenming", "A", "尽力施为，成败由天", "Dốc lòng hành sự, thành bại tại thiên", 225, 316),
            ("wenming", "B", "且醉今朝，不管明日", "Hãy say hôm nay, mặc kệ ngày mai", 225, 316),
            ("wenming", "C", "命数之说，无稽之谈", "Chuyện định mệnh kia, toàn lời vô căn", 225, 316),
            ("wenming", "D", "我命由我，逆天改命", "Mệnh ta do ta, nghịch thiên cải mệnh", 225, 316),
            ("wenqing", "A", "神仙眷侣，携手天涯", "Thần tiên quyến lữ, nắm tay chân trời", 225, 316),
            ("wenqing", "B", "胜友如云，论道观花", "Bạn hiền như mây, luận đạo thưởng hoa", 225, 316),
            ("wenqing", "C", "师门情重，衣钵相传", "Nghĩa nặng sư môn, y bát tương truyền", 225, 316),
            ("wenqing", "D", "傲然独行，志在青天", "Ngạo nghễ độc hành, chí ở trời xanh", 225, 316),
            ("wenzhi", "A", "傲视群雄，天下无敌", "Ngạo thị quần hùng, thiên hạ vô địch", 225, 316),
            ("wenzhi", "B", "降妖除魔，名扬四海", "Hàng yêu trừ ma, danh vang bốn bể", 225, 316),
            ("wenzhi", "C", "亲朋知己，比邻相望", "Thân bằng tri kỷ, kề cận bên nhau", 225, 316),
            ("wenzhi", "D", "访秘猎奇，云游八方", "Tầm bí hiếu kỳ, vân du tám cõi", 225, 316),
        )
        for st in ("Normal", "Check")
    ],
    # --- Step 3C: All 28 Lunar Mansions (Nhị Thập Bát Tú, 200x400 PF_B8G8R8A8 transparent overlays) ---
    *[
        {
            "rel_path": f"UI_Texture/UI_DengLu/UI_xingxiu/28XingXiu/UI_Img_{num}_{stem}_Words",
            "mode": "28xingxiu_words",
            "cn": cn_name,
            "vi_lines": vi_lines,
            "verse_a": va,
            "verse_b": vb,
            "aura_rgb": aura,
            "old_size": [200, 400],
            "new_size": [200, 400],
            "pak_uasset": "pakchunk16-Windows.pak",
            "pak_uexp": "pakchunk16-Windows.pak",
            "emit_hud": True,
        }
        for num, stem, cn_name, vi_lines, va, vb, aura in (
            (1, "JiaoMuJiao", "角木蛟", ["Giác", "Mộc", "Giao"], "Giác Mộc Giao cát · danh Bách Lâm", "Phi quá phong vân cánh dũng kiêu", [56, 172, 172]),
            (2, "KangJinLong", "亢金龙", ["Cang", "Kim", "Long"], "Cang Kim Long cát · danh Ngô Hán", "Kim lân xích vĩ nhậm thi vi", [56, 172, 172]),
            (3, "DiTuHe", "氐土貉", ["Đê", "Thổ", "Lạc"], "Đê Thổ Lạc cát · danh Cao Bính", "Giá vụ hưng vân bích ngọc phong", [56, 172, 172]),
            (4, "FangRiTu", "房日兔", ["Phòng", "Nhật", "Thố"], "Phòng Nhật Thố cát · danh Cảnh Hợp", "Tiềm tiêu sương tuyết noãn sơn hà", [66, 175, 166]),
            (5, "XinYueHu", "心月狐", ["Tâm", "Nguyệt", "Hồ"], "Tâm Nguyệt Hồ cát · danh Tô Nguyên", "Đa đa vô thúc tích vô câu", [66, 175, 166]),
            (6, "WeiHuoHu", "尾火虎", ["Vĩ", "Hỏa", "Hổ"], "Vĩ Hỏa Hổ cát · danh Chu Chiêu", "Thanh vân hữu lộ bộ đan tiêu", [54, 170, 174]),
            (7, "JiShuiBao", "箕水豹", ["Cơ", "Thủy", "Báo"], "Cơ Thủy Báo cát · danh Phùng Dị", "Thanh phong minh nguyệt tự tương an", [66, 175, 168]),
            (8, "KuiMuLang", "奎木狼", ["Khuê", "Mộc", "Lang"], "Khuê Mộc Lang cát · danh Mã Vũ", "Tiễn tiễn hư kình trực khả phòng", [95, 139, 168]),
            (9, "LouJinGou", "娄金狗", ["Lâu", "Kim", "Cẩu"], "Lâu Kim Cẩu cát · danh Lưu Long", "Tế hội phong vân chính thị thời", [95, 139, 168]),
            (10, "WeiTuZhi", "胃土雉", ["Vị", "Thổ", "Trĩ"], "Vị Thổ Trĩ cát · danh Mã Thành", "Bình bộ thanh vân đáo phượng trì", [96, 140, 169]),
            (11, "MaoRiJi", "昴日鸡", ["Mão", "Nhật", "Kê"], "Mão Nhật Kê cát · danh Vương Lương", "Đắc thời phi thượng thái vân lộ", [100, 142, 171]),
            (12, "BiYueWu", "毕月乌", ["Tất", "Nguyệt", "Ô"], "Tất Nguyệt Ô cát · danh Trần Tuấn", "Phi vân khánh hội thượng thiên cù", [94, 138, 167]),
            (13, "ZiHuoHou", "觜火猴", ["Chủy", "Hỏa", "Hầu"], "Chủy Hỏa Hầu cát · danh Phó Tuấn", "Quản giáo niên thiểu bái đan trì", [95, 139, 168]),
            (14, "CanShuiYuan", "参水猿", ["Sâm", "Thủy", "Viên"], "Sâm Thủy Viên cát · danh Đỗ Mậu", "Đẳng nhàn bình bộ thượng thanh vân", [94, 138, 167]),
            (15, "JingMuAn", "井木犴", ["Tỉnh", "Mộc", "Hãn"], "Tỉnh Mộc Hãn cát · danh Diêu Kỳ", "Học đường thập niên thưởng phương hoa", [167, 73, 84]),
            (16, "GuiJinYang", "鬼金羊", ["Quỷ", "Kim", "Dương"], "Quỷ Kim Dương cát · danh Vương Bá", "Niên thiểu thành tiên sinh ngọc đường", [171, 78, 89]),
            (17, "LiuTuZhang", "柳土獐", ["Liễu", "Thổ", "Chướng"], "Liễu Thổ Chướng cát · danh Nhậm Quang", "Bất sầu phong vũ bất sầu sương", [167, 70, 82]),
            (18, "XingRiMa", "星日马", ["Tinh", "Nhật", "Mã"], "Tinh Nhật Mã cát · danh Lý Trung", "Chứng đạo đăng tiên yến quỳnh lâm", [156, 56, 66]),
            (19, "ZhangYueLu", "张月鹿", ["Trương", "Nguyệt", "Lộc"], "Trương Nguyệt Lộc cát · danh Vạn Tu", "Hảo tự minh thiềm diệu bích thiên", [164, 65, 77]),
            (20, "YiHuoShe", "翼火蛇", ["Dực", "Hỏa", "Xà"], "Dực Hỏa Xà cát · danh Thiệu Toàn", "Chí khí hân đằng quá hải nhai", [158, 52, 66]),
            (21, "ZhenShuiYin", "轸水蚓", ["Chẩn", "Thủy", "Dẫn"], "Chẩn Thủy Dẫn cát · danh Lưu Trực", "Kim tẫn tàng châu cách tối thanh", [162, 61, 74]),
            (22, "DouMuXie", "斗木獬", ["Đẩu", "Mộc", "Giải"], "Đẩu Mộc Giải cát · danh Chu Hựu", "Thời chi phúc khánh vĩnh vô tai", [122, 94, 168]),
            (23, "NiuJinNiu", "牛金牛", ["Ngưu", "Kim", "Ngưu"], "Ngưu Kim Ngưu cát · danh Tế Tuân", "Nguyệt hạ hoa tiền lạc thái bình", [122, 94, 168]),
            (24, "NvTuFu", "女土蝠", ["Nữ", "Thổ", "Bức"], "Nữ Thổ Bức cát · danh Cảnh Đan", "Yến ước oanh kỳ nhân tự tri", [122, 96, 169]),
            (25, "XuRiShu", "虚日鼠", ["Hư", "Nhật", "Thử"], "Hư Nhật Thử cát · danh Cái Diên", "Xứ kỳ sở tại ngộ tri âm", [121, 93, 167]),
            (26, "WeiYueYan", "危月燕", ["Nguy", "Nguyệt", "Yến"], "Nguy Nguyệt Yến cát · danh Kiên Chung", "Nguyệt hạ kiều nga tự hữu kỳ", [121, 94, 167]),
            (27, "ShiHuoZhu", "室火猪", ["Thất", "Hỏa", "Trư"], "Thất Hỏa Trư cát · danh Cảnh Thuần", "Bất phong lưu xứ dã phong lưu", [123, 96, 169]),
            (28, "BiShuiYu", "壁水貐", ["Bích", "Thủy", "Du"], "Bích Thủy Du cát · danh Tang Cung", "Sanh ca dẫn nhập Động Đình hồ", [122, 94, 167]),
        )
    ],
    # --- Step 3D: 20 Đồ Giám medallions (376x376 PF_B8G8R8A8) ---
    *[
        {
            "rel_path": f"UI_Texture/UI_TuJian/UI_TuJian_ShouYe/UI_Btn_{nm}_{st}",
            "mode": "tujian_medallion",
            "cn": cn_lbl,
            "vi_lines": vi_lines,
            "state": st,
            "old_size": [376, 376],
            "new_size": [376, 376],
            "pak_uasset": "pakchunk16-Windows.pak",
            "pak_uexp": "pakchunk16-Windows.pak",
            "emit_hud": True,
        }
        for nm, cn_lbl, vi_lines in (
            ("Renwuhui", "人物绘", ["Nhân", "Vật", "Hội"]),
            ("Shijizhi", "事迹志", ["Sự", "Tích", "Chí"]),
            ("Wuchanji", "物产集", ["Vật", "Sản", "Tập"]),
            ("Xianfalv", "仙法律", ["Tiên", "Pháp", "Luật"]),
            ("Zhenqilu", "珍奇录", ["Trân", "Kỳ", "Lục"]),
        )
        for st in ("Disabled", "Hovered", "Normal", "Pressed")
    ],
    # --- Step 3D: XunBao tags, GradeAward stamps, Weekly tag icon ---
    {
        "rel_path": "UI_Texture/UI_XunBao/XunBao_Entrance/UI_Bg_xunbao_dangqianquyu",
        "mode": "xunbao_tag",
        "cn": "位于当前区域",
        "vi": "Khu vực hiện tại",
        "style": "amber",
        "old_size": [154, 42],
        "new_size": [154, 42],
        "pak_uasset": "pakchunk16-Windows.pak",
        "pak_uexp": "pakchunk16-Windows.pak",
        "emit_hud": True,
    },
    {
        "rel_path": "UI_Texture/UI_XunBao/XunBao_Entrance/UI_Bg_xunbao_已收集",
        "mode": "xunbao_tag",
        "cn": "已收集",
        "vi": "Đã có",
        "style": "red_seal",
        "old_size": [48, 24],
        "new_size": [48, 24],
        "pak_uasset": "pakchunk16-Windows.pak",
        "pak_uexp": "pakchunk16-Windows.pak",
        "emit_hud": True,
    },
    {
        "rel_path": "UI_Texture/UI_XunBao/XunBao_Entrance/UI_Img_xunbaozhong",
        "mode": "xunbao_tag",
        "cn": "寻宝中",
        "vi": "Đang Tầm Bảo",
        "style": "dark_gold",
        "old_size": [232, 44],
        "new_size": [232, 44],
        "pak_uasset": "pakchunk16-Windows.pak",
        "pak_uexp": "pakchunk16-Windows.pak",
        "emit_hud": True,
    },
    {
        "rel_path": "UI_Texture/UI_GradeAward/UI_Img_dengjijiangli_weidacheng",
        "mode": "stamp_badge",
        "cn": "未达成",
        "vi_lines": ["Chưa", "đạt"],
        "kind": "unmet",
        "old_size": [48, 48],
        "new_size": [48, 48],
        "pak_uasset": "pakchunk16-Windows.pak",
        "pak_uexp": "pakchunk16-Windows.pak",
        "emit_hud": True,
    },
    {
        "rel_path": "UI_Texture/UI_GradeAward/UI_Img_dengjijiangli_yilingqu",
        "mode": "stamp_badge",
        "cn": "已领取",
        "vi_lines": ["Đã", "nhận"],
        "kind": "claimed",
        "old_size": [48, 48],
        "new_size": [48, 48],
        "pak_uasset": "pakchunk16-Windows.pak",
        "pak_uexp": "pakchunk16-Windows.pak",
        "emit_hud": True,
    },
    {
        "rel_path": "UI_Texture/0_UI_Calendar/S5/UI_Icon_ReplayableTag_Weekly",
        "mode": "weekly_icon",
        "cn": "周",
        "vi": "Tuần",
        "old_size": [48, 48],
        "new_size": [48, 48],
        "pak_uasset": "pakchunk16-Windows.pak",
        "pak_uexp": "pakchunk16-Windows.pak",
        "emit_hud": True,
    },
    # --- Step 3D: 8 Verified Nano Banana S5 Banners & Alpha-Keyed Calligraphy Titles ---
    *[
        {
            "rel_path": rel,
            "mode": "artwork_full",
            "cn": cn_lbl,
            "vi": vi_lbl,
            "overlay": ov_fn,
            "alpha_composite": is_alpha,
            "old_size": sz,
            "new_size": sz,
            "pak_uasset": pk,
            "pak_uexp": pk,
            "emit_hud": True,
        }
        for rel, cn_lbl, vi_lbl, ov_fn, sz, pk, is_alpha in (
            ("UI_Texture/0_UI_Gacha/Banner/UI_Img_Gacha_Banner_92681", "九天玄翼", "Cửu Thiên Huyền Dực", "s5_gacha_92681_vi.png", [1920, 1081], "pakchunk16-Windows.pak", False),
            ("UI_Texture/0_UI_Activity/Anniversary/2Anniversary/XingYuanTiSheng/UI_Img_xingyuantisheng_bg", "雾隐长生·星元提升", "Vụ Ẩn Trường Sinh · Tinh Nguyên Đề Thăng", "s5_xingyuantisheng_bg_vi.png", [1264, 640], "pakchunk16-Windows.pak", False),
            ("UI_Texture/0_UI_Activity/OptimizeList/UI_Img_DengJiZhiShengS5_bg1", "雾隐长生·等级直升", "Vụ Ẩn Trường Sinh · Thăng Cấp Trực Tiếp", "s5_dengjizhisheng_bg_vi.png", [1264, 640], "pakchunk16-Windows_0_P.pak", False),
            ("UI_Texture/0_UI_Activity/UI_title_chutaxiantu", "初踏仙途", "Sơ Đạp Tiên Đồ", "s5_title_chutaxiantu_520.png", [520, 232], "pakchunk16-Windows.pak", True),
            ("UI_Texture/UI_GradeAward/UI_title_chutaxiantu", "初踏仙途", "Sơ Đạp Tiên Đồ", "s5_title_chutaxiantu_465.png", [465, 144], "pakchunk16-Windows.pak", True),
            ("UI_Texture/UI_HuiLiu/UI_title_gurengui", "故人归·旧梦新章", "Cố Nhân Quy · Cựu Mộng Tân Chương", "s5_title_gurengui_vi.png", [422, 214], "pakchunk16-Windows.pak", True),
            ("UI_Texture/0_UI_Activity/XingYuanTiSheng/UI_title_xingyuantisheng_XYTS", "禅音破晓·星元提升", "Thiền Âm Phá Hiểu · Tinh Nguyên Đề Thăng", "s5_title_xyts_vi.png", [440, 264], "pakchunk16-Windows.pak", True),
            ("UI_Texture/0_UI_Activity/ChengWu/UI_Img_ChengWu_Title", "神兵鸣世", "Thần Binh Minh Thế", "s5_title_chengwu_vi.png", [560, 276], "pakchunk16-Windows.pak", True),
            ("UI_Texture/0_UI_Activity/UI_title_hd", "活动", "Hoạt Động", "ui_title_hd_vi.png", [268, 148], "pakchunk16-Windows.pak", True),
            ("UI_Texture/0_UI_Map/MapChapter/UI_Img_MapChapter_zhubiaoti", "仙途手札", "Tiên Đồ Thủ Trát", "mapchapter_zhubiaoti_vi.png", [160, 264], "pakchunk16-Windows.pak", True),
        )
    ],
    *[
        {
            "rel_path": rel,
            "mode": "mapchapter_stamp",
            "cn": cn_lbl,
            "vi": vi_lbl,
            "old_size": [80, 48],
            "new_size": [80, 48],
            "pak_uasset": "pakchunk16-Windows.pak",
            "pak_uexp": "pakchunk16-Windows.pak",
            "emit_hud": True,
        }
        for rel, cn_lbl, vi_lbl in (
            ("UI_Texture/0_UI_Map/MapChapter/UI_Img_MapChapter_LingQu", "已领取", "Đã nhận"),
            ("UI_Texture/0_UI_Map/MapChapter/UI_Img_MapChapter_WanCheng", "完成", "Xong"),
        )
    ],
]


def all_texture_specs() -> list[dict]:
    specs = list(DEFAULT_TEXTURE_SPECS)
    if CHENGHAO_TITLES_PATH.is_file():
        ch_data = json.loads(CHENGHAO_TITLES_PATH.read_bytes())
        for item in ch_data["titles"]:
            specs.append({**item, "mode": "chenghao_badge", "emit_hud": True})
    return specs


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: pathlib.Path) -> str:
    return sha256_bytes(path.read_bytes())


def extend_plate_9slice(plate: Image.Image, target_w: int = 152) -> Image.Image:
    """Keep left motif (0..16) and right slope/tail (34..110), seamlessly mirroring interior plateau (16..34)."""
    if plate.size != (110, 24):
        raise ValueError(f"Expected 110x24 gold plate, got {plate.size}")
    add_w = target_w - 110
    left = plate.crop((0, 0, 16, 24))
    right = plate.crop((34, 0, 110, 24))
    mid_src = plate.crop((16, 0, 34, 24))
    mid_flip = mid_src.transpose(Image.Transpose.FLIP_LEFT_RIGHT)
    tile_w = 18 + add_w
    mid = Image.new("RGBA", (tile_w, 24))
    px = mid.load()
    spx = mid_src.load()
    fpx = mid_flip.load()
    for x in range(tile_w):
        block = x // 18
        u = x % 18
        for y in range(24):
            px[x, y] = spx[u, y] if block % 2 == 0 else fpx[u, y]
    out = Image.new("RGBA", (target_w, 24))
    out.paste(left, (0, 0))
    out.paste(mid, (16, 0))
    out.paste(right, (16 + tile_w, 0))
    return out


def render_gold_decal(text: str, width: int = 96, height: int = 24) -> Image.Image:
    """Render 4x-supersampled metallic champagne-gold Charm-Bold calligraphic header."""
    ss = SUPERSAMPLE
    cw, ch = width * ss, height * ss
    max_text_w = (width - 10) * ss

    font_px = int(14.0 * ss)
    probe = ImageDraw.Draw(Image.new("RGBA", (cw, ch)))
    font = ImageFont.truetype(str(FONT_CHARM), font_px)
    while font_px > 9 * ss:
        font = ImageFont.truetype(str(FONT_CHARM), font_px)
        bbox = probe.textbbox((0, 0), text, font=font)
        if bbox[2] - bbox[0] <= max_text_w:
            break
        font_px -= 1

    bbox = probe.textbbox((0, 0), text, font=font)
    tx = 6 * ss - bbox[0]
    baseline_y = int(17.5 * ss)
    ascent = font.getmetrics()[0]
    ty = baseline_y - ascent

    shadow = Image.new("RGBA", (cw, ch), (0, 0, 0, 0))
    ImageDraw.Draw(shadow).text(
        (tx, ty + int(0.85 * ss)),
        text,
        font=font,
        fill=(44, 24, 6, 185),
        stroke_width=int(0.6 * ss),
        stroke_fill=(44, 24, 6, 160),
    )
    shadow = shadow.filter(ImageFilter.GaussianBlur(radius=1.5))

    stroke_layer = Image.new("RGBA", (cw, ch), (0, 0, 0, 0))
    ImageDraw.Draw(stroke_layer).text(
        (tx, ty),
        text,
        font=font,
        fill=(76, 46, 12, 210),
        stroke_width=int(0.55 * ss),
        stroke_fill=(76, 46, 12, 210),
    )

    mask = Image.new("L", (cw, ch), 0)
    ImageDraw.Draw(mask).text((tx, ty), text, font=font, fill=255)

    grad = Image.new("RGBA", (cw, ch), (0, 0, 0, 0))
    gy0 = max(0, ty + int(0.15 * ascent))
    gy1 = min(ch - 1, baseline_y)
    span = max(1, gy1 - gy0)
    stops = [
        (0.0, (255, 246, 210)),
        (0.32, (249, 228, 164)),
        (0.65, (232, 196, 118)),
        (1.0, (206, 164, 82)),
    ]
    gdraw = ImageDraw.Draw(grad)
    for y in range(ch):
        t = max(0.0, min(1.0, (y - gy0) / span))
        for (t0, c0), (t1, c1) in zip(stops, stops[1:]):
            if t0 <= t <= t1:
                u = (t - t0) / max(1e-6, t1 - t0)
                col = tuple(int(round(c0[i] + (c1[i] - c0[i]) * u)) for i in range(3)) + (255,)
                gdraw.line([(0, y), (cw, y)], fill=col)
                break

    text_layer = Image.new("RGBA", (cw, ch), (0, 0, 0, 0))
    text_layer.paste(grad, (0, 0), mask)

    out = Image.alpha_composite(shadow, stroke_layer)
    out = Image.alpha_composite(out, text_layer)
    return out.resize((width, height), Image.Resampling.LANCZOS)


def decode_bgra_texture(ua: bytes, ue: bytes) -> Image.Image:
    pkg = sup.parse_summary(ua)
    names = [n[0] for n in pkg["names"]]
    pnone = ue.find(struct.pack("<II", names.index("None"), 0))
    sx, sy = struct.unpack_from("<ii", ue, pnone + 52)
    ecnt = struct.unpack_from("<i", ue, pnone + 92)[0]
    off = struct.unpack_from("<q", ue, pnone + 100)[0] - len(ua)
    return Image.frombytes("RGBA", (sx, sy), ue[off : off + ecnt], "raw", "BGRA")


def patch_texture_pair(
    ua: bytes,
    ue: bytes,
    img: Image.Image,
    old_size: tuple[int, int],
    new_size: tuple[int, int],
    label: str = "",
) -> tuple[bytes, bytes, dict]:
    pkg = sup.verify_invariants(ua, ue, label or "tex-input")
    if len(pkg["exports"]) != 1:
        raise ValueError(f"{label}: expected 1 Texture2D export, got {len(pkg['exports'])}")
    names = [n[0] for n in pkg["names"]]
    for req in ("PF_B8G8R8A8", "None"):
        if req not in names:
            raise ValueError(f"{label}: missing required FName {req!r}")

    old_w, old_h = old_size
    new_w, new_h = new_size
    pnone = ue.find(struct.pack("<II", names.index("None"), 0))
    if pnone == -1:
        raise ValueError(f"{label}: None terminator missing in uexp")
    got_sx, got_sy = struct.unpack_from("<ii", ue, pnone + 52)
    old_ecnt = struct.unpack_from("<i", ue, pnone + 92)[0]
    old_disk = struct.unpack_from("<i", ue, pnone + 96)[0]
    old_off = struct.unpack_from("<q", ue, pnone + 100)[0]
    bgra_off = old_off - len(ua)
    if (got_sx, got_sy) != (old_w, old_h):
        raise ValueError(f"{label}: expected {old_w}x{old_h}, got {got_sx}x{got_sy}")
    if old_ecnt != old_w * old_h * 4 or old_disk != old_ecnt or bgra_off != pnone + 108:
        raise ValueError(f"{label}: unexpected mip header layout ecnt={old_ecnt} disk={old_disk} bgra_off={bgra_off} pnone={pnone}")
    old_xor_sx, old_mip_sy = struct.unpack_from("<II", ue, bgra_off + old_ecnt)
    if (old_xor_sx ^ MIP_SIZEX_XOR) != old_w or old_mip_sy != old_h:
        raise ValueError(f"{label}: unexpected Mip tail ({hex(old_xor_sx)}, {old_mip_sy}) vs ({old_w}, {old_h})")

    rgba = img.convert("RGBA")
    if rgba.size != (new_w, new_h):
        raise ValueError(f"{label}: image size {rgba.size} != {(new_w, new_h)}")
    new_bgra = rgba.tobytes("raw", "BGRA")
    new_ecnt = len(new_bgra)
    delta = new_ecnt - old_ecnt

    out_ue = bytearray(ue[:bgra_off])
    if (old_w, old_h) != (new_w, new_h):
        if "ImportedSize" not in names:
            raise ValueError(f"{label}: resize requires ImportedSize FName")
        imp_pat = struct.pack("<ii", old_w, old_h)
        imp_hits = []
        pos = 0
        while True:
            idx = ue.find(imp_pat, pos, pnone)
            if idx == -1:
                break
            imp_hits.append(idx)
            pos = idx + 1
        if len(imp_hits) != 1:
            raise ValueError(f"{label}: ImportedSize ({old_w},{old_h}) matched {len(imp_hits)} sites")
        struct.pack_into("<ii", out_ue, imp_hits[0], new_w, new_h)
        old_skip = struct.unpack_from("<q", out_ue, pnone + 28)[0]
        struct.pack_into("<q", out_ue, pnone + 28, old_skip + delta)
        struct.pack_into("<ii", out_ue, pnone + 52, new_w, new_h)
        struct.pack_into("<ii", out_ue, pnone + 92, new_ecnt, new_ecnt)

    out_ue.extend(new_bgra)
    out_ue.extend(struct.pack("<II", new_w ^ MIP_SIZEX_XOR, new_h))
    out_ue.extend(ue[bgra_off + old_ecnt + 8 :])

    out_ua = bytearray(ua)
    if delta != 0:
        exp0 = pkg["exports"][0]
        struct.pack_into("<q", out_ua, exp0["rec_off"] + 28, exp0["ser_size"] + delta)
        struct.pack_into("<q", out_ua, pkg["bulk_pos"], len(out_ua) + len(out_ue) - 4)

    out_ua_b, out_ue_b = bytes(out_ua), bytes(out_ue)
    sup.verify_invariants(out_ua_b, out_ue_b, f"{label} (patched)")
    return out_ua_b, out_ue_b, {
        "old_size": [old_w, old_h],
        "new_size": [new_w, new_h],
        "size_delta_bytes": delta,
        "mip_sizex_xor": hex(new_w ^ MIP_SIZEX_XOR),
    }


def write_esc_preview(stock_plate: Image.Image, ext_plate: Image.Image, stock_cy: Image.Image, decals: list[tuple[dict, Image.Image]], preview_path: pathlib.Path) -> None:
    rows = [("Stock (110×24, 常用)", stock_plate, stock_cy)] + [
        (f"{s['rel_path'].split('_')[-1]} -> {s['vi']}", ext_plate, im) for s, im in decals
    ]
    scale = 2
    sheet_w = 320 * scale
    sheet_h = (16 + len(rows) * 34) * scale
    sheet = Image.new("RGBA", (sheet_w, sheet_h), (24, 24, 28, 255))
    draw = ImageDraw.Draw(sheet)
    lbl_font = ImageFont.truetype(str(ROOT / "resources" / "fonts" / "NotoSans-UI-source.ttf"), 11 * scale)
    for i, (caption, pl, dec) in enumerate(rows):
        y = (10 + i * 34) * scale
        comp = pl.copy()
        comp.alpha_composite(dec, (0, 0))
        sheet.alpha_composite(comp.resize((pl.width * scale, pl.height * scale), Image.Resampling.NEAREST), (10 * scale, y))
        draw.text((172 * scale, y + 4 * scale), caption, font=lbl_font, fill=(235, 232, 224, 255))
    preview_path.parent.mkdir(parents=True, exist_ok=True)
    sheet.save(preview_path)
    print(f"Wrote Esc header preview: {preview_path}")


def _split_balanced_two_lines(text: str) -> list[str]:
    words = text.split()
    if len(words) <= 2:
        return [text]
    best_idx = 1
    best_diff = 10**9
    for i in range(1, len(words)):
        a = " ".join(words[:i])
        b = " ".join(words[i:])
        diff = abs(len(a) - len(b))
        if diff < best_diff:
            best_diff = diff
            best_idx = i
    return [" ".join(words[:best_idx]), " ".join(words[best_idx:])]


def _robust_row_bg(px, xs, y, max_lum: float = 148.0):
    vals = [px[x, y] for x in xs]
    filt = [c for c in vals if 0.299 * c[0] + 0.587 * c[1] + 0.114 * c[2] < max_lum]
    use = filt if len(filt) >= 2 else vals
    return tuple(statistics.median(c[k] for c in use) for k in range(4))


def _sample_glyph_palette(
    img: Image.Image,
    box: list[int],
    is_floating: bool,
) -> tuple[tuple[int, int, int], tuple[int, int, int], float, bool]:
    """Sample native core RGB, saturated outer neon halo RGB, halo strength, and dark outline presence."""
    w, h = img.size
    x0, y0, x1, y1 = max(0, box[0]), max(0, box[1]), min(w, box[2]), min(h, box[3])
    px = img.load()

    def _norm_bright(rgb: tuple[float, float, float], min_peak: float = 215.0) -> tuple[int, int, int]:
        pk = max(rgb)
        if pk <= 1.0:
            return (220, 220, 220)
        if pk < min_peak:
            s = min(255.0 / pk, min_peak / pk)
            return tuple(max(0, min(255, int(round(c * s)))) for c in rgb)
        return tuple(max(0, min(255, int(round(c)))) for c in rgb)

    def _boost_sat_and_clamp_lum(rgb: tuple[float, float, float], sat_mul: float, lo_lum: float, hi_lum: float) -> tuple[int, int, int]:
        r, g, b = rgb
        lum = 0.299 * r + 0.587 * g + 0.114 * b
        r = lum + (r - lum) * sat_mul
        g = lum + (g - lum) * sat_mul
        b = lum + (b - lum) * sat_mul
        r, g, b = max(0.0, min(255.0, r)), max(0.0, min(255.0, g)), max(0.0, min(255.0, b))
        cur_lum = 0.299 * r + 0.587 * g + 0.114 * b
        if cur_lum > 1e-3:
            target = max(lo_lum, min(hi_lum, cur_lum))
            sc = target / cur_lum
            r, g, b = min(255.0, r * sc), min(255.0, g * sc), min(255.0, b * sc)
        elif lo_lum > 0:
            r = g = b = lo_lum
        return (max(0, min(255, int(round(r)))), max(0, min(255, int(round(g)))), max(0, min(255, int(round(b)))))

    if is_floating:
        # Core RGB: top 25% brightest opaque pixels inside tight glyph box
        core_px = []
        opaque_cnt = 0
        dark_cnt = 0
        for y in range(y0, y1):
            for x in range(x0, x1):
                r, g, b, a = px[x, y]
                if a >= 165:
                    opaque_cnt += 1
                    lum = 0.299 * r + 0.587 * g + 0.114 * b
                    if lum < 52.0:
                        dark_cnt += 1
                if a >= 190:
                    lum = 0.299 * r + 0.587 * g + 0.114 * b
                    core_px.append((lum, r, g, b))
        if core_px:
            core_px.sort(reverse=True)
            top = core_px[: max(4, len(core_px) // 4)]
            raw_core = (
                statistics.median(t[1] for t in top),
                statistics.median(t[2] for t in top),
                statistics.median(t[3] for t in top),
            )
            core_rgb = _boost_sat_and_clamp_lum(raw_core, 1.0, 232.0, 255.0)
        else:
            core_rgb = (244, 248, 252)

        # Halo RGB: expanded window capturing soft outer neon aura (12 <= a <= 185)
        hx0, hy0, hx1, hy1 = max(0, x0 - 8), max(0, y0 - 8), min(w, x1 + 8), min(h, y1 + 8)
        halo_px = []
        halo_alphas = []
        for y in range(hy0, hy1):
            for x in range(hx0, hx1):
                r, g, b, a = px[x, y]
                if 12 <= a <= 185:
                    chroma = max(r, g, b) - min(r, g, b)
                    halo_px.append((chroma, r, g, b))
                    halo_alphas.append(a)
        if halo_px:
            halo_alphas.sort()
            p90_a = halo_alphas[min(len(halo_alphas) - 1, int(len(halo_alphas) * 0.90))]
            halo_strength = min(1.05, max(0.50, p90_a / 135.0))
            sat_px = [t for t in halo_px if t[0] >= 28]
            if len(sat_px) >= 8:
                sat_px.sort(reverse=True)
                pick = sat_px[: max(8, int(len(sat_px) * 0.35))]
            else:
                pick = halo_px
            hr = statistics.median(t[1] for t in pick)
            hg = statistics.median(t[2] for t in pick)
            hb = statistics.median(t[3] for t in pick)
            halo_rgb = _boost_sat_and_clamp_lum((hr, hg, hb), 1.35, 65.0, 130.0)
        else:
            halo_rgb = _boost_sat_and_clamp_lum(core_rgb, 1.35, 65.0, 130.0)
            halo_strength = 0.55

        has_dark_outline = True
        return core_rgb, halo_rgb, halo_strength, has_dark_outline

    # Opaque ribbon title: estimate clean ribbon background from flanking non-border rows
    by0 = y0 + 3 if (y1 - y0) > 10 else y0
    by1 = y1 - 3 if (y1 - y0) > 10 else y1
    lxs = range(max(0, x0 - 7), max(1, x0))
    rxs = range(min(w - 1, x1), min(w, x1 + 7))
    bg_samples = [
        px[x, y][:3]
        for y in range(by0, by1)
        for x in (*lxs, *rxs)
        if px[x, y][3] >= 120
    ]
    if bg_samples:
        bg_r = statistics.median(c[0] for c in bg_samples)
        bg_g = statistics.median(c[1] for c in bg_samples)
        bg_b = statistics.median(c[2] for c in bg_samples)
    else:
        bg_r, bg_g, bg_b = 45.0, 38.0, 56.0
    bg_lum = 0.299 * bg_r + 0.587 * bg_g + 0.114 * bg_b

    # True bright warm parchment ribbons -> crisp dark ink (lum <= 48) with light rim halo.
    # Cool blue/cyan/gold/pink glowing ribbons (incl. translucent white-blue pills) must keep bright white text + dark micro-outline!
    bg_sat = max(bg_r, bg_g, bg_b) - min(bg_r, bg_g, bg_b)
    if bg_lum >= 220.0 and bg_sat < 22.0 and (bg_b - bg_r) < 12.0:
        dark_px = []
        for y in range(y0, y1):
            for x in range(x0, x1):
                r, g, b, a = px[x, y]
                if a >= 180:
                    lum = 0.299 * r + 0.587 * g + 0.114 * b
                    if lum <= 96.0:
                        dark_px.append((lum, r, g, b))
        if dark_px:
            dark_px.sort()
            pick = dark_px[: max(4, int(len(dark_px) * 0.25))]
            raw_ink = (
                statistics.median(t[1] for t in pick),
                statistics.median(t[2] for t in pick),
                statistics.median(t[3] for t in pick),
            )
            core_rgb = _boost_sat_and_clamp_lum(raw_ink, 1.15, 16.0, 48.0)
        else:
            core_rgb = (28, 22, 18)
        halo_rgb = (248, 244, 232)
        return core_rgb, halo_rgb, 0.45, False

    core_px = []
    for y in range(y0, y1):
        for x in range(x0, x1):
            r, g, b, a = px[x, y]
            if a >= 180:
                lum = 0.299 * r + 0.587 * g + 0.114 * b
                core_px.append((lum, r, g, b))
    if core_px:
        core_px.sort(reverse=True)
        top = core_px[: max(4, int(len(core_px) * 0.18))]
        raw_core = (
            statistics.median(t[1] for t in top),
            statistics.median(t[2] for t in top),
            statistics.median(t[3] for t in top),
        )
        core_rgb = _boost_sat_and_clamp_lum(raw_core, 1.0, 232.0, 255.0)
        core_lum = 0.299 * core_rgb[0] + 0.587 * core_rgb[1] + 0.114 * core_rgb[2]
    else:
        core_rgb = (246, 240, 228)
        core_lum = 240.0

    # Recover halo excess color above ribbon background inside expanded box
    hx0, hy0, hx1, hy1 = max(0, x0 - 4), max(0, y0 - 4), min(w, x1 + 4), min(h, y1 + 4)
    hi_lum_cap = max(bg_lum + 28.0, core_lum - 10.0)
    excess = []
    for y in range(hy0, hy1):
        for x in range(hx0, hx1):
            r, g, b, a = px[x, y]
            if a < 150:
                continue
            lum = 0.299 * r + 0.587 * g + 0.114 * b
            if (bg_lum + 16.0) <= lum <= hi_lum_cap:
                er = max(0.0, r - bg_r * 0.75)
                eg = max(0.0, g - bg_g * 0.75)
                eb = max(0.0, b - bg_b * 0.75)
                if (er + eg + eb) >= 45.0:
                    excess.append((er, eg, eb))
    if len(excess) >= 6:
        med_e = (
            statistics.median(t[0] for t in excess),
            statistics.median(t[1] for t in excess),
            statistics.median(t[2] for t in excess),
        )
        halo_rgb = _boost_sat_and_clamp_lum(med_e, 1.35, 65.0, 130.0)
        halo_strength = min(0.95, max(0.55, len(excess) / 160.0 + 0.50))
    else:
        halo_rgb = _boost_sat_and_clamp_lum(core_rgb, 1.35, 65.0, 130.0)
        halo_strength = 0.55

    has_dark_outline = True
    return core_rgb, halo_rgb, halo_strength, has_dark_outline


def compute_ribbon_layout_box(base: Image.Image, wipe_box: list[int]) -> list[int]:
    """Keep tight wipe_box for erasing CN glyphs, expand horizontally across the flat ribbon interior."""
    w, h = base.size
    wx0, wy0, wx1, wy1 = wipe_box
    px = base.load()
    mid_y = (wy0 + wy1) // 2
    edge_a = [px[x, y][3] for y in range(max(2, wy0), min(h - 2, wy1)) for x in (max(0, wx0 - 4), min(w - 1, wx1 + 3))]
    if edge_a and statistics.median(edge_a) < 35:
        return [max(6, wx0 - 38), max(4, wy0 - 6), min(w - 6, wx1 + 38), min(h - 4, wy1 + 6)]

    band_ys = range(max(2, mid_y - 7), min(h - 2, mid_y + 8))

    def col_stats(x: int):
        vals = [px[x, y] for y in band_ys]
        lums = [0.299 * r + 0.587 * g + 0.114 * b for r, g, b, _ in vals]
        alphas = [a for _, _, _, a in vals]
        return statistics.median(alphas), max(lums), statistics.pstdev(lums)

    hard_l = int(w * 0.24) if w >= 200 else 6
    hard_r = int(w * 0.82) if w >= 200 else w - 6
    lx = wx0
    for x in range(wx0 - 1, hard_l - 1, -1):
        a, mlum, std = col_stats(x)
        if a < 60 or mlum > 195 or std > 38:
            break
        lx = x
    rx = wx1
    for x in range(wx1, hard_r):
        a, mlum, std = col_stats(x)
        if a < 60 or mlum > 195 or std > 38:
            break
        rx = x
    if w == 240 and h == 64:
        lx = max(58, min(lx, 76))
        rx = min(198, max(rx, 178))
        return [lx, 17, rx, 47]
    return [max(4, lx), max(4, wy0 - 6), min(w - 4, rx), min(h - 4, wy1 + 6)]


def render_chenghao_badge(base: Image.Image, vi: str, text_box: list[int]) -> Image.Image:
    """Adaptively erase CN title inside tight wipe_box and draw crisp CormorantUpright-Bold with native neon glow."""
    w, h = base.size
    x0, y0, x1, y1 = max(2, text_box[0]), max(2, text_box[1]), min(w - 2, text_box[2]), min(h - 2, text_box[3])
    if y1 - y0 < 22 and h >= 56:
        mid_y = (y0 + y1) // 2
        y0 = max(18 if h >= 60 else 4, mid_y - 11)
        y1 = min(46 if h >= 60 else h - 4, mid_y + 12)

    out = base.copy()
    px = base.load()
    opx = out.load()

    edge_alphas = [px[x, y][3] for y in range(y0, y1) for x in (max(0, x0 - 3), min(w - 1, x1 + 2))]
    is_floating = (statistics.median(edge_alphas) < 35) if edge_alphas else False
    core_rgb, halo_rgb, halo_strength, has_dark_outline = _sample_glyph_palette(base, [x0, y0, x1, y1], is_floating)

    if is_floating:
        for y in range(max(0, y0 - 8), min(h, y1 + 8)):
            for x in range(max(0, x0 - 8), min(w, x1 + 8)):
                opx[x, y] = (0, 0, 0, 0)
    else:
        lxs = range(max(0, x0 - 7), max(1, x0))
        rxs = range(min(w - 1, x1), min(w, x1 + 7))
        raw_l = [_robust_row_bg(px, lxs, y) for y in range(y0, y1)]
        raw_r = [_robust_row_bg(px, rxs, y) for y in range(y0, y1)]

        def _sm(rows):
            res = []
            for i in range(len(rows)):
                seg = rows[max(0, i - 1) : min(len(rows), i + 2)]
                res.append(tuple(sum(r[k] for r in seg) / len(seg) for k in range(4)))
            return res

        sm_l, sm_r = _sm(raw_l), _sm(raw_r)
        span_x = max(1, x1 - x0 - 1)
        for idx, y in enumerate(range(y0, y1)):
            lr, lg, lb, la = sm_l[idx]
            rr, rg, rb, ra = sm_r[idx]
            for x in range(x0, x1):
                t = (x - x0) / span_x
                wgt = min(1.0, (x - x0 + 1) / 4.0, (x1 - x) / 4.0)
                if idx < 2:
                    wgt *= (idx + 1) / 2.5
                elif idx >= (y1 - y0) - 2:
                    wgt *= (y1 - y0 - idx) / 2.5
                orig = px[x, y]
                r = lr * (1 - t) + rr * t
                g = lg * (1 - t) + rg * t
                b = lb * (1 - t) + rb * t
                a = la * (1 - t) + ra * t
                opx[x, y] = (
                    max(0, min(255, int(round(r * wgt + orig[0] * (1 - wgt))))),
                    max(0, min(255, int(round(g * wgt + orig[1] * (1 - wgt))))),
                    max(0, min(255, int(round(b * wgt + orig[2] * (1 - wgt))))),
                    max(0, min(255, int(round(a * wgt + orig[3] * (1 - wgt))))),
                )

    lay = compute_ribbon_layout_box(base, [x0, y0, x1, y1])
    lx0, ly0, lx1, ly1 = lay
    ss = 4
    max_w = max(24, lx1 - lx0 - 4) * ss
    max_h = max(16, ly1 - ly0 - 2) * ss
    cx = int(((lx0 + lx1) * 0.5) * ss)
    cy = int(((ly0 + ly1) * 0.5) * ss)

    probe = ImageDraw.Draw(Image.new("L", (16, 16)))

    def _fit_font(lines: list[str], start_px: float, min_px: float, line_sp: float = 1.02):
        fpx = start_px * ss
        while fpx >= min_px * ss:
            ft = ImageFont.truetype(str(FONT_CORM), int(round(fpx)))
            mw = max(probe.textbbox((0, 0), ln, font=ft)[2] - probe.textbbox((0, 0), ln, font=ft)[0] for ln in lines)
            lh = int(round(fpx * line_sp))
            if mw <= max_w and lh * len(lines) <= max_h:
                return ft, int(round(fpx)), lh
            fpx -= 0.5 * ss
        ft = ImageFont.truetype(str(FONT_CORM), int(round(min_px * ss)))
        return ft, int(round(min_px * ss)), int(round(min_px * ss * line_sp))

    single_ft, single_px, single_lh = _fit_font([vi], min(24.0, (ly1 - ly0) * 0.72), 10.0, line_sp=1.02)
    if single_px >= 13.0 * ss or len(vi) <= 20 or (ly1 - ly0) < 26:
        lines, font, fpx, lh = [vi], single_ft, single_px, single_lh
    else:
        two = _split_balanced_two_lines(vi)
        two_ft, two_px, two_lh = _fit_font(two, min(16.0, (ly1 - ly0) * 0.52), 9.5, line_sp=0.88)
        if two_px > single_px + 1.0 * ss:
            lines, font, fpx, lh = two, two_ft, two_px, two_lh
        else:
            lines, font, fpx, lh = [vi], single_ft, single_px, single_lh

    cw, ch = w * ss, h * ss
    outer_aura_mask = Image.new("L", (cw, ch), 0)
    outline = Image.new("RGBA", (cw, ch), (0, 0, 0, 0)) if has_dark_outline else None
    mask = Image.new("L", (cw, ch), 0)
    oad, md = ImageDraw.Draw(outer_aura_mask), ImageDraw.Draw(mask)
    od = ImageDraw.Draw(outline) if outline is not None else None
    total_h = len(lines) * lh
    start_y = cy - total_h // 2

    is_two_line = len(lines) > 1
    core_sw = 0 if is_two_line else max(1, int(0.15 * ss))
    dark_rgb = (max(4, halo_rgb[0] // 10), max(4, halo_rgb[1] // 10), max(4, halo_rgb[2] // 10))
    for i, ln in enumerate(lines):
        bb = md.textbbox((0, 0), ln, font=font)
        tx = cx - (bb[2] - bb[0]) // 2 - bb[0]
        ty = start_y + i * lh + (lh - (bb[3] - bb[1])) // 2 - bb[1]
        oad.text((tx, ty), ln, font=font, fill=255, stroke_width=max(2, int(1.4 * ss)), stroke_fill=255)
        if od is not None:
            # Crisp 1px dark micro-outline @4x separates thin diacritics sharply from glowing ribbons
            od.text((tx, ty + int(0.25 * ss)), ln, font=font, fill=(*dark_rgb, 235), stroke_width=max(1, int(0.85 * ss)), stroke_fill=(*dark_rgb, 235))
        md.text((tx, ty), ln, font=font, fill=255, stroke_width=core_sw, stroke_fill=255)

    # Tight outer aura only (NO inner_bloom wash!) so glyphs never look foggy
    outer_a_scale = min(155, int(round(105 * halo_strength))) / 255.0
    outer_aura_mask = outer_aura_mask.filter(ImageFilter.GaussianBlur(radius=3.4 * ss))
    outer_aura = Image.new("RGBA", (cw, ch), (*halo_rgb, 0))
    outer_aura.putalpha(outer_aura_mask.point(lambda v: int(round(v * outer_a_scale))))

    grad = Image.new("RGBA", (cw, ch), (0, 0, 0, 0))
    gd = ImageDraw.Draw(grad)
    gy0 = max(0, start_y)
    gy1 = min(ch - 1, start_y + total_h)
    span_y = max(1, gy1 - gy0)
    core_lum = 0.299 * core_rgb[0] + 0.587 * core_rgb[1] + 0.114 * core_rgb[2]
    if core_lum < 96.0:
        hi_rgb = core_rgb
        lo_rgb = tuple(max(0, int(round(c * 0.85))) for c in core_rgb)
    else:
        hi_rgb = tuple(min(255, int(round(c * 0.55 + 255 * 0.45))) for c in core_rgb)
        lo_rgb = tuple(max(0, min(255, int(round(c * 0.94)))) for c in core_rgb)
    for y in range(gy0, gy1 + 1):
        t = (y - gy0) / span_y
        col = tuple(max(0, min(255, int(round(hi_rgb[k] * (1 - t) + lo_rgb[k] * t)))) for k in range(3)) + (255,)
        gd.line([(0, y), (cw, y)], fill=col)
    txt = Image.new("RGBA", (cw, ch), (0, 0, 0, 0))
    txt.paste(grad, (0, 0), mask)

    comp = outer_aura
    if outline is not None:
        comp = Image.alpha_composite(comp, outline)
    comp = Image.alpha_composite(comp, txt).resize((w, h), Image.Resampling.LANCZOS)
    out.alpha_composite(comp)
    return out


def render_denglu_button(base: Image.Image, vi: str, state: str, is_cancel: bool) -> Image.Image:
    """Replace central Chinese text on 648x236 Login / Cancel Login button while keeping flourishes & glow."""
    w, h = base.size  # 648x236
    out = base.copy()
    px = base.load()
    opx = out.load()

    # Preserve side flourishes (x<264, x>392) and top-left sparkle on UI_enter_* (y<98, x<269)
    x0, y0, x1, y1 = 264, 96, 393, 138
    if not is_cancel:
        # Smooth misty radial glow interpolation from surrounding rows/cols
        top_row = [_robust_row_bg(px, range(x0, x1), max(0, y0 - 4), max_lum=255.0) for _ in range(1)][0]
        bot_row = [_robust_row_bg(px, range(x0, x1), min(h - 1, y1 + 4), max_lum=255.0) for _ in range(1)][0]
        for y in range(y0, y1):
            ty = (y - y0) / max(1, y1 - y0 - 1)
            row_l = px[256, y]
            row_r = px[400, y]
            for x in range(x0, x1):
                if x < 271 and y < 106:
                    continue  # preserve 4-point star glint!
                tx = (x - x0) / max(1, x1 - x0 - 1)
                wgt = min(1.0, (x - x0 + 1) / 8.0, (x1 - x) / 8.0, (y - y0 + 1) / 6.0, (y1 - y) / 6.0)
                c_h = tuple(row_l[k] * (1 - tx) + row_r[k] * tx for k in range(4))
                c_v = tuple(top_row[k] * (1 - ty) + bot_row[k] * ty for k in range(4))
                c = tuple(0.55 * c_h[k] + 0.45 * c_v[k] for k in range(4))
                orig = px[x, y]
                opx[x, y] = tuple(max(0, min(255, int(round(c[k] * wgt + orig[k] * (1 - wgt))))) for k in range(4))
    else:
        # Cancel login has a soft circular swirl directly behind center — rebuild from clean outer ring columns
        for y in range(y0, y1):
            # Sample average alpha/color slightly left & right inside swirl area
            row_l = px[260, y]
            row_r = px[396, y]
            for x in range(x0, x1):
                tx = (x - x0) / max(1, x1 - x0 - 1)
                wgt = min(1.0, (x - x0 + 1) / 7.0, (x1 - x) / 7.0, (y - y0 + 1) / 6.0, (y1 - y) / 6.0)
                # Subtle radial fill matching soft gray swirl
                dx = (x - 328.0) / 56.0
                dy = (y - 117.0) / 36.0
                rad = max(0.0, 1.0 - (dx * dx + dy * dy) * 0.5)
                c = (
                    int(round((row_l[0] * (1 - tx) + row_r[0] * tx) * 0.55 + 150 * 0.45)),
                    int(round((row_l[1] * (1 - tx) + row_r[1] * tx) * 0.55 + 152 * 0.45)),
                    int(round((row_l[2] * (1 - tx) + row_r[2] * tx) * 0.55 + 158 * 0.45)),
                    int(round((row_l[3] * (1 - tx) + row_r[3] * tx) * 0.65 + (68 * rad))),
                )
                orig = px[x, y]
                opx[x, y] = tuple(max(0, min(255, int(round(c[k] * wgt + orig[k] * (1 - wgt))))) for k in range(4))

    ss = 2
    cw, ch = w * ss, h * ss
    font_px = int((31 if not is_cancel else 26) * ss)
    font = ImageFont.truetype(str(FONT_CHARM), font_px)
    probe = ImageDraw.Draw(Image.new("L", (16, 16)))
    max_tw = 178 * ss
    while probe.textbbox((0, 0), vi, font=font)[2] - probe.textbbox((0, 0), vi, font=font)[0] > max_tw and font_px > 18 * ss:
        font_px -= 1
        font = ImageFont.truetype(str(FONT_CHARM), font_px)

    bb = probe.textbbox((0, 0), vi, font=font)
    tx = (cw - (bb[2] - bb[0])) // 2 - bb[0]
    ty = (116 * ss) - (bb[3] - bb[1]) // 2 - bb[1]

    glow_a = 215 if state == "Hovered" else (155 if state == "Pressed" else 175)
    glow_col = (255, 240, 198, glow_a) if not is_cancel else (216, 224, 240, glow_a)
    halo = Image.new("RGBA", (cw, ch), (0, 0, 0, 0))
    sh = Image.new("RGBA", (cw, ch), (0, 0, 0, 0))
    mask = Image.new("L", (cw, ch), 0)
    ImageDraw.Draw(halo).text((tx, ty), vi, font=font, fill=glow_col, stroke_width=int(2.6 * ss), stroke_fill=glow_col)
    ImageDraw.Draw(sh).text((tx, ty + int(1.1 * ss)), vi, font=font, fill=(38, 28, 22, 165), stroke_width=int(0.8 * ss), stroke_fill=(38, 28, 22, 150))
    ImageDraw.Draw(mask).text((tx, ty), vi, font=font, fill=255)
    halo = halo.filter(ImageFilter.GaussianBlur(radius=5.2 if state == "Hovered" else 3.8))
    sh = sh.filter(ImageFilter.GaussianBlur(radius=1.2))

    grad = Image.new("RGBA", (cw, ch), (0, 0, 0, 0))
    gd = ImageDraw.Draw(grad)
    y_top, y_bot = ty + bb[1], ty + bb[3]
    for y in range(max(0, y_top), min(ch, y_bot + 1)):
        t = (y - y_top) / max(1, y_bot - y_top)
        if state == "Pressed":
            col = (int(242 - 14 * t), int(234 - 22 * t), int(208 - 30 * t), 255)
        elif state == "Hovered":
            col = (255, int(252 - 14 * t), int(238 - 28 * t), 255)
        else:
            col = (int(255 - 4 * t), int(250 - 18 * t), int(232 - 36 * t), 255)
        gd.line([(0, y), (cw, y)], fill=col)
    txt = Image.new("RGBA", (cw, ch), (0, 0, 0, 0))
    txt.paste(grad, (0, 0), mask)

    comp = Image.alpha_composite(halo, sh)
    comp = Image.alpha_composite(comp, txt).resize((w, h), Image.Resampling.LANCZOS)
    out.alpha_composite(comp)
    return out


def render_denglu_age_badge(base: Image.Image, vi: str) -> Image.Image:
    out = base.copy()
    # Replace bottom white label strip (y=83..105) cleanly
    ImageDraw.Draw(out).rectangle([2, 83, 79, 103], fill=(255, 255, 255, 255))
    ss = 4
    w, h = out.size
    layer = Image.new("RGBA", (w * ss, h * ss), (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    font = ImageFont.truetype(str(FONT_NOTO), 14 * ss)
    bb = d.textbbox((0, 0), vi, font=font)
    tx = (w * ss - (bb[2] - bb[0])) // 2 - bb[0]
    ty = 93 * ss - (bb[3] - bb[1]) // 2 - bb[1]
    d.text((tx, ty), vi, font=font, fill=(36, 36, 40, 255))
    out.alpha_composite(layer.resize((w, h), Image.Resampling.LANCZOS))
    return out


def render_denglu_gender_btn(base: Image.Image, vi: str, state: str) -> Image.Image:
    """Keep circular glass ring background cleanly while replacing central Chinese glyph."""
    out = base.copy()
    w, h = out.size  # 64x64
    px = base.load()
    opx = out.load()
    # Sample interior fill RGB from inner ring (r=18..20) & clear old glyph inside r<=16
    inner = [px[x, y] for y in range(14, 50) for x in range(14, 50) if 17 <= ((x - 32) ** 2 + (y - 32) ** 2) ** 0.5 <= 20]
    fill_rgba = tuple(int(statistics.median(c[k] for c in inner)) for k in range(4))
    is_checked = state == "Check"
    for y in range(12, 52):
        for x in range(12, 52):
            dist = ((x - 32.0) ** 2 + (y - 32.0) ** 2) ** 0.5
            if dist < 19.5:
                wgt = 1.0 if dist < 16.5 else (19.5 - dist) / 3.0
                orig = px[x, y]
                opx[x, y] = tuple(max(0, min(255, int(round(fill_rgba[k] * wgt + orig[k] * (1 - wgt))))) for k in range(4))

    ss = 4
    layer = Image.new("RGBA", (w * ss, h * ss), (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    fpx = (14 if len(vi) <= 3 else (10.5 if len(vi) <= 6 else 9.5)) * ss
    font = ImageFont.truetype(str(FONT_NOTO), int(round(fpx)))
    # Split "Thiếu nữ" onto 2 compact centered lines inside circle
    lines = vi.split() if len(vi) > 4 else [vi]
    lh = int(fpx * 1.12)
    sy = 32 * ss - (len(lines) * lh) // 2
    txt_col = (28, 30, 36, 255) if is_checked else ((168, 168, 174, 210) if state == "Disabled" else (242, 240, 236, 250))
    for i, ln in enumerate(lines):
        bb = d.textbbox((0, 0), ln, font=font)
        tx = 32 * ss - (bb[2] - bb[0]) // 2 - bb[0]
        ty = sy + i * lh + (lh - (bb[3] - bb[1])) // 2 - bb[1]
        d.text((tx, ty), ln, font=font, fill=txt_col)
    out.alpha_composite(layer.resize((w, h), Image.Resampling.LANCZOS))
    return out


def render_denglu_sect_logo(vi_lines: list[str], seal_txt: str) -> Image.Image:
    """Render 360x360 ivory-white & gold-leaf tipped brush calligraphy sect logo + crimson seal."""
    w, h = 360, 360
    ss = 2
    cw, ch = w * ss, h * ss
    mask = Image.new("L", (cw, ch), 0)
    md = ImageDraw.Draw(mask)
    halo = Image.new("RGBA", (cw, ch), (0, 0, 0, 0))
    hd = ImageDraw.Draw(halo)

    font_px = 98 * ss
    font = ImageFont.truetype(str(FONT_WBRUSH), font_px)
    max_w = int(288 * ss)
    while max(md.textbbox((0, 0), ln, font=font)[2] - md.textbbox((0, 0), ln, font=font)[0] for ln in vi_lines) > max_w and font_px > 58 * ss:
        font_px -= 2 * ss
        font = ImageFont.truetype(str(FONT_WBRUSH), font_px)

    # Diagonal stacked brush composition echoing the stock vertical sect logos, clear of bottom-right crimson seal!
    y_positions = [int(62 * ss), int(166 * ss)]
    x_offsets = [int(-26 * ss), int(-10 * ss)]
    for i, ln in enumerate(vi_lines):
        bb = md.textbbox((0, 0), ln, font=font)
        tx = (cw - (bb[2] - bb[0])) // 2 - bb[0] + x_offsets[i % 2]
        ty = y_positions[i] - bb[1]
        hd.text((tx, ty + 4), ln, font=font, fill=(10, 12, 16, 155), stroke_width=4, stroke_fill=(10, 12, 16, 120))
        md.text((tx, ty), ln, font=font, fill=255, stroke_width=2, stroke_fill=255)

    halo = halo.filter(ImageFilter.GaussianBlur(radius=6.0))
    # Ivory-white brush fill with sparkling warm gold-leaf accent sweeping across lower-right strokes
    fill = Image.new("RGBA", (cw, ch), (248, 246, 240, 255))
    fpx = fill.load()
    for y in range(0, ch, 2):
        for x in range(0, cw, 2):
            diag = (x / cw) * 0.55 + (y / ch) * 0.45
            if diag > 0.62:
                g = min(1.0, (diag - 0.62) / 0.24)
                c = (248, int(246 - 40 * g), int(240 - 122 * g), 255)
                fpx[x, y] = c
                if x + 1 < cw:
                    fpx[x + 1, y] = c
                if y + 1 < ch:
                    fpx[x, y + 1] = c
                    if x + 1 < cw:
                        fpx[x + 1, y + 1] = c
    txt = Image.new("RGBA", (cw, ch), (0, 0, 0, 0))
    txt.paste(fill, (0, 0), mask)

    # Small weathered crimson vertical seal positioned cleanly to the lower-right clear of brush strokes
    seal_x, seal_y = 304 * ss, 272 * ss
    seal_w, seal_h = 34 * ss, 56 * ss
    sd = ImageDraw.Draw(txt)
    sd.rounded_rectangle([seal_x, seal_y, seal_x + seal_w, seal_y + seal_h], radius=4 * ss, fill=(168, 36, 32, 238), outline=(212, 82, 72, 220), width=2)
    sfont = ImageFont.truetype(str(FONT_CORM), 17 * ss)
    sbb = sd.textbbox((0, 0), seal_txt, font=sfont)
    sd.text((seal_x + (seal_w - (sbb[2] - sbb[0])) // 2 - sbb[0], seal_y + (seal_h - (sbb[3] - sbb[1])) // 2 - sbb[1]), seal_txt, font=sfont, fill=(248, 234, 214, 250))

    comp = Image.alpha_composite(halo, txt)
    return comp.resize((w, h), Image.Resampling.LANCZOS)


def render_denglu_sect_couplet(base: Image.Image, vi_title: str, vi_couplet: str) -> Image.Image:
    """Keep middle ornamental diamond divider (y=36..49) bit-for-bit; replace top title & bottom couplet."""
    w, h = base.size  # 400x80
    out = base.copy()
    opx = out.load()
    for y in range(0, 35):
        for x in range(w):
            opx[x, y] = (0, 0, 0, 0)
    for y in range(50, h):
        for x in range(w):
            opx[x, y] = (0, 0, 0, 0)

    ss = 4
    layer = Image.new("RGBA", (w * ss, h * ss), (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    # Top title in bright crisp CormorantUpright-Bold
    tfpx = 23 * ss
    tfont = ImageFont.truetype(str(FONT_CORM), tfpx)
    while d.textbbox((0, 0), vi_title, font=tfont)[2] - d.textbbox((0, 0), vi_title, font=tfont)[0] > 372 * ss and tfpx > 14 * ss:
        tfpx -= ss
        tfont = ImageFont.truetype(str(FONT_CORM), tfpx)
    tbb = d.textbbox((0, 0), vi_title, font=tfont)
    tx = (w * ss - (tbb[2] - tbb[0])) // 2 - tbb[0]
    ty = 19 * ss - (tbb[3] - tbb[1]) // 2 - tbb[1]
    d.text((tx, ty + ss), vi_title, font=tfont, fill=(10, 12, 16, 175))
    d.text((tx, ty), vi_title, font=tfont, fill=(248, 248, 246, 255))

    # Bottom couplet in soft silver-mist Charm-Bold
    cfpx = 12.5 * ss
    cfont = ImageFont.truetype(str(FONT_CHARM), int(round(cfpx)))
    while d.textbbox((0, 0), vi_couplet, font=cfont)[2] - d.textbbox((0, 0), vi_couplet, font=cfont)[0] > 382 * ss and cfpx > 8.5 * ss:
        cfpx -= 0.5 * ss
        cfont = ImageFont.truetype(str(FONT_CHARM), int(round(cfpx)))
    cbb = d.textbbox((0, 0), vi_couplet, font=cfont)
    cx = (w * ss - (cbb[2] - cbb[0])) // 2 - cbb[0]
    cy = 63 * ss - (cbb[3] - cbb[1]) // 2 - cbb[1]
    d.text((cx, cy + ss), vi_couplet, font=cfont, fill=(10, 12, 16, 165))
    d.text((cx, cy), vi_couplet, font=cfont, fill=(208, 212, 216, 240))

    out.alpha_composite(layer.resize((w, h), Image.Resampling.LANCZOS))
    return out


def _render_gold_grad_lines(
    w: int,
    h: int,
    lines: list[str],
    font_path: pathlib.Path,
    max_w: int,
    max_h: int,
    cx: float,
    cy: float,
    top_rgb=(255, 248, 218),
    mid_rgb=(245, 210, 128),
    bot_rgb=(202, 152, 64),
    shadow_rgba=(20, 12, 6, 210),
    outline_rgba=(38, 22, 8, 220),
    glow_rgba=None,
    line_spacing: float = 0.96,
    ss: int = 4,
    stroke_frac: float = 0.045,
) -> Image.Image:
    cw, ch = w * ss, h * ss
    probe = ImageDraw.Draw(Image.new("L", (16, 16)))
    fpx = max(8 * ss, int(round(max_h * 0.88 * ss / max(1, len(lines)))))
    while fpx >= 6 * ss:
        font = ImageFont.truetype(str(font_path), fpx)
        mw = max(probe.textbbox((0, 0), ln, font=font)[2] - probe.textbbox((0, 0), ln, font=font)[0] for ln in lines)
        lh = int(round(fpx * line_spacing))
        if mw <= max_w * ss and lh * len(lines) <= max_h * ss:
            break
        fpx -= max(1, ss // 2)
    font = ImageFont.truetype(str(font_path), max(6 * ss, fpx))
    lh = int(round(max(6 * ss, fpx) * line_spacing))
    tot_h = len(lines) * lh
    sy = int(round(cy * ss)) - tot_h // 2

    mask = Image.new("L", (cw, ch), 0)
    sh = Image.new("RGBA", (cw, ch), (0, 0, 0, 0))
    gl = Image.new("RGBA", (cw, ch), (0, 0, 0, 0))
    md, sd, gd = ImageDraw.Draw(mask), ImageDraw.Draw(sh), ImageDraw.Draw(gl)
    sw = max(1, int(round(fpx * stroke_frac)))

    for i, ln in enumerate(lines):
        bb = md.textbbox((0, 0), ln, font=font)
        tx = int(round(cx * ss)) - (bb[2] - bb[0]) // 2 - bb[0]
        ty = sy + i * lh + (lh - (bb[3] - bb[1])) // 2 - bb[1]
        if glow_rgba is not None:
            gd.text((tx, ty), ln, font=font, fill=glow_rgba, stroke_width=sw + ss, stroke_fill=glow_rgba)
        if shadow_rgba[3] > 0:
            sd.text((tx, ty + max(1, int(0.65 * ss))), ln, font=font, fill=shadow_rgba, stroke_width=sw, stroke_fill=outline_rgba)
        md.text((tx, ty), ln, font=font, fill=255, stroke_width=max(1, int(0.18 * ss)), stroke_fill=255)

    out = Image.new("RGBA", (cw, ch), (0, 0, 0, 0))
    if glow_rgba is not None:
        out = Image.alpha_composite(out, gl.filter(ImageFilter.GaussianBlur(radius=2.6 * (ss / 2))))
    if shadow_rgba[3] > 0:
        out = Image.alpha_composite(out, sh.filter(ImageFilter.GaussianBlur(radius=0.8 * (ss / 2))))

    grad = Image.new("RGBA", (cw, ch), (0, 0, 0, 0))
    gdr = ImageDraw.Draw(grad)
    gy0, gy1 = max(0, sy), min(ch - 1, sy + tot_h)
    span = max(1, gy1 - gy0)
    for y in range(gy0, gy1 + 1):
        t = (y - gy0) / span
        if t < 0.5:
            u = t * 2.0
            col = tuple(int(round(top_rgb[k] * (1 - u) + mid_rgb[k] * u)) for k in range(3)) + (255,)
        else:
            u = (t - 0.5) * 2.0
            col = tuple(int(round(mid_rgb[k] * (1 - u) + bot_rgb[k] * u)) for k in range(3)) + (255,)
        gdr.line([(0, y), (cw, y)], fill=col)
    txt = Image.new("RGBA", (cw, ch), (0, 0, 0, 0))
    txt.paste(grad, (0, 0), mask)
    return Image.alpha_composite(out, txt).resize((w, h), Image.Resampling.BOX)


def _feathered_fill(base: Image.Image, box: tuple[int, int, int, int], pad_sample: int = 5, feather: int = 4, max_lum: float = 165.0) -> Image.Image:
    """Smoothly erase glyphs inside box using filtered row interpolation from left/right samples."""
    w, h = base.size
    x0, y0, x1, y1 = max(0, box[0]), max(0, box[1]), min(w, box[2]), min(h, box[3])
    out = base.copy()
    px, opx = base.load(), out.load()
    lxs = range(max(0, x0 - pad_sample), max(1, x0))
    rxs = range(min(w - 1, x1), min(w, x1 + pad_sample))
    raw_l = [_robust_row_bg(px, lxs, y, max_lum=max_lum) for y in range(y0, y1)]
    raw_r = [_robust_row_bg(px, rxs, y, max_lum=max_lum) for y in range(y0, y1)]
    span_x = max(1, x1 - x0 - 1)
    bh = max(1, y1 - y0)
    for i, y in enumerate(range(y0, y1)):
        lr = tuple(sum(raw_l[j][k] for j in range(max(0, i - 1), min(bh, i + 2))) / len(range(max(0, i - 1), min(bh, i + 2))) for k in range(4))
        rr = tuple(sum(raw_r[j][k] for j in range(max(0, i - 1), min(bh, i + 2))) / len(range(max(0, i - 1), min(bh, i + 2))) for k in range(4))
        for x in range(x0, x1):
            t = (x - x0) / span_x
            wt = min(1.0, (x - x0 + 1) / max(1, feather), (x1 - x) / max(1, feather), (i + 1) / max(1, feather), (bh - i) / max(1, feather))
            orig = px[x, y]
            opx[x, y] = tuple(max(0, min(255, int(round((lr[k] * (1 - t) + rr[k] * t) * wt + orig[k] * (1 - wt))))) for k in range(4))
    return out


def render_banner_title(w: int, h: int, vi_lines: list[str]) -> Image.Image:
    return _render_gold_grad_lines(
        w, h, vi_lines, FONT_WBRUSH, max_w=w - 32, max_h=h - 30, cx=w * 0.5, cy=h * 0.5,
        top_rgb=(255, 250, 224), mid_rgb=(245, 208, 124), bot_rgb=(194, 142, 52),
        shadow_rgba=(16, 10, 4, 215), outline_rgba=(32, 18, 6, 225), glow_rgba=(255, 206, 104, 110),
        line_spacing=0.90, ss=2, stroke_frac=0.04,
    )


def render_ygc_title(w: int, h: int) -> Image.Image:
    """Render glowing ivory-gold vertical calligraphy 'Nhân / Quả / Sách' aligned to the 3 diamonds."""
    canvas = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    for word, cy in (("Nhân", 82), ("Quả", 224), ("Sách", 358)):
        glyph = _render_gold_grad_lines(
            w, 124, [word], FONT_CORM, max_w=w - 16, max_h=96, cx=w * 0.51, cy=62,
            top_rgb=(255, 254, 244), mid_rgb=(252, 232, 168), bot_rgb=(218, 174, 78),
            shadow_rgba=(28, 22, 8, 195), outline_rgba=(68, 48, 14, 200), glow_rgba=(255, 222, 118, 145),
            ss=2, stroke_frac=0.04,
        )
        canvas.alpha_composite(glyph, (0, cy - 62))
    return canvas


def render_mini_stamp(base: Image.Image, vi: str, style: str) -> Image.Image:
    """Repaint interior of 64x28 YinGuoCe mini-stamp preserving outer border & frame shape."""
    w, h = base.size  # 64x28
    out = base.copy()
    if style == "stone":
        fill_rgb, border_rgb, txt_rgb = (196, 186, 166), (86, 78, 66), (52, 44, 34)
    elif style == "amber":
        fill_rgb, border_rgb, txt_rgb = (78, 52, 22), (218, 168, 72), (255, 224, 134)
    else:  # crimson
        fill_rgb, border_rgb, txt_rgb = (92, 26, 22), (192, 72, 58), (255, 222, 212)
    d = ImageDraw.Draw(out)
    d.rounded_rectangle([3, 5, w - 4, h - 6], radius=3, fill=(*fill_rgb, 245), outline=(*border_rgb, 240), width=1)
    ss = 4
    layer = Image.new("RGBA", (w * ss, h * ss), (0, 0, 0, 0))
    ld = ImageDraw.Draw(layer)
    fpx = int(12.5 * ss)
    font = ImageFont.truetype(str(FONT_CORM), fpx)
    while ld.textbbox((0, 0), vi, font=font)[2] - ld.textbbox((0, 0), vi, font=font)[0] > (w - 11) * ss and fpx > 8 * ss:
        fpx -= ss // 2
        font = ImageFont.truetype(str(FONT_CORM), fpx)
    bb = ld.textbbox((0, 0), vi, font=font)
    tx = (w * ss - (bb[2] - bb[0])) // 2 - bb[0]
    ty = (h * ss - (bb[3] - bb[1])) // 2 - bb[1] - ss
    ld.text((tx, ty), vi, font=font, fill=(*txt_rgb, 255), stroke_width=max(1, int(0.2 * ss)), stroke_fill=(*txt_rgb, 255))
    out.alpha_composite(layer.resize((w, h), Image.Resampling.BOX))
    return out


def render_yinguo_jiyuan_seal(base: Image.Image) -> Image.Image:
    """Erase white 机缘 strokes inside the right-hand green watercolor blot and paint 'Cơ / Duyên'."""
    out = base.copy()
    px, opx = base.load(), out.load()
    # Cleanly replace bright cream/white glyph pixels inside x=402..443, y=54..136 with local green blot median
    green_samples = []
    for y in range(44, 146):
        for x in range(398, 448):
            r, g, b, a = px[x, y]
            if a > 120 and g > r + 4 and (0.299 * r + 0.587 * g + 0.114 * b) < 168:
                green_samples.append((r, g, b))
    fill_rgb = (
        int(statistics.median(c[0] for c in green_samples)) if green_samples else 110,
        int(statistics.median(c[1] for c in green_samples)) if green_samples else 132,
        int(statistics.median(c[2] for c in green_samples)) if green_samples else 78,
    )
    for y in range(52, 138):
        for x in range(404, 442):
            r, g, b, a = px[x, y]
            lum = 0.299 * r + 0.587 * g + 0.114 * b
            if a > 80 and lum > 152:
                wgt = min(1.0, (lum - 152) / 28.0)
                opx[x, y] = (
                    int(round(fill_rgb[0] * wgt + r * (1 - wgt))),
                    int(round(fill_rgb[1] * wgt + g * (1 - wgt))),
                    int(round(fill_rgb[2] * wgt + b * (1 - wgt))),
                    a,
                )
    txt = _render_gold_grad_lines(
        48, 84, ["Cơ", "Duyên"], FONT_CORM, max_w=44, max_h=72, cx=24, cy=42,
        top_rgb=(250, 250, 236), mid_rgb=(238, 240, 218), bot_rgb=(218, 224, 196),
        shadow_rgba=(42, 58, 24, 145), outline_rgba=(48, 64, 28, 120),
        line_spacing=0.95, ss=4, stroke_frac=0.02,
    )
    out.alpha_composite(txt, (399, 54))
    return out


def render_majiang_card(base: Image.Image, vi: str) -> Image.Image:
    """Replace bottom '血流麻将' on 310x482 Mahjong lobby card, preserving tiles, bamboo & gold diamonds."""
    # Erase strictly inside x=92..218, y=378..414 with low max_lum so all bright gold CN pixels vanish cleanly.
    out = _feathered_fill(base, (92, 378, 218, 414), pad_sample=10, feather=5, max_lum=88.0)
    txt = _render_gold_grad_lines(
        260, 58, ["Mạt Chược", "Huyết Lưu"], FONT_CORM, max_w=240, max_h=52, cx=130, cy=29,
        top_rgb=(255, 246, 214), mid_rgb=(242, 208, 134), bot_rgb=(202, 156, 76),
        shadow_rgba=(18, 12, 6, 235), outline_rgba=(32, 22, 8, 230), glow_rgba=(255, 208, 106, 95),
        line_spacing=0.92, ss=4, stroke_frac=0.045,
    )
    out.alpha_composite(txt, (25, 371))
    return out


def render_jingqingqidai_card(base: Image.Image, vi: str) -> Image.Image:
    """Replace '敬请期待' inside center dark translucent band on 320x482 Coming Soon card."""
    out = _feathered_fill(base, (118, 224, 202, 260), pad_sample=12, feather=4, max_lum=95.0)
    txt = _render_gold_grad_lines(
        220, 40, [vi], FONT_CORM, max_w=200, max_h=28, cx=110, cy=20,
        top_rgb=(252, 248, 236), mid_rgb=(238, 232, 216), bot_rgb=(216, 208, 188),
        shadow_rgba=(14, 12, 8, 225), outline_rgba=(18, 14, 10, 220),
        ss=4, stroke_frac=0.04,
    )
    out.alpha_composite(txt, (50, 221))
    return out


def render_huijuan_scroll_title(base: Image.Image, vi_lines: list[str]) -> Image.Image:
    """Replace '绘卷' inside cream vertical cartouche on 146x567 left scroll binding."""
    out = _feathered_fill(base, (75, 242, 113, 314), pad_sample=4, feather=2, max_lum=255.0)
    # Sample cream paper color from y=236..242 and fill cleanly so zero dark stroke remnants remain
    px = base.load()
    cream = px[94, 238]
    ImageDraw.Draw(out).rectangle([77, 244, 111, 310], fill=cream)
    txt = _render_gold_grad_lines(
        56, 74, vi_lines, FONT_CORM, max_w=52, max_h=68, cx=28, cy=37,
        top_rgb=(66, 54, 42), mid_rgb=(54, 42, 32), bot_rgb=(44, 34, 26),
        shadow_rgba=(0, 0, 0, 0), outline_rgba=(0, 0, 0, 0),
        line_spacing=0.92, ss=4, stroke_frac=0.0,
    )
    out.alpha_composite(txt, (66, 241))
    return out


def render_tiny_label(w: int, h: int, vi: str) -> Image.Image:
    return _render_gold_grad_lines(
        w, h, [vi], FONT_CORM, max_w=w - 2, max_h=h - 1, cx=w * 0.5, cy=h * 0.5,
        top_rgb=(218, 198, 168), mid_rgb=(202, 178, 144), bot_rgb=(182, 156, 120),
        shadow_rgba=(18, 12, 8, 130), outline_rgba=(18, 12, 8, 80),
        ss=4, stroke_frac=0.02,
    )


def render_huijuan_name_tag(base: Image.Image, vi_lines: list[str], tag_box: list[int], is_locked: bool) -> Image.Image:
    """Erase CN vertical calligraphy strictly inside the stock parchment slip (keeping borders & portrait untouched)."""
    out = base.copy()
    px, opx = base.load(), out.load()
    x0, y0, x1, y1 = tag_box
    samples = []
    for y in range(y0 + 2, y1 - 2):
        for x in range(x0 + 2, x1 - 2):
            r, g, b, a = px[x, y]
            lum = 0.299 * r + 0.587 * g + 0.114 * b
            if a > 160 and lum > (125 if is_locked else 160):
                samples.append((r, g, b))
    fallback_rgb = tuple(int(statistics.median(c[k] for c in samples)) for k in range(3)) if samples else ((162, 158, 148) if is_locked else (208, 194, 164))
    bg_lum_thresh = (0.299 * fallback_rgb[0] + 0.587 * fallback_rgb[1] + 0.114 * fallback_rgb[2]) - 10.0

    # Replace ONLY dark ink pixels inside existing opaque parchment mask using local clean parchment neighbor median
    ix0, iy0, ix1, iy1 = max(1, x0 + 2), max(1, y0 + 4), min(base.width - 1, x1 - 2), min(base.height - 1, y1 - 4)
    for y in range(iy0, iy1):
        for x in range(ix0, ix1):
            r, g, b, a = px[x, y]
            if a > 120:
                lum = 0.299 * r + 0.587 * g + 0.114 * b
                if lum < bg_lum_thresh:
                    nb = []
                    for ny in range(max(y0, y - 5), min(y1, y + 6)):
                        for nx in range(max(x0, x - 5), min(x1, x + 6)):
                            nr, ng, nbv, na = px[nx, ny]
                            if na > 150:
                                nlum = 0.299 * nr + 0.587 * ng + 0.114 * nbv
                                if nlum >= bg_lum_thresh:
                                    nb.append((nr, ng, nbv))
                    use_rgb = tuple(int(round(statistics.median(c[k] for c in nb))) for k in range(3)) if len(nb) >= 3 else fallback_rgb
                    opx[x, y] = (use_rgb[0], use_rgb[1], use_rgb[2], a)

    ink = (52, 50, 44) if is_locked else (40, 32, 22)
    tx0, ty0, tx1, ty1 = x0 + 1, y0 + 5, x1 - 1, y1 - 5
    tw, th = max(16, tx1 - tx0), max(24, ty1 - ty0)
    txt = _render_gold_grad_lines(
        tw, th, vi_lines, FONT_CORM,
        max_w=tw - 2, max_h=th - 2, cx=tw * 0.5, cy=th * 0.5,
        top_rgb=ink, mid_rgb=ink, bot_rgb=(ink[0] + 10, ink[1] + 8, ink[2] + 6),
        shadow_rgba=(248, 244, 232, 100) if not is_locked else (200, 196, 188, 80),
        outline_rgba=(248, 244, 232, 80) if not is_locked else (200, 196, 188, 60),
        line_spacing=0.90, ss=4, stroke_frac=0.015,
    )
    out.alpha_composite(txt, (tx0, ty0))
    return out


def render_new_badge(w: int, h: int, vi: str) -> Image.Image:
    return _render_gold_grad_lines(
        w, h, [vi], FONT_CORM, max_w=w - 2, max_h=h - 4, cx=w * 0.5, cy=h * 0.5,
        top_rgb=(255, 250, 212), mid_rgb=(252, 206, 86), bot_rgb=(224, 146, 36),
        shadow_rgba=(58, 24, 4, 225), outline_rgba=(78, 32, 6, 235), glow_rgba=(255, 194, 62, 140),
        ss=4, stroke_frac=0.06,
    )


def render_esc_unopened(w: int, h: int, vi_lines: list[str]) -> Image.Image:
    return _render_gold_grad_lines(
        w, h, vi_lines, FONT_CORM, max_w=w - 4, max_h=h - 6, cx=w * 0.5, cy=h * 0.5,
        top_rgb=(224, 226, 230), mid_rgb=(188, 192, 198), bot_rgb=(150, 154, 160),
        shadow_rgba=(16, 16, 20, 210), outline_rgba=(22, 22, 28, 200),
        line_spacing=0.90, ss=4, stroke_frac=0.045,
    )


def render_wax_seal_stamp(base: Image.Image, vi: str) -> Image.Image:
    """Keep circular red wax border ring, replace inner '已领取' with tilted crisp 'Đã nhận'."""
    w, h = base.size  # 56x56
    out = base.copy()
    d = ImageDraw.Draw(out)
    d.ellipse([11, 11, w - 12, h - 12], fill=(98, 24, 22, 235))
    txt = _render_gold_grad_lines(
        w, h, [vi], FONT_CORM, max_w=w - 10, max_h=18, cx=w * 0.5, cy=h * 0.5,
        top_rgb=(248, 218, 210), mid_rgb=(236, 186, 174), bot_rgb=(218, 158, 146),
        shadow_rgba=(42, 6, 4, 200), outline_rgba=(48, 8, 6, 210),
        ss=4, stroke_frac=0.04,
    ).rotate(14, resample=Image.Resampling.BICUBIC, expand=False)
    out.alpha_composite(txt)
    return out


def render_gold_tag_badge(base: Image.Image, vi: str) -> Image.Image:
    """Replace inner '已获得' on S5 48x48 gold badge with clean horizontal dark-bronze ribbon gradient."""
    w, h = base.size
    out = base.copy()
    px, opx = base.load(), out.load()
    x0, y0, x1, y1 = 8, 16, 40, 32
    top_s = [px[x, 15] for x in range(x0, x1) if px[x, 15][3] > 120]
    bot_s = [px[x, 33] for x in range(x0, x1) if px[x, 33][3] > 120]
    top_c = tuple(statistics.median(c[k] for c in top_s) for k in range(3)) if top_s else (62.0, 44.0, 24.0)
    bot_c = tuple(statistics.median(c[k] for c in bot_s) for k in range(3)) if bot_s else (48.0, 32.0, 16.0)
    for y in range(y0, y1):
        ty = (y - y0) / max(1, y1 - y0 - 1)
        wt_y = min(1.0, (y - y0 + 1) / 2.5, (y1 - y) / 2.5)
        rc = tuple(top_c[k] * (1.0 - ty) + bot_c[k] * ty for k in range(3))
        for x in range(x0, x1):
            wt = min(wt_y, (x - x0 + 1) / 3.0, (x1 - x) / 3.0)
            orig = px[x, y]
            if orig[3] < 80:
                continue
            opx[x, y] = (
                max(0, min(255, int(round(rc[0] * wt + orig[0] * (1.0 - wt))))),
                max(0, min(255, int(round(rc[1] * wt + orig[1] * (1.0 - wt))))),
                max(0, min(255, int(round(rc[2] * wt + orig[2] * (1.0 - wt))))),
                orig[3],
            )
    txt = _render_gold_grad_lines(
        w, h, [vi], FONT_CORM, max_w=w - 6, max_h=18, cx=w * 0.5, cy=h * 0.5,
        top_rgb=(255, 244, 198), mid_rgb=(248, 210, 118), bot_rgb=(218, 164, 62),
        shadow_rgba=(44, 22, 4, 220), outline_rgba=(58, 28, 6, 230),
        ss=4, stroke_frac=0.055,
    )
    out.alpha_composite(txt)
    return out


def render_damage_word(w: int, h: int, vi_lines: list[str]) -> Image.Image:
    return _render_gold_grad_lines(
        w, h, vi_lines, FONT_CORM, max_w=w - 16, max_h=h - 14, cx=w * 0.5, cy=h * 0.5,
        top_rgb=(248, 248, 250), mid_rgb=(220, 222, 226), bot_rgb=(172, 174, 180),
        shadow_rgba=(10, 10, 12, 250), outline_rgba=(8, 8, 10, 255),
        line_spacing=0.88, ss=2, stroke_frac=0.09,
    )


def render_exp_orb(base: Image.Image, vi_lines: list[str], orb_kind: str) -> Image.Image:
    """Keep fiery/blue outer aura & top-left specular, replace inner CN strokes with crisp EXP / Gia Viên."""
    w, h = base.size
    out = base.copy()
    px, opx = base.load(), out.load()
    cx, cy = w * 0.5, h * 0.52
    r_inner = w * 0.34
    # Smooth radial orb core fill using exact stock hue
    if orb_kind == "amber":
        c_hi, c_lo = (255, 228, 112), (218, 134, 18)
        t_top, t_mid, t_bot = (255, 254, 240), (255, 244, 200), (252, 218, 124)
        sh_col = (124, 58, 4, 220)
    else:
        c_hi, c_lo = (164, 136, 252), (82, 112, 232)
        t_top, t_mid, t_bot = (255, 255, 255), (238, 244, 255), (214, 226, 255)
        sh_col = (34, 24, 96, 220)
    for y in range(h):
        for x in range(w):
            d = ((x - cx) ** 2 + (y - cy) ** 2) ** 0.5
            if d < r_inner:
                wgt = 1.0 if d < r_inner * 0.72 else (r_inner - d) / max(1.0, r_inner * 0.28)
                t = min(1.0, d / max(1.0, r_inner))
                r0, g0, b0, a0 = px[x, y]
                nr = c_hi[0] * (1 - t) + c_lo[0] * t
                ng = c_hi[1] * (1 - t) + c_lo[1] * t
                nb = c_hi[2] * (1 - t) + c_lo[2] * t
                opx[x, y] = (
                    int(round(nr * wgt + r0 * (1 - wgt))),
                    int(round(ng * wgt + g0 * (1 - wgt))),
                    int(round(nb * wgt + b0 * (1 - wgt))),
                    a0,
                )
    txt = _render_gold_grad_lines(
        w, h, vi_lines, FONT_CORM, max_w=int(w * 0.78), max_h=int(h * 0.56), cx=cx, cy=cy - h * 0.02,
        top_rgb=t_top, mid_rgb=t_mid, bot_rgb=t_bot,
        shadow_rgba=sh_col, outline_rgba=sh_col,
        line_spacing=0.88, ss=4, stroke_frac=0.065,
    )
    out.alpha_composite(txt)
    return out


# --- Phase 3 Artistic Renderers ---

def render_s5_logo(w: int, h: int) -> Image.Image:
    """Render S5 'Tru Tiên Thế Giới · Vụ Ẩn Trường Sinh' brush calligraphy matching icy cyan-ink aesthetic."""
    canvas = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    # Top silver-cyan 'Tru Tiên'
    top_txt = _render_gold_grad_lines(
        w, 96, ["Tru Tiên"], FONT_WBRUSH, max_w=270, max_h=78, cx=w * 0.45, cy=48,
        top_rgb=(246, 252, 255), mid_rgb=(162, 214, 236), bot_rgb=(64, 134, 168),
        shadow_rgba=(10, 24, 34, 200), outline_rgba=(24, 58, 82, 215), glow_rgba=(122, 212, 240, 110),
        ss=2, stroke_frac=0.045,
    )
    canvas.alpha_composite(top_txt, (0, 4))
    # Crimson vertical seal 'Thế / Giới'
    sx, sy, sw, sh = 318, 18, 34, 62
    seal = Image.new("RGBA", (sw * 2, sh * 2), (0, 0, 0, 0))
    sd = ImageDraw.Draw(seal)
    sd.rounded_rectangle([2, 2, sw * 2 - 3, sh * 2 - 3], radius=14, fill=(142, 34, 30, 235), outline=(218, 108, 92, 200), width=3)
    sfont = ImageFont.truetype(str(FONT_CORM), 20)
    for idx, word in enumerate(("Thế", "Giới")):
        bb = sd.textbbox((0, 0), word, font=sfont)
        tx = sw - (bb[2] - bb[0]) // 2 - bb[0]
        ty = 12 + idx * 46 + (42 - (bb[3] - bb[1])) // 2 - bb[1]
        sd.text((tx, ty), word, font=sfont, fill=(246, 232, 210, 245))
    canvas.alpha_composite(seal.resize((sw, sh), Image.Resampling.LANCZOS), (sx, sy))
    # Main sweeping dark-ink 'Vụ Ẩn Trường Sinh' with bright cyan-teal watercolor rim aura
    main_txt = _render_gold_grad_lines(
        w, 184, ["Vụ Ẩn", "Trường Sinh"], FONT_WBRUSH, max_w=w - 32, max_h=168, cx=w * 0.5, cy=92,
        top_rgb=(12, 26, 38), mid_rgb=(16, 48, 72), bot_rgb=(32, 118, 162),
        shadow_rgba=(68, 178, 218, 145), outline_rgba=(92, 198, 232, 210), glow_rgba=(58, 174, 214, 130),
        line_spacing=0.86, ss=2, stroke_frac=0.055,
    )
    canvas.alpha_composite(main_txt, (0, 82))
    return canvas


def render_gfgg_seal(base: Image.Image, vi_lines: list[str]) -> Image.Image:
    """Keep parchment, border, torn paper alpha, and outer red seal frame intact; replace inner seal script with 'Khâm / Thiên'."""
    out = base.copy()
    px, opx = base.load(), out.load()
    # Locate the full outer red square seal border using relaxed threshold so weathered edges stay intact
    red_xs, red_ys = [], []
    for y in range(550, 632):
        for x in range(405, 486):
            r, g, b, a = px[x, y]
            if a > 120 and r - g > 22 and r - b > 24:
                red_xs.append(x)
                red_ys.append(y)
    if not red_xs:
        return out
    bx0, bx1 = min(red_xs), max(red_xs)
    by0, by1 = min(red_ys), max(red_ys)
    # Strict interior inside outer red frame border (preserve all 4 sides 100%)
    ix0, iy0, ix1, iy1 = bx0 + 6, by0 + 6, bx1 - 6, by1 - 6
    red_samples = [
        px[x, y][:3]
        for y in range(by0, by1 + 1)
        for x in range(bx0, bx1 + 1)
        if px[x, y][3] > 120 and px[x, y][0] - px[x, y][1] > 28 and px[x, y][0] - px[x, y][2] > 28
    ]
    ink_rgb = tuple(int(statistics.median(c[k] for c in red_samples)) for k in range(3)) if red_samples else (168, 102, 78)

    # Clear ONLY old reddish seal strokes inside interior using local 11x11 non-red parchment median (keeps shading/alpha!)
    global_bg = [
        px[x, y][:3]
        for y in range(max(0, by0 - 6), min(base.height, by1 + 7))
        for x in range(max(0, bx0 - 6), min(base.width, bx1 + 7))
        if px[x, y][3] > 180 and px[x, y][0] - px[x, y][1] < 16
    ]
    fallback_bg = tuple(int(statistics.median(c[k] for c in global_bg)) for k in range(3)) if global_bg else (188, 182, 170)
    for y in range(iy0, iy1 + 1):
        for x in range(ix0, ix1 + 1):
            r, g, b, a = px[x, y]
            if r - g > 14 or r - b > 16:
                local_nb = []
                for ny in range(max(0, y - 5), min(base.height, y + 6)):
                    for nx in range(max(0, x - 5), min(base.width, x + 6)):
                        nr, ng, nb, na = px[nx, ny]
                        if na > 160 and nr - ng < 14 and nr - nb < 16:
                            local_nb.append((nr, ng, nb))
                use_bg = (
                    tuple(int(statistics.median(c[k] for c in local_nb)) for k in range(3))
                    if len(local_nb) >= 3
                    else fallback_bg
                )
                opx[x, y] = (use_bg[0], use_bg[1], use_bg[2], a)

    iw = max(16, ix1 - ix0)
    ih = max(16, iy1 - iy0)
    stamp = _render_gold_grad_lines(
        iw, ih, vi_lines, FONT_CORM, max_w=iw - 4, max_h=ih - 4, cx=iw * 0.5, cy=ih * 0.5,
        top_rgb=ink_rgb, mid_rgb=ink_rgb, bot_rgb=(max(0, ink_rgb[0] - 12), max(0, ink_rgb[1] - 10), max(0, ink_rgb[2] - 8)),
        shadow_rgba=(0, 0, 0, 0), outline_rgba=(0, 0, 0, 0),
        line_spacing=0.92, ss=4, stroke_frac=0.04,
    )
    # Respect torn paper alpha in UI_Img_gfgg_3 by scaling stamp alpha with original paper alpha
    spx = stamp.load()
    for sy in range(ih):
        for sx in range(iw):
            sr, sg, sb, sa = spx[sx, sy]
            if sa > 0:
                oa = px[ix0 + sx, iy0 + sy][3]
                spx[sx, sy] = (sr, sg, sb, int(round(sa * 0.88 * (oa / 255.0))))
    out.alpha_composite(stamp, (ix0, iy0))
    return out


def render_verdict_glyph(w: int, h: int, vi: str) -> Image.Image:
    """Render single ivory-marble & warm gold-flecked brush word matching WB_Verdict style."""
    return _render_gold_grad_lines(
        w, h, [vi], FONT_WBRUSH, max_w=w - 16, max_h=h - 18, cx=w * 0.5, cy=h * 0.5,
        top_rgb=(254, 252, 244), mid_rgb=(244, 224, 174), bot_rgb=(204, 158, 78),
        shadow_rgba=(32, 22, 10, 175), outline_rgba=(255, 250, 232, 120), glow_rgba=(246, 206, 122, 90),
        ss=2, stroke_frac=0.025,
    )


def render_verdict_seal(base: Image.Image, vi: str) -> Image.Image:
    """Keep outer red seal border & smooth dark backdrop shadow on 30x30 yinzhang badge; replace inner glyph with 'Ấn'."""
    w, h = base.size
    out = base.copy()
    px, opx = base.load(), out.load()
    # Sample non-red interior backdrop pixel so erasing old red glyph never punches a sharp square hole
    nb = [
        px[x, y]
        for y in range(6, h - 6)
        for x in range(6, w - 6)
        if px[x, y][0] - px[x, y][1] < 15
    ]
    bg = tuple(int(statistics.median(c[k] for c in nb)) for k in range(4)) if nb else (28, 22, 22, 78)
    for y in range(7, h - 7):
        for x in range(7, w - 7):
            r, g, b, a = px[x, y]
            if r - g > 15 or r - b > 15:
                opx[x, y] = bg
    txt = _render_gold_grad_lines(
        w, h, [vi], FONT_CORM, max_w=w - 12, max_h=h - 12, cx=w * 0.5, cy=h * 0.5,
        top_rgb=(218, 86, 80), mid_rgb=(198, 66, 62), bot_rgb=(172, 50, 46),
        shadow_rgba=(28, 12, 12, 140), outline_rgba=(0, 0, 0, 0), glow_rgba=(196, 64, 58, 90),
        ss=4, stroke_frac=0.035,
    )
    out.alpha_composite(txt)
    return out


def render_verdict_combo(base: Image.Image, vi_lines: list[str]) -> Image.Image:
    """Erase saturated CN calligraphy cleanly inside the medallion while keeping the faint carved ring,
    and render 2-line brush words in the combo's native rarity palette (peach/lavender/sky-blue)."""
    w, h = base.size
    out = base.copy()
    px, opx = base.load(), out.load()
    # Determine native calligraphy palette from saturated opaque pixels
    sat_px = [px[x, y][:3] for y in range(28, h - 28) for x in range(28, w - 28)
              if px[x, y][3] > 200 and (max(px[x, y][:3]) - min(px[x, y][:3])) > 26]
    if sat_px:
        mr = int(statistics.median(c[0] for c in sat_px))
        mg = int(statistics.median(c[1] for c in sat_px))
        mb = int(statistics.median(c[2] for c in sat_px))
    else:
        mr, mg, mb = 250, 214, 168
    hi = (min(255, int(mr * 0.45 + 255 * 0.55)), min(255, int(mg * 0.45 + 255 * 0.55)), min(255, int(mb * 0.45 + 255 * 0.55)))
    lo = (max(0, int(mr * 0.88)), max(0, int(mg * 0.88)), max(0, int(mb * 0.88)))
    sh = (max(0, int(mr * 0.28)), max(0, int(mg * 0.28)), max(0, int(mb * 0.28)), 175)
    # Erase ALL saturated/dense CN foreground pixels (warm peach, lavender, or sky-blue) & dark drop shadows inside medallion
    cx, cy = w * 0.5, h * 0.5
    for y in range(h):
        for x in range(w):
            r, g, b, a = px[x, y]
            if a <= 20:
                continue
            sat = max(r, g, b) - min(r, g, b)
            dist = ((x - cx) ** 2 + (y - cy) ** 2) ** 0.5
            # Clear CN strokes & their tight glow inside center region while preserving faint outer octagon/pentagon ring
            if dist < 82 and (sat > 14 or a > 125):
                opx[x, y] = (r, g, b, 0)
            elif dist < 72 and a > 75:
                opx[x, y] = (r, g, b, int(a * 0.28))
    txt = _render_gold_grad_lines(
        w, h, vi_lines, FONT_WBRUSH, max_w=w - 26, max_h=h - 28, cx=w * 0.5, cy=h * 0.5,
        top_rgb=hi, mid_rgb=(mr, mg, mb), bot_rgb=lo,
        shadow_rgba=sh, outline_rgba=(255, 252, 248, 110), glow_rgba=(mr, mg, mb, 110),
        line_spacing=0.88, ss=2, stroke_frac=0.028,
    )
    out.alpha_composite(txt)
    return out


def render_naming_comment(base: Image.Image, vi_lines: list[str]) -> Image.Image:
    """Preserve top diamond arch (y<=125), side pillars (x<=120, x>=246), and bottom (y>=300).
    Seamlessly interpolate the colored ambient mist inside x=121..245, y=126..299 (no zero-alpha box!),
    and render luminous full-canvas WaterBrush-Regular calligraphy centered at cx=183, cy=205 with zero dark shadow."""
    w, h = base.size  # 337x722
    out = base.copy()
    px, opx = base.load(), out.load()

    # Sample vibrant stroke RGB (mr, mg, mb) & soft ambient mist RGB (gr, gg, gb)
    hue_samples = [px[x, y][:3] for y in range(135, 285) for x in range(130, 236) if px[x, y][3] > 150]
    if hue_samples:
        mr = int(statistics.median(c[0] for c in hue_samples))
        mg = int(statistics.median(c[1] for c in hue_samples))
        mb = int(statistics.median(c[2] for c in hue_samples))
    else:
        mr, mg, mb = 226, 179, 83
    glow_samples = [px[x, y][:3] for y in range(126, 300) for x in range(121, 246) if 15 <= px[x, y][3] <= 55]
    if glow_samples:
        gr = int(statistics.median(c[0] for c in glow_samples))
        gg = int(statistics.median(c[1] for c in glow_samples))
        gb = int(statistics.median(c[2] for c in glow_samples))
    else:
        gr, gg, gb = mr, mg, mb

    hi = (min(255, int(mr * 0.50 + 255 * 0.50)), min(255, int(mg * 0.50 + 255 * 0.50)), min(255, int(mb * 0.50 + 255 * 0.50)))
    lo = (max(0, int(mr * 0.88)), max(0, int(mg * 0.88)), max(0, int(mb * 0.88)))

    # Bilinearly interpolate clean boundary alpha field across x=121..245, y=126..299
    x0, x1 = 121, 245
    y0, y1 = 126, 299
    bw, bh = x1 - x0 + 1, y1 - y0 + 1
    top_a = [min(48, px[x, 125][3]) for x in range(x0, x1 + 1)]
    bot_a = [min(48, px[x, 300][3]) for x in range(x0, x1 + 1)]
    left_a = [min(52, px[120, y][3]) for y in range(y0, y1 + 1)]
    right_a = [min(52, px[246, y][3]) for y in range(y0, y1 + 1)]

    alpha_field = Image.new("L", (bw, bh), 0)
    afpx = alpha_field.load()
    for iy in range(bh):
        ty = iy / max(1, bh - 1)
        for ix in range(bw):
            tx = ix / max(1, bw - 1)
            av = top_a[ix] * (1.0 - ty) + bot_a[ix] * ty
            ah = left_a[iy] * (1.0 - tx) + right_a[iy] * tx
            afpx[ix, iy] = int(round(max(0.0, min(52.0, 0.5 * (av + ah)))))
    alpha_field = alpha_field.filter(ImageFilter.GaussianBlur(radius=6.0))
    afpx = alpha_field.load()

    import math
    for iy in range(bh):
        y = y0 + iy
        fy = min(1.0, (iy + 1) / 8.0, (bh - iy) / 8.0)
        for ix in range(bw):
            x = x0 + ix
            fx = min(1.0, (ix + 1) / 8.0, (bw - ix) / 8.0)
            w_lin = min(fx, fy)
            wgt = 0.5 - 0.5 * math.cos(math.pi * w_lin)
            orig = px[x, y]
            na = afpx[ix, iy]
            opx[x, y] = (
                int(round(gr * wgt + orig[0] * (1.0 - wgt))),
                int(round(gg * wgt + orig[1] * (1.0 - wgt))),
                int(round(gb * wgt + orig[2] * (1.0 - wgt))),
                int(round(na * wgt + orig[3] * (1.0 - wgt))),
            )

    # Full-canvas 2x supersampled WaterBrush-Regular calligraphy centered at TRUE axis cx=183, cy=205
    # Zero dark drop shadow; blurs never clip against any sub-canvas edge!
    ss = 2
    cw, ch = w * ss, h * ss
    probe = ImageDraw.Draw(Image.new("L", (16, 16)))
    max_w_s = 108 * ss
    max_h_s = 148 * ss
    line_spacing = 0.86
    fpx = 78 * ss
    while fpx >= 28 * ss:
        font = ImageFont.truetype(str(FONT_WBRUSH), fpx)
        mw = max(probe.textbbox((0, 0), ln, font=font)[2] - probe.textbbox((0, 0), ln, font=font)[0] for ln in vi_lines)
        lh = int(round(fpx * line_spacing))
        if mw <= max_w_s and lh * len(vi_lines) <= max_h_s:
            break
        fpx -= ss
    font = ImageFont.truetype(str(FONT_WBRUSH), max(28 * ss, fpx))
    lh = int(round(max(28 * ss, fpx) * line_spacing))
    tot_h = lh * len(vi_lines)
    cx_s, cy_s = 183 * ss, 205 * ss
    sy_s = cy_s - tot_h // 2

    mask = Image.new("L", (cw, ch), 0)
    md = ImageDraw.Draw(mask)
    for i, ln in enumerate(vi_lines):
        bb = md.textbbox((0, 0), ln, font=font)
        tx = cx_s - (bb[2] - bb[0]) // 2 - bb[0]
        ty = sy_s + i * lh + (lh - (bb[3] - bb[1])) // 2 - bb[1]
        md.text((tx, ty), ln, font=font, fill=255, stroke_width=max(1, int(0.45 * ss)), stroke_fill=255)

    # Wide soft colored aura (radius=14 at 1x) + tight luminous bloom (radius=3.2 at 1x)
    aura_mask = mask.filter(ImageFilter.GaussianBlur(radius=14.0 * ss))
    aura_im = Image.new("RGBA", (cw, ch), (mr, mg, mb, 0))
    aura_im.putalpha(aura_mask.point(lambda v: int(round(v * (95.0 / 255.0)))))

    bloom_mask = mask.filter(ImageFilter.GaussianBlur(radius=3.2 * ss))
    bloom_im = Image.new("RGBA", (cw, ch), (hi[0], hi[1], hi[2], 0))
    bloom_im.putalpha(bloom_mask.point(lambda v: int(round(v * (175.0 / 255.0)))))

    grad = Image.new("RGBA", (cw, ch), (0, 0, 0, 0))
    gdr = ImageDraw.Draw(grad)
    gy0 = max(0, sy_s)
    gy1 = min(ch - 1, sy_s + tot_h)
    span = max(1, gy1 - gy0)
    for y in range(gy0, gy1 + 1):
        t = (y - gy0) / span
        col = tuple(int(round(hi[k] * (1.0 - t) + lo[k] * t)) for k in range(3)) + (255,)
        gdr.line([(0, y), (cw, y)], fill=col)
    core_im = Image.new("RGBA", (cw, ch), (0, 0, 0, 0))
    core_im.paste(grad, (0, 0), mask)

    comp = Image.alpha_composite(aura_im, bloom_im)
    comp = Image.alpha_composite(comp, core_im).resize((w, h), Image.Resampling.LANCZOS)
    out.alpha_composite(comp)
    return out


def render_28xingxiu_words(
    w: int,
    h: int,
    vi_lines: list[str],
    verse_a: str,
    verse_b: str,
    aura_rgb: list[int],
) -> Image.Image:
    """Render 4x-supersampled glowing celestial calligraphy + 2-line divination verse for 28XingXiu."""
    ss = 4
    cw, ch = w * ss, h * ss
    ar, ag, ab = aura_rgb
    aura = Image.new("RGBA", (cw, ch), (0, 0, 0, 0))
    txt_im = Image.new("RGBA", (cw, ch), (0, 0, 0, 0))
    a_mask = Image.new("L", (cw, ch), 0)
    ad = ImageDraw.Draw(a_mask)
    td = ImageDraw.Draw(txt_im)

    # Main 3-word constellation title stacked dynamically in upper-left / center (matching stock silhouette)
    f_title = ImageFont.truetype(str(FONT_WBRUSH), int(42 * ss))
    # Slight organic vertical/horizontal stagger across 3 words
    stagger = [(-14, 0), (14, 46), (-6, 98)]
    y_base = 28 * ss
    for i, word in enumerate(vi_lines[:3]):
        dx, dy = stagger[i] if i < len(stagger) else (0, i * 48)
        fnt = f_title
        bb = td.textbbox((0, 0), word, font=fnt)
        tw = bb[2] - bb[0]
        if tw > 142 * ss:
            sc_px = int(42 * ss * (142 * ss) / tw)
            fnt = ImageFont.truetype(str(FONT_WBRUSH), max(24 * ss, sc_px))
            bb = td.textbbox((0, 0), word, font=fnt)
            tw = bb[2] - bb[0]
        tx = int(cw * 0.44 + dx * ss - tw * 0.5 - bb[0])
        ty = int(y_base + dy * ss - bb[1])
        ad.text((tx, ty), word, font=fnt, fill=255, stroke_width=int(3.2 * ss), stroke_fill=255)
        td.text((tx, ty), word, font=fnt, fill=(246, 250, 255, 255), stroke_width=int(0.6 * ss), stroke_fill=(min(255, ar + 90), min(255, ag + 90), min(255, ab + 90), 255))

    # Crisp 2-line Hán-Việt divination verse centered cleanly below the celestial title
    f_v = ImageFont.truetype(str(FONT_CORM), int(12 * ss))
    vy = int(ch * 0.56)
    for ln in (verse_a, verse_b):
        # Wrap gently if wider than canvas
        words = ln.split()
        cur = []
        out_lns = []
        for wd in words:
            cand = " ".join(cur + [wd])
            bb = td.textbbox((0, 0), cand, font=f_v)
            if cur and (bb[2] - bb[0]) > (w - 16) * ss:
                out_lns.append(" ".join(cur))
                cur = [wd]
            else:
                cur.append(wd)
        if cur:
            out_lns.append(" ".join(cur))
        for oln in out_lns:
            bb = td.textbbox((0, 0), oln, font=f_v)
            lx = int((cw - (bb[2] - bb[0])) * 0.5 - bb[0])
            ad.text((lx, vy - bb[1]), oln, font=f_v, fill=205, stroke_width=int(1.6 * ss), stroke_fill=205)
            td.text((lx, vy - bb[1]), oln, font=f_v, fill=(238, 246, 255, 255))
            vy += int(16.5 * ss)
        vy += int(6 * ss)

    # Outer elemental celestial aura glow
    glow_m = a_mask.filter(ImageFilter.GaussianBlur(radius=6.2 * ss))
    glow_c = Image.new("RGBA", (cw, ch), (ar, ag, ab, 0))
    glow_c.putalpha(glow_m.point(lambda v: min(255, int(v * 0.95))))
    # Tight crisp inner colored rim
    rim_m = a_mask.filter(ImageFilter.GaussianBlur(radius=1.8 * ss))
    rim_c = Image.new("RGBA", (cw, ch), (min(255, ar + 50), min(255, ag + 50), min(255, ab + 50), 0))
    rim_c.putalpha(rim_m.point(lambda v: min(255, int(v * 0.85))))

    comp = Image.alpha_composite(glow_c, rim_c)
    comp = Image.alpha_composite(comp, txt_im)
    return comp.resize((w, h), Image.Resampling.LANCZOS)


def render_tujian_medallion(base: Image.Image, vi_lines: list[str], state: str) -> Image.Image:
    """Erase vertical CN calligraphy from center of 376x376 Đồ Giám medallion while keeping moon/art."""
    w, h = base.size
    out = base.copy().convert("RGBA")
    px = out.load()
    x0, y0, x1, y1 = 132, 36, 244, 344
    rw, rh = x1 - x0, y1 - y0
    mask = Image.new("L", (rw, rh), 0)
    mpx = mask.load()
    bg_rows: list[list[tuple[float, float, float, float]]] = []
    for yy in range(rh):
        sy = y0 + yy
        lr = lg = lb = la = 0.0
        for sx in range(118, 130):
            r, g, b, a = px[sx, sy]
            lr += r; lg += g; lb += b; la += a
        lr /= 12.0; lg /= 12.0; lb /= 12.0; la /= 12.0
        rr = rg = rb = ra = 0.0
        for sx in range(246, 258):
            r, g, b, a = px[sx, sy]
            rr += r; rg += g; rb += b; ra += a
        rr /= 12.0; rg /= 12.0; rb /= 12.0; ra /= 12.0
        row_bg: list[tuple[float, float, float, float]] = []
        denom = max(1, rw - 1)
        for xx in range(rw):
            t = xx / denom
            br = lr * (1.0 - t) + rr * t
            bg = lg * (1.0 - t) + rg * t
            bb = lb * (1.0 - t) + rb * t
            ba = la * (1.0 - t) + ra * t
            row_bg.append((br, bg, bb, ba))
            r, g, b, a = px[x0 + xx, sy]
            lum = 0.299 * r + 0.587 * g + 0.114 * b
            bg_lum = 0.299 * br + 0.587 * bg + 0.114 * bb
            if (lum - bg_lum) > 20.0 and a > 60:
                mpx[xx, yy] = 255
        bg_rows.append(row_bg)
    sm = mask.filter(ImageFilter.MaxFilter(9)).filter(ImageFilter.GaussianBlur(radius=2.2))
    spx = sm.load()
    for yy in range(rh):
        sy = y0 + yy
        row_bg = bg_rows[yy]
        for xx in range(rw):
            mv = spx[xx, yy] / 255.0
            if mv <= 0.0:
                continue
            r, g, b, a = px[x0 + xx, sy]
            br, bg, bb, ba = row_bg[xx]
            px[x0 + xx, sy] = (
                max(0, min(255, int(round(r * (1.0 - mv) + br * mv)))),
                max(0, min(255, int(round(g * (1.0 - mv) + bg * mv)))),
                max(0, min(255, int(round(b * (1.0 - mv) + bb * mv)))),
                max(0, min(255, int(round(a * (1.0 - mv) + ba * mv)))),
            )

    # Crisp state-tinted Vietnamese calligraphy stacked upright inside the medallion
    palettes = {
        "Normal": ((248, 242, 206), (206, 184, 118), (38, 32, 18, 210)),
        "Hovered": ((255, 252, 226), (232, 208, 138), (52, 42, 16, 225)),
        "Pressed": ((236, 224, 178), (182, 158, 96), (28, 22, 12, 230)),
        "Disabled": ((176, 176, 172), (126, 126, 122), (24, 24, 24, 180)),
    }
    top_c, bot_c, sh_c = palettes.get(state, palettes["Normal"])
    ss = 2
    cw, ch = w * ss, h * ss
    fnt = ImageFont.truetype(str(FONT_WBRUSH), int(64 * ss))
    layer = Image.new("RGBA", (cw, ch), (0, 0, 0, 0))
    sh = Image.new("RGBA", (cw, ch), (0, 0, 0, 0))
    ld, sd = ImageDraw.Draw(layer), ImageDraw.Draw(sh)
    line_h = int(84 * ss)
    total_h = line_h * len(vi_lines)
    sy = (ch - total_h) // 2 - int(4 * ss)
    for i, wd in enumerate(vi_lines):
        f_use = fnt
        bb = ld.textbbox((0, 0), wd, font=f_use)
        if (bb[2] - bb[0]) > 236 * ss:
            f_use = ImageFont.truetype(str(FONT_WBRUSH), int(64 * ss * 236 * ss / (bb[2] - bb[0])))
            bb = ld.textbbox((0, 0), wd, font=f_use)
        tx = int((cw - (bb[2] - bb[0])) * 0.5 - bb[0])
        ty = int(sy + i * line_h + (line_h - (bb[3] - bb[1])) * 0.5 - bb[1])
        sd.text((tx, ty + int(2 * ss)), wd, font=f_use, fill=sh_c, stroke_width=int(2.4 * ss), stroke_fill=sh_c)
        ld.text((tx, ty), wd, font=f_use, fill=top_c + (255,), stroke_width=int(0.5 * ss), stroke_fill=bot_c + (255,))
    sh = sh.filter(ImageFilter.GaussianBlur(radius=2.6 * ss))
    comp = Image.alpha_composite(sh, layer).resize((w, h), Image.Resampling.LANCZOS)
    out.alpha_composite(comp)
    return out


def render_xunbao_tag(base: Image.Image, vi: str, style: str) -> Image.Image:
    w, h = base.size
    ss = 4
    cw, ch = w * ss, h * ss
    im = Image.new("RGBA", (cw, ch), (0, 0, 0, 0))
    dr = ImageDraw.Draw(im)
    if style == "amber":
        dr.rounded_rectangle([2 * ss, 2 * ss, cw - 2 * ss, ch - 2 * ss], radius=6 * ss, fill=(198, 146, 52, 232), outline=(246, 214, 134, 240), width=int(1.5 * ss))
        fg, sh = (255, 250, 234, 255), (68, 42, 10, 220)
        start_px = 16
    elif style == "red_seal":
        dr.rounded_rectangle([ss, ss, cw - ss, ch - ss], radius=3 * ss, fill=(146, 36, 30, 242), outline=(232, 194, 138, 220), width=ss)
        fg, sh = (252, 242, 222, 255), (56, 12, 10, 220)
        start_px = 11
    else:
        im = base.copy().convert("RGBA")
        px = im.load()
        # Seamless horizontal gradient fill preserving translucent feathered olive-gold ribbon
        lx0, lx1 = int(w * 0.24), int(w * 0.28)
        rx0, rx1 = int(w * 0.72), int(w * 0.76)
        x_a, x_b = int(w * 0.27), int(w * 0.73)
        y_a, y_b = int(h * 0.14), int(h * 0.86)
        denom = max(1, x_b - x_a)
        for y in range(y_a, y_b):
            l_cnt = max(1, lx1 - lx0)
            r_cnt = max(1, rx1 - rx0)
            lc = [sum(px[x, y][c] for x in range(lx0, lx1)) / l_cnt for c in range(4)]
            rc = [sum(px[x, y][c] for x in range(rx0, rx1)) / r_cnt for c in range(4)]
            for x in range(x_a, x_b):
                t = (x - x_a) / denom
                px[x, y] = tuple(max(0, min(255, int(round(lc[c] * (1.0 - t) + rc[c] * t)))) for c in range(4))
        im = im.resize((cw, ch), Image.Resampling.LANCZOS)
        dr = ImageDraw.Draw(im)
        fg, sh = (248, 224, 152, 255), (14, 10, 6, 240)
        start_px = 18
    fpx = int(start_px * ss)
    while fpx >= 7 * ss:
        fnt = ImageFont.truetype(str(FONT_CORM), fpx)
        bb = dr.textbbox((0, 0), vi, font=fnt)
        if (bb[2] - bb[0]) <= cw - 12 * ss and (bb[3] - bb[1]) <= ch - 6 * ss:
            break
        fpx -= ss
    fnt = ImageFont.truetype(str(FONT_CORM), max(7 * ss, fpx))
    bb = dr.textbbox((0, 0), vi, font=fnt)
    tx = int((cw - (bb[2] - bb[0])) * 0.5 - bb[0])
    ty = int((ch - (bb[3] - bb[1])) * 0.5 - bb[1])
    dr.text((tx, ty + ss), vi, font=fnt, fill=sh)
    dr.text((tx, ty), vi, font=fnt, fill=fg)
    return im.resize((w, h), Image.Resampling.LANCZOS)


def render_stamp_badge(base: Image.Image, vi_lines: list[str], kind: str) -> Image.Image:
    w, h = base.size
    ss = 4
    cw, ch = w * ss, h * ss
    im = Image.new("RGBA", (cw, ch), (0, 0, 0, 0))
    dr = ImageDraw.Draw(im)
    if kind == "claimed":
        dr.ellipse([3 * ss, 3 * ss, cw - 3 * ss, ch - 3 * ss], fill=(102, 22, 22, 215), outline=(218, 86, 76, 238), width=int(2.2 * ss))
        fg, sh = (255, 244, 228, 255), (36, 8, 8, 235)
    else:
        dr.ellipse([3 * ss, 3 * ss, cw - 3 * ss, ch - 3 * ss], fill=(38, 42, 48, 200), outline=(146, 152, 162, 210), width=int(1.8 * ss))
        fg, sh = (224, 230, 238, 255), (14, 16, 20, 235)
    fpx = int(12.5 * ss)
    fnt = ImageFont.truetype(str(FONT_CORM), fpx)
    lh = int(14 * ss)
    sy = (ch - lh * len(vi_lines)) // 2
    for i, ln in enumerate(vi_lines):
        bb = dr.textbbox((0, 0), ln, font=fnt)
        tx = int((cw - (bb[2] - bb[0])) * 0.5 - bb[0])
        ty = int(sy + i * lh + (lh - (bb[3] - bb[1])) * 0.5 - bb[1])
        dr.text((tx, ty + ss), ln, font=fnt, fill=sh)
        dr.text((tx, ty), ln, font=fnt, fill=fg)
    return im.resize((w, h), Image.Resampling.LANCZOS)


def render_mapchapter_stamp(base: Image.Image, vi: str) -> Image.Image:
    """Render tilted crimson ink seal stamp matching UI_Img_MapChapter_LingQu/WanCheng (80x48)."""
    w, h = base.size
    ss = 4
    sw, sh = 66 * ss, 28 * ss
    stamp = Image.new("RGBA", (sw, sh), (0, 0, 0, 0))
    dr = ImageDraw.Draw(stamp)
    dr.rounded_rectangle([2 * ss, 2 * ss, sw - 2 * ss, sh - 2 * ss], radius=3 * ss, fill=(138, 32, 28, 232), outline=(228, 178, 152, 200), width=ss)
    dr.rounded_rectangle([5 * ss, 5 * ss, sw - 5 * ss, sh - 5 * ss], radius=2 * ss, outline=(196, 126, 112, 145), width=max(1, ss // 2))
    fpx = int(14 * ss)
    while fpx >= 8 * ss:
        fnt = ImageFont.truetype(str(FONT_CORM), fpx)
        bb = dr.textbbox((0, 0), vi, font=fnt)
        if (bb[2] - bb[0]) <= sw - 14 * ss:
            break
        fpx -= ss
    fnt = ImageFont.truetype(str(FONT_CORM), max(8 * ss, fpx))
    bb = dr.textbbox((0, 0), vi, font=fnt)
    tx = int((sw - (bb[2] - bb[0])) * 0.5 - bb[0])
    ty = int((sh - (bb[3] - bb[1])) * 0.5 - bb[1])
    dr.text((tx, ty + ss), vi, font=fnt, fill=(52, 10, 8, 220))
    dr.text((tx, ty), vi, font=fnt, fill=(252, 238, 224, 255))
    rot = stamp.rotate(14, resample=Image.Resampling.BICUBIC, expand=True)
    canvas = Image.new("RGBA", (w * ss, h * ss), (0, 0, 0, 0))
    canvas.alpha_composite(rot, ((w * ss - rot.size[0]) // 2, (h * ss - rot.size[1]) // 2))
    return canvas.resize((w, h), Image.Resampling.LANCZOS)


def render_weekly_icon(base: Image.Image, vi: str) -> Image.Image:
    w, h = base.size
    ss = 4
    cw, ch = w * ss, h * ss
    im = base.resize((cw, ch), Image.Resampling.LANCZOS).copy()
    dr = ImageDraw.Draw(im)
    # Cover central `周` glyph cleanly with matching deep amethyst diamond fill
    dr.polygon([(cw // 2, int(ch * 0.20)), (int(cw * 0.80), ch // 2), (cw // 2, int(ch * 0.80)), (int(cw * 0.20), ch // 2)], fill=(96, 62, 134, 248))
    fpx = int(13.5 * ss)
    while fpx >= 8 * ss:
        fnt = ImageFont.truetype(str(FONT_CORM), fpx)
        bb = dr.textbbox((0, 0), vi, font=fnt)
        if (bb[2] - bb[0]) <= int(cw * 0.62):
            break
        fpx -= ss
    fnt = ImageFont.truetype(str(FONT_CORM), max(8 * ss, fpx))
    bb = dr.textbbox((0, 0), vi, font=fnt)
    tx = int((cw - (bb[2] - bb[0])) * 0.5 - bb[0])
    ty = int((ch - (bb[3] - bb[1])) * 0.5 - bb[1])
    dr.text((tx, ty + ss), vi, font=fnt, fill=(32, 16, 52, 230))
    dr.text((tx, ty), vi, font=fnt, fill=(248, 242, 255, 255))
    return im.resize((w, h), Image.Resampling.LANCZOS)


def render_confirm_ding(w: int, h: int, vi: str) -> Image.Image:
    """Render glowing sky-blue brush calligraphy 'Định' centered on 517x517 transparent canvas."""
    return _render_gold_grad_lines(
        w, h, [vi], FONT_WBRUSH, max_w=180, max_h=140, cx=w * 0.5, cy=h * 0.5,
        top_rgb=(218, 240, 255), mid_rgb=(142, 198, 252), bot_rgb=(96, 156, 232),
        shadow_rgba=(32, 68, 128, 165), outline_rgba=(168, 214, 255, 110), glow_rgba=(76, 148, 240, 155),
        ss=2, stroke_frac=0.03,
    )


def render_wuwen_question_full(width: int, slices: list[tuple[int, list[str]]]) -> Image.Image:
    """Render elegant 300x334 poetic stanza framed by delicate silver-cyan star-diamond dividers (___ ✦ ___).
    Uses a uniform CormorantUpright-Bold font size across all 5 Thiên Nhân Ngũ Vấn questions."""
    total_h = sum(sh for sh, _ in slices)
    ss = 2
    cw, ch = width * ss, total_h * ss
    probe = ImageDraw.Draw(Image.new("L", (16, 16)))

    # Uniform fixed font size (28px target; capped only if the longest line exceeds width-24)
    text_lines = [ln for _, lns in slices for ln in lns if not ln.startswith("__ORN_")]
    fpx = 28 * ss
    while fpx >= 20 * ss:
        font = ImageFont.truetype(str(FONT_CORM), fpx)
        if max(probe.textbbox((0, 0), ln, font=font)[2] - probe.textbbox((0, 0), ln, font=font)[0] for ln in text_lines) <= (width - 24) * ss:
            break
        fpx -= ss
    font = ImageFont.truetype(str(FONT_CORM), max(20 * ss, fpx))

    mask = Image.new("L", (cw, ch), 0)
    sh_im = Image.new("RGBA", (cw, ch), (0, 0, 0, 0))
    gl_im = Image.new("RGBA", (cw, ch), (0, 0, 0, 0))
    orn_im = Image.new("RGBA", (cw, ch), (0, 0, 0, 0))
    md, sd, gd = ImageDraw.Draw(mask), ImageDraw.Draw(sh_im), ImageDraw.Draw(gl_im)
    od = ImageDraw.Draw(orn_im)
    sw = max(1, int(round(fpx * 0.025)))

    def draw_divider(cy_1x: float) -> None:
        cy = int(round(cy_1x * ss))
        cx = cw // 2
        # Tapered horizontal hairlines fading smoothly outward at x=56..136 and x=164..244
        for side in (-1, 1):
            for dx in range(14 * ss, 95 * ss):
                t = (dx - 14 * ss) / max(1.0, (95 - 14) * ss)
                fade = (1.0 - t) ** 1.6
                al = int(round(190 * fade))
                x = cx + side * dx
                od.line([(x, cy - 1), (x, cy)], fill=(214, 232, 248, al))
                gd.point((x, cy), fill=(140, 198, 240, int(round(120 * fade))))
        # Central crisp glowing hollow diamond + 4-point star glint
        r = 6 * ss
        pts = [(cx, cy - r), (cx + r, cy), (cx, cy + r), (cx - r, cy)]
        od.polygon(pts, outline=(238, 246, 255, 245), fill=(190, 224, 250, 90))
        od.line([(cx - int(3.5 * ss), cy), (cx + int(3.5 * ss), cy)], fill=(255, 255, 255, 245), width=2)
        od.line([(cx, cy - int(3.5 * ss)), (cx, cy + int(3.5 * ss))], fill=(255, 255, 255, 245), width=2)
        gd.ellipse([cx - 8 * ss, cy - 8 * ss, cx + 8 * ss, cy + 8 * ss], fill=(148, 206, 248, 130))

    y_cur = 0
    for sh, lines in slices:
        if len(lines) == 1 and lines[0].startswith("__ORN_"):
            draw_divider(y_cur + sh * 0.5)
        else:
            lh = int(round(fpx * 1.15))
            tot_band = len(lines) * lh
            sy = y_cur * ss + (sh * ss - tot_band) // 2
            for i, ln in enumerate(lines):
                bb = md.textbbox((0, 0), ln, font=font)
                tx = (cw - (bb[2] - bb[0])) // 2 - bb[0]
                ty = sy + i * lh + (lh - (bb[3] - bb[1])) // 2 - bb[1]
                gd.text((tx, ty), ln, font=font, fill=(150, 202, 244, 105), stroke_width=sw + ss, stroke_fill=(150, 202, 244, 100))
                sd.text((tx, ty + max(1, int(0.8 * ss))), ln, font=font, fill=(12, 22, 38, 195), stroke_width=sw, stroke_fill=(16, 30, 52, 160))
                md.text((tx, ty), ln, font=font, fill=255, stroke_width=max(1, int(0.18 * ss)), stroke_fill=255)
        y_cur += sh

    comp = Image.alpha_composite(
        gl_im.filter(ImageFilter.GaussianBlur(radius=3.2)),
        sh_im.filter(ImageFilter.GaussianBlur(radius=1.0)),
    )
    comp = Image.alpha_composite(comp, orn_im)

    grad = Image.new("RGBA", (cw, ch), (0, 0, 0, 0))
    gdr = ImageDraw.Draw(grad)
    top_rgb, mid_rgb, bot_rgb = (248, 252, 255), (228, 238, 248), (198, 214, 232)
    for y in range(ch):
        t = y / max(1, ch - 1)
        if t < 0.5:
            u = t * 2.0
            col = tuple(int(round(top_rgb[k] * (1 - u) + mid_rgb[k] * u)) for k in range(3)) + (255,)
        else:
            u = (t - 0.5) * 2.0
            col = tuple(int(round(mid_rgb[k] * (1 - u) + bot_rgb[k] * u)) for k in range(3)) + (255,)
        gdr.line([(0, y), (cw, y)], fill=col)
    txt = Image.new("RGBA", (cw, ch), (0, 0, 0, 0))
    txt.paste(grad, (0, 0), mask)
    return Image.alpha_composite(comp, txt).resize((width, total_h), Image.Resampling.LANCZOS)


def render_wuwen_option(w: int, h: int, vi: str, is_check: bool) -> Image.Image:
    """Render Thiên Nhân Ngũ Vấn answer option: Normal cool silver-blue vs Check bright ivory + amber stardust halo."""
    if is_check:
        out = _render_gold_grad_lines(
            w, h, [vi], FONT_CORM, max_w=w - 14, max_h=h - 10, cx=w * 0.5, cy=h * 0.5,
            top_rgb=(255, 254, 248), mid_rgb=(244, 242, 236), bot_rgb=(228, 222, 212),
            shadow_rgba=(42, 28, 12, 190), outline_rgba=(212, 168, 92, 90), glow_rgba=(218, 168, 86, 125),
            ss=4, stroke_frac=0.025,
        )
    else:
        out = _render_gold_grad_lines(
            w, h, [vi], FONT_CORM, max_w=w - 14, max_h=h - 10, cx=w * 0.5, cy=h * 0.5,
            top_rgb=(192, 208, 226), mid_rgb=(172, 190, 210), bot_rgb=(154, 172, 196),
            shadow_rgba=(12, 18, 28, 155), outline_rgba=(0, 0, 0, 0), glow_rgba=None,
            ss=4, stroke_frac=0.02,
        )
    return out


def apply_from_stock(stock_dir: pathlib.Path, preview_path: pathlib.Path | None) -> None:
    entries = []
    esc_plate_stock = None
    esc_plate_ext = None
    esc_cy_stock = None
    esc_decals = []
    wuwen_cache: dict[str, Image.Image] = {}

    for spec in all_texture_specs():
        rel = spec["rel_path"]
        mode = spec["mode"]
        ua = (stock_dir / (rel + ".uasset")).read_bytes()
        ue = (stock_dir / (rel + ".uexp")).read_bytes()
        old_size = tuple(spec["old_size"])
        new_size = tuple(spec["new_size"])

        extra_meta = {}
        if mode == "plate_9slice":
            esc_plate_stock = decode_bgra_texture(ua, ue)
            esc_plate_ext = extend_plate_9slice(esc_plate_stock, new_size[0])
            out_img = esc_plate_ext
        elif mode == "gold_decal":
            if rel.endswith("_cy"):
                esc_cy_stock = decode_bgra_texture(ua, ue)
            out_img = render_gold_decal(spec["vi"], new_size[0], new_size[1])
            esc_decals.append((spec, out_img))
        elif mode == "artwork_overlay":
            base_img = decode_bgra_texture(ua, ue)
            ov_path = OVERLAY_DIR / spec["overlay"]
            ov_img = Image.open(ov_path).convert("RGBA")
            ox, oy = spec["overlay_pos"]
            out_img = base_img.copy()
            # Replace patch region directly so original alpha & surrounding pixels stay 100% exact.
            out_img.paste(ov_img, (ox, oy))
            extra_meta["overlay_sha256"] = sha256_file(ov_path)
        elif mode == "chenghao_badge":
            out_img = render_chenghao_badge(decode_bgra_texture(ua, ue), spec["vi"], spec["text_box"])
        elif mode == "denglu_button":
            out_img = render_denglu_button(decode_bgra_texture(ua, ue), spec["vi"], spec["state"], spec["is_cancel"])
        elif mode == "denglu_age_badge":
            out_img = render_denglu_age_badge(decode_bgra_texture(ua, ue), spec["vi"])
        elif mode == "denglu_gender_btn":
            out_img = render_denglu_gender_btn(decode_bgra_texture(ua, ue), spec["vi"], spec["state"])
        elif mode == "denglu_sect_logo":
            out_img = render_denglu_sect_logo(spec["vi_lines"], spec["seal"])
        elif mode == "denglu_sect_couplet":
            out_img = render_denglu_sect_couplet(decode_bgra_texture(ua, ue), spec["vi_title"], spec["vi_couplet"])
        elif mode == "banner_title":
            out_img = render_banner_title(new_size[0], new_size[1], spec["vi_lines"])
        elif mode == "ygc_title":
            out_img = render_ygc_title(new_size[0], new_size[1])
        elif mode == "mini_stamp":
            out_img = render_mini_stamp(decode_bgra_texture(ua, ue), spec["vi"], spec["style"])
        elif mode == "yinguo_jiyuan_seal":
            out_img = render_yinguo_jiyuan_seal(decode_bgra_texture(ua, ue))
        elif mode == "majiang_card":
            out_img = render_majiang_card(decode_bgra_texture(ua, ue), spec["vi"])
        elif mode == "jingqingqidai_card":
            out_img = render_jingqingqidai_card(decode_bgra_texture(ua, ue), spec["vi"])
        elif mode == "huijuan_scroll_title":
            out_img = render_huijuan_scroll_title(decode_bgra_texture(ua, ue), spec["vi_lines"])
        elif mode == "tiny_label":
            out_img = render_tiny_label(new_size[0], new_size[1], spec["vi"])
        elif mode == "huijuan_name_tag":
            out_img = render_huijuan_name_tag(decode_bgra_texture(ua, ue), spec["vi_lines"], spec["tag_box"], spec["is_locked"])
        elif mode == "new_badge":
            out_img = render_new_badge(new_size[0], new_size[1], spec["vi"])
        elif mode == "esc_unopened":
            out_img = render_esc_unopened(new_size[0], new_size[1], spec["vi_lines"])
        elif mode == "wax_seal_stamp":
            out_img = render_wax_seal_stamp(decode_bgra_texture(ua, ue), spec["vi"])
        elif mode == "gold_tag_badge":
            out_img = render_gold_tag_badge(decode_bgra_texture(ua, ue), spec["vi"])
        elif mode == "damage_word":
            out_img = render_damage_word(new_size[0], new_size[1], spec["vi_lines"])
        elif mode == "exp_orb":
            exp_base = decode_bgra_texture(ua, ue)
            if exp_base.size != new_size:
                exp_base = exp_base.resize(new_size, Image.Resampling.LANCZOS)
            out_img = render_exp_orb(exp_base, spec["vi_lines"], spec["orb_kind"])
        elif mode == "s5_logo":
            out_img = render_s5_logo(new_size[0], new_size[1])
        elif mode == "gfgg_seal":
            out_img = render_gfgg_seal(decode_bgra_texture(ua, ue), spec["vi_lines"])
        elif mode == "verdict_glyph":
            out_img = render_verdict_glyph(new_size[0], new_size[1], spec["vi"])
        elif mode == "verdict_seal":
            out_img = render_verdict_seal(decode_bgra_texture(ua, ue), spec["vi"])
        elif mode == "verdict_combo":
            out_img = render_verdict_combo(decode_bgra_texture(ua, ue), spec["vi_lines"])
        elif mode == "naming_comment":
            out_img = render_naming_comment(decode_bgra_texture(ua, ue), spec["vi_lines"])
        elif mode == "confirm_ding":
            out_img = render_confirm_ding(new_size[0], new_size[1], spec["vi"])
        elif mode == "wuwen_question":
            qk = spec["q_key"]
            if qk not in wuwen_cache:
                wuwen_cache[qk] = render_wuwen_question_full(new_size[0], spec["slices"])
            full_q = wuwen_cache[qk]
            sidx = spec["slice_idx"]
            if sidx == 0:
                out_img = full_q
            else:
                y0 = sum(sh for sh, _ in spec["slices"][: sidx - 1])
                sh = spec["slices"][sidx - 1][0]
                out_img = full_q.crop((0, y0, new_size[0], y0 + sh))
        elif mode == "wuwen_option":
            out_img = render_wuwen_option(new_size[0], new_size[1], spec["vi"], spec["is_check"])
        elif mode == "28xingxiu_words":
            out_img = render_28xingxiu_words(new_size[0], new_size[1], spec["vi_lines"], spec["verse_a"], spec["verse_b"], spec["aura_rgb"])
        elif mode == "tujian_medallion":
            out_img = render_tujian_medallion(decode_bgra_texture(ua, ue), spec["vi_lines"], spec["state"])
        elif mode == "xunbao_tag":
            out_img = render_xunbao_tag(decode_bgra_texture(ua, ue), spec["vi"], spec["style"])
        elif mode == "stamp_badge":
            out_img = render_stamp_badge(decode_bgra_texture(ua, ue), spec["vi_lines"], spec["kind"])
        elif mode == "weekly_icon":
            out_img = render_weekly_icon(decode_bgra_texture(ua, ue), spec["vi"])
        elif mode == "mapchapter_stamp":
            out_img = render_mapchapter_stamp(decode_bgra_texture(ua, ue), spec["vi"])
        elif mode == "artwork_full":
            ov_path = OVERLAY_DIR / spec["overlay"]
            ov_img = Image.open(ov_path).convert("RGBA")
            if ov_img.size != new_size:
                ov_img = ov_img.resize(new_size, Image.Resampling.LANCZOS)
            if spec.get("alpha_composite"):
                out_img = ov_img
            else:
                out_img = decode_bgra_texture(ua, ue).copy()
                out_img.paste(ov_img.convert("RGB"), (0, 0))
            extra_meta["overlay_sha256"] = sha256_file(ov_path)
        else:
            raise ValueError(f"Unknown texture mode: {mode}")

        out_ua, out_ue, meta = patch_texture_pair(ua, ue, out_img, old_size, new_size, label=rel)
        asset_rel = (CONTENT_PREFIX / rel).as_posix()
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
                **extra_meta,
            }
        )
        if mode != "chenghao_badge" or len(entries) % 100 == 0 or "haiyanguxitiandizhen" in rel:
            print(f"TEXTURE PATCHED [{mode}] {rel}: {old_size}->{new_size} ua={len(out_ua)} ue={len(out_ue)} xor={meta['mip_sizex_xor']}")

    if preview_path is not None and esc_plate_stock and esc_plate_ext and esc_cy_stock:
        write_esc_preview(esc_plate_stock, esc_plate_ext, esc_cy_stock, esc_decals, preview_path)

    manifest = {
        "format_version": 2,
        "fonts": {
            "Charm-Bold.ttf": {"sha256": sha256_file(FONT_CHARM), "license": "docs/OFL-Charm.txt"},
            "CormorantUpright-Bold.ttf": {"sha256": sha256_file(FONT_CORM), "license": "docs/OFL-CormorantUpright.txt"},
            "WaterBrush-Regular.ttf": {"sha256": sha256_file(FONT_WBRUSH), "license": "docs/OFL-WaterBrush.txt"},
        },
        "textures": entries,
    }
    MANIFEST_PATH.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"Wrote {MANIFEST_PATH} with {len(entries)} declarative texture patches.")


def verify_offline() -> None:
    manifest = json.loads(MANIFEST_PATH.read_bytes())
    for fname, info in manifest["fonts"].items():
        fp = ROOT / "resources" / "fonts" / fname
        if sha256_file(fp) != info["sha256"]:
            raise ValueError(f"Font SHA-256 mismatch: {fname}")
        if not (ROOT / info["license"]).is_file():
            raise ValueError(f"Missing license file: {info['license']}")
    for entry in manifest["textures"]:
        ap = entry["asset_path"]
        tw, th = entry["new_size"]
        if entry["mode"] == "artwork_overlay":
            ov_path = OVERLAY_DIR / entry["overlay"]
            if sha256_file(ov_path) != entry["overlay_sha256"]:
                raise ValueError(f"Artwork overlay SHA-256 mismatch: {entry['overlay']}")
        ua = (VI_BASE / (ap + ".uasset")).read_bytes()
        ue = (VI_BASE / (ap + ".uexp")).read_bytes()
        pkg = sup.verify_invariants(ua, ue, ap)
        if sha256_bytes(ua) != entry["output_uasset_sha256"] or len(ua) != entry["output_uasset_bytes"]:
            raise ValueError(f"vi-base texture mismatch: {ap}.uasset")
        if sha256_bytes(ue) != entry["output_uexp_sha256"] or len(ue) != entry["output_uexp_bytes"]:
            raise ValueError(f"vi-base texture mismatch: {ap}.uexp")
        m_pf = re.search(rb"PF_(DXT1|DXT5|BC4|BC5|BC7|B8G8R8A8|G8)\x00", ue)
        if not m_pf:
            raise ValueError(f"Missing PF_ tag in {ap}")
        pf = m_pf.group(0)[:-1].decode("ascii")
        pos = m_pf.end() + 8
        bflags, ecnt, disk_sz, _ = struct.unpack_from("<Iiiq", ue, pos)
        if pf == "PF_B8G8R8A8":
            exp_ecnt = tw * th * 4
        elif pf == "PF_G8":
            exp_ecnt = tw * th
        elif pf in ("PF_DXT1", "PF_BC4"):
            exp_ecnt = max(1, (tw + 3) // 4) * max(1, (th + 3) // 4) * 8
        elif pf in ("PF_DXT5", "PF_BC5", "PF_BC7"):
            exp_ecnt = max(1, (tw + 3) // 4) * max(1, (th + 3) // 4) * 16
        else:
            raise ValueError(f"Unsupported pf {pf} in {ap}")
        if ecnt != exp_ecnt or disk_sz != exp_ecnt:
            raise ValueError(f"Bad mip0 ecnt in {ap} ({pf}): {ecnt} != {exp_ecnt}")
        meta_off = pos + 20 + (0 if (bflags & 0x0100) else ecnt)
        xor_sx, mip_sy = struct.unpack_from("<II", ue, meta_off)
        if (xor_sx ^ MIP_SIZEX_XOR) != tw or mip_sy != th:
            raise ValueError(f"Bad Mip tail dims in {ap}: ({hex(xor_sx)}, {mip_sy}) expected ({tw}, {th})")
        if entry["emit_hud"]:
            if (VI_HUD / (ap + ".uasset")).read_bytes() != ua or (VI_HUD / (ap + ".uexp")).read_bytes() != ue:
                raise ValueError(f"vi-hud diverges from vi-base for texture {ap}")
    print(f"UI TEXTURE VERIFY PASS: {len(manifest['textures'])} textures.")


def check_game_root(game_root: pathlib.Path, aes_key: str, oodle_dll: str, stock_dir: pathlib.Path | None) -> None:
    manifest = json.loads(MANIFEST_PATH.read_bytes())
    stale = []
    if stock_dir is not None:
        for entry in manifest["textures"]:
            rel = entry["rel_path"]
            ua_sha = sha256_file(stock_dir / (rel + ".uasset"))
            ue_sha = sha256_file(stock_dir / (rel + ".uexp"))
            if ua_sha != entry["source_uasset_sha256"] or ue_sha != entry["source_uexp_sha256"]:
                stale.append((rel, ua_sha, ue_sha))
    else:
        if not aes_key or not oodle_dll:
            raise ValueError("Provide --aes-key / WOJD_PAK_AES_KEY and --oodle-dll / WOJD_OODLE_DLL (or --stock-dir)")
        paks_dir = sup.resolve_paks_dir(game_root)
        read_entries = sup._load_pak_reader(aes_key, oodle_dll)
        want = {entry["rel_path"] + ext for entry in manifest["textures"] for ext in (".uasset", ".uexp")}
        effective: dict[str, tuple[str, bytes]] = {}
        for pak_name in ("pakchunk16-Windows.pak", "pakchunk16-Windows_0_P.pak", "pakchunklast-Windows.pak"):
            pak_path = paks_dir / pak_name
            if not pak_path.exists():
                continue
            for rel, data in read_entries(pak_path, want).items():
                effective[rel] = (pak_name, data)
        for entry in manifest["textures"]:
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
            print(f"STALE TEXTURE: {item}", file=sys.stderr)
        raise SystemExit(2)
    print(f"UPSTREAM TEXTURE CHECK PASS: all {len(manifest['textures'])} textures match pinned game sources.")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--stock-dir", type=pathlib.Path)
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--preview", type=pathlib.Path)
    parser.add_argument("--verify", action="store_true")
    parser.add_argument("--check-game-root", type=pathlib.Path)
    parser.add_argument("--aes-key", default=os.environ.get("WOJD_PAK_AES_KEY", ""))
    parser.add_argument("--oodle-dll", default=os.environ.get("WOJD_OODLE_DLL", ""))
    args = parser.parse_args()
    if args.apply:
        if not args.stock_dir:
            parser.error("--apply requires --stock-dir")
        apply_from_stock(args.stock_dir, args.preview)
    if args.verify:
        verify_offline()
    if args.check_game_root:
        check_game_root(args.check_game_root, args.aes_key, args.oodle_dll, args.stock_dir)
    if not any((args.apply, args.verify, args.check_game_root)):
        parser.print_help()


if __name__ == "__main__":
    main()
