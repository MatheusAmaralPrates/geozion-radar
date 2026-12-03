"""Sonda as fontes do monitor de ociosidade: MapBiomas (COG), Sentinel-2 L2A (STAC) e CAR (WFS)."""
import json, time, urllib.request, sys
def head(u, extra=None):
    try:
        r = urllib.request.urlopen(urllib.request.Request(u, method='HEAD', headers=extra or {}), timeout=30)
        return r.status, r.headers.get('content-length'), r.headers.get('content-type')
    except Exception as e: return 'ERR', str(e)[:120], None
B = 'https://storage.googleapis.com/mapbiomas-public/initiatives/brasil'
for u in [f'{B}/collection_10/lulc/coverage/brazil_coverage_2024.tif', f'{B}/collection_10/lulc/transitions/brazil_transitions_2018_2024.tif', f'{B}/collection_10/lulc/secondary_vegetation/brazil_secondary_vegetation_age_2024.tif', f'{B}/collection_10/lulc/coverage/brasil_coverage_2024.tif', f'{B}/collection_10/lclu/coverage/brasil_coverage_2024.tif',
          f'{B}/collection_9/lclu/coverage/brasil_coverage_2023.tif', f'{B}/collection_10_1/lulc/coverage/brasil_coverage_2024.tif',
          f'{B}/collection_10/lulc/transitions/brasil_transitions_2018_2024.tif']:
    print('MB', head(u), u)
try:
    import rasterio
    for u in [f'{B}/collection_10/lulc/coverage/brazil_coverage_2024.tif', f'{B}/collection_10/lulc/coverage/brazil_coverage_2016.tif']:
        try:
            with rasterio.open('/vsicurl/' + u) as s:
                print('COG', u.split('/')[-1], s.crs, s.res, s.shape, s.block_shapes[:1], s.overviews(1)[:4], s.profile.get('compress'))
                t = time.time()
                from rasterio.windows import from_bounds
                w = from_bounds(-45.6, -17.6, -44.9, -17.0, s.transform)
                a = s.read(1, window=w); import numpy as np
                v, c = np.unique(a, return_counts=True); print('  janela Buritizeiro', a.shape, round(time.time()-t,1), 's', dict(zip(v.tolist(), c.tolist())))
        except Exception as e: print('COG ERR', u.split('/')[-1], str(e)[:200])
except ImportError: print('sem rasterio')
# Sentinel-2
for api in ['https://planetarycomputer.microsoft.com/api/stac/v1/search']:
    try:
        body = json.dumps({'collections': ['sentinel-2-l2a'], 'bbox': [-45.6, -17.6, -44.9, -17.0], 'datetime': '2026-10-01/2026-11-30', 'limit': 3}).encode()
        r = json.load(urllib.request.urlopen(urllib.request.Request(api, data=body, headers={'content-type': 'application/json'}), timeout=60))
        f = r['features']; print('S2', api.split('/')[2], len(f), [x['id'] for x in f], list(f[0]['assets'])[:14] if f else '')
        if f and 'element84' in api: print('  B04', f[0]['assets']['red']['href'] if 'red' in f[0]['assets'] else f[0]['assets'].get('B04', {}).get('href'))
    except Exception as e: print('S2 ERR', api, str(e)[:200])
# CAR
for u in ['https://geoserver.car.gov.br/geoserver/sicar/wfs?service=WFS&version=2.0.0&request=GetCapabilities',
          'https://geoserver.car.gov.br/geoserver/ows?service=WFS&request=GetCapabilities',
          'https://consultapublica.car.gov.br/publico/imoveis/index']:
    try:
        r = urllib.request.urlopen(u, timeout=40); t = r.read(4000).decode('utf8', 'ignore')
        print('CAR', r.status, u, t[:300].replace('\n', ' '))
        import re; print('  camadas', re.findall(r'<(?:wfs:)?Name>([^<]+)<', t)[:20])
    except Exception as e: print('CAR ERR', u, str(e)[:160])

import subprocess
for u in ['https://geoserver.car.gov.br/geoserver/sicar/wfs?service=WFS&version=2.0.0&request=GetCapabilities']:
    r = subprocess.run(['curl', '-sS', '-m', '40', '-o', '/tmp/cap.xml', '-w', '%{http_code} %{ssl_verify_result}', u], capture_output=True, text=True)
    print('CAR curl', r.stdout, r.stderr[:200])
    try:
        t = open('/tmp/cap.xml', encoding='utf8', errors='ignore').read(); import re
        print('  camadas', [x for x in re.findall(r'<(?:wfs:)?Name>([^<]+)<', t) if 'mg' in x.lower() or 'imove' in x.lower()][:30], len(t))
    except Exception as e: print(e)
