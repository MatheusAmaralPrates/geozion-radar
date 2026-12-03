"""Monitor de ociosidade (GeoZion) · passo 1: fenologia mensal do Sentinel-2.

Para um ano agrícola (julho do ano anterior a junho do ano informado) ou para a janela móvel
dos últimos 12 meses completos, monta um composto mensal de NDVI (mediana dos dias sem nuvem,
máscara SCL) numa grade de 40 m em UTM 23S e grava um GeoTIFF de 12 bandas (NDVI x 100, int8,
-128 = sem dado).

Fonte: Sentinel-2 L2A (ESA/Copernicus) pelo catálogo STAC do Microsoft Planetary Computer.

uso: python fenologia.py --ano 2022 --aoi aoi.json --saida feno_2022.tif
     python fenologia.py --movel 2026-11 --aoi aoi.json --saida feno_atual.tif
"""
import argparse, json, time, warnings, datetime as dt
import numpy as np

warnings.filterwarnings('ignore')
p = argparse.ArgumentParser()
p.add_argument('--ano', type=int)
p.add_argument('--movel', help='último mês completo da janela móvel, AAAA-MM')
p.add_argument('--aoi', required=True)
p.add_argument('--saida', required=True)
p.add_argument('--res', type=int, default=40)
p.add_argument('--cenas', type=int, default=3, help='máximo de passagens por mês e por tile (as menos nubladas)')
a = p.parse_args()

import pystac_client, planetary_computer, odc.stac, rasterio
from rasterio.transform import from_origin
from pyproj import Transformer

aoi = json.load(open(a.aoi))
W, S, E, N = aoi['bbox']
if a.movel:
    y, m = map(int, a.movel.split('-'))
    fim = dt.date(y, m, 1)
    meses = [(fim.year + (fim.month - 12 + i - 1) // 12, (fim.month - 12 + i - 1) % 12 + 1) for i in range(1, 13)]
else:
    meses = [(a.ano - 1, mm) for mm in range(7, 13)] + [(a.ano, mm) for mm in range(1, 7)]

# grade fixa em UTM 23S, alinhada a múltiplos da resolução (todos os anos caem no mesmo pixel)
tr = Transformer.from_crs(4326, 31983, always_xy=True)
xs, ys = zip(*[tr.transform(x, y) for x, y in [(W, S), (W, N), (E, S), (E, N)]])
x0, x1 = np.floor(min(xs) / a.res) * a.res, np.ceil(max(xs) / a.res) * a.res
y0, y1 = np.floor(min(ys) / a.res) * a.res, np.ceil(max(ys) / a.res) * a.res
from odc.geo.geobox import GeoBox
geobox_kw = dict(geobox=GeoBox.from_bbox((x0, y0, x1, y1), crs='EPSG:31983', resolution=a.res))
largura, altura = int((x1 - x0) / a.res), int((y1 - y0) / a.res)
print(f'grade {largura}x{altura} px de {a.res} m; meses {meses[0]}..{meses[-1]}', flush=True)

cat = pystac_client.Client.open('https://planetarycomputer.microsoft.com/api/stac/v1', modifier=planetary_computer.sign_inplace)
VALIDO = np.array([0, 0, 0, 0, 1, 1, 1, 1, 0, 0, 0, 1, 0], bool)   # SCL: 4 vegetação, 5 solo, 6 água, 7 sem classe, 11 neve(raro)
out = np.full((12, altura, largura), -128, np.int8)
t0 = time.time()
for i, (yy, mm) in enumerate(meses):
    ini = dt.date(yy, mm, 1); fim_m = (dt.date(yy + (mm == 12), mm % 12 + 1, 1) - dt.timedelta(days=1))
    for tentativa in range(4):
        try:
            its = list(cat.search(collections=['sentinel-2-l2a'], bbox=[W, S, E, N], datetime=f'{ini}/{fim_m}',
                                  query={'eo:cloud_cover': {'lt': 70}}).items())
            break
        except Exception as e:
            print('  busca falhou, nova tentativa:', str(e)[:120], flush=True); time.sleep(20 * (tentativa + 1))
    else:
        its = []
    # por tile, fica com as passagens menos nubladas
    por_tile = {}
    for it in its: por_tile.setdefault(it.properties.get('s2:mgrs_tile'), []).append(it)
    its = [x for v in por_tile.values() for x in sorted(v, key=lambda z: z.properties['eo:cloud_cover'])[:a.cenas]]
    if not its:
        print(f'  {yy}-{mm:02d}: sem cenas', flush=True); continue
    for tentativa in range(3):
        try:
            ds = odc.stac.load(its, bands=['B04', 'B08', 'SCL'], groupby='solar_day', chunks={'x': 2048, 'y': 2048},
                               resampling={'SCL': 'nearest', '*': 'average'}, fail_on_error=False, **geobox_kw)
            red = ds.B04.values.astype('float32'); nir = ds.B08.values.astype('float32'); scl = ds.SCL.values
            break
        except Exception as e:
            print('  leitura falhou, nova tentativa:', str(e)[:160], flush=True); time.sleep(30)
    else:
        continue
    scl = np.nan_to_num(scl.astype('float32'), nan=0).astype(np.int16)
    ok = VALIDO[np.clip(scl, 0, 12)] & (red > 0) & (nir > 0)
    # L2A a partir de 2022-01-25 tem deslocamento radiométrico de +1000 (processing baseline 04.00)
    for k, d in enumerate(ds.time.values):
        if np.datetime64(d) >= np.datetime64('2022-01-25'):
            red[k] -= 1000; nir[k] -= 1000
    ndvi = np.where(ok, (nir - red) / np.maximum(nir + red, 1), np.nan)
    with warnings.catch_warnings():
        warnings.simplefilter('ignore'); med = np.nanmedian(ndvi, axis=0)
    out[i] = np.where(np.isfinite(med), np.clip(np.round(med * 100), -100, 100), -128).astype(np.int8)
    print(f'  {yy}-{mm:02d}: {len(its)} cenas, {len(ds.time)} dias, {np.isfinite(med).mean()*100:.0f}% coberto · {time.time()-t0:.0f}s', flush=True)

perfil = dict(driver='GTiff', width=largura, height=altura, count=12, dtype='int8', nodata=-128, crs='EPSG:31983',
              transform=from_origin(x0, y1, a.res, a.res), compress='deflate', predictor=2, tiled=True, blockxsize=512, blockysize=512)
with rasterio.open(a.saida, 'w', **perfil) as d:
    d.write(out)
    d.update_tags(meses=json.dumps([f'{y}-{m:02d}' for y, m in meses]), fonte='Sentinel-2 L2A, Planetary Computer', res=str(a.res))
print('gravado', a.saida, f'{time.time()-t0:.0f}s', flush=True)
