# GeminiPetBridge v3 Pixel Protocol Reference

Source of truth pair (always update together):
- Encoder: `wow-addon/GeminiPetBridge/GeminiPetBridge.lua`
- Decoder: `sidecar/vision/wow_bridge.py`

## Geometry & Encoding
- Footprint: `200 × 32` physical pixels at top-left corner (`TOOLTIP` strata), `UPDATE_INTERVAL = 0.25s` (4 Hz).
- Pure binary cells: each R/G/B channel is strictly `0` or `255` (3 bits per cell, LSB first) — immune to Gamma, Night Light, HDR, ICC profiles, and GPU drivers.
- Cell size: `CELL_PX = 4` (4×4 physical pixels per logical cell), `ROW_CELLS = 50` cells per row (200 px wide).
- Row 0: `ROW0_DATA_CELLS = 48` (cells `2..49` = 144 bits = 18 header bytes).
- Rows 1..5: `UTF8_ROWS = 5` (`5 × 50 = 250` cells = 750 bits = 93 bytes: `84` UTF-8 bytes for `zone\tplayer\ttarget\ttot\tspec` + `4` Mythic+ binary bytes + `3` checksum bytes).
- Native StatusBars (Secret-Value compliant): `BAR_W_PX = 100` (1px = 1% on pure black backdrop), `BAR_H_PX = 2`, starting at `bar_start_rows = 5` in decoder.

## Decoder Enum Maps (`wow_bridge.py`)
- `_FLAVOR_MAP`: `1=forever`, `2=retail`, `3=classic`
- `_GROUP_MODE_MAP`: `0=solo`, `1=party_5`, `2=raid`
- `_TARGET_KIND_MAP`: `0=none`, `1=boss`, `2=elite`, `3=rare`, `4=mob`, `5=friendly_npc`, `6=player`
- `_ROLE_MAP`: `0=unknown`, `1=tank`, `2=healer`, `3=damager`
- `_RESOURCE_TYPE_MAP`: `0=mana`, `1=rage`, `2=focus`, `3=energy`, `4=runic_power`, `5=resource`
- `_LOOT_QUALITY_MAP`: `3=藍裝(精良)`, `4=紫裝(史詩)`, `5=橙裝(傳說)`

## Sampling Rule
When cell size >= 3 px, `_sample_cell_rgb` takes the median over the center 25%–75% patch to reject subpixel edge artifacts.
