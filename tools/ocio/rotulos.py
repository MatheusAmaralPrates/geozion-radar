"""Monitor de ociosidade (GeoZion) · rótulos de treino.

Baixa o mapa anual de cobertura da terra do Impact Observatory (io-lulc-annual-v02, 10 m, CC BY 4.0,
Planetary Computer) na mesma grade de 40 m dos compostos (moda dos pixels) e grava io_<ano>.tif.
Classes usadas: 1 água, 2 árvores, 5 lavoura, 11 campo/pasto; o resto vira 0.

uso: python rotulos.py --ref feno_2022.tif --saida rotulos/ --anos 2018-2023
"""
import argparse, os, numpy as np, rasterio, pystac_client, planetary_computer, odc.stac
from odc.geo.geobox import GeoBox
from odc.geo import CRS
p = argparse.ArgumentParser(); p.add_argument('--ref', required=True); p.add_argument('--saida', required=True); p.add_argument('--anos', default='2018-2023')
a = p.parse_args(); os.makedirs(a.saida, exist_ok=True)
with rasterio.open(a.ref) as r: prof = r.profile; gb = GeoBox((r.height, r.width), r.transform, CRS(r.crs.to_wkt()))
cat = pystac_client.Client.open('https://planetarycomputer.microsoft.com/api/stac/v1', modifier=planetary_computer.sign_inplace)
bbox = list(gb.geographic_extent.boundingbox)
a0, a1 = map(int, a.anos.split('-'))
for y in range(a0, a1 + 1):
    its = list(cat.search(collections=['io-lulc-annual-v02'], bbox=bbox, datetime=str(y)).items())
    if not its: print('sem', y); continue
    ds = odc.stac.load(its, bands=['data'], geobox=gb, resampling='mode', groupby='solar_day', chunks={'x': 2048, 'y': 2048})
    v = ds.data.max('time').values.astype(np.uint8)
    v[~np.isin(v, [1, 2, 5, 11])] = 0
    pr = dict(prof); pr.update(count=1, dtype='uint8', nodata=0, compress='deflate', predictor=1)
    with rasterio.open(os.path.join(a.saida, f'io_{y}.tif'), 'w', **pr) as d: d.write(v, 1)
    print('io', y, len(its), {k: int((v == k).sum()) for k in (1, 2, 5, 11)}, flush=True)
