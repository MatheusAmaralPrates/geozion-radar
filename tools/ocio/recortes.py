"""Monitor de ociosidade (GeoZion) · recortes de antes e depois.

Para os maiores polígonos de alerta e de abandono, busca uma passagem do Sentinel-2 sem nuvem antes
e depois da mudança e grava um recorte em cor natural (asset "visual", 10 m) com o contorno do
polígono. Saída: recortes.json {id: {"antes": {"data", "png"}, "depois": {...}}}, PNG em base64.

uso: python recortes.py --dir ocio/ --max 40
"""
import argparse, base64, io, json, os, datetime as dt, warnings
import numpy as np, rasterio
from rasterio.windows import from_bounds
from rasterio.enums import Resampling
from shapely.geometry import shape
from shapely.ops import transform as stransform
from pyproj import Transformer
from PIL import Image, ImageDraw
import pystac_client, planetary_computer
warnings.filterwarnings('ignore')
p = argparse.ArgumentParser(); p.add_argument('--dir', required=True); p.add_argument('--max', type=int, default=40); a = p.parse_args()
cat = pystac_client.Client.open('https://planetarycomputer.microsoft.com/api/stac/v1', modifier=planetary_computer.sign_inplace)
hoje = dt.date.today()

def cena(bbox, ini, fim):
    its = list(cat.search(collections=['sentinel-2-l2a'], bbox=bbox, datetime=f'{ini}/{fim}', query={'eo:cloud_cover': {'lt': 10}}, max_items=40).items())
    # estação seca (maio a setembro) dá as cenas mais limpas no Cerrado
    its.sort(key=lambda i: (i.properties['eo:cloud_cover'] > 3, -int(i.datetime.month in (5, 6, 7, 8, 9)), i.properties['eo:cloud_cover']))
    return its[0] if its else None

def recorte(item, geom, px=256):
    href = item.assets['visual'].href
    with rasterio.open(href) as s:
        g = stransform(Transformer.from_crs(4326, s.crs, always_xy=True).transform, geom)
        x0, y0, x1, y1 = g.bounds; m = max(x1 - x0, y1 - y0) * 0.35 + 150
        cx, cy, lado = (x0 + x1) / 2, (y0 + y1) / 2, max(x1 - x0, y1 - y0) / 2 + m
        b = (cx - lado, cy - lado, cx + lado, cy + lado)
        w = from_bounds(*b, s.transform)
        rgb = s.read([1, 2, 3], window=w, out_shape=(3, px, px), resampling=Resampling.bilinear, boundless=True, fill_value=0)
    img = Image.fromarray(np.clip(rgb.transpose(1, 2, 0).astype('float32') * 1.25, 0, 255).astype('uint8'))
    d = ImageDraw.Draw(img)
    conv = lambda x, y: ((x - b[0]) / (b[2] - b[0]) * px, (b[3] - y) / (b[3] - b[1]) * px)
    for poly in (getattr(g, 'geoms', None) or [g]):
        d.line([conv(*c) for c in poly.exterior.coords], fill=(255, 214, 64), width=2)
    buf = io.BytesIO(); img.save(buf, 'JPEG', quality=78)
    return base64.b64encode(buf.getvalue()).decode()

def alvos(arq, chave):
    fc = json.load(open(os.path.join(a.dir, arq)))['features']
    fc.sort(key=lambda f: -f['properties']['ha'])
    return [(f, chave) for f in fc[:a.max]]

out = {}
for f, tipo in alvos('alertas.geojson', 'a') + alvos('situacao.geojson', 's'):
    pr = f['properties']; geom = shape(f['geometry']); bbox = list(geom.bounds); fid = pr.get('id')
    if not fid: continue
    try:
        if tipo == 'a':        # alerta: mesmo período do ano anterior x passagem mais recente
            ant = cena(bbox, hoje - dt.timedelta(days=540), hoje - dt.timedelta(days=330))
            dep = cena(bbox, hoje - dt.timedelta(days=150), hoje)
        else:                  # abandono: ano anterior ao início do abandono x passagem mais recente
            d0 = int(pr.get('desde') or 2020)
            ant = cena(bbox, dt.date(d0 - 2, 7, 1), dt.date(d0 - 1, 6, 30))
            dep = cena(bbox, hoje - dt.timedelta(days=240), hoje)
        if not (ant and dep): continue
        out[fid] = {'antes': {'data': ant.datetime.date().isoformat(), 'img': recorte(ant, geom)},
                    'depois': {'data': dep.datetime.date().isoformat(), 'img': recorte(dep, geom)}}
        print(' ', fid, pr['tipo'], pr['ha'], out[fid]['antes']['data'], '->', out[fid]['depois']['data'], flush=True)
    except Exception as e:
        print('  falhou', fid, str(e)[:120], flush=True)
json.dump(out, open(os.path.join(a.dir, 'recortes.json'), 'w'), separators=(',', ':'))
print('recortes', len(out), round(os.path.getsize(os.path.join(a.dir, 'recortes.json')) / 1e6, 2), 'MB')
