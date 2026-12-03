"""Monitor de ociosidade (GeoZion) · publica os resultados no KV da Cloudflare.

Chaves: ocio:<piloto>:meta, :estatistica, :situacao, :alertas, :imoveis, :imoveis_geo, :municipios
e o índice ocio:pilotos. Só imprime tamanhos e contagens (o repositório é público).
"""
import argparse, json, os, urllib.request, datetime as dt
p = argparse.ArgumentParser(); p.add_argument('--dir', required=True); p.add_argument('--aoi', required=True); p.add_argument('--piloto', required=True)
a = p.parse_args()

def kv(chave, corpo):
    acc, ns, tok = os.environ['CF_ACCOUNT_ID'], os.environ['CF_KV_ID'], os.environ['CF_API_TOKEN']
    url = f'https://api.cloudflare.com/client/v4/accounts/{acc}/storage/kv/namespaces/{ns}/values/{chave}'
    dados = corpo if isinstance(corpo, bytes) else corpo.encode()
    req = urllib.request.Request(url, method='PUT', data=dados, headers={'Authorization': 'Bearer ' + tok, 'Content-Type': 'application/octet-stream'})
    with urllib.request.urlopen(req, timeout=120) as r: r.read()
    print(f'  {chave}: {len(corpo)/1e6:.2f} MB', flush=True)

ler = lambda n: open(os.path.join(a.dir, n), encoding='utf8').read()
est = json.loads(ler('estatistica.json'))
aoi = json.load(open(a.aoi))
mun = aoi['municipios']
for f in mun['features']:
    from shapely.geometry import shape, mapping
    f['geometry'] = mapping(shape(f['geometry']).simplify(0.002))
meta = {'piloto': a.piloto, 'gerado': dt.datetime.now(dt.timezone.utc).strftime('%Y-%m-%dT%H:%MZ'), 'anos': est['anos'],
        'janela_movel': est['janela_movel'], 'bbox': aoi['bbox'], 'res_m': est['res_m'], 'min_ha': est['min_ha'],
        'fonte': 'Sentinel-2 L2A (ESA/Copernicus) via Microsoft Planetary Computer; CAR/SICAR; malha IBGE'}
P = f'ocio:{a.piloto}:'
kv(P + 'estatistica', json.dumps(est, ensure_ascii=False, separators=(',', ':')))
kv(P + 'situacao', ler('situacao.geojson'))
kv(P + 'alertas', ler('alertas.geojson'))
kv(P + 'imoveis', ler('imoveis.json'))
kv(P + 'imoveis_geo', ler('imoveis.geojson'))
kv(P + 'municipios', json.dumps(mun, separators=(',', ':')))
if os.path.exists(os.path.join(a.dir, 'ocio.gpkg')): kv(P + 'gpkg', open(os.path.join(a.dir, 'ocio.gpkg'), 'rb').read())
if os.path.exists(os.path.join(a.dir, 'recortes.json')): kv(P + 'recortes', ler('recortes.json'))
kv(P + 'meta', json.dumps(meta, ensure_ascii=False))
kv('ocio:pilotos', json.dumps({a.piloto: {'nome': 'Norte de Minas', 'gerado': meta['gerado']}}, ensure_ascii=False))
print('publicado', meta['gerado'])
