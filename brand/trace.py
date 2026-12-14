"""Trace a black-on-white logo into SVG paths (marching squares on the grey levels, then RDP)."""
import json, sys
import numpy as np
from PIL import Image

src, out = sys.argv[1], sys.argv[2]
g = np.asarray(Image.open(src).convert("L"), dtype=np.float64) / 255.0
ink = np.pad(1.0 - g, 2, constant_values=0.0)            # 1 = black; pad so every contour closes
H, W = ink.shape
lv = 0.5
b = ink > lv
case = (b[:-1, :-1].astype(int) << 3) | (b[:-1, 1:].astype(int) << 2) | (b[1:, 1:].astype(int) << 1) | b[1:, :-1].astype(int)
cells = np.argwhere((case != 0) & (case != 15))

def interp(a, c):
    return 0.5 if a == c else (lv - a) / (c - a)

def pt(key):
    t, i, j = key
    if t == "h":   # between (i,j) and (i,j+1)
        return (j + interp(ink[i, j], ink[i, j + 1]), i)
    return (j, i + interp(ink[i, j], ink[i + 1, j]))   # 'v': between (i,j) and (i+1,j)

adj = {}
def link(a, c):
    adj.setdefault(a, []).append(c); adj.setdefault(c, []).append(a)

for i, j in cells:
    k = case[i, j]
    T, R, B, L = ("h", i, j), ("v", i, j + 1), ("h", i + 1, j), ("v", i, j)
    segs = {1: [(L, B)], 2: [(B, R)], 3: [(L, R)], 4: [(T, R)], 6: [(T, B)], 7: [(T, L)], 8: [(T, L)],
            9: [(T, B)], 11: [(T, R)], 12: [(L, R)], 13: [(B, R)], 14: [(L, B)]}
    if k in (5, 10):
        centre = (ink[i, j] + ink[i, j + 1] + ink[i + 1, j + 1] + ink[i + 1, j]) / 4 > lv
        if k == 5:
            s = [(T, L), (B, R)] if not centre else [(T, R), (L, B)]
        else:
            s = [(T, R), (L, B)] if not centre else [(T, L), (B, R)]
    else:
        s = segs[k]
    for a, c in s:
        link(a, c)

loops, seen = [], set()
for start in adj:
    if start in seen:
        continue
    loop, prev, cur = [start], None, start
    seen.add(start)
    while True:
        nxt = [n for n in adj[cur] if n != prev]
        n = nxt[0] if nxt else None
        if n is None or n == start:
            break
        if n in seen:
            break
        loop.append(n); seen.add(n); prev, cur = cur, n
    if len(loop) > 8:
        loops.append(np.array([pt(k) for k in loop]) - 2.0)   # undo the padding

def rdp(p, eps):
    if len(p) < 3:
        return p
    a, c = p[0], p[-1]
    d = c - a
    n = np.hypot(*d)
    dist = np.abs(np.cross(d, p - a)) / n if n else np.hypot(*(p - a).T)
    k = int(np.argmax(dist))
    if dist[k] > eps:
        return np.vstack([rdp(p[:k + 1], eps)[:-1], rdp(p[k:], eps)])
    return np.array([a, c])

def simplify(loop, eps=0.3):
    far = int(np.argmax(np.hypot(*(loop - loop[0]).T)))
    a = rdp(np.vstack([loop[:far + 1]]), eps)
    c = rdp(np.vstack([loop[far:], loop[:1]]), eps)
    return np.vstack([a[:-1], c[:-1]])

res = []
for lp in loops:
    s = simplify(lp)
    x0, y0 = s.min(0); x1, y1 = s.max(0)
    res.append({"pts": s.round(2).tolist(), "bbox": [float(x0), float(y0), float(x1), float(y1)]})
json.dump({"w": W - 4, "h": H - 4, "loops": res}, open(out, "w"))
print(len(res), "loops,", sum(len(r["pts"]) for r in res), "points")
for r in res:
    print([round(v) for v in r["bbox"]], len(r["pts"]))
