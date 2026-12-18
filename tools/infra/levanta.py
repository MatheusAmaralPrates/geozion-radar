"""Infraestrutura para o Score de localização do Monitor (geozion.com.br): ferrovias, portos, energia, restrições e armazéns.

Partes (--parte; quais rodam está em tools/infra/partes.txt):
  ferrovias  = Infra S.A. (Ministério dos Transportes, base ANTT): terminais ferroviários, pátios, malha em operação e
               projetos ferroviários
  portos     = Infra S.A.: terminais portuários (Brasil inteiro)
  restricoes = Infra S.A.: terras indígenas e unidades de conservação na região de Mato Grosso (geometria simplificada)
  energia    = ANEEL (SIGEL) e, se não responder, EPE: procura as camadas de subestações e linhas de transmissão existentes
  armazens   = capacidade estática somada por município (cadastro da Conab publicado pela Infra S.A.) e o indicador de
               déficit de armazenagem da ONTL; nome, CPF e CNPJ de armazenadores não são baixados nem gravados
Grava em infra/ (vai para a branch dados-brutos). São dados públicos de infraestrutura; o log mostra só nomes de camadas,
campos e contagens. Nada de pessoas físicas é gravado.
"""
import json, os, re, sys, time, unicodedata, urllib.parse, urllib.request
UA = {'User-Agent': 'GeoZion-radar/1.0 (+https://geozion.com.br)'}
OUT = 'infra'; os.makedirs(OUT, exist_ok=True)
PARTE = (sys.argv[sys.argv.index('--parte') + 1] if '--parte' in sys.argv else 'tudo')
faz = lambda p: PARTE in (p, 'tudo')
low = lambda s: unicodedata.normalize('NFKD', s or '').encode('ascii', 'ignore').decode().lower()
BBOX = (-64.0, -20.5, -48.0, -5.3)   # Mato Grosso com folga de ~250 km (lon_min, lat_min, lon_max, lat_max)
INFRA = 'https://geo.infrasa.gov.br/server/rest/services'
catalogo = {'gerado': time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()), 'parte': PARTE, 'camadas': [], 'descoberta': [], 'erros': []}
def salva_catalogo(): json.dump(catalogo, open(f'{OUT}/catalogo_{PARTE}.json', 'w', encoding='utf-8'), ensure_ascii=False, indent=1)

def get(url, params=None, t=120, bruto=False, tent=3):
    if params: url = url + ('&' if '?' in url else '?') + urllib.parse.urlencode(params)
    for k in range(tent):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=t) as r:
                b = r.read(); return b if bruto else json.loads(b)
        except Exception as e:
            print(f'   tentativa {k + 1} falhou ({type(e).__name__}: {str(e)[:80]}): {url[:140]}', flush=True); time.sleep(6 * (k + 1))
    return None

def esri2geo(g):
    """Converte geometria Esri JSON (já em 4326) para GeoJSON, para servidores sem f=geojson."""
    if not g: return None
    if 'x' in g: return {'type': 'Point', 'coordinates': [g['x'], g['y']]}
    if 'points' in g: return {'type': 'MultiPoint', 'coordinates': g['points']}
    if 'paths' in g: return {'type': 'MultiLineString', 'coordinates': g['paths']}
    if 'rings' in g: return {'type': 'Polygon', 'coordinates': g['rings']}   # anéis Esri: aproximação suficiente para distância e sobreposição
    return None

def baixa_camada(url, chave, bbox=BBOX, mao=None, campos='*', lote_max=500):
    """Baixa uma camada ArcGIS (FeatureServer/MapServer) em GeoJSON 4326, recortada no bbox, por lotes de objectIds."""
    meta = get(url, {'f': 'json'})
    if not meta or 'error' in meta:
        catalogo['erros'].append({'chave': chave, 'url': url, 'erro': (meta or {}).get('error', 'sem resposta')}); print(f'{chave}: sem metadados', flush=True); return None
    flds = [[f.get('name'), f.get('alias'), f.get('type')] for f in meta.get('fields') or []]
    geo = {'geometry': f'{bbox[0]},{bbox[1]},{bbox[2]},{bbox[3]}', 'geometryType': 'esriGeometryEnvelope', 'inSR': 4326, 'spatialRel': 'esriSpatialRelIntersects'} if bbox else {}
    ids = get(url + '/query', {'where': '1=1', 'returnIdsOnly': 'true', 'f': 'json', **geo}, t=180)
    oids = sorted((ids or {}).get('objectIds') or [])
    print(f"{chave}: {meta.get('name')} · {meta.get('geometryType')} · {len(oids)} feições no recorte · campos {[f[0] for f in flds][:25]}", flush=True)
    lote = max(20, min(int(meta.get('maxRecordCount') or 1000), lote_max)); feats = []
    for i in range(0, len(oids), lote):
        p = {'objectIds': ','.join(map(str, oids[i:i + lote])), 'outFields': campos, 'outSR': 4326, 'returnGeometry': 'true'}
        if mao: p['maxAllowableOffset'] = mao
        d = get(url + '/query', {**p, 'f': 'geojson'}, t=240)
        if d and d.get('type') == 'FeatureCollection': feats += d.get('features') or []; continue
        d = get(url + '/query', {**p, 'f': 'json'}, t=240)
        if d and 'features' in d:
            feats += [{'type': 'Feature', 'properties': f.get('attributes') or {}, 'geometry': esri2geo(f.get('geometry'))} for f in d['features']]
        else:
            catalogo['erros'].append({'chave': chave, 'url': url, 'erro': f'lote {i} sem resposta'})
    for f in feats:   # tira campos de controle de edição (usuário e data de quem editou a camada)
        f['properties'] = {k: v for k, v in (f.get('properties') or {}).items() if not SEM.match(k)}
    arq = f'{OUT}/{chave}.geojson'
    json.dump({'type': 'FeatureCollection', 'fonte': url, 'baixado': catalogo['gerado'], 'features': feats}, open(arq, 'w', encoding='utf-8'), ensure_ascii=False, separators=(',', ':'))
    catalogo['camadas'].append({'chave': chave, 'url': url, 'nome': meta.get('name'), 'geometria': meta.get('geometryType'), 'n': len(feats), 'campos': flds,
                                'arquivo': arq, 'kb': os.path.getsize(arq) // 1024, 'descricao': (meta.get('description') or '')[:400]})
    print(f'   {len(feats)} feições gravadas em {arq} ({os.path.getsize(arq) // 1024} KB)', flush=True)
    if feats:   # amostra dos atributos (infraestrutura pública) para conferir os campos
        print(f"   exemplo: {json.dumps(feats[0].get('properties'), ensure_ascii=False)[:400]}", flush=True)
    salva_catalogo(); return feats

def servicos(raiz, pastas=None):
    top = get(raiz, {'f': 'json'}) or {}
    svs = list(top.get('services') or [])
    for p in (pastas if pastas is not None else top.get('folders') or []):
        s = get(f'{raiz}/{p}', {'f': 'json'}) or {}; svs += s.get('services') or []
    return svs

def descobre(raiz, padroes, pastas=None, tipos=('MapServer', 'FeatureServer')):
    """Lista as camadas de todos os serviços sob a raiz cujo nome casa com algum padrão. Devolve [(chave, url, nome, geometria)]."""
    achados, vistos = [], set()
    for s in servicos(raiz, pastas):
        if s.get('type') not in tipos: continue
        nome_s = s['name']
        if nome_s in vistos and s['type'] == 'MapServer': continue   # o mesmo serviço costuma vir como Feature e MapServer
        if re.search(r'teste|test_|aula', low(nome_s)): continue      # serviços de teste e de aula não servem de fonte
        vistos.add(nome_s)
        u = f"{raiz}/{urllib.parse.quote(nome_s)}/{s['type']}"; L = get(u, {'f': 'json'}, t=60, tent=2) or {}
        for l in (L.get('layers') or []):
            alvo = low(f"{nome_s} {l.get('name')}")
            for ch, rx in padroes.items():
                if re.search(rx, alvo):
                    achados.append((ch, f"{u}/{l['id']}", f"{nome_s} › {l.get('name')}", l.get('geometryType')))
    for a in achados: print(f'   achou [{a[0]}] {a[2]} ({a[3]}): {a[1]}', flush=True)
    catalogo['descoberta'] += [{'chave': a[0], 'url': a[1], 'nome': a[2], 'geometria': a[3]} for a in achados]; salva_catalogo()
    return achados

q = urllib.parse.quote
SEM = re.compile(r'^(created|last_edit|last_edi|edited|creator|editor|globalid)', re.I)
# ---------------------------------------------------------------- 1. ferrovias (Infra S.A.)
if faz('ferrovias'):
    baixa_camada(f'{INFRA}/Ferroviario/Terminais_Ferroviarios/FeatureServer/0', 'ferro_terminais', bbox=None)
    baixa_camada(f"{INFRA}/{q('Pátio_Ferroviário')}/FeatureServer/0", 'ferro_patios', bbox=None)
    baixa_camada(f'{INFRA}/Ferroviario/Projetos_Ferroviarios/FeatureServer/0', 'ferro_projetos', bbox=BBOX, mao=0.002)
    baixa_camada(f"{INFRA}/{q('Ferrovias_Concedidas_em_operação')}/FeatureServer/0", 'ferro_operacao', bbox=BBOX, mao=0.002)
    baixa_camada(f'{INFRA}/Ferroviario/Base_Ferroviaria/FeatureServer/0', 'ferro_base', bbox=BBOX, mao=0.002)
    # se alguma camada tiver outro número, a descoberta mostra os nomes certos
    descobre(INFRA, {'ferro': r'terminai|patio|base_ferrov|projetos_ferrov|ferrovias_concedidas'}, pastas=['Ferroviario'])

# ---------------------------------------------------------------- 2. portos (Infra S.A.)
if faz('portos'):
    baixa_camada(f"{INFRA}/{q('Terminais_Portuárias')}/FeatureServer/0", 'portos_terminais', bbox=None)
    descobre(INFRA, {'porto': r'terminais_portuar|porto'}, pastas=['Portal_Aquaviario'])

# ---------------------------------------------------------------- 3. restrições: terras indígenas e unidades de conservação (Infra S.A.)
if faz('restricoes'):
    baixa_camada(f"{INFRA}/{q('Terras_Indígenas')}/FeatureServer/0", 'restr_terras_indigenas', bbox=BBOX, mao=0.004)
    baixa_camada(f"{INFRA}/{q('Unidades_de_Conservação')}/FeatureServer/0", 'restr_unidades_conservacao', bbox=BBOX, mao=0.004)

# ---------------------------------------------------------------- 4. energia: Webmap da EPE (base do SIN em operação); SIGEL/ANEEL só se a EPE falhar
if faz('energia'):
    for f in os.listdir(OUT):   # zera os arquivos de energia da rodada anterior (vinham de um serviço de teste e de um retrato de 2021)
        if f.startswith('energia_') and f.endswith('.geojson'):
            json.dump({'type': 'FeatureCollection', 'features': [], 'nota': 'substituído'}, open(f'{OUT}/{f}', 'w'))
    sig = get('https://sigel.aneel.gov.br/arcgis/rest/services', {'f': 'json'}, t=60, tent=2)
    print(f"SIGEL/ANEEL: {'respondeu, pastas ' + str((sig or {}).get('folders')) if sig else 'sem resposta daqui'}", flush=True)
    EPE = 'https://gisepeprd2.epe.gov.br/arcgis/rest/services/WMS_Webmap_EPE_Data/MapServer'
    L = get(EPE, {'f': 'json'}) or {}
    lay = [(l['id'], l['name']) for l in L.get('layers') or []]
    print(f'camadas do Webmap EPE ({len(lay)}): {lay}', flush=True)
    catalogo['descoberta'] += [{'chave': 'epe_webmap', 'url': f'{EPE}/{i}', 'nome': n} for i, n in lay]
    op = lambda n: re.search(r'operation|operac|existe', low(n)) and not re.search(r'planned|planej|futur', low(n))
    sub = [l for l in lay if re.search(r'substation|subesta', low(l[1])) and op(l[1])]
    lin = [l for l in lay if re.search(r'transmission line|linhas? de transmiss', low(l[1])) and op(l[1])]
    for i, l in enumerate(sub[:2]): baixa_camada(f'{EPE}/{l[0]}', f'energia_subestacoes_{i}', bbox=BBOX)
    for i, l in enumerate(lin[:2]): baixa_camada(f'{EPE}/{l[0]}', f'energia_linhas_{i}', bbox=BBOX, mao=0.01, lote_max=25)   # linhas pesadas: lotes pequenos
    # para a logística do etanol: bases de distribuição de combustíveis; usinas de etanol e de biodiesel da EPE para conferência
    for rx, ch in ((r'fuel distribution depots', 'combustivel_bases'), (r'^ethanol plants', 'epe_usinas_etanol'), (r'^biodiesel plants', 'epe_usinas_biodiesel')):
        for l in [l for l in lay if re.search(rx, low(l[1]))][:1]: baixa_camada(f'{EPE}/{l[0]}', ch, bbox=BBOX)
    if not sub or not lin:
        PAD = {'subestacao': r'subesta|substation', 'linha': r'linhas? de transmiss|transmission line'}
        ach = []
        for raiz in ('https://sigel.aneel.gov.br/arcgis/rest/services', 'https://gisepeprd2.epe.gov.br/arcgis/rest/services'):
            print(f'procurando camadas de energia em {raiz}', flush=True); ach = descobre(raiz, PAD)
            if ach: break
        def escolhe(ch):
            c = [a for a in ach if a[0] == ch and op(a[2])]
            return c[:1]
        if not sub:
            for i, a in enumerate(escolhe('subestacao')): baixa_camada(a[1], f'energia_subestacoes_{i}', bbox=BBOX)
        if not lin:
            for i, a in enumerate(escolhe('linha')): baixa_camada(a[1], f'energia_linhas_{i}', bbox=BBOX, mao=0.002)
    salva_catalogo()

# ---------------------------------------------------------------- 5. armazéns: capacidade estática SOMADA por município
# As camadas de armazéns podem ter nome, CPF ou CNPJ do armazenador (muitos são produtores pessoa física). Aqui nada disso
# é pedido ao servidor: só município, UF, capacidade e tipo. O que se grava é a soma por município; o log mostra só nomes
# de campos e totais, nunca uma linha.
PESSOAL = re.compile(r'nome|razao|raz_|cpf|cnpj|propriet|armazenador|deposit|endere|email|e_mail|telefone|fone|contato|respons|socio|bairro|cep|logradouro|complemento|^numero|inscri', re.I)
def campo(fl, rx, evita=None):
    for f in fl:
        if re.search(rx, low(f)) and not (evita and re.search(evita, low(f))): return f
    return None
def agrega_armazens(url, chave):
    meta = get(url, {'f': 'json'})
    if not meta or 'error' in meta:
        catalogo['erros'].append({'chave': chave, 'url': url, 'erro': (meta or {}).get('error', 'sem resposta')}); print(f'{chave}: sem metadados', flush=True); return
    fl = [f['name'] for f in meta.get('fields') or []]
    seg = [f for f in fl if not PESSOAL.search(f)]
    cod = campo(seg, r'(cod|cd|geoc).*(ibge|mun)|^ibge|ibge$|geocod')
    mun = campo(seg, r'munic|cidade', evita=r'cod|cd_|ibge')
    uf = campo(seg, r'^uf$|_uf$|^uf_|^sigla|estado|^uf ')
    cap = campo(seg, r'capac|cap_est|^cap$|cap_t|capt|toneladas')
    tipo = campo(seg, r'tipo')
    print(f"{chave}: {meta.get('name')} · {len(fl)} campos; usados: código={cod} município={mun} UF={uf} capacidade={cap} tipo={tipo}", flush=True)
    print(f"   campos disponíveis (só nomes): {fl}", flush=True)
    usar = [c for c in (cod, mun, uf, cap, tipo) if c]
    ids = get(url + '/query', {'where': '1=1', 'returnIdsOnly': 'true', 'f': 'json'}, t=180)
    oids = sorted((ids or {}).get('objectIds') or [])
    agg, n_tot, cap_tot, sem_mun = {}, 0, 0.0, 0
    for i in range(0, len(oids), 500):
        d = get(url + '/query', {'objectIds': ','.join(map(str, oids[i:i + 500])), 'outFields': ','.join(usar) or 'OBJECTID',
                                 'returnGeometry': 'false' if (cod or mun) else 'true', 'outSR': 4326, 'f': 'json'}, t=240)
        for f in (d or {}).get('features') or []:
            a = f.get('attributes') or {}
            try: c = float(a.get(cap) or 0) if cap else 0.0
            except (TypeError, ValueError): c = 0.0
            if cod and a.get(cod): k = str(a.get(cod)).split('.')[0]
            elif mun and a.get(mun): k = f"{str(a.get(mun)).strip().upper()}|{str(a.get(uf) or '').strip().upper()}"
            else:   # sem município: célula de 0,1 grau (nada que identifique uma unidade)
                g = f.get('geometry') or {}
                if 'x' not in g: sem_mun += 1; continue
                k = f"g{round(g['y'], 1)}|{round(g['x'], 1)}"
            t = str(a.get(tipo) or '').strip()[:30] if tipo else ''
            e = agg.setdefault(k, {'cap': 0.0, 'n': 0, 'tipos': {}})
            e['cap'] += c; e['n'] += 1
            if t: e['tipos'][t] = round(e['tipos'].get(t, 0.0) + c, 1)
            n_tot += 1; cap_tot += c
    for e in agg.values(): e['cap'] = round(e['cap'], 1)
    mt = sum(e['cap'] for k, e in agg.items() if k.endswith('|MT') or k.startswith('51'))
    arq = f'{OUT}/armazens_{chave}.json'
    json.dump({'fonte': url, 'nome': meta.get('name'), 'baixado': catalogo['gerado'], 'campos_usados': {'codigo': cod, 'municipio': mun, 'uf': uf, 'capacidade': cap, 'tipo': tipo},
               'unidades': n_tot, 'capacidade_total': round(cap_tot, 1), 'sem_municipio': sem_mun, 'por_municipio': agg},
              open(arq, 'w', encoding='utf-8'), ensure_ascii=False, separators=(',', ':'))
    catalogo['camadas'].append({'chave': f'armazens_{chave}', 'url': url, 'nome': meta.get('name'), 'n': n_tot, 'arquivo': arq, 'kb': os.path.getsize(arq) // 1024})
    print(f"   {n_tot} unidades em {len(agg)} municípios/células · capacidade somada {cap_tot:,.0f} · em MT {mt:,.0f} · sem município {sem_mun}", flush=True)
    salva_catalogo()
def baixa_atributos(url, chave):
    """Camada já agregada (indicador da ONTL, por exemplo): só a tabela de atributos, sem geometria."""
    meta = get(url, {'f': 'json'})
    if not meta or 'error' in meta: catalogo['erros'].append({'chave': chave, 'url': url, 'erro': (meta or {}).get('error', 'sem resposta')}); return
    fl = [f['name'] for f in meta.get('fields') or []]
    seg = [f for f in fl if not PESSOAL.search(f) or re.search(r'nm_mun|nome_mun|nm_uf|municipio', low(f))]
    ids = get(url + '/query', {'where': '1=1', 'returnIdsOnly': 'true', 'f': 'json'}, t=180)
    oids = sorted((ids or {}).get('objectIds') or []); linhas = []
    for i in range(0, len(oids), 1000):
        d = get(url + '/query', {'objectIds': ','.join(map(str, oids[i:i + 1000])), 'outFields': ','.join(seg), 'returnGeometry': 'false', 'f': 'json'}, t=240)
        linhas += [f.get('attributes') or {} for f in (d or {}).get('features') or []]
    arq = f'{OUT}/{chave}.json'
    json.dump({'fonte': url, 'nome': meta.get('name'), 'baixado': catalogo['gerado'], 'campos': fl, 'linhas': linhas}, open(arq, 'w', encoding='utf-8'), ensure_ascii=False, separators=(',', ':'))
    catalogo['camadas'].append({'chave': chave, 'url': url, 'nome': meta.get('name'), 'n': len(linhas), 'campos': fl, 'arquivo': arq, 'kb': os.path.getsize(arq) // 1024})
    print(f"{chave}: {meta.get('name')} · {len(linhas)} linhas · campos {fl}", flush=True); salva_catalogo()

if faz('armazens'):
    H = f'{INFRA}/Hosted'
    agrega_armazens(f'{H}/Armazens_CONAB/FeatureServer/0', 'conab')
    agrega_armazens(f'{H}/armazens_e_silos/FeatureServer/0', 'silos')
    agrega_armazens(f"{H}/{q('Autorizações_Ferroviárias_WFL1')}/FeatureServer/39", 'compilacao_2021')
    baixa_atributos(f'{H}/ONTL_Ind02_Deficit_Armazenagem/FeatureServer/0', 'armazens_deficit_ontl')
    baixa_atributos(f'{H}/Armazenagem/FeatureServer/0', 'armazens_armazenagem')

salva_catalogo()
print(f"fim · {len(catalogo['camadas'])} camadas gravadas · {len(catalogo['descoberta'])} achados na descoberta · {len(catalogo['erros'])} erros", flush=True)
