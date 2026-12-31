# Project work

- Use the Git repository and CI as the release authority. Do not treat local artifacts as a hosted release.
- Player packages contain only optimized native runtime (CAPTURE=0, SELFTEST=0); dump/test DLLs remain development targets. Build native binaries from source.
- Preserve exact source, targets, markup, placeholders, numeric meaning and newline/escape depth. Reuse by literal source is not semantic approval or proof of runtime origin.
- Quality evidence binds both source and target. Keep unreviewed/draft/source_reviewed/client_verified distinct. Structural or native fixtures do not certify translation meaning or universal UI fit.
- Keep both exact locres route bindings, all current FormatString templates and the approved UI/HUD payload manifests synchronized with reviewed changes. Preserve the two PAK priorities.
- For authorized parallel editorial/review work, use disjoint immutable batches and an independent reviewer. Only the coordinator imports approved catalog subsets and builds packages.
- Preserve unrelated user changes. Never commit raw captures, account/chat logs, credentials or original game DLL/EXE/.data. Keep work and build outputs ignored; use D: for local scratch in the current workspace.
- Do not launch/login/kill the game unattended. Install only while the user has closed it. Never inspect the protected game process with external debugging tools.
- Run the relevant checks in .github/workflows/build.yml. Review source and staged files before committing; publication requires the user's release authorization.
- Keep lightweight core updates (`VI_PATCH.zip` / `VI_LEGACY.zip`) decoupled from download-once heavy media (`VI_CONTENT_HD.zip`: movies, loading artwork, World Map LOD 1 tiles, localized 3D world PBR assets). Keep `assets/vi-base` and `assets/vi-hud` synchronized (`python scripts/sync_ui_textures.py --verify`) and clean stale `work/package-stage` directories before `repak` verification.
- Before modifying any shared texture atlas or 3D world sign, parse all referencing `MaterialInstanceConstant` sub-UV clamp/viewport windows (such as `MI_BG_Decal_Label`) and UI `DataTable` `SlateBrush.UVRegion` boxes to enforce zero cross-tile bleed, and compute `UStaticMesh` LOD0 3D UV0 Jacobians (`dPos/dU`, `dPos/dV` vs outward normal) for exact `0/90/180/270` degree rotation, mirror (`det < 0`), and multi-panel reading order.
- Whenever embossed or carved `_BC` text changes, check `MaterialInstance` exclusivity for companion `_N` and `_RHAM`/`_RMEA` maps: flatten stale CJK relief and synthesize matching relief only on exclusive companions (restricting prop edits to modified bounding boxes), dilate RGB into `alpha=0` borders before full-mip BCn encoding, and preserve `RHAM` Ambient Occlusion (`B >= 200` across mips `0..5` on 3/4-channel formats).
- Keep compact UI fonts, player-name fonts, and Wwise login soundbank HIRC stop-before-play transitions synchronized when typography or login video subtitle timing changes.
