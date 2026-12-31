"""Build the optional download-once HD content pack (artifacts/content-hd/VI_CONTENT_HD.zip).

Separates heavy media (4K login.mp4 MV, 28 4K Loading Screens, PWRD_Logo.mp4,
ultra-zoom World Map LOD 1 30720x24576 BC7 patches, 3D world PBR signboards/
books/scrolls, and extruded 3D calligraphy UStaticMesh replacements) from Core
VI_PATCH.zip / VI_LEGACY.zip so routine localization updates stay lightweight
while users can install HD assets once.
"""
import argparse
import json
import os
import pathlib
import shutil
import tempfile

from build_package import file_index, pack_verified, zip_verified
from catalog_core import digest, write_json

ROOT = pathlib.Path(__file__).resolve().parents[1]
ASSET_MANIFEST_PATH = ROOT / 'resources/content-hd.manifest.json'
MOVIES_MANIFEST_PATH = ROOT / 'resources/movies.manifest.json'
LOADING_MANIFEST_PATH = ROOT / 'resources/loading-screens.manifest.json'
WORLD_ASSETS_MANIFEST_PATH = ROOT / 'resources/world-assets.manifest.json'
CREDITS = (
    'OFL-Noto-Sans.txt',
    'OFL-Charm.txt',
    'OFL-CormorantUpright.txt',
    'OFL-WaterBrush.txt',
    'MIT-HanViet-PhongPhan.txt',
    'Unicode-LICENSE.txt',
)


def expected_pak_paths():
    expected = set()
    if LOADING_MANIFEST_PATH.is_file():
        data = json.loads(LOADING_MANIFEST_PATH.read_bytes())
        expected |= {entry['pak_path'] for entry in data['screens']}
    if MOVIES_MANIFEST_PATH.is_file():
        data = json.loads(MOVIES_MANIFEST_PATH.read_bytes())
        expected |= {entry['pak_path'] for entry in data['movies']}
    if WORLD_ASSETS_MANIFEST_PATH.is_file():
        data = json.loads(WORLD_ASSETS_MANIFEST_PATH.read_bytes())
        expected |= {entry['pak_path'] for entry in data['assets']}
    return expected


def main():
    parser = argparse.ArgumentParser(description='Build optional VI_CONTENT_HD.zip pack')
    parser.add_argument('--repak', required=True, type=pathlib.Path)
    parser.add_argument('--source', type=pathlib.Path, default=ROOT / 'work/content-hd')
    parser.add_argument('--out', type=pathlib.Path, default=ROOT / 'artifacts/content-hd')
    parser.add_argument('--revision', default=os.environ.get('GITHUB_SHA', 'local-unpublished'))
    parser.add_argument('--refresh-manifest', action='store_true')
    args = parser.parse_args()

    repak = args.repak.resolve()
    source = args.source.resolve()
    pak_src = source / 'pak'
    loose_src = source / 'loose'
    if not pak_src.is_dir():
        raise ValueError(f'Missing HD PAK source directory: {pak_src}')
    if not loose_src.is_dir():
        raise ValueError(f'Missing HD loose source directory: {loose_src}')

    pak_index = file_index(pak_src)
    expected_pak = expected_pak_paths()
    if expected_pak and set(pak_index) != expected_pak:
        missing = sorted(expected_pak - set(pak_index))
        extra = sorted(set(pak_index) - expected_pak)
        raise ValueError(f'HD PAK source differs from content manifests: missing={missing} extra={extra}')
    if any(p.endswith('.locres') for p in pak_index):
        raise ValueError('HD content pack must never include .locres files')

    loose_index = file_index(loose_src)
    required_loose = {'PWRD_Logo.mp4', 'worldmap-tiles.bin', 'worldmap-tiles.json'}
    if not required_loose.issubset(loose_index):
        raise ValueError(f'Missing HD loose files: {sorted(required_loose - set(loose_index))}')
    tiles_meta = json.loads((loose_src / 'worldmap-tiles.json').read_bytes())
    if int(tiles_meta.get('format_version', 0)) != 3:
        raise ValueError('HD worldmap-tiles.json must use format_version 3')
    if any(int(t.get('lod', -1)) != 1 for t in tiles_meta.get('tiles', [])):
        raise ValueError('HD worldmap-tiles.json must contain only LOD 1 tiles')
    if tiles_meta.get('bundle_sha256') != loose_index['worldmap-tiles.bin']['sha256']:
        raise ValueError('HD worldmap-tiles.bin SHA-256 mismatch with metadata')

    if args.refresh_manifest:
        write_json(ASSET_MANIFEST_PATH, dict(
            format_version=1,
            owner='wojd-localization',
            variant='content-hd',
            pak_files=pak_index,
            loose_files=loose_index,
            worldmap_lod1_tiles=len(tiles_meta.get('tiles', [])),
        ))
    elif ASSET_MANIFEST_PATH.is_file():
        pinned = json.loads(ASSET_MANIFEST_PATH.read_bytes())
        if pinned.get('pak_files') != pak_index or pinned.get('loose_files') != loose_index:
            raise ValueError('HD source differs from resources/content-hd.manifest.json; pass --refresh-manifest after intentional updates')

    args.out.mkdir(parents=True, exist_ok=True)
    parent = ROOT / 'work/package-stage'
    parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='content-hd-', dir=parent) as tmp:
        stage = pathlib.Path(tmp)
        payload = stage / 'payload'
        payload.mkdir()

        hd_pak = payload / 'zz_WOJD_CONTENT_HD_P.pak'
        packed_index = pack_verified(repak, pak_src, hd_pak)
        for name in sorted(required_loose):
            shutil.copyfile(loose_src / name, payload / name)

        for name in ('Install-ContentHD.ps1', 'Apply-LooseArtwork.ps1', 'install-hd.bat', 'verify-hd.bat', 'uninstall-hd.bat', 'README-HD.txt'):
            shutil.copyfile(ROOT / 'distribution' / name, stage / name)
        shutil.copyfile(ROOT / 'LICENSE', stage / 'LICENSE')
        shutil.copyfile(ROOT / 'docs/font-credits.txt', stage / 'Font-CREDITS.txt')
        for credit in CREDITS:
            shutil.copyfile(ROOT / 'docs' / credit, stage / credit)

        files = [dict(path=name, **pin) for name, pin in file_index(stage).items()]
        release_id = 'WOJD-CONTENT-HD-' + args.revision[:16]
        manifest = dict(
            format_version=1,
            owner='wojd-localization',
            variant='content-hd',
            release_id=release_id,
            source_revision=args.revision,
            pak_file='zz_WOJD_CONTENT_HD_P.pak',
            worldmap_lod1_tiles=len(tiles_meta.get('tiles', [])),
            files=files,
        )
        write_json(stage / 'manifest-hd.json', manifest)

        archive = args.out / 'VI_CONTENT_HD.zip'
        zip_verified(stage, archive)
        archive_sha = digest(archive)
        archive_bytes = archive.stat().st_size

    report = dict(
        format_version=1,
        owner='wojd-localization',
        variant='content-hd',
        file='VI_CONTENT_HD.zip',
        bytes=archive_bytes,
        sha256=archive_sha,
        source_revision=args.revision,
        release_id=release_id,
        pak_file_count=len(packed_index),
        worldmap_lod1_tiles=len(tiles_meta.get('tiles', [])),
        rolling_tag='content-hd-latest',
    )
    write_json(args.out / 'vi-content-hd.json', report)
    (args.out / 'VI_CONTENT_HD.sha256').write_text(f'{archive_sha}  VI_CONTENT_HD.zip\n', encoding='ascii')
    print(json.dumps(report, indent=2))


if __name__ == '__main__':
    main()
