"""Build a globally smaller UI face and its two conversion derivatives.

Only the font's em scale and family metadata change. Outlines, advances,
kerning, hinting, Vietnamese coverage and Han-Viet readings are preserved.
No font from third-party player PAKs is used.
"""
import hashlib,pathlib
from fontTools.ttLib import TTFont
from fontTools.ttLib.tables._c_m_a_p import CmapSubtable
from fontTools.pens.ttGlyphPen import TTGlyphPen
from build_player_name_font import build,READINGS,LEGACY_OVERRIDES
import json

ROOT=pathlib.Path(__file__).resolve().parents[1]
SOURCE=ROOT/'resources/fonts/NotoSans-UI-source.ttf'
SOURCE_SHA256='4fdd2dfd3d826828fcdddd13e6bbb99307d215ff09d342ddaeff385d9b0175a9'
BASE=ROOT/'assets/vi-base/ZhuxianClient/Content/UI/UI_Texture/UI_ziti'
BASE_EM=1000
NEW_EM=1280

# Synthesize missing CJK brackets and fullwidth punctuation strictly from
# NotoSans-UI-source.ttf component outlines so UI text never shows [字] boxes.
CJK_PUNCT_COMPONENTS={
    0x3001:0x002C,  # 、 -> ,
    0x3002:0x002E,  # 。 -> .
    0x300A:0x00AB,  # 《 -> «
    0x300B:0x00BB,  # 》 -> »
    0x300C:0x201C,  # 「 -> “
    0x300D:0x201D,  # 」 -> ”
    0x300E:0x00AB,  # 『 -> «
    0x300F:0x00BB,  # 』 -> »
    0x3010:0x005B,  # 【 -> [
    0x3011:0x005D,  # 】 -> ]
    0xFF01:0x0021,  # ！ -> !
    0xFF08:0x0028,  # （ -> (
    0xFF09:0x0029,  # ） -> )
    0xFF0C:0x002C,  # ， -> ,
    0xFF1A:0x003A,  # ： -> :
    0xFF1B:0x003B,  # ； -> ;
    0xFF1F:0x003F,  # ？ -> ?
    0xFF5E:0x007E,  # ～ -> ~
}

def _add_cjk_punctuation(font):
    cmap=font.getBestCmap();wide=dict(cmap)
    base_order=list(font.getGlyphOrder());glyphset=font.getGlyphSet()
    added=[]
    for cp in sorted(CJK_PUNCT_COMPONENTS):
        if cp in cmap:raise ValueError(f'Punctuation U+{cp:04X} already exists in source font')
        src_cp=CJK_PUNCT_COMPONENTS[cp]
        if src_cp not in cmap:raise ValueError(f'Component U+{src_cp:04X} missing from source font')
        src_name=cmap[src_cp]
        src_adv,src_lsb=font['hmtx'][src_name]
        adv=max(src_adv+160,760)
        dx=(adv-src_adv)//2
        gname='wojdP%X'%cp
        pen=TTGlyphPen(glyphset)
        pen.addComponent(src_name,(1,0,0,1,dx,0))
        font['glyf'][gname]=pen.glyph()
        font['hmtx'][gname]=(adv,src_lsb+dx)
        wide[cp]=gname;added.append(gname)
    font.setGlyphOrder(base_order+added)
    for table in font['cmap'].tables:
        if table.isUnicode() and table.format==4:
            table.cmap={cp:g for cp,g in wide.items() if cp<0xffff}
    for platform,encoding in ((3,10),(0,4)):
        table=CmapSubtable.newSubtable(12);table.platformID=platform;table.platEncID=encoding;table.language=0;table.cmap=wide
        font['cmap'].tables=[x for x in font['cmap'].tables if (x.platformID,x.platEncID)!=(platform,encoding)]+[table]

def compact(source,output):
    if hashlib.sha256(pathlib.Path(source).read_bytes()).hexdigest()!=SOURCE_SHA256:
        raise ValueError('UI source font differs from the reviewed baseline')
    font=TTFont(source,recalcTimestamp=False)
    if font['head'].unitsPerEm!=BASE_EM:raise ValueError('Unexpected baseline em scale')
    font['head'].unitsPerEm=NEW_EM
    _add_cjk_punctuation(font)
    for record in font['name'].names:
        if record.nameID in (1,3,4,6,16):
            family='WOJD UI Compact'
            record.string=(family.replace(' ','') if record.nameID==6 else family).encode(record.getEncoding())
    font.save(output);font.close()

def main():
    primary=BASE/'FZShengSKSJW_Zhong.ufont'
    compact(SOURCE,primary);data=primary.read_bytes()
    # These 24 existing UI aliases intentionally share one Latin face.
    aliases=[p for p in BASE.glob('*.ufont') if p.name!='WOJD_HV_PlayerName.ufont']
    if len(aliases)!=24:raise ValueError('Unexpected UI font alias set')
    for path in aliases:path.write_bytes(data)
    build(primary,READINGS,BASE/'WOJD_HV_PlayerName.ufont')
    build(primary,READINGS,ROOT/'assets/vi-legacy/WOJD_Legacy_Convert.ufont',
          json.loads(LEGACY_OVERRIDES.read_bytes()),'WOJD Legacy Convert')
    print(f'Built 24 compact UI aliases and both conversion faces; scale={BASE_EM}/{NEW_EM}')

if __name__=='__main__':main()
