"""Synthetic coexistence tests for Core VI_PATCH + optional VI_CONTENT_HD."""
import hashlib
import json
import os
import pathlib
import struct
import subprocess
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
DIST = ROOT / 'distribution'
POWERSHELL = str(pathlib.Path(os.environ.get('SystemRoot', r'C:\Windows')) / 'System32/WindowsPowerShell/v1.0/powershell.exe')
TILE_BYTES = 262292
DDS_HDR = 148


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def pe(dll: bool, marker: bytes = b'') -> bytes:
    buf = bytearray(256) + marker
    struct.pack_into('<H', buf, 0, 0x5A4D)
    struct.pack_into('<I', buf, 0x3C, 64)
    struct.pack_into('<IHH', buf, 64, 0x4550, 0x8664, 0)
    struct.pack_into('<H', buf, 86, 0x2000 if dll else 0)
    struct.pack_into('<H', buf, 88, 0x20B)
    return bytes(buf)


def write(path: pathlib.Path, data: bytes | str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data if isinstance(data, (bytes, bytearray)) else data.encode('utf-8'))


def make_tile(fill: int) -> bytes:
    buf = bytearray(TILE_BYTES)
    buf[:4] = b'DDS '
    for i in range(DDS_HDR, TILE_BYTES):
        buf[i] = (fill + i) & 0xFF
    return bytes(buf)


def make_rect_bundle(stock: bytes, patched: bytes, rect: list[int]):
    bx0, by0, bx1, by1 = rect
    row_bytes = (bx1 - bx0) * 16
    span = bytearray()
    for by in range(by0, by1):
        off = DDS_HDR + by * 128 * 16 + bx0 * 16
        span.extend(patched[off:off + row_bytes])
    return bytes(span)


def run_ps(script: pathlib.Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [POWERSHELL, '-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', str(script), *args],
        capture_output=True,
        text=True,
        encoding='utf-8',
        errors='replace',
        timeout=60,
    )


@unittest.skipUnless(os.name == 'nt', 'Windows PowerShell 5.1 fixture')
class ContentHDCoexistenceTests(unittest.TestCase):
    def _build_fixture(self, root: pathlib.Path):
        game = root / 'Game'
        client = game / 'ZhuxianClient'
        binp = client / 'Binaries/Win64'
        pak = client / 'Content/Paks'
        vendor = game / 'Engine/Binaries/ThirdParty/DbgHelp/dbghelp.dll'
        write(binp / 'ZhuxianClient-Win64-Shipping.exe', pe(False, b'EXE'))
        write(vendor, pe(True, b'VENDOR'))
        write(pak / 'pakchunk0-Windows.pak', b'stock-pak')

        orig_video = b'orig-pwrd-logo'
        hd_video = b'vi-hd-pwrd-logo'
        write(client / 'Content/Movies/PWRD_Logo.mp4', orig_video)

        stock_core_tile = make_tile(10)
        patched_core_tile = bytearray(stock_core_tile)
        patched_core_tile[DDS_HDR:DDS_HDR + 64] = b'\xAA' * 64
        patched_core_tile = bytes(patched_core_tile)

        stock_hd_tile = make_tile(90)
        patched_hd_tile = bytearray(stock_hd_tile)
        patched_hd_tile[DDS_HDR:DDS_HDR + 64] = b'\xDD' * 64
        patched_hd_tile = bytes(patched_hd_tile)

        write(client / 'gamedata/mapdata/map.tilesdata', stock_core_tile + stock_hd_tile)

        # Build Core package fixture
        core_pkg = root / 'core-pkg'
        for name in ('Installer.ps1', 'Apply-LooseArtwork.ps1', 'install.bat', 'verify.bat', 'uninstall.bat', 'rollback.bat'):
            write(core_pkg / name, (DIST / name).read_bytes())
        for name in ('README.txt', 'LICENSE', 'MinHook-LICENSE.txt', 'Archive-Session.ps1'):
            write(core_pkg / name, f'fixture {name}\n')
        write(core_pkg / 'payload/dbghelp.dll', pe(True, b'PROXY'))
        write(core_pkg / 'payload/catalog.bin', b'catalog-v1')
        write(core_pkg / 'payload/zz_WOJD_LOCALIZATION_P.pak', b'core-loc-v1')
        write(core_pkg / 'payload/zz_WOJD_HUD_S2_1_P.pak', b'core-hud-v1')
        core_rect = [0, 0, 4, 1]
        core_span = make_rect_bundle(stock_core_tile, patched_core_tile, core_rect)
        write(core_pkg / 'payload/worldmap-tiles.bin', core_span)
        write(core_pkg / 'payload/worldmap-tiles.json', json.dumps(dict(
            format_version=3,
            tile_bytes=TILE_BYTES,
            bundle_file='worldmap-tiles.bin',
            bundle_bytes=len(core_span),
            bundle_sha256=sha(core_span),
            tiles=[dict(
                file='gamedata/mapdata/map.tilesdata',
                lod=12,
                tx=0,
                ty=0,
                offset=0,
                bytes=TILE_BYTES,
                source_sha256=sha(stock_core_tile),
                patched_sha256=sha(patched_core_tile),
                rect=core_rect,
                bundle_offset=0,
            )],
        )))
        self._sign_core(core_pkg, vendor, 'CORE-V1')

        # Build HD package fixture
        hd_pkg = root / 'hd-pkg'
        for name in ('Install-ContentHD.ps1', 'Apply-LooseArtwork.ps1', 'install-hd.bat', 'verify-hd.bat', 'uninstall-hd.bat', 'README-HD.txt'):
            write(hd_pkg / name, (DIST / name).read_bytes())
        write(hd_pkg / 'LICENSE', b'fixture license\n')
        write(hd_pkg / 'payload/zz_WOJD_CONTENT_HD_P.pak', b'hd-pak-v1')
        write(hd_pkg / 'payload/PWRD_Logo.mp4', hd_video)
        hd_rect = [0, 0, 4, 1]
        hd_span = make_rect_bundle(stock_hd_tile, patched_hd_tile, hd_rect)
        write(hd_pkg / 'payload/worldmap-tiles.bin', hd_span)
        write(hd_pkg / 'payload/worldmap-tiles.json', json.dumps(dict(
            format_version=3,
            tile_bytes=TILE_BYTES,
            bundle_file='worldmap-tiles.bin',
            bundle_bytes=len(hd_span),
            bundle_sha256=sha(hd_span),
            tiles=[dict(
                file='gamedata/mapdata/map.tilesdata',
                lod=1,
                tx=0,
                ty=0,
                offset=TILE_BYTES,
                bytes=TILE_BYTES,
                source_sha256=sha(stock_hd_tile),
                patched_sha256=sha(patched_hd_tile),
                rect=hd_rect,
                bundle_offset=0,
            )],
        )))
        hd_files = []
        for p in sorted(hd_pkg.rglob('*')):
            if p.is_file() and p.name != 'manifest-hd.json':
                b = p.read_bytes()
                hd_files.append(dict(path=p.relative_to(hd_pkg).as_posix(), bytes=len(b), sha256=sha(b)))
        write(hd_pkg / 'manifest-hd.json', json.dumps(dict(
            format_version=1,
            owner='wojd-localization',
            variant='content-hd',
            release_id='HD-V1',
            source_revision='fixture',
            files=hd_files,
        )))
        return dict(
            game=game,
            client=client,
            bin=binp,
            pak=pak,
            vendor=vendor,
            core_pkg=core_pkg,
            hd_pkg=hd_pkg,
            orig_video=orig_video,
            hd_video=hd_video,
            stock_core=stock_core_tile,
            patched_core=patched_core_tile,
            stock_hd=stock_hd_tile,
            patched_hd=patched_hd_tile,
        )

    def _sign_core(self, core_pkg: pathlib.Path, vendor: pathlib.Path, release_id: str) -> None:
        files = []
        for p in sorted(core_pkg.rglob('*')):
            if p.is_file() and p.name != 'manifest.json':
                b = p.read_bytes()
                files.append(dict(path=p.relative_to(core_pkg).as_posix(), bytes=len(b), sha256=sha(b)))
        vb = vendor.read_bytes()
        write(core_pkg / 'manifest.json', json.dumps(dict(
            format_version=2,
            owner='wojd-localization',
            profile='runtime',
            supported_profiles=['runtime'],
            release_id=release_id,
            source_revision='fixture',
            vendor_dbghelp=dict(bytes=len(vb), sha256=sha(vb)),
            accepted_legacy_installations=[],
            files=files,
        )))

    def test_hd_requires_core_then_survives_core_update_and_uninstall(self):
        with tempfile.TemporaryDirectory(dir=ROOT / 'work') as td:
            fx = self._build_fixture(pathlib.Path(td))
            tiles_path = fx['client'] / 'gamedata/mapdata/map.tilesdata'
            video_path = fx['client'] / 'Content/Movies/PWRD_Logo.mp4'

            # Installing HD before Core must refuse without creating Binaries/Win64/wojd.
            res = run_ps(fx['hd_pkg'] / 'Install-ContentHD.ps1', '-Action', 'Install', '-GameRoot', str(fx['game']))
            self.assertNotEqual(res.returncode, 0, res.stdout + res.stderr)
            self.assertFalse((fx['bin'] / 'wojd').exists())

            # Install Core -> Install HD -> Verify HD
            res = run_ps(fx['core_pkg'] / 'Installer.ps1', '-Action', 'Install', '-GameRoot', str(fx['game']), '-Profile', 'runtime')
            self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
            res = run_ps(fx['hd_pkg'] / 'Install-ContentHD.ps1', '-Action', 'Install', '-GameRoot', str(fx['game']))
            self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
            res = run_ps(fx['hd_pkg'] / 'Install-ContentHD.ps1', '-Action', 'Verify', '-GameRoot', str(fx['game']))
            self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
            self.assertEqual(video_path.read_bytes(), fx['hd_video'])
            self.assertEqual(tiles_path.read_bytes(), fx['patched_core'] + fx['patched_hd'])

            # Update Core to CORE-V2 -> HD PAK, video, and LOD 1 tile stay intact.
            write(fx['core_pkg'] / 'payload/zz_WOJD_LOCALIZATION_P.pak', b'core-loc-v2')
            self._sign_core(fx['core_pkg'], fx['vendor'], 'CORE-V2')
            res = run_ps(fx['core_pkg'] / 'Installer.ps1', '-Action', 'Install', '-GameRoot', str(fx['game']), '-Profile', 'runtime')
            self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
            res = run_ps(fx['core_pkg'] / 'Installer.ps1', '-Action', 'Verify', '-GameRoot', str(fx['game']))
            self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
            res = run_ps(fx['hd_pkg'] / 'Install-ContentHD.ps1', '-Action', 'Verify', '-GameRoot', str(fx['game']))
            self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
            self.assertEqual((fx['pak'] / 'zz_WOJD_CONTENT_HD_P.pak').read_bytes(), b'hd-pak-v1')
            self.assertEqual(video_path.read_bytes(), fx['hd_video'])
            self.assertEqual(tiles_path.read_bytes(), fx['patched_core'] + fx['patched_hd'])

            # Uninstall Core -> must NOT revert HD PWRD_Logo.mp4 or HD LOD 1 tile.
            res = run_ps(fx['core_pkg'] / 'Installer.ps1', '-Action', 'Uninstall', '-GameRoot', str(fx['game']))
            self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
            self.assertEqual(video_path.read_bytes(), fx['hd_video'])
            self.assertEqual(tiles_path.read_bytes(), fx['stock_core'] + fx['patched_hd'])
            self.assertTrue((fx['pak'] / 'zz_WOJD_CONTENT_HD_P.pak').is_file())

            # Re-install Core -> Uninstall HD -> restores PWRD_Logo & LOD 1, keeps Core LOD 12 & PAKs.
            res = run_ps(fx['core_pkg'] / 'Installer.ps1', '-Action', 'Install', '-GameRoot', str(fx['game']), '-Profile', 'runtime')
            self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
            res = run_ps(fx['hd_pkg'] / 'Install-ContentHD.ps1', '-Action', 'Uninstall', '-GameRoot', str(fx['game']))
            self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
            self.assertFalse((fx['pak'] / 'zz_WOJD_CONTENT_HD_P.pak').exists())
            self.assertEqual(video_path.read_bytes(), fx['orig_video'])
            self.assertEqual(tiles_path.read_bytes(), fx['patched_core'] + fx['stock_hd'])
            self.assertTrue((fx['pak'] / 'zz_WOJD_LOCALIZATION_P.pak').is_file())


if __name__ == '__main__':
    unittest.main()
