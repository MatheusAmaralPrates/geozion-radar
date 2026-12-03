"""Calibração: sorteia pixels, junta o perfil mensal de NDVI de cada ano com a classe do
Impact Observatory LULC (10 m, anual, Planetary Computer) e grava um CSV pequeno."""
import glob, json, re, sys, numpy as np, rasterio, pystac_client, planetary_computer
from rasterio.warp import transform as wtr
d, saida, n = sys.argv[1], sys.argv[2], int(sys.argv[3])
arqs = {int(m.group(1)): f for f in glob.glob(d + '/**/feno_*.tif', recursive=True) if (m := re.search(r'feno_(\d{4})\.tif$', f))}
ref = rasterio.open(arqs[min(arqs)]); H, W = ref.height, ref.width
rng = np.random.default_rng(7); rr, cc = rng.integers(0, H, n), rng.integers(0, W, n)
xs, ys = rasterio.transform.xy(ref.transform, rr, cc); lon, lat = wtr(ref.crs, 'EPSG:4326', xs, ys)
cat = pystac_client.Client.open('https://planetarycomputer.microsoft.com/api/stac/v1', modifier=planetary_computer.sign_inplace)
lab = {}
for y in range(2019, 2024):
    its = list(cat.search(collections=['io-lulc-annual-v02'], bbox=[min(lon), min(lat), max(lon), max(lat)], datetime=f'{y}').items())
    v = np.zeros(n, np.uint8)
    for it in its:
        with rasterio.open(it.assets['data'].href) as s:
            px, py = wtr('EPSG:4326', s.crs, lon, lat)
            vals = np.array([x[0] for x in s.sample(zip(px, py))]); b = s.bounds
            ok = (np.array(px) >= b.left) & (np.array(px) <= b.right) & (np.array(py) >= b.bottom) & (np.array(py) <= b.top)
            v[ok & (v == 0)] = vals[ok & (v == 0)]
    lab[y] = v; print('io', y, len(its), np.bincount(v, minlength=12).tolist(), flush=True)
with open(saida, 'w') as o:
    o.write('i,lon,lat,ano,io,' + ','.join(f'm{k}' for k in range(12)) + '\n')
    for y, f in sorted(arqs.items()):
        with rasterio.open(f) as s: a = s.read()[:, rr, cc]
        for i in range(n):
            o.write(f'{i},{lon[i]:.5f},{lat[i]:.5f},{y},{lab.get(y, lab.get(y - 1, np.zeros(n, int)))[i] if y <= 2024 else ""},' + ','.join(str(int(x)) for x in a[:, i]) + '\n')
print('ok', saida)
