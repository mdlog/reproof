# Brand

The Reproof logo: the R mark above the lowercase wordmark. `reproof-logo-source.webp` is the master
the project was given; every other file here was traced from it with `trace.py` (marching squares on
the grey levels, then Ramer–Douglas–Peucker at 0.3 px), so the shapes match the source to about a
pixel at 1536 × 1024.

| File | Use |
|---|---|
| `reproof-logo.svg`, `reproof-logo-light.svg` | Stacked logo, dark ink for light backgrounds and light ink for dark ones |
| `reproof-mark.svg`, `reproof-mark-light.svg` | The R mark alone |
| `reproof-wordmark.svg`, `reproof-wordmark-light.svg` | The wordmark alone |
| `reproof-icon.svg`, `reproof-icon-{32,180,512}.png` | App icon and favicon: the light mark on a `#0a0d11` rounded square |
| `reproof-logo-1024.png`, `reproof-logo-dark-1024.png` | Square logo for profiles and listings, on white and on `#0a0d11` |

The landing page (`landing/site/`) and the status page (`status/index.html`) inline the mark and
wordmark as an SVG sprite and draw them in `currentColor`; their favicons are `reproof-icon.svg`.

```sh
python3 brand/trace.py brand/reproof-logo-source.webp traced.json   # needs numpy and Pillow
```
