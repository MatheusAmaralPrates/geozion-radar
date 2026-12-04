"""Testa as rotas de recorte em PNG da API de dados do Planetary Computer (para o antes e depois no navegador)."""
import json, urllib.request
S = 'https://planetarycomputer.microsoft.com/api/stac/v1/search'
b = [-45.2, -17.4, -45.15, -17.35]
body = json.dumps({'collections': ['sentinel-2-l2a'], 'bbox': b, 'datetime': '2026-07-01/2026-09-30', 'query': {'eo:cloud_cover': {'lt': 5}}, 'limit': 1}).encode()
r = urllib.request.urlopen(urllib.request.Request(S, data=body, headers={'content-type': 'application/json', 'Origin': 'https://geozion.com.br'}), timeout=60)
print('STAC CORS', r.headers.get('access-control-allow-origin'))
it = json.load(r)['features'][0]['id']; print('item', it)
D = 'https://planetarycomputer.microsoft.com/api/data/v1/item'
q = f'collection=sentinel-2-l2a&item={it}&assets=visual&asset_bidx=visual%7C1%2C2%2C3&nodata=0&coord_crs=epsg:4326'
bb = ','.join(map(str, b))
for u in [f'{D}/bbox/{bb}/480x480.png?{q}&dst_crs=epsg:4326', f'{D}/bbox/{bb}/512x512.png?{q}', f'{D}/bbox/{bb}.png?{q}&max_size=512', f'{D}/crop/{bb}.png?{q}&max_size=512', f'{D}/crop/{bb}/512x512.png?{q}', f'{D}/preview.png?{q}&max_size=256']:
    try:
        r = urllib.request.urlopen(urllib.request.Request(u, headers={'Origin': 'https://geozion.com.br'}), timeout=90); d = r.read()
        print('OK', r.status, r.headers.get('content-type'), len(d), r.headers.get('access-control-allow-origin'), u.split('/item/')[1][:40])
    except Exception as e: print('ERR', str(e)[:100], u.split('/item/')[1][:40])
