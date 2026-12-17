"""Levantamento da cadeia bovina para o Monitor (geozion.com.br): abate e carcaça, couro, indústria, confinamento e exportações.

Partes (--parte; quais rodam está em tools/bovinos/partes.txt):
  abate = IBGE, Pesquisa Trimestral do Abate (tabela 1092): cabeças e peso das carcaças por tipo de rebanho (bois,
          vacas, novilhos, novilhas, vitelos), Brasil e UF, série inteira
  couro = IBGE, Pesquisa Trimestral do Couro: couro cru adquirido por procedência (1088) e couro curtido por método (1090)
  pia   = IBGE, PIA-Produto (7752 e 10476): carne bovina, rações, couro curtido, artefatos de couro, selaria, calçados de couro
  comex = exportações por NCM, mês, país e UF (carne, miúdos, boi vivo, sebo, couro, calçados de couro, selaria, genética)
          e importação de genética e boi vivo
  censo = Censo Agro 2006: bovinos confinados (927) e inseminação/transferência de embriões (935); o Censo 2017 não perguntou
  busca = só lista tabelas do Censo Agro sobre bovinos e confinamento
Grava em bovinos/ (vai para a branch dados-brutos). O log mostra só o que achou e contagens.
"""
import json, os, re, sys, time, unicodedata, urllib.request
UA = {'User-Agent': 'GeoZion-radar/1.0 (+https://geozion.com.br)'}
OUT = 'bovinos'; os.makedirs(OUT, exist_ok=True)
PARTE = (sys.argv[sys.argv.index('--parte') + 1] if '--parte' in sys.argv else 'tudo')
faz = lambda p: PARTE in (p, 'tudo')
low = lambda s: unicodedata.normalize('NFKD', s or '').encode('ascii', 'ignore').decode().lower()
API = 'https://servicodados.ibge.gov.br/api/v3/agregados'
def get(url, t=180):
    for k in range(4):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=t) as r: return json.loads(r.read())
        except Exception as e:
            print(f'   tentativa {k + 1} falhou ({type(e).__name__}): {url[:120]}', flush=True); time.sleep(8 * (k + 1))
    return None
catalogo = {'gerado': time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()), 'ibge': [], 'pia': [], 'ncm': []}
def salva_catalogo(): json.dump(catalogo, open(f'{OUT}/catalogo_{PARTE}.json', 'w', encoding='utf-8'), ensure_ascii=False, indent=1)

# ---------------------------------------------------------------- 1. IBGE: abate (1092) e couro (1088), trimestral
def trimestral(t, nome):
    m = get(f'{API}/{t}/metadados', 120)
    if not m: print(f'{nome} {t}: sem metadados', flush=True); return
    pers = [str(p['id']) for p in (get(f'{API}/{t}/periodos', 120) or [])]   # série inteira (desde 1997)
    vs = '|'.join(str(v['id']) for v in m.get('variaveis', [])[:8])
    filtro, desc = [], []
    for c in m.get('classificacoes', []):
        cn, cats = low(c.get('nome')), c.get('categorias', [])
        if 'referencia temporal' in cn: esc = [x for x in cats if 'total do trimestre' in low(x['nome'])] or cats[:1]
        elif 'inspecao' in cn: esc = [x for x in cats if low(x['nome']).strip() == 'total'] or cats[:1]
        else: esc = cats   # tipo de rebanho e afins: todas as categorias
        filtro.append(f"{c['id']}[{','.join(str(x['id']) for x in esc)}]"); desc.append([c['id'], c.get('nome'), [[x['id'], x['nome']] for x in esc]])
    print(f"{nome} {t}: {(m.get('nome') or '')[:110]} · {len(pers)} trimestres ({pers[:1]}…{pers[-1:]}) · variáveis {[[v['id'], v['nome']] for v in m.get('variaveis', [])]}", flush=True)
    for d_ in desc: print(f'   classificação {d_[0]} {d_[1]}: {[x[1] for x in d_[2]]}', flush=True)
    out = {'tabela': t, 'nome': m.get('nome'), 'variaveis': [[v['id'], v['nome'], v.get('unidade')] for v in m.get('variaveis', [])], 'classificacoes': desc, 'periodos': pers}
    for nv in ('N1', 'N3'):
        partes = []
        for i in range(0, len(pers), 16):   # 4 anos por consulta
            d = get(f"{API}/{t}/periodos/{'|'.join(pers[i:i + 16])}/variaveis/{vs}?localidades={nv}[all]&classificacao={'|'.join(filtro)}", 400)
            if d is None: print(f'   {nv} {pers[i]}…: sem resposta', flush=True); continue
            partes.append(d)
        n = sum(1 for d in partes for v in d for r in v.get('resultados', []) for s in r.get('series', []) for x in s.get('serie', {}).values() if x not in ('-', '...', 'X', None))
        print(f'   {nv}: {len(partes)} blocos, {n} valores', flush=True); out[nv] = partes
    json.dump(out, open(f'{OUT}/ibge_{t}.json', 'w', encoding='utf-8'), ensure_ascii=False)
    catalogo['ibge'].append({'tabela': t, 'nome': m.get('nome'), 'arquivo': f'ibge_{t}.json'})
LISTA = None
def lista():
    global LISTA
    if LISTA is None: LISTA = get(API, 300) or []
    return LISTA
def acha(pesq, *palavras, padrao=None):
    achou = [(str(p.get('nome')), a['id'], a['nome']) for p in lista() if re.search(pesq, low(p.get('nome')))
             for a in p.get('agregados', []) if all(w in low(a.get('nome')) for w in palavras)]
    for x in achou[:12]: print(f'   achada: {x[1]} · {x[2][:120]} ({x[0][:50]})', flush=True)
    ids = [int(x[1]) for x in achou]
    return padrao if (padrao in ids or not ids) else ids[0]
if faz('abate'): trimestral(acha('abate', 'bovinos', 'carca', padrao=1092), 'Abate'); salva_catalogo()
if faz('couro'):
    trimestral(acha('couro', 'couro', padrao=1088), 'Couro')
    trimestral(acha('couro', 'curtido', 'metodo', padrao=1090), 'Couro curtido'); salva_catalogo()
def simples(t, nome, todas=r'finalidade'):
    """Tabela do Censo Agro: 'Total' em cada classificação, menos as que casam com `todas` (vêm todas as categorias). Brasil e UFs."""
    m = get(f'{API}/{t}/metadados', 120)
    if not m: print(f'{nome} {t}: sem metadados', flush=True); return
    pers = [str(p['id']) for p in (get(f'{API}/{t}/periodos', 120) or [])]
    filtro, desc = [], []
    for c in m.get('classificacoes', []):
        cats = c.get('categorias', [])
        esc = cats if re.search(todas, low(c.get('nome'))) else ([x for x in cats if low(x['nome']).strip() == 'total'] or cats[:1])
        filtro.append(f"{c['id']}[{','.join(str(x['id']) for x in esc)}]"); desc.append([c['id'], c.get('nome'), [[x['id'], x['nome']] for x in esc]])
    print(f"{nome} {t}: {(m.get('nome') or '')[:140]} · períodos {pers} · variáveis {[[v['id'], v['nome'], v.get('unidade')] for v in m.get('variaveis', [])]}", flush=True)
    for d_ in desc: print(f'   classificação {d_[0]} {d_[1]}: {[x[1] for x in d_[2]]}', flush=True)
    vs = '|'.join(str(v['id']) for v in m.get('variaveis', []))
    out = {'tabela': t, 'nome': m.get('nome'), 'variaveis': [[v['id'], v['nome'], v.get('unidade')] for v in m.get('variaveis', [])], 'classificacoes': desc, 'periodos': pers}
    for nv in ('N1', 'N3'):
        d = get(f"{API}/{t}/periodos/{'|'.join(pers)}/variaveis/{vs}?localidades={nv}[all]&classificacao={'|'.join(filtro)}", 400)
        n = sum(1 for v in d or [] for r in v.get('resultados', []) for s_ in r.get('series', []) for x in s_.get('serie', {}).values() if x not in ('-', '...', 'X', None))
        print(f'   {nv}: {n} valores', flush=True); out[nv] = [d] if d else []
    json.dump(out, open(f'{OUT}/ibge_{t}.json', 'w', encoding='utf-8'), ensure_ascii=False)
    catalogo['ibge'].append({'tabela': t, 'nome': m.get('nome'), 'arquivo': f'ibge_{t}.json'})
if faz('censo'):   # Censo Agro 2006: bovinos confinados (927) e inseminação artificial e transferência de embriões (935); o Censo 2017 não perguntou
    simples(927, 'Confinamento 2006'); simples(935, 'Inseminação 2006'); salva_catalogo()
if faz('busca'):   # só lista: onde o IBGE tem confinamento, sistema de criação ou finalidade do rebanho bovino
    achados = []
    for p in lista():
        for a in p.get('agregados', []):
            n = low(a.get('nome'))
            if 'confin' in n or ('bovino' in n and re.search(r'censo agro', low(p.get('nome')))):
                achados.append([a['id'], a['nome'], p.get('nome')])
    print(f'busca: {len(achados)} tabelas', flush=True)
    for t, nome, pesq in achados[:60]:
        m = get(f'{API}/{t}/metadados', 120) or {}
        cl = [[c['id'], c['nome'], [x['nome'] for x in c.get('categorias', []) if re.search(r'confin|sistema|pasto|semi|corte|leite|finalidade', low(x['nome']))][:12]] for c in m.get('classificacoes', [])]
        cl = [c for c in cl if c[2] or re.search(r'confin|sistema|finalidade', low(c[1]))]
        print(f"   {t} · {nome[:140]} · períodos {m.get('periodicidade', {}).get('inicio')}–{m.get('periodicidade', {}).get('fim')} · variáveis {[v['nome'][:40] for v in m.get('variaveis', [])][:6]}", flush=True)
        for c in cl: print(f'      classificação {c[0]} {c[1]}: {c[2]}', flush=True)
        catalogo['ibge'].append({'tabela': t, 'nome': nome, 'pesquisa': pesq, 'classificacoes': cl})
    salva_catalogo()

# ---------------------------------------------------------------- 2. PIA-Produto (indústria; só Brasil; um produto por consulta)
def da_cadeia(nome):
    n = low(nome); cod = (nome or '').split(' ')[0]
    bov = 'bovin' in n and 'exceto bovin' not in n
    outras = re.search(r'\bovin|caprin|suin|reptei|reptil|peixe|sintetic|plastic', n)   # \bovin não pega "bovinos"
    if re.match(r'101\d\.', cod): return bov                                  # abate e carnes: só bovinos
    if cod.startswith('1066.'): return True                                    # rações: o IBGE não separa por espécie; vem tudo para ver os nomes
    if re.match(r'15[0-2]\d\.', cod): return bool(bov or (not outras and re.search(r'couro|sela|seleir|correei|correar|arreio', n)))
    if re.match(r'153\d\.', cod): return 'couro' in n                        # calçados de couro
    return False
def junta(d, dados):
    for v in d or []:
        for r in v.get('resultados', []):
            cl = r.get('classificacoes') or []
            it = list(cl[-1].get('categoria', {}).items()) if cl else []
            if not it: continue
            cid, cnome = it[0]
            for se in r.get('series', [])[:1]:
                x = dados.setdefault(str(cid), {'nome': cnome, 'var': []})
                x['var'] = [y for y in x['var'] if y[0] != v.get('id')] + [[v.get('id'), v.get('variavel'), v.get('unidade'), se.get('serie', {})]]
if faz('pia'):
    for t in (7752, 10476):
        m = get(f'{API}/{t}/metadados', 120)
        if not m: continue
        pers = [str(p['id']) for p in (get(f'{API}/{t}/periodos', 120) or [])]
        vs = '|'.join(str(v['id']) for v in m.get('variaveis', [])[:8])
        for c in m.get('classificacoes', []):
            cats = [x for x in c.get('categorias', []) if da_cadeia(x.get('nome'))]
            if not cats: continue
            print(f"PIA {t} · {len(cats)} produtos: " + '; '.join(x['nome'][:70] for x in cats), flush=True)
            arq = f"pia_{t}_{c['id']}.json"; dados = {}
            if os.path.exists(f'{OUT}/{arq}'):
                try: dados = json.load(open(f'{OUT}/{arq}', encoding='utf-8'))
                except Exception: dados = {}
            for x in [x for x in cats if str(x['id']) not in dados]:
                d = get(f"{API}/{t}/periodos/{'|'.join(pers)}/variaveis/{vs}?localidades=N1[all]&classificacao={c['id']}[{x['id']}]", 400)
                if d is None: print(f"   {x['nome'][:60]}: sem resposta", flush=True); continue
                junta(d, dados); json.dump(dados, open(f'{OUT}/{arq}', 'w', encoding='utf-8'), ensure_ascii=False)
            catalogo['pia'].append({'tabela': t, 'classif': c['id'], 'arquivo': arq, 'periodos': pers, 'produtos': [[x['id'], x['nome']] for x in cats]})
    salva_catalogo()

# ---------------------------------------------------------------- 3. Comex Stat (exportação por grupo; importação só de genética e boi vivo)
GRUPO = {'0102': 'vivo', '0201': 'carne', '0202': 'carne', '0206': 'carne', '0210': 'carne', '1602': 'carne', '1502': 'sebo', '0511': 'genetica',
         '4101': 'couro', '4104': 'couro', '4107': 'couro', '4201': 'selaria', '6403': 'calcado'}
SO_BOVINO = {'0206', '0210', '1602', '1502', '0511', '4101', '4104', '4107'}   # capítulos que misturam espécies
def comex(corpo):
    r = urllib.request.Request('https://api-comexstat.mdic.gov.br/general', data=json.dumps(corpo).encode(), headers={**UA, 'Content-Type': 'application/json'})
    for k in range(4):
        try:
            with urllib.request.urlopen(r, timeout=300) as x: return json.loads(x.read())['data']['list']
        except Exception as e: print(f'   comex tentativa {k + 1} ({type(e).__name__})', flush=True); time.sleep(15 * (k + 1))
    return None
def campo(row, *nomes):
    for n in nomes:
        if n in row: return row[n]
    return None
def ncm_de(r):
    cod = str(campo(r, 'coNcm', 'ncmCode') or campo(r, 'ncm')); return cod if re.fullmatch(r'\d{8}', cod) else str(campo(r, 'ncm'))
if faz('comex'):
    ncms = {}
    for fluxo in ('export', 'import'):
        for r in comex({'flow': fluxo, 'monthDetail': False, 'period': {'from': '2019-01', 'to': '2025-12'}, 'filters': [{'filter': 'heading', 'values': list(GRUPO)}],
                        'details': ['ncm'], 'metrics': ['metricFOB', 'metricKG']}) or []:
            cod = str(campo(r, 'coNcm', 'ncmCode') or ''); nome = str(campo(r, 'ncm', 'noNcmpt') or '')
            if not re.fullmatch(r'\d{8}', cod): cod, nome = (nome, cod) if re.fullmatch(r'\d{8}', nome) else (cod, nome)
            cap = cod[:4]
            if cap not in GRUPO or (cap in SO_BOVINO and not re.search(r'bovin|bufal', low(nome))): continue
            ncms[cod] = {'ncm': cod, 'nome': nome, 'grupo': GRUPO[cap]}
        time.sleep(3)
    for v in sorted(ncms.values(), key=lambda x: x['ncm']): print(f"NCM {v['ncm']} [{v['grupo']}]: {v['nome'][:110]}", flush=True)
    catalogo['ncm'] = list(ncms.values())
    up = None
    try: up = json.loads(urllib.request.urlopen(urllib.request.Request('https://api-comexstat.mdic.gov.br/general/dates/updated', headers=UA), timeout=60).read())['data']
    except Exception: pass
    ult = f"{up['year']}-{int(up['monthNumber']):02d}" if up else '2026-11'
    grupos = sorted(set(v['grupo'] for v in ncms.values()))
    for fluxo, gs in (('export', grupos), ('import', [g for g in grupos if g in ('genetica', 'vivo')])):
        mes, ano_uf = [], []
        for ano in range(2019, int(ult[:4]) + 1):
            per = {'from': f'{ano}-01', 'to': ult if ano == int(ult[:4]) else f'{ano}-12'}
            for g in gs:
                lst = [c for c, v in ncms.items() if v['grupo'] == g]
                A = comex({'flow': fluxo, 'monthDetail': True, 'period': per, 'filters': [{'filter': 'ncm', 'values': lst}], 'details': ['ncm', 'country'], 'metrics': ['metricFOB', 'metricKG']}); time.sleep(3)
                B = comex({'flow': fluxo, 'monthDetail': False, 'period': per, 'filters': [{'filter': 'ncm', 'values': lst}], 'details': ['ncm', 'country', 'state'], 'metrics': ['metricFOB', 'metricKG']}); time.sleep(3)
                for r in A or []:
                    mes.append([str(campo(r, 'year', 'coAno')), int(campo(r, 'monthNumber', 'coMes') or 0), ncm_de(r), campo(r, 'country', 'noPaispt') or '',
                                round(float(r.get('metricKG') or 0)), round(float(r.get('metricFOB') or 0))])
                for r in B or []:
                    ano_uf.append([str(campo(r, 'year', 'coAno') or ano), ncm_de(r), campo(r, 'country', 'noPaispt') or '', campo(r, 'state', 'noUf', 'sgUf') or '',
                                   round(float(r.get('metricKG') or 0)), round(float(r.get('metricFOB') or 0))])
                print(f"Comex {fluxo} {ano} {g}: {'sem resposta' if A is None else len(A)} linhas mês×país, {'sem resposta' if B is None else len(B)} ano×país×UF", flush=True)
        json.dump({'atualizado': ult, 'fluxo': fluxo, 'ncm': ncms, 'mes_pais': mes, 'col_mes_pais': ['ano', 'mes', 'ncm', 'pais', 'kg', 'fob_usd'],
                   'ano_pais_uf': ano_uf, 'col_ano_pais_uf': ['ano', 'ncm', 'pais', 'uf', 'kg', 'fob_usd']},
                  open(f'{OUT}/comex_{fluxo}.json', 'w', encoding='utf-8'), ensure_ascii=False)
    salva_catalogo()
print('resumo:', json.dumps({'parte': PARTE, 'ibge': len(catalogo['ibge']), 'pia': len(catalogo['pia']), 'ncm': len(catalogo['ncm'])}), flush=True)
