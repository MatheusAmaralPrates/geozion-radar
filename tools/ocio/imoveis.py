"""Monitor de ociosidade (GeoZion) · cruzamento com os imóveis do CAR.

Para cada imóvel: área em lavoura e em arbórea perene por ano, situação atual (ociosa, abandonada,
floresta cortada sem replantio, floresta degradada) e alertas dos últimos 12 meses.
Grava imoveis.json (estatística por código do CAR) e imoveis.geojson (contorno simplificado).

uso: python imoveis.py --car car.geojson --dir ocio/
"""
import argparse, json, os, warnings
import numpy as np, rasterio
from rasterio import features
from rasterio.windows import from_bounds, Window
from shapely.geometry import shape, mapping
from shapely.ops import transform as stransform
from pyproj import Transformer
warnings.filterwarnings('ignore')
p = argparse.ArgumentParser(); p.add_argument('--car', required=True); p.add_argument('--dir', required=True); p.add_argument('--aoi'); a = p.parse_args()
to_utm = Transformer.from_crs(4326, 31983, always_xy=True).transform
U_ = rasterio.open(os.path.join(a.dir, 'usos.tif')); S_ = rasterio.open(os.path.join(a.dir, 'situacao.tif'))
anos = json.loads(U_.tags()['anos']); pix = U_.transform.a ** 2 / 1e4
SIT = {1: 'ociosa', 2: 'abandonada', 3: 'silv_pasto', 4: 'silv_regen', 5: 'pasto_regen'}; ALE = {1: 'parou', 2: 'corte_raso', 3: 'retomada'}
car = json.load(open(a.car))['features']
if a.aoi:   # só imóveis dos municípios do piloto (a busca no WFS é pelo retângulo e traz vizinhos)
    cods = {f['properties']['cod'] for f in json.load(open(a.aoi))['municipios']['features']}
    car = [f for f in car if str(f['properties'].get('cod_municipio_ibge', '')) in cods]
    print('imóveis nos municípios do piloto', len(car), flush=True)
cod_k = next(k for k in car[0]['properties'] if 'cod_imovel' in k.lower()) if car else 'cod_imovel'
out, geo = {}, []
for f in car:
    pr = f['properties']; cod = pr.get(cod_k)
    if not cod or not f.get('geometry'): continue
    g = stransform(to_utm, shape(f['geometry'])).buffer(0)
    if g.is_empty: continue
    w = from_bounds(*g.bounds, U_.transform).round_offsets().round_lengths()
    try: w = w.intersection(Window(0, 0, U_.width, U_.height))
    except Exception: continue
    if w.width < 1 or w.height < 1: continue
    tr = U_.window_transform(w)
    m = features.geometry_mask([g], out_shape=(int(w.height), int(w.width)), transform=tr, invert=True, all_touched=False)
    if m.sum() == 0: continue
    u = U_.read(window=w); s = S_.read(window=w)
    hh = lambda q: round(float((q & m).sum() * pix), 1)   # TerraClass: lavoura, silvicultura, pastagem, vegetação secundária
    serie = {str(y): [hh(np.isin(u[i], [12, 13, 14, 15])), hh(u[i] == 9), hh(u[i] == 11), hh(u[i] == 2)] for i, y in enumerate(anos)}
    sit = {SIT[k]: round(float(((s[0] == k) & m).sum() * pix), 1) for k in SIT}
    ale = {ALE[k]: round(float(((s[2] == k) & m).sum() * pix), 1) for k in ALE}
    ds = s[1][(s[0] >= 2) & m]
    out[cod] = {'ha': round(g.area / 1e4, 1), 'ha_decl': pr.get('num_area') or pr.get('area'), 'mun': pr.get('municipio') or pr.get('nom_munici'),
                'status': pr.get('ind_status') or pr.get('status_imovel'), 'serie': serie, 'situacao': {k: v for k, v in sit.items() if v},
                'alertas': {k: v for k, v in ale.items() if v}, 'abandono_desde': int(np.min(ds)) if ds.size else None}
    geo.append({'type': 'Feature', 'properties': {'cod': cod}, 'geometry': mapping(shape(f['geometry']).simplify(0.0003))})
json.dump({'anos': anos, 'campos_serie': ['lavoura_ha', 'silvicultura_ha', 'pastagem_ha', 'veg_secundaria_ha'], 'imoveis': out}, open(os.path.join(a.dir, 'imoveis.json'), 'w'), separators=(',', ':'), ensure_ascii=False)
arred = lambda fc: json.loads(json.dumps(fc), parse_float=lambda x: round(float(x), 5))
json.dump(arred({'type': 'FeatureCollection', 'features': geo}), open(os.path.join(a.dir, 'imoveis.geojson'), 'w'), separators=(',', ':'))
com = sum(1 for v in out.values() if v['situacao'])
print('imóveis', len(out), 'com área ociosa ou abandonada', com)
