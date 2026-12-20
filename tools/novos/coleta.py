"""GeoZion · levantamento inicial de fontes novas do Monitor (dados públicos, só leitura).

Partes (tools/novos/partes.txt):
  defeso  tabela oficial do Ministério da Pesca com todos os defesos vigentes (HTML + tabelas lidas pelo pandas)
  etanol  preço semanal do etanol pago ao produtor em SP (MAPA, PDF) e relatórios quinzenais da UNICA (vendas de etanol)
  feijao  preços agropecuários da Conab (arquivos do Portal de Informações), só as linhas de feijão
  trigo   importações e exportações de trigo e farinha de trigo (Comex Stat/MDIC), por país, NCM, estado e ano
  anp     preço semanal nos postos (ANP, Levantamento de Preços de Combustíveis): resumos das últimas semanas e série por estado desde 2013

Grava tudo em novos/ (a workflow leva para a branch dados-brutos). O repositório é público:
nada de dado pessoal; o log mostra só contagens, nomes de arquivo e erros.
Uso: python tools/novos/coleta.py --parte defeso|etanol|feijao|trigo|pessego|precos|anp
"""
import datetime as dt, html as H, io, json, os, re, socket, subprocess, sys, time, urllib.parse, urllib.request

# só IPv4: no runner do GitHub o gov.br do MPA respondeu por IPv6 com "Network is unreachable"
_gai = socket.getaddrinfo
socket.getaddrinfo = lambda host, port, family=0, type=0, proto=0, flags=0: _gai(host, port, socket.AF_INET, type, proto, flags)

UA = {'User-Agent': 'Mozilla/5.0 (X11; Linux x86_64) GeoZion-Monitor/1.0 (+https://geozion.com.br)'}
OUT = 'novos'
os.makedirs(OUT, exist_ok=True)
LOG = {}


def log(k, v):
    LOG[k] = v
    print(k, '=', v if not isinstance(v, (list, dict)) else json.dumps(v, ensure_ascii=False)[:600], flush=True)


def baixa(url, timeout=90, dados=None, h=None, tentativas=3):
    erro = None
    for i in range(tentativas):
        try:
            req = urllib.request.Request(url, data=dados, headers={**UA, **(h or {})})
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.read()
        except Exception as e:
            erro = e
            time.sleep(4 * (i + 1))
    raise erro


def grava(nome, conteudo):
    p = os.path.join(OUT, nome)
    if isinstance(conteudo, (dict, list)):
        with open(p, 'w', encoding='utf-8') as f:
            json.dump(conteudo, f, ensure_ascii=False, indent=1)
    elif isinstance(conteudo, bytes):
        open(p, 'wb').write(conteudo)
    else:
        open(p, 'w', encoding='utf-8').write(conteudo)
    return p


def pdf_txt(pdf_bytes):
    open('/tmp/x.pdf', 'wb').write(pdf_bytes)
    r = subprocess.run(['pdftotext', '-layout', '/tmp/x.pdf', '-'], capture_output=True)
    return r.stdout.decode('utf-8', 'replace')


def links(html, base):
    out = []
    for m in re.finditer(r'<a\b[^>]*href="([^"]+)"[^>]*>(.*?)</a>', html, flags=re.S | re.I):
        href = H.unescape(m.group(1)).strip()
        txt = re.sub(r'\s+', ' ', H.unescape(re.sub(r'<[^>]+>', ' ', m.group(2)))).strip()
        out.append((urllib.parse.urljoin(base, href), txt))
    return out


# ------------------------------------------------------------------ defeso (MPA)
def defeso():
    import pandas as pd
    url = 'https://www.gov.br/mpa/pt-br/assuntos/pesca/periodo-de-defeso-1/acesse-aqui-a-planilha-com-todos-os-defesos-vigentes'
    b = baixa(url)
    grava('defeso.html', b)
    txt = b.decode('utf-8', 'replace')
    log('defeso_html_bytes', len(b))
    try:
        tabs = pd.read_html(io.StringIO(txt))
        out = []
        for t in tabs:
            t = t.astype(str)
            out.append({'colunas': [str(c) for c in t.columns], 'linhas': t.values.tolist()})
        grava('defeso_tabelas.json', out)
        log('defeso_tabelas', [len(t['linhas']) for t in out])
    except Exception as e:
        log('defeso_tabelas_erro', f'{type(e).__name__}: {e}')
    # página-mãe (textos e links das normas)
    try:
        mae = 'https://www.gov.br/mpa/pt-br/assuntos/pesca/periodo-de-defeso-1'
        b2 = baixa(mae)
        grava('defeso_pagina.html', b2)
        L = [(u, t) for u, t in links(b2.decode('utf-8', 'replace'), mae) if 'defeso' in (u + t).lower()]
        grava('defeso_links.json', L)
        log('defeso_links', len(L))
    except Exception as e:
        log('defeso_pagina_erro', type(e).__name__)


# ------------------------------------------------------------------ etanol (MAPA + UNICA)
MAPA_PRECOS = 'https://www.gov.br/agricultura/pt-br/assuntos/sustentabilidade/agroenergia/precos'
MAPA_ANTIGOS = [   # versões anteriores do mesmo PDF (série do ano anterior, para comparar com o mesmo período)
    'https://www.gov.br/agricultura/pt-br/assuntos/sustentabilidade/agroenergia/arquivos-precos/009PREOSEMANALDOETANOLPAGOAOPRODUTORNOESTADODESOPAULO_04122025.pdf',
    'https://www.gov.br/agricultura/pt-br/assuntos/sustentabilidade/agroenergia/arquivos-precos/009PREOSEMANALDOETANOLPAGOAOPRODUTORNOESTADODESOPAULO_06112025.pdf/@@download/file',
    'https://www.gov.br/agricultura/pt-br/assuntos/sustentabilidade/agroenergia/arquivos-precos/009PREOSEMANALDOETANOLPAGOAOPRODUTORNOESTADODESOPAULO_05092025.pdf',
    'https://www.gov.br/agricultura/pt-br/assuntos/sustentabilidade/agroenergia/arquivos-precos/009PREOSEMANALDOETANOLPAGOAOPRODUTORNOESTADODESOPAULO_14012025.pdf/@@download/file',
    'https://www.gov.br/agricultura/pt-br/assuntos/sustentabilidade/agroenergia/arquivos-precos/009PREOSEMANALDOETANOLPAGOAOPRODUTORNOESTADODESOPAULO_11092026.pdf',
]


def etanol():
    if os.environ.get('SO_UNICA'):
        return unica()
    # MAPA: página de preços e todos os PDFs listados (nomes e datas), com o texto do 009 (semanal SP)
    try:
        pg = baixa(MAPA_PRECOS).decode('utf-8', 'replace')
        grava('mapa_precos.html', pg)
        L = sorted({u for u, t in links(pg, MAPA_PRECOS) if re.search(r'arquivos-precos/.+\.pdf', u, re.I)})
        grava('mapa_precos_links.json', L)
        log('mapa_pdfs_listados', len(L))
        for u in L:
            nome = re.search(r'arquivos-precos/([^/]+?\.pdf)', u, re.I).group(1)
            if not re.match(r'0(09|11|12|14)', nome):
                continue
            try:
                t = pdf_txt(baixa(u))
                grava('mapa_' + nome.replace('.pdf', '.txt'), t)
                log('mapa_' + nome[:3], f'{nome} · {len(t)} caracteres')
            except Exception as e:
                log('mapa_erro_' + nome[:3], type(e).__name__)
    except Exception as e:
        log('mapa_pagina_erro', f'{type(e).__name__}: {e}')
    for u in MAPA_ANTIGOS:
        nome = re.search(r'(009[^/]+?\.pdf)', u).group(1)
        try:
            t = pdf_txt(baixa(u))
            grava('mapa_antigo_' + nome.replace('.pdf', '.txt'), t)
            log('mapa_antigo_' + nome[-12:-4], len(t))
        except Exception as e:
            log('mapa_antigo_erro_' + nome[-12:-4], type(e).__name__)
    # MAPA: histórico das versões publicadas do 009 (datas no nome do arquivo), pela listagem da pasta
    try:
        pasta = 'https://www.gov.br/agricultura/pt-br/assuntos/sustentabilidade/agroenergia/arquivos-precos'
        pg = baixa(pasta).decode('utf-8', 'replace')
        L = sorted({u for u, t in links(pg, pasta) if '009PRE' in u.upper()})
        grava('mapa_pasta_009.json', L)
        log('mapa_pasta_009', len(L))
    except Exception as e:
        log('mapa_pasta_erro', type(e).__name__)

    unica()


PDF_RE = re.compile(r'(?:https?://(?:www\.)?unicadata\.com\.br/)?(arquivos/pdfs/\d{4}/\d{2}/[0-9a-fA-F]{32}\.pdf)')


def unica():
    # listagens do unicadata: guarda o HTML cru (para entender o formato) e procura PDFs em qualquer lugar do texto
    achados = {}
    for n in (63, 135, 157):
        u = f'https://unicadata.com.br/listagem.php?idMn={n}'
        try:
            p = baixa(u, 60).decode('utf-8', 'replace')
            grava(f'unica_listagem_{n}.html', p)
            pdfs = sorted(set(PDF_RE.findall(p)))
            outros = sorted(set(re.findall(r'(?:href|action|src|onclick)\s*=\s*["\']([^"\']+)', p)))
            achados[n] = {'pdfs': pdfs, 'links': [x for x in outros if not re.search(r'\.(css|js|png|jpe?g|svg|ico)(\?|$)', x)][:200]}
            log(f'unica_listagem_{n}', f'{len(p)} bytes, {len(pdfs)} PDFs')
        except Exception as e:
            log(f'unica_listagem_{n}_erro', type(e).__name__)
    # páginas de detalhe da listagem 63 (relatórios de safra): segue até 40 links internos e junta os PDFs
    vistos = set()
    for x in achados.get(63, {}).get('links', []):
        if len(vistos) >= 40: break
        if not re.search(r'(conteudo|listagem|detalhe|relatorio|download)[^/]*\.php', x, re.I) or 'idMn=63' == x.split('?')[-1]: continue
        u = urllib.parse.urljoin('https://unicadata.com.br/', x)
        if u in vistos: continue
        vistos.add(u)
        try:
            p = baixa(u, 60).decode('utf-8', 'replace')
            if len(vistos) <= 3: grava(f'unica_detalhe_{len(vistos)}.html', p)
            for q in PDF_RE.findall(p): achados.setdefault('detalhes', {'pdfs': []})['pdfs'].append(q)
            time.sleep(1)
        except Exception as e:
            log('unica_detalhe_erro', type(e).__name__)
    try:
        p = baixa('https://observatoriodacana.com.br/', 60).decode('utf-8', 'replace')
        grava('observatorio_home.html', p)
        achados['observatorio'] = {'pdfs': sorted(set(re.findall(r'https?://[^"\'\s>]+\.pdf', p))),
                                   'links': sorted(set(re.findall(r'href\s*=\s*["\']([^"\']+)', p)))[:300]}
        log('observatorio_home', len(p))
    except Exception as e:
        log('observatorio_erro', type(e).__name__)
    grava('unica_achados.json', achados)
    todos = []
    for v in achados.values():
        for q in v.get('pdfs', []):
            q = q if q.startswith('http') else 'https://unicadata.com.br/' + q
            if q not in todos: todos.append(q)
    log('unica_pdfs_achados', len(todos))
    n = 0
    for x in todos[:80]:
        try:
            txt = pdf_txt(baixa(x, 90))
            if not re.search(r'quinzen', txt, re.I): continue
            pos = re.search(r'Posi[cç][aã]o at[eé]\s*(\d{2})/(\d{2})/(\d{4})', txt)
            nome = f'unica_{pos.group(3)}{pos.group(2)}{pos.group(1)}.txt' if pos else f'unica_sem_data_{n:03d}.txt'
            grava(nome, f'# fonte: {x}\n' + txt)
            n += 1
            time.sleep(1)
        except Exception as e:
            log('unica_pdf_erro', type(e).__name__)
    log('unica_pdfs_baixados', n)


def unica_antigo():
    # UNICA: catálogo das listagens do unicadata e os PDFs quinzenais mais recentes
    cat = {}
    try:
        home = 'https://unicadata.com.br/'
        pg = baixa(home).decode('utf-8', 'replace')
        grava('unica_home.html', pg)
        idmn = sorted({int(m) for m in re.findall(r'listagem\.php\?idMn=(\d+)', pg)} | {63, 93, 100, 101, 102})
        log('unica_listagens', idmn)
        for n in idmn:
            u = f'https://unicadata.com.br/listagem.php?idMn={n}'
            try:
                p = baixa(u, 60).decode('utf-8', 'replace')
                itens = [(x, t) for x, t in links(p, u) if re.search(r'\.pdf', x, re.I)]
                tit = re.search(r'<title>(.*?)</title>', p, re.S | re.I)
                cat[n] = {'titulo': tit.group(1).strip() if tit else '', 'pdfs': itens}
                time.sleep(1)
            except Exception as e:
                cat[n] = {'erro': type(e).__name__}
        grava('unica_catalogo.json', cat)
        log('unica_pdfs_por_listagem', {k: len(v.get('pdfs', [])) for k, v in cat.items()})
    except Exception as e:
        log('unica_home_erro', f'{type(e).__name__}: {e}')
    # escolhe a listagem dos relatórios quinzenais (a que tem mais itens com "quinzen"/"safra") e baixa os 70 mais recentes
    melhor = None
    for n, v in cat.items():
        k = sum(1 for x, t in v.get('pdfs', []) if re.search(r'quinzen|acompanhamento|posi[cç][aã]o', t, re.I))
        if k and (not melhor or k > melhor[1]):
            melhor = (n, k)
    log('unica_listagem_escolhida', melhor)
    if melhor:
        vistos, n = set(), 0
        for x, t in cat[melhor[0]]['pdfs']:
            if x in vistos:
                continue
            vistos.add(x)
            try:
                txt = pdf_txt(baixa(x, 90))
                pos = re.search(r'Posi[cç][aã]o at[eé]\s*(\d{2})/(\d{2})/(\d{4})', txt)
                nome = f'unica_{pos.group(3)}{pos.group(2)}{pos.group(1)}.txt' if pos else f'unica_sem_data_{n:03d}.txt'
                grava(nome, f'# fonte: {x}\n# titulo: {t}\n' + txt)
                n += 1
                time.sleep(1)
            except Exception as e:
                log('unica_pdf_erro', type(e).__name__)
            if n >= 70:
                break
        log('unica_pdfs_baixados', n)


# ------------------------------------------------------------------ feijão (Conab)
CONAB_CANDIDATOS = ['PrecosSemanalUF.txt', 'PrecosMensalUF.txt', 'PrecosSemanalMunicipio.txt', 'PrecosMensalMunicipio.txt']


def feijao():
    base = 'https://portaldeinformacoes.conab.gov.br/'
    arquivos = []
    for pg in ('download-arquivos.html', 'precos-agropecuarios.html', ''):
        try:
            h = baixa(base + pg, 60).decode('utf-8', 'replace')
            grava('conab_' + (pg or 'home').replace('.html', '') + '.html', h)
            L = [(u, t) for u, t in links(h, base + pg) if re.search(r'\.(txt|csv|xlsx?|zip)(\?|$)', u, re.I)]
            arquivos += L
            log('conab_links_' + (pg or 'home'), len(L))
        except Exception as e:
            log('conab_erro_' + (pg or 'home'), type(e).__name__)
    grava('conab_arquivos.json', arquivos)
    alvos = [u for u, t in arquivos if re.search(r'pre[cç]o', u + t, re.I)]
    alvos += [base + 'downloads/arquivos/' + c for c in CONAB_CANDIDATOS]
    feitos = set()
    for u in alvos:
        nome = u.rstrip('/').split('/')[-1].split('?')[0]
        if nome in feitos:
            continue
        try:
            req = urllib.request.Request(u, headers=UA)
            with urllib.request.urlopen(req, timeout=300) as r:
                cab, linhas, n, prods = None, [], 0, {}
                for raw in r:
                    s = raw.decode('latin-1').rstrip('\r\n')
                    if cab is None:
                        cab = s
                        continue
                    n += 1
                    campos = re.split(r'[;\t|]', s)
                    if len(campos) > 1:
                        p = campos[0] if not campos[0].isdigit() else campos[1]
                    if 'FEIJ' in s.upper():
                        linhas.append(s)
                    if n <= 200000:   # amostra dos produtos para entender a estrutura
                        for c in campos[:4]:
                            if re.search(r'[A-Za-z]{4}', c) and len(prods) < 400:
                                prods[c] = prods.get(c, 0) + 1
            grava('conab_feijao_' + nome, cab + '\n' + '\n'.join(linhas))
            grava('conab_campos_' + nome + '.json', {'cabecalho': cab, 'linhas_total': n, 'linhas_feijao': len(linhas), 'valores_frequentes': sorted(prods.items(), key=lambda x: -x[1])[:120]})
            log('conab_' + nome, f'{n} linhas, {len(linhas)} de feijão')
            feitos.add(nome)
        except Exception as e:
            log('conab_erro_' + nome, f'{type(e).__name__}: {str(e)[:120]}')


# ------------------------------------------------------------------ trigo (Comex Stat)
API = 'https://api-comexstat.mdic.gov.br'


def comex(corpo):
    r = json.loads(baixa(API + '/general', 300, json.dumps(corpo).encode(), {'Content-Type': 'application/json'}))
    time.sleep(12)   # a API limita o ritmo de consultas
    return r['data']['list']


def trigo():
    up = json.loads(baixa(API + '/general/dates/updated', 60))['data']
    ano, mes = int(up['year']), int(up['monthNumber'])
    fim = f'{ano}-{mes:02d}'
    log('comex_atualizado', fim)
    res = {'atualizado': fim, 'gerado': dt.datetime.utcnow().strftime('%Y-%m-%dT%H:%MZ')}
    ncm = ['10011100', '10011900', '10019100', '10019900', '11010010', '11010020']
    try:
        res['imp_pais_ncm_mensal'] = comex({'flow': 'import', 'monthDetail': True, 'period': {'from': '2015-01', 'to': fim},
                                            'filters': [{'filter': 'ncm', 'values': ncm}], 'details': ['country', 'ncm'], 'metrics': ['metricFOB', 'metricKG']})
        log('imp_pais_ncm_mensal', len(res['imp_pais_ncm_mensal']))
    except Exception as e:
        log('erro_imp_pais', f'{type(e).__name__}: {e}')
    try:
        res['imp_uf_mensal'] = comex({'flow': 'import', 'monthDetail': True, 'period': {'from': '2015-01', 'to': fim},
                                      'filters': [{'filter': 'heading', 'values': ['1001']}], 'details': ['state'], 'metrics': ['metricFOB', 'metricKG']})
        log('imp_uf_mensal', len(res['imp_uf_mensal']))
    except Exception as e:
        log('erro_imp_uf', f'{type(e).__name__}: {e}')
    try:
        res['imp_urf_anual'] = comex({'flow': 'import', 'monthDetail': False, 'period': {'from': f'{ano - 2}-01', 'to': fim},
                                      'filters': [{'filter': 'heading', 'values': ['1001']}], 'details': ['urf'], 'metrics': ['metricKG']})
        log('imp_urf_anual', len(res['imp_urf_anual']))
    except Exception as e:
        log('erro_imp_urf', f'{type(e).__name__}: {e}')
    try:
        res['exp_pais_mensal'] = comex({'flow': 'export', 'monthDetail': True, 'period': {'from': '2015-01', 'to': fim},
                                        'filters': [{'filter': 'heading', 'values': ['1001']}], 'details': ['country'], 'metrics': ['metricFOB', 'metricKG']})
        log('exp_pais_mensal', len(res['exp_pais_mensal']))
    except Exception as e:
        log('erro_exp', f'{type(e).__name__}: {e}')
    if mes < 12:
        de = f'2015-{mes + 1:02d}'; ate = f'{ano - 1}-12'
        for k, fl, flt, det in (('imp_pais_ncm_mensal', 'import', [{'filter': 'ncm', 'values': ncm}], ['country', 'ncm']),
                                ('imp_uf_mensal', 'import', [{'filter': 'heading', 'values': ['1001']}], ['state']),
                                ('exp_pais_mensal', 'export', [{'filter': 'heading', 'values': ['1001']}], ['country'])):
            try:
                L = comex({'flow': fl, 'monthDetail': True, 'period': {'from': de, 'to': ate}, 'filters': flt, 'details': det, 'metrics': ['metricFOB', 'metricKG']})
                res[k] = res.get(k, []) + L
                log(k + '_meses_restantes', len(L))
            except Exception as e:
                log('erro_restantes_' + k, f'{type(e).__name__}: {e}')
    grava('trigo_comex.json', res)


# ------------------------------------------------------------------ pêssego (PAM 1613, produto 2742) e comércio exterior
SIDRA = 'https://apisidra.ibge.gov.br/values'
UFC = {'11': 'RO', '12': 'AC', '13': 'AM', '14': 'RR', '15': 'PA', '16': 'AP', '17': 'TO', '21': 'MA', '22': 'PI', '23': 'CE', '24': 'RN',
       '25': 'PB', '26': 'PE', '27': 'AL', '28': 'SE', '29': 'BA', '31': 'MG', '32': 'ES', '33': 'RJ', '35': 'SP', '41': 'PR', '42': 'SC',
       '43': 'RS', '50': 'MS', '51': 'MT', '52': 'GO', '53': 'DF'}
VK = {'214': 'q', '215': 'v', '216': 'a'}


def sidra(url):
    for i in range(5):
        try:
            return json.loads(baixa(url, 180, tentativas=1))
        except Exception as e:
            print('   sidra tentativa', i + 1, type(e).__name__, flush=True)
            time.sleep(20 * (i + 1))
    raise RuntimeError('SIDRA sem resposta')


def num(v):
    return float(v) if re.fullmatch(r'-?\d+(\.\d+)?', v or '') else None


def pessego():
    # mesma série que o tools/sidra_cache.py do site grava em site/sidra/serie_<produto>.json (Brasil, UFs e municípios ano a ano)
    base, c, v, y0 = '/t/1613', 'c82/2742', '214,215,216', 2001
    br, uf, mun = {}, {}, {}
    for r in sidra(f'{SIDRA}{base}/n1/all/v/{v}/p/all/{c}')[1:]:
        y, k, x = int(r['D3C']), VK.get(r['D2C']), num(r['V'])
        if k and y >= y0 and x is not None: br.setdefault(y, {})[k] = x
    for r in sidra(f'{SIDRA}{base}/n3/all/v/{v}/p/all/{c}')[1:]:
        y, k, x, s_ = int(r['D3C']), VK.get(r['D2C']), num(r['V']), UFC.get(r['D1C'])
        if k and s_ and y >= y0 and x is not None: uf.setdefault(s_, {}).setdefault(y, {})[k] = x
    fim = max(br)
    for y in range(y0, fim + 1):
        for r in sidra(f'{SIDRA}{base}/n6/all/v/{v}/p/{y}/{c}')[1:]:
            k, x = VK.get(r['D2C']), num(r['V'])
            if k and x and x > 0: mun.setdefault(r['D1C'], {}).setdefault(y, {})[k] = x
        time.sleep(2)
    anos = range(y0, fim + 1)
    ks = ['q', 'v', 'a']
    M = {cod: [[int(d.get(y, {}).get(k, 0)) for y in anos] for k in ks] for cod, d in mun.items()}
    grava('serie_pessego.json', {'y0': y0, 'br': br, 'uf': uf, 'mun': {cod: x for cod, x in M.items() if any(x[0])}})
    log('pessego_sidra', f'Brasil {min(br)}–{fim}, {len(uf)} UFs, {len(M)} municípios')
    # Comex Stat: pêssego e nectarina frescos (0809.30) e pêssego preparado/em calda (2008.70)
    up = json.loads(baixa(API + '/general/dates/updated', 60))['data']
    ano, mes = int(up['year']), int(up['monthNumber'])
    ncm = ['08093010', '08093020', '20087010', '20087020', '20087090']
    res = {'atualizado': f'{ano}-{mes:02d}'}
    for fl in ('import', 'export'):
        L = []
        try:
            L += comex({'flow': fl, 'monthDetail': True, 'period': {'from': '2015-01', 'to': f'{ano}-{mes:02d}'}, 'filters': [{'filter': 'ncm', 'values': ncm}],
                        'details': ['country', 'ncm'], 'metrics': ['metricFOB', 'metricKG']})
            if mes < 12:
                L += comex({'flow': fl, 'monthDetail': True, 'period': {'from': f'2015-{mes + 1:02d}', 'to': f'{ano - 1}-12'}, 'filters': [{'filter': 'ncm', 'values': ncm}],
                            'details': ['country', 'ncm'], 'metrics': ['metricFOB', 'metricKG']})
        except Exception as e:
            log('pessego_comex_erro_' + fl, f'{type(e).__name__}: {e}')
        res[fl] = L
        log('pessego_comex_' + fl, len(L))
    grava('pessego_comex.json', res)


# ------------------------------------------------------------------ preços da Conab: boi gordo (e outros bovinos) e pêssego, por UF e por praça
ALVO = re.compile(r'BOI|VACA|BEZERR|NOVILH|GARROT|PESSEG|PÊSSEG|NECTAR', re.I)


def precos():
    base = 'https://portaldeinformacoes.conab.gov.br/'
    try:   # nomes dos arquivos de download citados no app do portal (só a lista, para saber se há histórico)
        h = baixa(base, 60).decode('utf-8', 'replace')
        js = [x for x in re.findall(r'src="([^"]+\.js)"', h)]
        nomes = set()
        for j in js:
            t = baixa(base + j, 120).decode('utf-8', 'replace')
            nomes |= set(re.findall(r'downloads/arquivos/[A-Za-z0-9_./-]+', t))
        grava('conab_downloads.json', sorted(nomes))
        log('conab_downloads', len(nomes))
    except Exception as e:
        log('conab_downloads_erro', type(e).__name__)
    for nome in CONAB_CANDIDATOS:
        u = base + 'downloads/arquivos/' + nome
        try:
            req = urllib.request.Request(u, headers=UA)
            cat, linhas, cab, n = {}, [], None, 0
            with urllib.request.urlopen(req, timeout=300) as r:
                for raw in r:
                    s_ = raw.decode('latin-1').rstrip('\r\n')
                    if cab is None:
                        cab = s_; continue
                    n += 1
                    c = [x.strip() for x in s_.split(';')]
                    k = ' | '.join(c[:2]) + ' | ' + (c[-2] if len(c) > 2 else '')
                    cat[k] = cat.get(k, 0) + 1
                    if ALVO.search(c[0] + ' ' + c[1]): linhas.append(s_)
            grava('conab_bov_' + nome, cab + '\n' + '\n'.join(linhas))
            grava('conab_catalogo_' + nome + '.json', {'cabecalho': cab, 'linhas': n, 'produtos': sorted(cat.items())})
            log('conab_' + nome, f'{n} linhas, {len(linhas)} de bovinos/pêssego, {len(cat)} produtos-níveis')
        except Exception as e:
            log('conab_erro_' + nome, f'{type(e).__name__}: {str(e)[:120]}')

# ------------------------------------------------------------------ ANP (preço semanal de revenda nos postos, por estado)
ANP_PAG = 'https://www.gov.br/anp/pt-br/assuntos/precos-e-defesa-da-concorrencia/precos/levantamento-de-precos-de-combustiveis-ultimas-semanas-pesquisadas'
ANP_HIST = 'https://www.gov.br/anp/pt-br/assuntos/precos-e-defesa-da-concorrencia/precos/precos-revenda-e-de-distribuicao-combustiveis/shlp/semanal/'


def cabecalho_xlsx(b, linhas=22):
    """Primeiras linhas de cada aba, como texto, para conhecer o formato sem subir planilha inteira para o log."""
    import pandas as pd
    x = pd.ExcelFile(io.BytesIO(b))
    return x.sheet_names, {sh: x.parse(sh, header=None, nrows=linhas).astype(str).values.tolist() for sh in x.sheet_names}


def anp():
    h = baixa(ANP_PAG, 120).decode('utf-8', 'replace')
    grava('anp_pagina.html', h)
    L = [(re.sub(r'/view$', '', u), t) for u, t in links(h, ANP_PAG) if re.search(r'\.xlsx?(/view)?$', u, re.I)]
    grava('anp_links.json', L[:120])
    res = [u for u, t in L if 'resumo_semanal' in u.lower()]
    log('anp_planilhas', len(L)); log('anp_resumos', len(res)); log('anp_resumos_primeiros', res[:4])
    for u in res[:4]:     # as últimas semanas: só os preços médios (o arquivo por posto revendedor não interessa)
        nome = 'anp_' + u.rsplit('/', 1)[-1]
        try:
            b = baixa(u, 180); grava(nome, b)
            abas, cab = cabecalho_xlsx(b); grava(nome + '.cabecalho.json', cab)
            log(nome, f'{len(b)} bytes, abas {abas}')
        except Exception as e:
            log('anp_erro_' + nome, f'{type(e).__name__}: {str(e)[:160]}')
    for arq in ('semanal-estados-desde-2013.xlsx', 'semanal-brasil-desde-2013.xlsx'):
        try:
            b = baixa(ANP_HIST + arq, 300); grava('anp_' + arq, b)
            abas, cab = cabecalho_xlsx(b); grava('anp_' + arq + '.cabecalho.json', cab)
            log('anp_' + arq, f'{len(b)} bytes, abas {abas}')
        except Exception as e:
            log('anp_erro_' + arq, f'{type(e).__name__}: {str(e)[:160]}')


if __name__ == '__main__':
    parte = sys.argv[sys.argv.index('--parte') + 1]
    try:
        {'defeso': defeso, 'etanol': etanol, 'feijao': feijao, 'trigo': trigo, 'pessego': pessego, 'precos': precos, 'anp': anp}[parte]()
    finally:
        grava(f'log_{parte}.json', LOG)
