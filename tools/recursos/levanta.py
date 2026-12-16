"""Levantamento para o Monitor: erva-mate, pinheiro (araucária e pinus), carvão vegetal e água mineral.

Partes (--parte, rodam em paralelo; quais rodam está em tools/recursos/partes.txt):
  ibge  = PAM (1613), PEVS extração vegetal (289), silvicultura (291) e área de silvicultura por espécie (5930),
          por Brasil, UF e município
  pia   = PIA-Produto (7752 e 10476): erva-mate, chá-mate e águas minerais (só Brasil; um produto por consulta)
  comex = exportações por NCM, país e UF (API do Comex Stat)
  anm   = Agência Nacional de Mineração: CFEM (royalties) e Anuário Mineral, só água mineral
A CFEM traz CPF/CNPJ de quem paga: aqui só se guardam somas por município, UF e ano (nenhuma linha individual).
Grava em recursos/ (vai para a branch dados-brutos). O log mostra só o que achou e contagens.
"""
import csv, json, os, re, shutil, sys, time, unicodedata, urllib.request
UA = {'User-Agent': 'GeoZion-radar/1.0 (+https://geozion.com.br)'}
OUT = 'recursos'; os.makedirs(OUT, exist_ok=True)
PARTE = (sys.argv[sys.argv.index('--parte') + 1] if '--parte' in sys.argv else 'tudo')
faz = lambda p: PARTE in (p, 'tudo')
low = lambda s: unicodedata.normalize('NFKD', s or '').encode('ascii', 'ignore').decode().lower()
RECURSOS = {   # chave do Monitor → expressão (texto sem acento, minúsculo)
    'mate': r'erva.?mate|cha.?mate|\bmate\b',
    'pinheiro': r'\bpinhao\b|pinheiro|\bpinus\b|araucaria|no de pinho',
    'carvao': r'carvao vegetal',
    'agua': r'aguas? minera|agua potavel de mesa',
}
def acha(nome):
    n = low(nome); return [k for k, rx in RECURSOS.items() if re.search(rx, n)]
def get(url, t=180, raw=False):
    for k in range(4):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=t) as r:
                b = r.read(); return b if raw else json.loads(b)
        except Exception as e:
            print(f'   tentativa {k + 1} falhou ({type(e).__name__}): {url[:110]}', flush=True); time.sleep(8 * (k + 1))
    return None
API = 'https://servicodados.ibge.gov.br/api/v3/agregados'
catalogo = {'gerado': time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()), 'ibge': [], 'pia': [], 'ncm': [], 'anm': []}
def salva_catalogo(): json.dump(catalogo, open(f'{OUT}/catalogo_{PARTE}.json', 'w', encoding='utf-8'), ensure_ascii=False, indent=1)

def metadados(t):
    m = get(f'{API}/{t}/metadados', 120)
    if not m: print(f'   tabela {t}: sem metadados', flush=True)
    return m
def faixa(t, desde=2015):
    ps = [int(p['id']) for p in (get(f'{API}/{t}/periodos', 120) or []) if str(p.get('id', '')).isdigit()]
    ps = [p for p in ps if p >= desde]
    return f'{min(ps)}-{max(ps)}' if ps else None
def baixa_valores(t, var, classif, cat, periodos, niveis, nome, arquivo=None):
    out = {}
    if arquivo and os.path.exists(f'{OUT}/{arquivo}'):
        try: out = json.load(open(f'{OUT}/{arquivo}', encoding='utf-8'))
        except Exception: out = {}
    for nv in niveis:
        if out.get(nv): continue   # já baixado numa rodada anterior
        if nv == 'N6' and '-' in periodos:   # município com vários anos não responde: um ano por vez
            a, b = map(int, periodos.split('-')); partes = dict(out.get('N6_por_ano') or {})
            for ano in range(a, b + 1):
                if str(ano) in partes: continue
                d = get(f'{API}/{t}/periodos/{ano}/variaveis/{var}?localidades=N6[all]&classificacao={classif}[{cat}]', 400)
                if d is not None: partes[str(ano)] = d
            print(f'   {nome} · tabela {t} · N6: {len(partes)} de {b - a + 1} anos', flush=True)
            if partes: out['N6_por_ano'] = partes; out['N6'] = len(partes) == b - a + 1
            continue
        d = get(f'{API}/{t}/periodos/{periodos}/variaveis/{var}?localidades={nv}[all]&classificacao={classif}[{cat}]', 400)
        if d is None: print(f'   {nome} {nv}: sem resposta', flush=True); continue
        n = sum(1 for v in d for r in v.get('resultados', []) for s in r.get('series', []) for x in s.get('serie', {}).values() if x not in ('-', '...', 'X', '0', None))
        print(f'   {nome} · tabela {t} · {nv}: {n} valores', flush=True); out[nv] = d
    return out

# ---------------------------------------------------------------- 1. IBGE: PAM, PEVS, silvicultura e área por espécie
if faz('ibge'):
    for t, fonte in ((1613, 'PAM'), (289, 'PEVS'), (291, 'Silvicultura'), (5930, 'Silvicultura · área por espécie')):
        m = metadados(t)
        if not m: continue
        per = faixa(t); adm = (m.get('nivelTerritorial') or {}).get('Administrativo') or []
        print(f"{fonte} {t}: {(m.get('nome') or '')[:100]} · {per}", flush=True)
        if not per: continue
        for c in m.get('classificacoes', []):
            for cat in c.get('categorias', []):
                ks = acha(cat.get('nome'))
                if not ks: continue
                reg = {'fonte': fonte, 'tabela': t, 'tabela_nome': m.get('nome'), 'classif': c['id'], 'classif_nome': c.get('nome'), 'cat': cat['id'],
                       'cat_nome': cat['nome'], 'unidade': cat.get('unidade'), 'recursos': ks, 'periodos': per,
                       'variaveis': [[v['id'], v['nome'], v.get('unidade')] for v in m.get('variaveis', [])], 'arquivo': f"ibge_{t}_{cat['id']}.json"}
                print(f"{fonte} {t}: {cat['nome']} → {','.join(ks)}", flush=True)
                vs = '|'.join(str(v['id']) for v in m.get('variaveis', [])[:8])
                v = baixa_valores(t, vs, c['id'], cat['id'], per, [n for n in ('N1', 'N3', 'N6') if n in adm], cat['nome'], reg['arquivo'])
                json.dump(v, open(f"{OUT}/{reg['arquivo']}", 'w', encoding='utf-8'), ensure_ascii=False)
                catalogo['ibge'].append(reg)
    salva_catalogo()

# ---------------------------------------------------------------- 2. PIA-Produto (indústria; só Brasil)
def junta(d, dados):
    for v in d or []:
        for r in v.get('resultados', []):
            cl = r.get('classificacoes') or []
            if not cl: continue
            it = list(cl[-1].get('categoria', {}).items())
            if not it: continue
            cid, cnome = it[0]
            for se in r.get('series', [])[:1]:
                x = dados.setdefault(str(cid), {'nome': cnome, 'var': []})
                x['var'] = [y for y in x['var'] if y[0] != v.get('id')] + [[v.get('id'), v.get('variavel'), v.get('unidade'), se.get('serie', {})]]
if faz('pia'):
    for t in (7752, 10476):
        m = metadados(t)
        if not m: continue
        pers = [str(p['id']) for p in (get(f'{API}/{t}/periodos', 120) or [])]
        if not pers: continue
        vs = '|'.join(str(v['id']) for v in m.get('variaveis', [])[:8])
        for c in m.get('classificacoes', []):
            cats = [x for x in c.get('categorias', []) if re.match(r'1[01]\d\d', x.get('nome') or '') and acha(x.get('nome'))]
            if not cats: continue
            print(f"PIA {t} · {len(cats)} produtos: " + '; '.join(x['nome'][:60] for x in cats), flush=True)
            arq = f"pia_{t}_{c['id']}.json"; dados = {}
            if os.path.exists(f'{OUT}/{arq}'):
                try: dados = json.load(open(f'{OUT}/{arq}', encoding='utf-8'))
                except Exception: dados = {}
            for x in [x for x in cats if str(x['id']) not in dados]:   # um produto por consulta: a unidade vem certa
                d = get(f"{API}/{t}/periodos/{'|'.join(pers)}/variaveis/{vs}?localidades=N1[all]&classificacao={c['id']}[{x['id']}]", 400)
                if d is None: print(f"   {x['nome'][:60]}: sem resposta", flush=True); continue
                junta(d, dados); json.dump(dados, open(f'{OUT}/{arq}', 'w', encoding='utf-8'), ensure_ascii=False)
            catalogo['pia'].append({'tabela': t, 'classif': c['id'], 'arquivo': arq, 'periodos': pers, 'produtos': [[x['id'], x['nome'], acha(x['nome'])] for x in cats]})
    salva_catalogo()

# ---------------------------------------------------------------- 3. Comex Stat (exportações)
def comex(corpo):
    r = urllib.request.Request('https://api-comexstat.mdic.gov.br/general', data=json.dumps(corpo).encode(), headers={**UA, 'Content-Type': 'application/json'})
    for k in range(4):
        try:
            with urllib.request.urlopen(r, timeout=300) as x: return json.loads(x.read())['data']['list']
        except Exception as e: print(f'   comex tentativa {k + 1} ({type(e).__name__})', flush=True); time.sleep(10 * (k + 1))
    return None
def campo(row, *nomes):
    for n in nomes:
        if n in row: return row[n]
    return None
if faz('comex'):
    CAPS = ['0903', '2201', '4402', '4403', '4407']
    ncms = {}
    for r in comex({'flow': 'export', 'monthDetail': False, 'period': {'from': '2022-01', 'to': '2025-12'}, 'filters': [{'filter': 'heading', 'values': CAPS}],
                    'details': ['ncm'], 'metrics': ['metricFOB', 'metricKG']}) or []:
        cod = str(campo(r, 'coNcm', 'ncmCode') or ''); nome = str(campo(r, 'ncm', 'noNcmpt') or '')
        if not re.fullmatch(r'\d{8}', cod): cod, nome = (nome, cod) if re.fullmatch(r'\d{8}', nome) else (cod, nome)
        ks = acha(nome)
        if ks: ncms[cod] = {'ncm': cod, 'nome': nome, 'recursos': ks}
    for v in ncms.values(): print(f"NCM {v['ncm']}: {v['nome'][:110]} → {','.join(v['recursos'])}", flush=True)
    catalogo['ncm'] = list(ncms.values())
    up = None
    try: up = json.loads(urllib.request.urlopen(urllib.request.Request('https://api-comexstat.mdic.gov.br/general/dates/updated', headers=UA), timeout=60).read())['data']
    except Exception: pass
    ult = f"{up['year']}-{int(up['monthNumber']):02d}" if up else '2026-10'
    linhas = []
    for ano in range(2019, int(ult[:4]) + 1):
        if not ncms: break
        L = comex({'flow': 'export', 'monthDetail': True, 'period': {'from': f'{ano}-01', 'to': ult if ano == int(ult[:4]) else f'{ano}-12'},
                   'filters': [{'filter': 'ncm', 'values': list(ncms)}], 'details': ['ncm', 'country', 'state'], 'metrics': ['metricFOB', 'metricKG']})
        if L is None: print(f'Comex {ano}: sem resposta', flush=True); continue
        for r in L:
            cod = str(campo(r, 'coNcm', 'ncmCode') or campo(r, 'ncm')); cod = cod if re.fullmatch(r'\d{8}', cod) else str(campo(r, 'ncm'))
            linhas.append([str(campo(r, 'year', 'coAno')), int(campo(r, 'monthNumber', 'coMes') or 0), cod, campo(r, 'country', 'noPaispt') or '',
                           campo(r, 'state', 'noUf', 'sgUf') or '', round(float(r.get('metricKG') or 0)), round(float(r.get('metricFOB') or 0))])
        print(f'Comex {ano}: {len(L)} linhas', flush=True)
    json.dump({'atualizado': ult, 'ncm': ncms, 'linhas': linhas, 'colunas': ['ano', 'mes', 'ncm', 'pais', 'uf', 'kg', 'fob_usd']},
              open(f'{OUT}/comex_exp.json', 'w', encoding='utf-8'), ensure_ascii=False)
    salva_catalogo()

# ---------------------------------------------------------------- 4. ANM: CFEM e Anuário Mineral (água mineral)
ANM = 'https://dadosabertos.anm.gov.br'
def lista(pasta):
    b = get(f'{ANM}/{pasta}/', 120, raw=True)
    if not b: return []
    h = b.decode('utf-8', 'ignore')
    return sorted(set(re.findall(r'href="([^"?#]+\.(?:csv|zip|txt))"', h, re.I)))
def baixa_arquivo(url, destino):
    for k in range(3):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=900) as r, open(destino, 'wb') as f: shutil.copyfileobj(r, f, 1 << 20)
            return True
        except Exception as e:
            print(f'   download tentativa {k + 1} falhou ({type(e).__name__}): {url}', flush=True); time.sleep(20 * (k + 1))
    return False
def abre_csv(caminho):
    cab = open(caminho, 'rb').read(200000)
    try: cab.decode('utf-8'); enc = 'utf-8-sig'
    except UnicodeDecodeError: enc = 'latin-1'
    txt = cab.decode(enc, 'ignore'); sep = ';' if txt.split('\n')[0].count(';') >= txt.split('\n')[0].count(',') else ','
    return csv.reader(open(caminho, encoding=enc, newline=''), delimiter=sep)
def num(s):
    s = (s or '').strip()
    if not s: return 0.0
    if ',' in s: s = s.replace('.', '').replace(',', '.')
    try: return float(s)
    except ValueError: return 0.0
chave_mun = lambda n: re.sub(r'[^a-z0-9]', '', low(n))
if faz('anm'):
    # código IBGE de cada município, para casar com os nomes da CFEM
    cod = {}
    for m in get('https://servicodados.ibge.gov.br/api/v1/localidades/municipios', 300) or []:
        try: uf = m['microrregiao']['mesorregiao']['UF']['sigla']
        except (TypeError, KeyError):
            try: uf = m['regiao-imediata']['regiao-intermediaria']['UF']['sigla']
            except (TypeError, KeyError): continue
        cod[(uf, chave_mun(m['nome']))] = str(m['id'])
    print(f'municípios do IBGE: {len(cod)}', flush=True)
    for pasta in ('CFEM', 'AMB'):
        arqs = lista(pasta); print(f'ANM/{pasta}: {arqs}', flush=True); catalogo['anm'].append({'pasta': pasta, 'arquivos': arqs})
    # CFEM: arrecadação por substância e município
    alvo = [a for a in (catalogo['anm'][0]['arquivos'] if catalogo['anm'] else []) if 'arrecad' in low(a)] or ['CFEM_Arrecadacao.csv']
    url = alvo[0] if alvo[0].startswith('http') else f"{ANM}/CFEM/{alvo[0].lstrip('/').split('/')[-1]}"
    if baixa_arquivo(url, '/tmp/cfem.csv'):
        rd = abre_csv('/tmp/cfem.csv'); cab = [low(c).strip().replace(' ', '') for c in next(rd)]
        print(f'CFEM: {os.path.getsize("/tmp/cfem.csv") // 1_000_000} MB · colunas {cab}', flush=True)
        def col(*nomes, exato=()):
            for i, c in enumerate(cab):
                if c in exato: return i
            for i, c in enumerate(cab):
                if any(n in c for n in nomes) and not (c.startswith('anodo') and 'ano' in nomes): return i
            return None
        iA, iM, iS, iU = col('ano', exato=('ano',)), col('mes', exato=('mes',)), col('substancia'), col('uf', exato=('uf', 'siglaestado', 'estado'))
        iMun, iQ, iUn, iV, iP = col('municipio', exato=('municipio',)), col('quantidade'), col('unidade'), col('valor'), col('processo', exato=('processo',))
        iCod = col('codigomunicipio', exato=('codigomunicipio', 'codigoibge', 'codmunicipio'))
        if iMun == iCod: iMun = next((i for i, c in enumerate(cab) if c == 'municipio'), None)
        print(f'   índices ano={iA} mes={iM} substância={iS} uf={iU} código={iCod} município={iMun} qtd={iQ} unidade={iUn} valor={iV} processo={iP}', flush=True)
        mun, uf_, br, subs, unid, sem = {}, {}, {}, {}, {}, {}
        n = 0
        for row in rd:
            if iS is None or len(row) <= iS: continue
            s = row[iS]
            if not re.search(RECURSOS['agua'], low(s)): continue
            g = lambda i: (row[i] if i is not None and i < len(row) else '').strip()
            n += 1; ano = g(iA)[:4] or '?'; u = g(iU).upper(); un = g(iUn).lower()
            q, v = num(g(iQ)), num(g(iV)); proc = g(iP)
            subs[s.strip()] = subs.get(s.strip(), 0) + 1; unid[un] = unid.get(un, 0) + 1
            c_ = g(iCod) if re.fullmatch(r'\d{7}', g(iCod)) else cod.get((u, chave_mun(g(iMun))))
            if not c_: sem[f'{g(iMun)}/{u}'] = sem.get(f'{g(iMun)}/{u}', 0) + 1
            grupo = 'potavel' if 'potavel' in low(s) else 'mineral'   # água potável de mesa é outro produto
            for alvo_, k in ((br, 'BR'), (uf_, u), (mun, c_)):
                if not k: continue
                x = alvo_.setdefault(grupo, {}).setdefault(k, {}).setdefault(ano, {'q': {}, 'v': 0.0, 'p': set()})
                x['q'][un] = x['q'].get(un, 0.0) + q; x['v'] += v
                if proc: x['p'].add(proc)
        fecha = lambda G: {g_: {k: {a: {'q': {u: round(q, 2) for u, q in x['q'].items()}, 'v': round(x['v'], 2), 'processos': len(x['p'])} for a, x in Y.items()} for k, Y in D.items()} for g_, D in G.items()}
        json.dump({'fonte': url, 'linhas_agua': n, 'substancias': subs, 'unidades': unid, 'nao_casados': len(sem), 'br': fecha(br), 'uf': fecha(uf_), 'mun': fecha(mun)},
                  open(f'{OUT}/anm_cfem_agua.json', 'w', encoding='utf-8'), ensure_ascii=False)
        print(f"CFEM água: {n} linhas · substâncias {subs} · unidades {unid} · municípios {({g_: len(D) for g_, D in mun.items()})} · {len(sem)} sem código (ex.: {list(sem)[:5]})", flush=True)
        os.remove('/tmp/cfem.csv')
    # Anuário Mineral Brasileiro: produção e venda por UF (água mineral)
    amb = {}
    for a in (catalogo['anm'][1]['arquivos'] if len(catalogo['anm']) > 1 else []):
        if not a.lower().endswith('.csv'): continue
        url = a if a.startswith('http') else f"{ANM}/AMB/{a.lstrip('/').split('/')[-1]}"
        if not baixa_arquivo(url, '/tmp/amb.csv'): continue
        rd = abre_csv('/tmp/amb.csv'); cab = next(rd)
        iS = next((i for i, c in enumerate(cab) if low(c).strip().startswith('substancia')), None)
        so_agua = 'agua' in low(url.split('/')[-1])   # Agua_Mineral_Producao.csv: só água, todas as linhas
        # nenhuma coluna que identifique pessoa ou empresa (CPF, CNPJ, titular, razão social)
        fica = [i for i, c in enumerate(cab) if not re.search(r'cpf|cnpj|titular|razao|nome|empresa|processo', low(c))]
        linhas = [[r[i] for i in fica if i < len(r)] for r in rd if so_agua or (iS is not None and len(r) > iS and re.search(RECURSOS['agua'], low(r[iS])))]
        amb[url.split('/')[-1]] = {'colunas': [cab[i] for i in fica], 'linhas': linhas}
        print(f'AMB {url.split("/")[-1]}: colunas {cab} · {len(linhas)} linhas de água mineral', flush=True)
    if amb: json.dump(amb, open(f'{OUT}/anm_amb_agua.json', 'w', encoding='utf-8'), ensure_ascii=False)
    salva_catalogo()
print('resumo:', json.dumps({'parte': PARTE, 'ibge': len(catalogo['ibge']), 'pia': len(catalogo['pia']), 'ncm': len(catalogo['ncm']), 'anm': len(catalogo['anm'])}), flush=True)
