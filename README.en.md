[🇧🇷 Português](README.md) · 🇺🇸 English

# Pomar Photos

Your photo library by year, month and day, with albums, favorites, videos and non-destructive editing.

Part of **[Pomar OS](https://github.com/Pomar-OS/pomar-os)**, which brings the Mac way of working to any computer running Ubuntu 24.04, especially old Macs. Development happens in `pomar-os`; this repository is a copy synced on every release, for anyone who wants to study or reuse just this program. The interface is in Brazilian Portuguese (in Pomar OS this app is called **Fotos**).

![Photos](https://raw.githubusercontent.com/Pomar-OS/pomar-os/main/docs/imagens/fotos.webp)

## What it does

- Reads the Imagens (Pictures) folder without copying anything; dates come from EXIF
- Library (Years, Months, Days), Memories, Favorites, Imports, Videos, Screenshots and My Albums
- Edit without touching the original: Light, Color, Black & White, Filters and Crop, with Revert; Export writes a new JPEG
- Recently Deleted for 30 days; import from a camera or USB drive without duplicates
- Fast with thousands of photos: only the visible thumbnails are loaded

## Shortcuts

| Shortcut | What it does |
|---|---|
| ⌘N | new album |
| ⌘⇧I | import |
| ⌘R | rotate |
| ⌘I | info |
| ⌘⌫ | delete |
| ⌘F | search |

## Use

The easiest way is to install the whole of Pomar OS: see the [install guide](https://github.com/Pomar-OS/pomar-os/blob/main/docs/INSTALL.en.md).

To study or run just this program on Ubuntu 24.04 with KDE Plasma 5, the code is in `src/` (with `src/comum/`, the library shared by the apps). Dependencies for each app are listed in step `75-macos.sh` of pomar-os.

The names shown on screen come from the brand package (`src/comum/marca.py`).

## Tests

The `teste_*.py` files run headless (`QT_QPA_PLATFORM=offscreen`) with fake data and services.

## License and authors

GPL-3.0. Created by **Alan Grossi** and **Claude** (Anthropic), 2026.

