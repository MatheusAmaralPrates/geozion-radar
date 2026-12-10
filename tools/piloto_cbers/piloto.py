"""Piloto: o CBERS-4A WPM fusionado (2 m, INPE, dado aberto) separa copas de laranjeira?
Lê janelas de 3 x 3 km em áreas de citros de SP direto do COG do INPE, grava recortes em PNG
(com e sem os picos detectados) e um resumo em JSON. Nada vai para o site."""
import json, sys, numpy as np, rasterio
from rasterio.windows import from_bounds
from rasterio.warp import transform_bounds
from scipy import ndimage as ndi
from PIL import Image, ImageDraw

STAC = json.load(open(sys.argv[1]))
JAN = {  # nome: (lon, lat) do centro; janelas de 3 km
  'pirangi':      (-48.66, -21.09),
  'monte_azul':   (-48.62, -20.93),
  'vista_alegre': (-48.62, -21.17),
  'itapolis':     (-48.80, -21.60),
  'novo_horiz':   (-49.20, -21.45),
}
def cena(lon, lat):
    best = None
    for f in STAC['features']:
        x0, y0, x1, y1 = f['bbox']
        if x0 + .02 < lon < x1 - .02 and y0 + .02 < lat < y1 - .02:
            if best is None or f['properties']['datetime'] > best['properties']['datetime']: best = f
    return best
def stretch(a):
    lo, hi = np.percentile(a, 2), np.percentile(a, 98)
    return np.clip((a - lo) / max(hi - lo, 1) * 255, 0, 255).astype(np.uint8)
res = {}
for nome, (lon, lat) in JAN.items():
    f = cena(lon, lat)
    if not f: res[nome] = 'sem cena'; continue
    href = f['assets']['tci']['href']; d = .015
    with rasterio.open('/vsicurl/' + href) as src:
        b = transform_bounds('EPSG:4326', src.crs, lon - d, lat - d, lon + d, lat + d)
        w = from_bounds(*b, src.transform)
        a = src.read(window=w, boundless=True).astype('float32')
        px = abs(src.transform.a)
    rgb = np.dstack([stretch(a[i]) for i in range(3)])
    Image.fromarray(rgb).save(f'out/{nome}.png')
    # "verdor" e picos locais (copas = mais verdes/escuras que a entrelinha)
    r, g = a[0], a[1]; v = ndi.gaussian_filter(g - r, 0.7)
    mx = ndi.maximum_filter(v, size=3); pk = (v == mx) & (v > np.percentile(v, 60))
    ys, xs = np.nonzero(pk)
    im = Image.fromarray(rgb).convert('RGB'); dr = ImageDraw.Draw(im)
    for y, x in zip(ys, xs): dr.point((x, y), fill=(255, 0, 0))
    im.save(f'out/{nome}_picos.png')
    # periodicidade: espectro 2D do verdor (fileiras regulares aparecem como picos)
    F = np.abs(np.fft.fftshift(np.fft.fft2(v - v.mean())))
    cy, cx = np.array(F.shape) // 2; F[cy-2:cy+3, cx-2:cx+3] = 0
    iy, ix = np.unravel_index(F.argmax(), F.shape)
    per = 1 / np.hypot((iy - cy) / F.shape[0], (ix - cx) / F.shape[1]) * px
    Image.fromarray(stretch(np.log1p(F))).save(f'out/{nome}_fft.png')
    res[nome] = {'cena': f['id'], 'pixel_m': round(px, 2), 'tam_px': list(a.shape[1:]),
                 'picos_por_ha': round(len(xs) / (a.shape[1] * a.shape[2] * px * px / 1e4), 1),
                 'periodo_dominante_m': round(float(per), 1)}
    print(nome, res[nome], flush=True)
json.dump(res, open('out/resumo.json', 'w'), indent=1, ensure_ascii=False)
