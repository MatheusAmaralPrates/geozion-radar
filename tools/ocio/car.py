"""Monitor de ociosidade (GeoZion) · imóveis do CAR na área do piloto.

Baixa do GeoServer público do SICAR (WFS, camada sicar:sicar_imoveis_<uf>) os imóveis que tocam a
área do piloto e grava só o que é público e necessário: código do imóvel, área declarada,
município, situação e condição do cadastro. Nenhum dado pessoal é gravado nem impresso.

uso: python car.py --aoi aoi.json --uf mg --saida car.geojson
"""
import argparse, json, subprocess, urllib.parse, time
p = argparse.ArgumentParser(); p.add_argument('--aoi', required=True); p.add_argument('--uf', required=True); p.add_argument('--saida', required=True)
a = p.parse_args()
W, S, E, N = json.load(open(a.aoi))['bbox']
base = 'https://geoserver.car.gov.br/geoserver/sicar/wfs'
camada = f'sicar:sicar_imoveis_{a.uf}'

def get(params):
    u = base + '?' + urllib.parse.urlencode(params)
    for t in range(5):
        r = subprocess.run(['curl', '-sS', '--fail', '-m', '300', u], capture_output=True)
        if r.returncode == 0: return r.stdout
        print('  tentativa', t + 1, 'falhou:', r.stderr[:150].decode('utf8', 'ignore'), flush=True); time.sleep(20 * (t + 1))
    raise SystemExit('WFS do SICAR indisponível')

# campos da camada (só os nomes)
dsc = get({'service': 'WFS', 'version': '2.0.0', 'request': 'DescribeFeatureType', 'typeNames': camada}).decode('utf8', 'ignore')
import re
campos = re.findall(r'name="([^"]+)"', dsc); print('campos', campos)
geom = next((c for c in campos if c.lower() in ('geom', 'the_geom', 'geometry', 'geometria')), 'geom')
MANTER = [c for c in campos if re.search(r'cod_imovel|area|munic|status|condic|tipo|ind_|mod_fiscal|num_area', c, re.I) and not re.search(r'cpf|cnpj|nome|propriet', c, re.I)]
print('mantidos', MANTER)

feats, inicio, passo = [], 0, 2000
while True:
    js = json.loads(get({'service': 'WFS', 'version': '2.0.0', 'request': 'GetFeature', 'typeNames': camada, 'outputFormat': 'application/json',
                         'srsName': 'EPSG:4326', 'bbox': f'{S},{W},{N},{E},urn:ogc:def:crs:EPSG::4326', 'count': passo, 'startIndex': inicio,
                         'sortBy': MANTER[0] if MANTER else ''}))
    fs = js.get('features', [])
    for f in fs:
        f['properties'] = {k: v for k, v in f['properties'].items() if k in MANTER}
        f.pop('id', None)
    feats += fs; print(f'  {len(feats)} imóveis', flush=True)
    if len(fs) < passo: break
    inicio += passo
json.dump({'type': 'FeatureCollection', 'features': feats}, open(a.saida, 'w'), separators=(',', ':'))
print('gravado', a.saida, len(feats))
