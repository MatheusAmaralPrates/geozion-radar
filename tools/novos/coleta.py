"""GeoZion · levantamento inicial de fontes novas do Monitor (dados públicos, só leitura).

Partes (tools/novos/partes.txt):
  defeso  tabela oficial do Ministério da Pesca com todos os defesos vigentes (HTML + tabelas lidas pelo pandas)
  etanol  preço semanal do etanol pago ao produtor em SP (MAPA, PDF) e relatórios quinzenais da UNICA (vendas de etanol)
  feijao  preços agropecuários da Conab (arquivos do Portal de Informações), só as linhas de feijão
  trigo   importações e exportações de trigo e farinha de trigo (Comex Stat/MDIC), por país, NCM, estado e ano
  anp     preço semanal nos postos (ANP, Levantamento de Preços de Combustíveis): resumos das últimas semanas e série por estado desde 2013
  cidades indicadores municipais abertos para o ranking de municípios (IBGE: estimativas, Censo, PIB, CEMPRE; INEP: IDEB; MTE: Novo CAGED; IPEA: Atlas da Violência)
  fao9    maiores produtores mundiais (FAOSTAT, produção das lavouras) de alho, amendoim, batata-doce, fumo, mamão, manga e tangerina
  pab     pato, avestruz e baunilha: Censo Agropecuário 2017 por UF e município (IBGE), FAOSTAT e Comex Stat
  armaz   armazenagem: Pesquisa de Estoques do IBGE (capacidade por tipo, UF e município) e somas por UF do cadastro da Conab
  palma   extratoras de óleo de palma: Universal Mill List (WRI/GFW, CC BY 4.0), as do Brasil e a contagem por país
  criticos minerais críticos: processos ativos do SIGMINE (ANM) somados por município, polígonos da Brazilian Rare Earths e infraestrutura do sul da Bahia (EPE, Infra S.A.)

Grava tudo em novos/ (a workflow leva para a branch dados-brutos). O repositório é público:
nada de dado pessoal; o log mostra só contagens, nomes de arquivo e erros.
Uso: python tools/novos/coleta.py --parte defeso|etanol|feijao|trigo|pessego|precos|anp|cidades|cidades2|cidades3|fao9|pab|armaz|palma|criticos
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

# ------------------------------------------------------------------ CIDADES (indicadores municipais para o ranking de municípios)
AGR = 'https://servicodados.ibge.gov.br/api/v3/agregados'
CHAVES_CAT = re.compile(r'esgotamento|abastecimento de [áa]gua|destino do lixo|coleta de lixo|alfabeti|Cadastro Central de Empresas|pessoal ocupado assalariado|'
                        r'Produto Interno Bruto dos Munic|Estimativas? (da|de) popula|taxa de crescimento|rendimento nominal m[ée]dio mensal|internet', re.I)


def sidra_tab(caminho):
    """Consulta /values e devolve {variável: {período: {município: valor}}} usando o cabeçalho para achar as dimensões."""
    R = sidra(SIDRA + caminho)
    if not R:
        return {}, {}
    cab = R[0]
    dim = {cab[k]: k[:-1] for k in cab if re.fullmatch(r'D\dN', k)}      # 'Município' -> 'D1'
    km = next((v for n, v in dim.items() if n.startswith('Munic')), None)
    kv = next((v for n, v in dim.items() if n.startswith('Vari')), None)
    kp = next((v for n, v in dim.items() if n in ('Ano', 'Mês', 'Trimestre') or n.startswith('Ano')), None)
    kc = [v for v in dim.values() if v not in (km, kv, kp)]          # classificações (ex.: tipo de esgotamento) entram na chave
    out, nomes = {}, {}
    for r in R[1:]:
        x = num(r.get('V'))
        if x is None or not km:
            continue
        v = (r.get(kv + 'C') if kv else '?') + ''.join('|' + r.get(k + 'C', '') for k in kc)
        p_ = r.get(kp + 'C') if kp else '?'
        nomes[v] = ((r.get(kv + 'N') if kv else '?') or '') + ''.join(' | ' + r.get(k + 'N', '') for k in kc)
        out.setdefault(v, {}).setdefault(p_, {})[r[km + 'C']] = x
    return out, nomes


def metadados(t):
    try:
        m = json.loads(baixa(f'{AGR}/{t}/metadados', 90))
        per = json.loads(baixa(f'{AGR}/{t}/periodos', 90))
        res = {'id': t, 'nome': m.get('nome'), 'pesquisa': m.get('pesquisa'), 'assunto': m.get('assunto'),
               'nivel': m.get('nivelTerritorial', {}), 'variaveis': [(v['id'], v['nome'], v.get('unidade')) for v in m.get('variaveis', [])],
               'classificacoes': [(c['id'], c['nome'], len(c.get('categorias', []))) for c in m.get('classificacoes', [])],
               'periodos': [p_['id'] for p_ in per][-12:]}
        log(f'cid_meta_{t}', f"{res['nome'][:90]} | vars {[(a, b[:40]) for a, b, c in res['variaveis']][:10]} | per {res['periodos'][-4:]} | n6 {'N6' in (res['nivel'].get('Administrativo') or [])}")
        return res
    except Exception as e:
        log(f'cid_meta_{t}', f'ERRO {type(e).__name__}: {str(e)[:120]}')
        return None


def tenta(nome, f):
    try:
        f()
    except Exception as e:
        log('cid_erro_' + nome, f'{type(e).__name__}: {str(e)[:200]}')


def cidades():
    # 1) catálogo do SIDRA: tabelas com nomes que interessam (saneamento do Censo 2022, CEMPRE municipal, PIB, estimativas)
    def catalogo():
        cat = json.loads(baixa(AGR, 180))
        achados = []
        for pq in cat:
            for a in pq.get('agregados', []):
                if CHAVES_CAT.search(a.get('nome', '')):
                    achados.append((a['id'], pq.get('nome', '')[:50], a['nome'][:160]))
        grava('cid_catalogo.json', achados)
        log('cid_catalogo', f'{len(achados)} tabelas candidatas')
    tenta('catalogo', catalogo)
    meta = {}
    cand = ['6579', '4709', '9514', '5938', '6449', '1685', '6450', '9605', '9606', '9607', '9608', '9609', '9610', '9611', '9612', '9613']
    try:
        for a in json.load(open(os.path.join(OUT, 'cid_catalogo.json'), encoding='utf-8')):
            t = str(a[0])
            if re.search(r'2022|Censo', a[1] + a[2]) and re.search(r'esgot|abastec|lixo|alfabeti|internet|rendimento', a[2], re.I) and t not in cand:
                cand.append(t)
    except Exception:
        pass
    for t in cand[:40]:
        r = metadados(t)
        if r:
            meta[t] = r
        time.sleep(1)
    grava('cid_metadados.json', meta)
    # 2) dados municipais principais
    def pega(nome, caminho):
        d, nomes = sidra_tab(caminho)
        grava(f'cid_{nome}.json', {'caminho': caminho, 'variaveis': nomes, 'dados': d})
        log(f'cid_{nome}', f"{len(nomes)} variáveis, períodos {sorted({p_ for v in d.values() for p_ in v})}, {max((len(m) for v in d.values() for m in v.values()), default=0)} municípios")
        time.sleep(3)
    tenta('estimativas', lambda: pega('estimativas', '/t/6579/n6/all/v/9324/p/2021,2024,2025'))
    tenta('censo_pop', lambda: pega('censo_pop', '/t/4709/n6/all/v/all/p/all'))
    def pib():
        anos = [p_ for p_ in (meta.get('5938') or {}).get('periodos', []) if p_.isdigit()] or ['2021', '2022', '2023']
        ult = max(int(a) for a in anos)
        for y in sorted({ult, ult - 1, ult - 5, ult - 10, 2013}):
            pega(f'pib_{y}', f'/t/5938/n6/all/v/all/p/{y}')
    tenta('pib', pib)
    def cempre():
        for t in ('6449', '1685'):
            m = meta.get(t)
            if not m or 'N6' not in (m['nivel'].get('Administrativo') or []):
                continue
            anos = [p_ for p_ in m['periodos'] if p_.isdigit()]
            ult = max(int(a) for a in anos)
            for y in sorted({ult, ult - 5}):
                pega(f'cempre_{t}_{y}', f'/t/{t}/n6/all/v/all/p/{y}')
            break
    tenta('cempre', cempre)
    # saneamento e alfabetização do Censo 2022: as três primeiras tabelas municipais achadas, com a classificação inteira
    def censo22():
        feitos = 0
        for t, m in meta.items():
            if t in cand[:16] or 'N6' not in (m['nivel'].get('Administrativo') or []) or '2022' not in m['periodos']:
                continue
            if feitos >= 4:
                break
            cl = ''.join(f"/c{c[0]}/allxt" for c in m['classificacoes'][:1])
            pega(f'censo22_{t}', f"/t/{t}/n6/all/v/{m['variaveis'][0][0]}/p/2022{cl}")
            feitos += 1
    tenta('censo22', censo22)
    # 3) outras fontes, só para conhecer o formato
    def ideb():
        for nome in ('divulgacao_anos_iniciais_municipios_2023.zip', 'divulgacao_anos_finais_municipios_2023.zip'):
            u = 'https://download.inep.gov.br/ideb/resultados/' + nome
            try:
                b = baixa(u, 180)
                grava('cid_' + nome, b)
                log('cid_ideb_' + nome, f'{len(b)} bytes')
            except Exception as e:
                log('cid_ideb_' + nome, f'ERRO {type(e).__name__}: {str(e)[:120]}')
    tenta('ideb', ideb)
    def caged():
        for u in ('ftp://ftp.mtps.gov.br/pdet/microdados/NOVO%20CAGED/', 'ftp://ftp.mtps.gov.br/pdet/microdados/NOVO%20CAGED/2026/'):
            try:
                t = baixa(u, 120).decode('latin-1', 'replace')
                grava('cid_caged_lista_' + str(len(u)) + '.txt', t)
                log('cid_caged_' + u.rsplit('/', 2)[-2], t.strip().splitlines()[-6:])
            except Exception as e:
                log('cid_caged_' + u.rsplit('/', 2)[-2], f'ERRO {type(e).__name__}: {str(e)[:120]}')
    tenta('caged', caged)
    def atlas():
        b = baixa('https://www.ipea.gov.br/atlasviolencia/api/v1/series/', 90)
        grava('cid_atlas_series.json', b)
        try:
            S = json.loads(b)
            log('cid_atlas', [(x.get('id'), (x.get('titulo') or x.get('nome') or '')[:60]) for x in (S if isinstance(S, list) else S.get('data', []))][:30])
        except Exception:
            log('cid_atlas', b[:300].decode('utf-8', 'replace'))
    tenta('atlas', atlas)

def cidades2():
    """2ª rodada: PIB por variável, estimativa 2026, CEMPRE mais recente e por seção (J, M), Censo 2022 (esgoto, água, lixo, internet),
    IDEB pela API de pesquisas do IBGE, Novo CAGED (saldo de 12 meses por município) e a página de dados abertos do Sinesp."""
    def pega(nome, caminho):
        d, nomes = sidra_tab(caminho)
        grava(f'cid_{nome}.json', {'caminho': caminho, 'variaveis': nomes, 'dados': d})
        log(f'cid_{nome}', f"{len(nomes)} variáveis, períodos {sorted({p_ for v in d.values() for p_ in v})}, {max((len(m) for v in d.values() for m in v.values()), default=0)} municípios")
        time.sleep(3)
    for y in (2013, 2018, 2022, 2023):
        tenta(f'pib_{y}', lambda y=y: pega(f'pib_{y}', f'/t/5938/n6/all/v/37,496,513,517,6575,525/p/{y}'))
    tenta('pib_br', lambda: pega('pib_br', '/t/5938/n1/all/v/37/p/2013,2018,2022,2023'))
    tenta('estimativa_2026', lambda: pega('estimativa_2026', '/t/6579/n6/all/v/9324/p/2026'))
    # CEMPRE: tabelas mais novas e a CNAE por seção
    meta = {}
    for t in ('9509', '9510', '7528', '992', '3421', '6805', '6803', '6892', '9936'):
        m = metadados(t)
        if m:
            meta[t] = m
        time.sleep(1)
    grava('cid_metadados2.json', meta)
    def cempre_novo():
        for t in ('9509', '9510', '7528', '992'):
            m = meta.get(t)
            if not m or 'N6' not in (m['nivel'].get('Administrativo') or []):
                continue
            anos = sorted(int(a) for a in m['periodos'] if a.isdigit())
            if anos and anos[-1] >= 2022:
                vs = ','.join(str(v[0]) for v in m['variaveis'] if re.search(r'^Pessoal ocupado assalariado$|^Pessoal ocupado total$|Salário médio mensal', v[1]))
                for y in (anos[-1], anos[-1] - 5):
                    pega(f'cempre_{t}_{y}', f'/t/{t}/n6/all/v/{vs or "all"}/p/{y}')
                log('cid_cempre_novo', f'tabela {t}, anos {anos[-6:]}')
                return
        log('cid_cempre_novo', 'nenhuma tabela municipal depois de 2021')
    tenta('cempre_novo', cempre_novo)
    def cnae():
        m = json.loads(baixa(f'{AGR}/6449/metadados', 90))
        cats = next(c for c in m['classificacoes'] if c['id'] == 12762)['categorias']
        sec = [(c['id'], c['nome']) for c in cats if c.get('nivel') == 1 or re.fullmatch(r'[A-U] .+', c['nome'] or '')]
        grava('cid_cnae_secoes.json', sec)
        alvo = [str(i) for i, n in sec if re.match(r'(J|M)\b', n) or re.search(r'Informação e comunicação|profissionais, científicas', n)]
        tot = next((str(c['id']) for c in cats if c['nome'] == 'Total'), None)
        log('cid_cnae', f'seções {len(sec)}, alvo {alvo}, total {tot}')
        for y in (2016, 2021):
            pega(f'cempre_secoes_{y}', f"/t/6449/n6/all/v/708/p/{y}/c12762/{','.join(alvo + ([tot] if tot else []))}")
    tenta('cnae', cnae)
    def censo22():
        for t in ('6805', '6803', '6892', '9936'):
            m = meta.get(t)
            if not m or '2022' not in m['periodos']:
                continue
            cl = f"/c{m['classificacoes'][0][0]}/all" if m['classificacoes'] else ''
            pega(f'censo22_{t}', f"/t/{t}/n6/all/v/{m['variaveis'][0][0]}/p/2022{cl}")
    tenta('censo22', censo22)
    # IDEB: API de pesquisas do IBGE (Cidades@)
    def ideb():
        P = json.loads(baixa('https://servicodados.ibge.gov.br/api/v1/pesquisas', 90))
        cand = [(p_['id'], p_['nome']) for p_ in P if re.search(r'IDEB|Desenvolvimento da Educa|Educa', p_.get('nome', ''), re.I)]
        log('cid_ideb_pesquisas', cand[:10])
        for pid, nome in cand[:3]:
            I = json.loads(baixa(f'https://servicodados.ibge.gov.br/api/v1/pesquisas/{pid}/indicadores', 90))
            grava(f'cid_ideb_indicadores_{pid}.json', I)
            def achata(L, out):
                for x in L:
                    out.append((x.get('id'), x.get('indicador') or x.get('nome'), x.get('unidade', {}).get('id') if isinstance(x.get('unidade'), dict) else x.get('unidade')))
                    achata(x.get('children') or [], out)
                return out
            F = achata(I, [])
            log(f'cid_ideb_ind_{pid}', [(a, (b or '')[:70]) for a, b, c in F][:25])
            for iid, nm, _ in F:
                if nm and re.search(r'IDEB', nm, re.I) and re.search(r'iniciais', nm, re.I):
                    r = baixa(f'https://servicodados.ibge.gov.br/api/v1/pesquisas/{pid}/indicadores/{iid}/ranking?contexto=BR', 180)
                    grava(f'cid_ideb_ranking_{iid}.json', r)
                    log(f'cid_ideb_ranking_{iid}', f'{len(r)} bytes · {r[:200]!r}')
                    break
    tenta('ideb', ideb)
    # Novo CAGED: saldo de 12 meses por município (movimentações no prazo + fora do prazo − exclusões)
    def caged():
        base = 'ftp://ftp.mtps.gov.br/pdet/microdados/NOVO%20CAGED/'
        meses = []
        for ano in (2026, 2025):
            t = baixa(f'{base}{ano}/', 120).decode('latin-1', 'replace')
            meses += re.findall(r'<DIR>\s+(\d{6})', t)
        meses = sorted(set(meses))[-12:]
        log('cid_caged_meses', meses)
        import subprocess, shutil
        sal = {}
        for mm in meses:
            lst = baixa(f'{base}{mm[:4]}/{mm}/', 120).decode('latin-1', 'replace')
            arqs = re.findall(r'(CAGED(?:MOV|FOR|EXC)\d{6}\.7z)', lst)
            for a in arqs:
                tipo = a[5:8]
                b = baixa(f'{base}{mm[:4]}/{mm}/{a}', 600)
                os.makedirs('/tmp/caged', exist_ok=True)
                open('/tmp/caged/x.7z', 'wb').write(b)
                subprocess.run(['7z', 'e', '-y', '-o/tmp/caged/out', '/tmp/caged/x.7z'], check=True, capture_output=True)
                import pandas as pd
                for f in os.listdir('/tmp/caged/out'):
                    fp = os.path.join('/tmp/caged/out', f)
                    with open(fp, encoding='utf-8', errors='replace') as fh:
                        cab = [c.strip().lstrip('\ufeff').lower() for c in fh.readline().split(';')]
                    im = next(i for i, c in enumerate(cab) if c.startswith('munic'))
                    isal = next(i for i, c in enumerate(cab) if c.startswith('saldomovimenta'))
                    n = 0
                    for ch in pd.read_csv(fp, sep=';', usecols=[im, isal], header=0, names=None, dtype=str, chunksize=1_000_000, encoding='utf-8', encoding_errors='replace'):
                        ch.columns = ['m' if str(c).strip().lstrip('\ufeff').lower().startswith('munic') else 's' for c in ch.columns]
                        ch['s'] = pd.to_numeric(ch['s'], errors='coerce').fillna(0).astype(int) * (-1 if tipo == 'EXC' else 1)
                        for m_, v in ch.groupby('m')['s'].sum().items():
                            sal.setdefault(mm, {})[m_] = sal.get(mm, {}).get(m_, 0) + int(v)
                        n += len(ch)
                    log(f'cid_caged_{mm}_{tipo}', f'{len(b)} bytes, {n} linhas, colunas {cab[:6]}')
                shutil.rmtree('/tmp/caged', ignore_errors=True)
        grava('cid_caged_saldo.json', sal)
    tenta('caged', caged)
    # Sinesp: página de dados abertos (só os links, para conhecer o formato)
    def sinesp():
        u = 'https://www.gov.br/mj/pt-br/acesso-a-informacao/dados-abertos/ocorrencias-criminais-sinesp'
        h = baixa(u, 90).decode('utf-8', 'replace')
        L = [(x, t) for x, t in links(h, u) if re.search(r'\.(xlsx?|csv|zip)(/@@download/file)?$|dados|ocorr', x, re.I)]
        grava('cid_sinesp_links.json', L[:200])
        log('cid_sinesp', [x for x, t in L if re.search(r'\.(xlsx?|csv|zip)', x, re.I)][:15])
    tenta('sinesp', sinesp)

def cidades3():
    """3ª rodada: CEMPRE novo (2022–2024, com salário e seções J e M), Censo 2022 (água, lixo e internet) só com as categorias certas e IDEB."""
    def pega(nome, caminho):
        d, nomes = sidra_tab(caminho)
        grava(f'cid_{nome}.json', {'caminho': caminho, 'variaveis': nomes, 'dados': d})
        log(f'cid_{nome}', f"{len(nomes)} variáveis, períodos {sorted({p_ for v in d.values() for p_ in v})}, {max((len(m) for v in d.values() for m in v.values()), default=0)} municípios")
        time.sleep(3)
    for y in (2022, 2023, 2024):
        tenta(f'cempre9509_{y}', lambda y=y: pega(f'cempre_9509_{y}', f'/t/9509/n6/all/v/708,1606,10143/p/{y}'))
    cats = {}
    for t in ('9510', '6803', '6892', '9936'):
        try:
            m = json.loads(baixa(f'{AGR}/{t}/metadados', 90))
            cats[t] = {c['id']: [(x['id'], x['nome'], x.get('nivel')) for x in c['categorias']] for c in m['classificacoes']}
        except Exception as e:
            log(f'cid_cats_{t}', f'ERRO {e}')
        time.sleep(1)
    grava('cid_categorias.json', cats)
    for t, cl in (('6803', 1821), ('6892', 67), ('9936', 2072)):
        C = cats.get(t, {}).get(cl) or []
        log(f'cid_cats_{t}', [(i, n) for i, n, nv in C])
        ids = [str(i) for i, n, nv in C if nv in (0, 1, None)] or [str(i) for i, n, nv in C]
        if len(ids) > 12:
            ids = [str(i) for i, n, nv in C if re.search(r'^Total$|rede geral|Coletado|Sim|Não', n, re.I)]
        tenta(f'censo22_{t}', lambda t=t, cl=cl, ids=ids: pega(f'censo22_{t}', f"/t/{t}/n6/all/v/381/p/2022/c{cl}/{','.join(ids)}"))
    def secoes():
        C = cats.get('9510', {}).get(12762) or []
        alvo = [str(i) for i, n, nv in C if re.match(r'(J|M)\s', n or '')]
        tot = next((str(i) for i, n, nv in C if n == 'Total'), '117897')
        log('cid_cnae_9510', f'alvo {alvo}, total {tot}')
        for y in (2022, 2024):
            pega(f'cempre_secoes9510_{y}', f"/t/9510/n6/all/v/708/p/{y}/c12762/{','.join(alvo + [tot])}")
    tenta('secoes9510', secoes)
    def ideb():
        B = 'https://servicodados.ibge.gov.br/api/v1/pesquisas/40'
        for nome, u in (('rk_br', f'{B}/periodos/2023/indicadores/78187/ranking?contexto=BR'), ('rk', f'{B}/periodos/2023/indicadores/78187/ranking'),
                        ('res7', f'{B}/periodos/2023/indicadores/78187/resultados/3550308|3304557'), ('res6', f'{B}/periodos/2023/indicadores/78187/resultados/355030|330455')):
            try:
                r = baixa(u, 120)
                grava(f'cid_ideb_teste_{nome}.json', r)
                log(f'cid_ideb_{nome}', f'{len(r)} bytes · {r[:260]!r}')
            except Exception as e:
                log(f'cid_ideb_{nome}', f'ERRO {type(e).__name__}: {str(e)[:120]}')
        # todos os municípios em lotes, com o formato de código que funcionou
        cods = sorted(json.load(open(os.path.join(OUT, 'cid_estimativa_2026.json'), encoding='utf-8'))['dados']['9324']['2026']) if os.path.exists(os.path.join(OUT, 'cid_estimativa_2026.json')) else []
        if not cods:
            E = json.loads(baixa('https://servicodados.ibge.gov.br/api/v1/localidades/municipios', 120))
            cods = sorted(str(x['id']) for x in E)
        dig = 7 if os.path.exists(os.path.join(OUT, 'cid_ideb_teste_res7.json')) and b'"res"' in open(os.path.join(OUT, 'cid_ideb_teste_res7.json'), 'rb').read() else 6
        out = {}
        for i in range(0, len(cods), 150):
            lote = '|'.join(c[:dig] for c in cods[i:i + 150])
            try:
                R = json.loads(baixa(f'{B}/periodos/2023/indicadores/78187/resultados/{lote}', 120))
                for ind in R:
                    for r in ind.get('res', []):
                        v = (r.get('res') or {}).get('2023')
                        if v not in (None, '', '-', '...'):
                            out[str(r['localidade'])] = v
            except Exception as e:
                log('cid_ideb_lote_erro', f'{i}: {type(e).__name__}')
            time.sleep(.5)
        grava('cid_ideb.json', out)
        log('cid_ideb', f'{len(out)} municípios com IDEB 2023 (anos iniciais, rede pública), códigos de {dig} dígitos')
    tenta('ideb', ideb)


def fao9():
    # FAOSTAT, domínio QCL (produção das lavouras), arquivo em massa normalizado: só a linha "Production" das culturas abaixo.
    # Saída: novos/fao9.json com o total mundial, os 15 maiores países, Brasil e EUA no último ano publicado (e no anterior).
    import zipfile, csv
    ITENS = {'alho': r'garlic', 'amendoim': r'^groundnuts', 'batatadoce': r'^sweet potatoes', 'fumo': r'^unmanufactured tobacco',
             'mamao': r'^papayas', 'manga': r'^mangoes', 'tangerina': r'^tangerines'}
    urls = ['https://bulks-faostat.fao.org/production/Production_Crops_Livestock_E_All_Data_(Normalized).zip',
            'https://fenixservices.fao.org/faostat/static/bulkdownloads/Production_Crops_Livestock_E_All_Data_(Normalized).zip']
    z = None
    for u in urls:
        try:
            b = baixa(u, 900)
            z = zipfile.ZipFile(io.BytesIO(b))
            log('fao9_fonte', f'{u} ({len(b) // 1_000_000} MB)')
            break
        except Exception as e:
            log('fao9_erro_' + u.split('/')[2], f'{type(e).__name__}: {str(e)[:150]}')
    if not z:
        return
    nomes = [n for n in z.namelist() if n.lower().endswith('.csv') and 'all_data' in n.lower()]
    log('fao9_arquivos', z.namelist())
    f = z.open(nomes[0])   # lido em fluxo (o CSV tem centenas de MB); nomes de países em inglês, latin-1 basta
    R = csv.reader(io.TextIOWrapper(f, encoding='latin-1', newline=''))
    H_ = [h.strip().strip('\ufeff').strip('ï»¿') for h in next(R)]
    log('fao9_colunas', H_)
    ix = {k: H_.index(k) for k in ['Area Code', 'Area Code (M49)', 'Area', 'Item Code', 'Item', 'Element', 'Year', 'Unit', 'Value'] if k in H_}
    if len(ix) < 9:
        log('fao9_erro_colunas', sorted(set(['Area Code', 'Area Code (M49)', 'Area', 'Item Code', 'Item', 'Element', 'Year', 'Unit', 'Value']) - set(ix)))
        return
    dados, itens_achados = {}, {}
    for r in R:
        if r[ix['Element']] != 'Production':
            continue
        item = r[ix['Item']]
        k = next((k for k, rx in ITENS.items() if re.search(rx, item, re.I)), None)
        if not k:
            continue
        try:
            y, v = int(r[ix['Year']]), float(r[ix['Value']])
        except ValueError:
            continue
        if y < 2018:
            continue
        itens_achados.setdefault(k, {})[item] = r[ix['Item Code']] + ' · ' + r[ix['Unit']]
        dados.setdefault((k, item), []).append((int(r[ix['Area Code']]), r[ix['Area Code (M49)']].strip("'"), r[ix['Area']], y, v))
    log('fao9_itens', itens_achados)
    out = {'fonte': 'FAOSTAT, Crops and livestock products (QCL), arquivo em massa normalizado', 'gerado': dt.datetime.utcnow().strftime('%Y-%m-%dT%H:%MZ'), 'culturas': {}}
    for (k, item), L in dados.items():
        anos = sorted({x[3] for x in L if x[0] < 5000 and x[4] > 0})
        if not anos:
            continue
        Y = anos[-1]
        def ano(y):
            P = [x for x in L if x[3] == y and x[0] < 5000 and x[0] != 351 and x[4] > 0]   # 351 = China (agregado); fica China continental (41)
            P.sort(key=lambda x: -x[4])
            return P
        P, P0 = ano(Y), ano(Y - 1)
        mundo = next((x[4] for x in L if x[3] == Y and x[0] == 5000), None)
        ant = {x[0]: x[4] for x in P0}
        rk = lambda nome: next(({'pos': i + 1, 't': x[4], 'm49': x[1]} for i, x in enumerate(P) if x[2] == nome), None)
        out['culturas'].setdefault(k, []).append({'item': item, 'ano': Y, 'mundo_t': mundo, 'n_paises': len(P),
            'top': [{'pos': i + 1, 'area': x[2], 'm49': x[1], 't': x[4], 't_ano_anterior': ant.get(x[0])} for i, x in enumerate(P[:15])],
            'brasil': rk('Brazil'), 'eua': rk('United States of America'),
            'mundo_ano_anterior': next((x[4] for x in L if x[3] == Y - 1 and x[0] == 5000), None)})
        log(f'fao9_{k}', f'{item} {Y}: mundo {mundo}; 1º {P[0][2]} {P[0][4]:.0f} t; Brasil {rk("Brazil")}')
    grava('fao9.json', out)


def pab():
    # Pato, avestruz e baunilha: nenhum dos três está na PAM/PPM. Censo Agropecuário 2017 (UF e município), FAOSTAT e Comex Stat; só agregados públicos.
    tenta('pab_censo', pab_censo)
    tenta('pab_fao', pab_fao)
    tenta('pab_comex', pab_comex)


def pab_censo():
    import unicodedata
    low = lambda s_: unicodedata.normalize('NFKD', s_ or '').encode('ascii', 'ignore').decode().lower()
    ALVO = {'avestruz': r'avestruz', 'pato': r'\bpatos?\b|marreco|ganso', 'baunilha': r'baunilha'}
    cat = json.loads(baixa(AGR, 180))
    tabs = []
    for p_ in cat:
        if re.search(r'censo agropecu', low(p_.get('nome')), re.I):
            tabs += [(int(a['id']), a['nome']) for a in p_.get('agregados', [])]
    log('pab_censo_tabelas', f'{len(tabs)} tabelas em pesquisas do Censo Agropecuário')
    cand = [(t, n) for t, n in tabs if re.search(r'aves|avestruz|outr[ao]s esp|efetivo|lavoura|horticult|extra[cç][aã]o|produ[cç][aã]o|produtos|venda', n, re.I)]
    log('pab_censo_candidatas', len(cand))
    achados = []
    for t, n in cand:
        try:
            m = json.loads(baixa(f'{AGR}/{t}/metadados', 60, tentativas=2))
        except Exception:
            continue
        per = m.get('periodicidade') or {}
        if str(per.get('fim', '')) < '2017':
            continue
        nv = (m.get('nivelTerritorial') or {}).get('Administrativo') or []
        vs = [[v['id'], v['nome'], v.get('unidade')] for v in m.get('variaveis', [])]
        outras = [[c['id'], c['nome'], len(c.get('categorias', []))] for c in m.get('classificacoes', [])]
        for c in m.get('classificacoes', []):
            for x in c.get('categorias', []):
                for k, rx in ALVO.items():
                    if re.search(rx, low(x['nome'])):
                        achados.append({'k': k, 'tabela': t, 'tabela_nome': m.get('nome'), 'classif': c['id'], 'classif_nome': c['nome'], 'cat': x['id'], 'cat_nome': x['nome'],
                                        'variaveis': vs, 'classificacoes': outras, 'niveis': nv, 'periodos': [per.get('inicio'), per.get('fim')]})
    for a in achados:
        log(f"pab_achado_{a['k']}_{a['tabela']}_{a['cat']}", f"{a['tabela_nome'][:110]} | {a['classif_nome']} = {a['cat_nome']} | vars {[(v[0], v[1][:45], v[2]) for v in a['variaveis']][:8]} | classif {a['classificacoes']} | níveis {a['niveis']} | per {a['periodos']}")
    # baixa no máximo 4 tabelas por alvo, as de menos classificações primeiro (mais simples de somar)
    out = {'gerado': dt.datetime.utcnow().strftime('%Y-%m-%dT%H:%MZ'), 'achados': achados, 'valores': {}}
    por = {}
    for a in sorted(achados, key=lambda a: (len(a['classificacoes']), a['tabela'])):
        por.setdefault(a['k'], [])
        if len(por[a['k']]) < 4 and a['tabela'] not in [x['tabela'] for x in por[a['k']]]:
            por[a['k']].append(a)
    for k, L in por.items():
        for a in L:
            vs = '|'.join(str(v[0]) for v in a['variaveis'])
            for nivel in ('N1', 'N3', 'N6'):
                if nivel not in a['niveis']:
                    continue
                url = f"{AGR}/{a['tabela']}/periodos/2017/variaveis/{vs}?localidades={nivel}[all]&classificacao={a['classif']}[{a['cat']}]"
                try:
                    d = json.loads(baixa(url, 400, tentativas=2))
                except Exception as e:
                    log(f"pab_erro_{k}_{a['tabela']}_{nivel}", f'{type(e).__name__}: {str(e)[:120]}')
                    continue
                out['valores'][f"{a['tabela']}|{a['classif']}|{a['cat']}|{nivel}"] = d
                n = sum(1 for v in d for r in v.get('resultados', []) for s_ in r.get('series', []) if (s_.get('serie', {}).get('2017') or '-') not in ('-', '...', 'X', '0'))
                tot = [s_.get('serie', {}).get('2017') for v in d for r in v.get('resultados', []) for s_ in r.get('series', [])][:3] if nivel == 'N1' else ''
                log(f"pab_val_{k}_{a['tabela']}_{nivel}", f'{n} valores preenchidos {tot}')
    grava('pab_censo.json', out)


def pab_fao():
    # FAOSTAT QCL: patos (rebanho e carne) e baunilha; avestruz, se a FAO tiver algum item
    import zipfile, csv
    ITENS = {'pato_rebanho': (r'^ducks$', 'Stocks'), 'pato_carne': (r'^meat of ducks', 'Production'), 'baunilha': (r'^vanilla', 'Production'), 'avestruz': (r'ostrich', None)}
    z = None
    for u in ['https://bulks-faostat.fao.org/production/Production_Crops_Livestock_E_All_Data_(Normalized).zip',
              'https://fenixservices.fao.org/faostat/static/bulkdownloads/Production_Crops_Livestock_E_All_Data_(Normalized).zip']:
        try:
            z = zipfile.ZipFile(io.BytesIO(baixa(u, 900))); break
        except Exception as e:
            log('pab_fao_erro_' + u.split('/')[2], f'{type(e).__name__}: {str(e)[:150]}')
    if not z:
        return
    nome = [n for n in z.namelist() if n.lower().endswith('.csv') and 'all_data' in n.lower()][0]
    R = csv.reader(io.TextIOWrapper(z.open(nome), encoding='utf-8', errors='replace', newline=''))
    H_ = [h.strip().strip('\ufeff') for h in next(R)]
    ix = {k: H_.index(k) for k in ['Area Code', 'Area Code (M49)', 'Area', 'Item Code', 'Item', 'Element', 'Year', 'Unit', 'Value']}
    dados, vistos = {}, {}
    for r in R:
        item, el = r[ix['Item']], r[ix['Element']]
        k = next((k for k, (rx, e) in ITENS.items() if re.search(rx, item, re.I) and (e is None or el == e)), None)
        if not k:
            continue
        vistos.setdefault(k, {})[f'{item} · {el}'] = r[ix['Item Code']] + ' · ' + r[ix['Unit']]
        try:
            y, v = int(r[ix['Year']]), float(r[ix['Value']])
        except ValueError:
            continue
        if y >= 2014:
            dados.setdefault((k, item, el, r[ix['Unit']]), []).append((int(r[ix['Area Code']]), r[ix['Area Code (M49)']].strip("'"), r[ix['Area']], y, v))
    log('pab_fao_itens', vistos)
    out = {'fonte': 'FAOSTAT, Crops and livestock products (QCL)', 'gerado': dt.datetime.utcnow().strftime('%Y-%m-%dT%H:%MZ'), 'itens': {}}
    for (k, item, el, un), L in dados.items():
        anos = sorted({x[3] for x in L if x[0] < 5000 and x[4] > 0})
        if not anos:
            continue
        Y = anos[-1]
        P = sorted([x for x in L if x[3] == Y and x[0] < 5000 and x[0] != 351 and x[4] > 0], key=lambda x: -x[4])
        mundo = {y: next((x[4] for x in L if x[3] == y and x[0] == 5000), None) for y in anos[-10:]}
        br = {x[3]: x[4] for x in L if x[2] == 'Brazil'}
        rk = lambda nm: next(({'pos': i + 1, 'v': x[4], 'm49': x[1]} for i, x in enumerate(P) if x[2] == nm), None)
        out['itens'].setdefault(k, []).append({'item': item, 'elemento': el, 'unidade': un, 'ano': Y, 'mundo': mundo, 'n_paises': len(P),
            'top': [{'pos': i + 1, 'area': x[2], 'm49': x[1], 'v': x[4]} for i, x in enumerate(P[:15])], 'brasil': rk('Brazil'), 'brasil_serie': br, 'eua': rk('United States of America')})
        log(f'pab_fao_{k}', f'{item} · {el} ({un}) {Y}: mundo {mundo.get(Y)}; 1º {P[0][2]} {P[0][4]:.0f}; Brasil {rk("Brazil")}')
    grava('pab_fao.json', out)


def pab_comex():
    NCM = {'02074100': 'pato', '02074200': 'pato', '02074300': 'pato', '02074400': 'pato', '02074500': 'pato', '01051300': 'pato_vivo', '09051000': 'baunilha', '09052000': 'baunilha'}
    def api(corpo):
        for k in range(4):
            try:
                return json.loads(baixa('https://api-comexstat.mdic.gov.br/general', 300, dados=json.dumps(corpo).encode(), h={'Content-Type': 'application/json'}, tentativas=1))['data']['list']
            except Exception as e:
                log('pab_comex_tentativa', f'{k + 1} {type(e).__name__}'); time.sleep(15 * (k + 1))
        return None
    try:
        up = json.loads(baixa('https://api-comexstat.mdic.gov.br/general/dates/updated', 60))['data']; ult = f"{up['year']}-{int(up['monthNumber']):02d}"
    except Exception:
        ult = '2026-11'
    out = {'ultimo_mes': ult, 'ncm': NCM, 'anos': {}}
    for ano in range(2019, int(ult[:4]) + 1):
        per = {'from': f'{ano}-01', 'to': ult if ano == int(ult[:4]) else f'{ano}-12'}
        for fluxo in ('export', 'import'):
            L = api({'flow': fluxo, 'monthDetail': False, 'period': per, 'filters': [{'filter': 'ncm', 'values': list(NCM)}], 'details': ['ncm', 'country', 'state'], 'metrics': ['metricFOB', 'metricKG']})
            out['anos'].setdefault(str(ano), {})[fluxo] = L
            if L is not None:
                soma = {}
                for r_ in L:
                    g = NCM.get(str(r_.get('coNcm') or r_.get('ncmCode') or r_.get('ncm') or '')[:8], '?')
                    soma[g] = soma.get(g, 0) + float(r_.get('metricFOB') or 0)
                log(f'pab_comex_{fluxo}_{ano}', {g: round(v) for g, v in soma.items()} | {'linhas': len(L)})
            time.sleep(3)
    grava('pab_comex.json', out)


def armaz():
    # Armazenagem: Pesquisa de Estoques do IBGE (capacidade útil por tipo de armazém, UF e, se houver, município, semestral)
    # e o tipo de armazenador no cadastro da Conab (só somas por UF, calculadas no próprio servidor: nada de nomes, CPF ou CNPJ).
    tenta('armaz_ibge', armaz_ibge)
    tenta('armaz_conab', armaz_conab)


def compacta(d, out):
    """resposta da API de agregados -> linhas [localidade, variável, categorias, período, valor] (sem '-' e '...')"""
    for v in d:
        for r_ in v.get('resultados', []):
            cats = '|'.join(f"{c['id']}:{next(iter(c.get('categoria') or {'': ''}))}" for c in r_.get('classificacoes', []))
            for s_ in r_.get('series', []):
                loc = s_['localidade']['id']
                for p_, x in (s_.get('serie') or {}).items():
                    if x not in (None, '', '-', '...'):
                        out.append([loc, str(v['id']), cats, p_, x])


def armaz_ibge():
    import unicodedata
    low = lambda s_: unicodedata.normalize('NFKD', s_ or '').encode('ascii', 'ignore').decode().lower()
    cat = json.loads(baixa(AGR, 180))
    tabs = []
    for p_ in cat:
        if re.search(r'estoques|armazen', low(p_.get('nome'))):
            log(f"armaz_pesquisa_{p_.get('id')}", f"{p_.get('nome')} | {len(p_.get('agregados', []))} tabelas")
            tabs += [(int(a['id']), a['nome']) for a in p_.get('agregados', [])]
    log('armaz_tabelas', [[t, n[:120]] for t, n in tabs])
    out = {'gerado': dt.datetime.utcnow().strftime('%Y-%m-%dT%H:%MZ'), 'tabelas': {}}
    for t, n in tabs:
        try:
            m = json.loads(baixa(f'{AGR}/{t}/metadados', 90, tentativas=2))
            per = [x['id'] for x in json.loads(baixa(f'{AGR}/{t}/periodos', 90, tentativas=2))]
        except Exception as e:
            log(f'armaz_meta_{t}', f'ERRO {type(e).__name__}: {str(e)[:120]}')
            continue
        nv = (m.get('nivelTerritorial') or {}).get('Administrativo') or []
        vs = [[v['id'], v['nome'], v.get('unidade')] for v in m.get('variaveis', [])]
        cl = [{'id': c['id'], 'nome': c['nome'], 'cats': [[x['id'], x['nome']] for x in c.get('categorias', [])]} for c in m.get('classificacoes', [])]
        T = {'nome': m.get('nome'), 'niveis': nv, 'variaveis': vs, 'classificacoes': cl, 'periodos': per, 'linhas': {}}
        log(f'armaz_meta_{t}', f"{T['nome'][:110]} | vars {[(a, b[:50], u) for a, b, u in vs][:8]} | classif {[(c['id'], c['nome'][:40], len(c['cats'])) for c in cl]} | níveis {nv} | per {per[:1]}…{per[-2:]} ({len(per)})")
        for c in cl:
            log(f"armaz_cats_{t}_{c['id']}", [x[1][:60] for x in c['cats']][:40])
        cls = '|'.join(f"{c['id']}[all]" for c in cl)
        vv = '|'.join(str(v[0]) for v in vs)
        for nivel in ('N1', 'N3', 'N6'):
            if nivel not in nv:
                continue
            pp = per if nivel != 'N6' else per[-2:]          # município: só os dois últimos semestres
            passo = 8 if nivel != 'N6' else 1
            L = []
            for i in range(0, len(pp), passo):
                url = f"{AGR}/{t}/periodos/{'|'.join(pp[i:i + passo])}/variaveis/{vv}?localidades={nivel}[all]" + (f'&classificacao={cls}' if cls else '')
                try:
                    compacta(json.loads(baixa(url, 400, tentativas=3)), L)
                except Exception as e:
                    log(f'armaz_erro_{t}_{nivel}_{i}', f'{type(e).__name__}: {str(e)[:150]}')
                time.sleep(1)
            T['linhas'][nivel] = L
            log(f'armaz_val_{t}_{nivel}', f"{len(L)} valores" + (f" | últimos N1: {[x for x in L if x[3] == per[-1]][:6]}" if nivel == 'N1' else ''))
        out['tabelas'][str(t)] = T
    grava('armaz_ibge.json', out)


def armaz_conab():
    # Cadastro da Conab publicado pela Infra S.A.: lista os campos e, para os categóricos sem dado pessoal, soma a capacidade por UF no servidor.
    L = 'https://geo.infrasa.gov.br/server/rest/services/Hosted/Armazens_CONAB/FeatureServer/0'
    m = json.loads(baixa(L + '?f=json', 120))
    campos = [(f['name'], f.get('alias'), f.get('type')) for f in m.get('fields', [])]
    log('armaz_conab_campos', campos)
    PESSOAL = re.compile(r'nome|razao|raz_|cpf|cnpj|propriet|deposit|endere|email|e_mail|telefone|fone|contato|respons|socio|bairro|cep|logradouro|complemento|^numero|inscri|cda|^id|objectid|globalid|lat|lon|coord', re.I)
    ok = lambda n, a: not PESSOAL.search(n) and not PESSOAL.search(a or '') and ('armazenador' not in (n + (a or '')).lower() or 'tipo' in (n + (a or '')).lower())
    cand = [n for n, a, ty in campos if ty == 'esriFieldTypeString' and ok(n, a) and n.lower() not in ('uf', 'municipio', 'cod_ibge')]
    out = {'camada': L, 'campos': campos, 'por_uf': {}}
    for c in cand:
        try:   # primeiro só a contagem de valores distintos (no servidor); campo com muitos valores nem é baixado
            q = urllib.parse.urlencode({'where': '1=1', 'outFields': c, 'returnDistinctValues': 'true', 'returnCountOnly': 'true', 'returnGeometry': 'false', 'f': 'json'})
            nd = json.loads(baixa(f'{L}/query?{q}', 120)).get('count')
        except Exception as e:
            nd = None
        if nd is None or nd > 40:
            log(f'armaz_conab_distintos_{c}', f'{nd} valores distintos (fica de fora)')
            continue
        q = urllib.parse.urlencode({'where': '1=1', 'outFields': c, 'returnDistinctValues': 'true', 'returnGeometry': 'false', 'f': 'json'})
        try:
            vals = [f['attributes'][c] for f in json.loads(baixa(f'{L}/query?{q}', 120)).get('features', [])]
        except Exception as e:
            log(f'armaz_conab_distintos_{c}', f'ERRO {type(e).__name__}: {str(e)[:100]}')
            continue
        if not vals or len(vals) > 40:
            log(f'armaz_conab_distintos_{c}', f'{len(vals)} valores distintos (fica de fora)')
            continue
        log(f'armaz_conab_distintos_{c}', vals)
        est = json.dumps([{'statisticType': 'sum', 'onStatisticField': 'cap_est', 'outStatisticFieldName': 'cap'},
                          {'statisticType': 'count', 'onStatisticField': 'cap_est', 'outStatisticFieldName': 'n'}])
        q = urllib.parse.urlencode({'where': '1=1', 'outStatistics': est, 'groupByFieldsForStatistics': f'uf,{c}', 'returnGeometry': 'false', 'f': 'json'})
        try:
            R = json.loads(baixa(f'{L}/query?{q}', 180)).get('features', [])
            out['por_uf'][c] = [[r_['attributes'].get('uf'), r_['attributes'].get(c), r_['attributes'].get('cap'), r_['attributes'].get('n')] for r_ in R]
            tot = {}
            for _, k, cap, n in out['por_uf'][c]:
                tot[k] = tot.get(k, 0) + (cap or 0)
            log(f'armaz_conab_soma_{c}', {str(k): round(v / 1e6, 2) for k, v in sorted(tot.items(), key=lambda x: -x[1])})
        except Exception as e:
            log(f'armaz_conab_soma_{c}', f'ERRO {type(e).__name__}: {str(e)[:120]}')
    grava('armaz_conab.json', out)


def palma():
    # Extratoras de óleo de palma: Universal Mill List (WRI, Rainforest Alliance e parceiros; CC BY 4.0), pela camada
    # pública do portal de dados do Global Forest Watch no ArcGIS Online. Guarda as extratoras do Brasil (nome, empresa,
    # grupo, certificação, coordenadas: tudo de empresas, nada de pessoas) e a contagem por país.
    out = {'fonte': 'Universal Mill List (WRI, Rainforest Alliance e parceiros), via Global Forest Watch', 'licenca': 'CC BY 4.0',
           'baixado': dt.date.today().isoformat()}
    q = urllib.parse.urlencode({'q': 'title:"Universal Mill List" AND owner:GlobalForestWatch', 'f': 'json', 'num': 50})
    itens = json.loads(baixa(f'https://www.arcgis.com/sharing/rest/search?{q}', 90)).get('results', [])
    dia = lambda ms: dt.datetime.fromtimestamp((ms or 0) / 1000, dt.timezone.utc).date().isoformat()
    log('palma_itens', [[i.get('id'), i.get('type'), i.get('title'), re.sub(r'\?.*', '', i.get('url') or '')[:120], dia(i.get('modified'))] for i in itens])  # sem query string: nada de chave no log
    camadas = []
    for i in itens:
        u = (i.get('url') or '').rstrip('/')
        if i.get('type') != 'Feature Service' or not u:
            continue
        try:
            sv = json.loads(baixa(f'{u}?f=json', 60))
            for ly in sv.get('layers', []) or [{'id': 0}]:
                L = f"{u}/{ly['id']}"
                try:
                    n = json.loads(baixa(f"{L}/query?where=1%3D1&returnCountOnly=true&f=json", 60)).get('count')
                    camadas.append((n or 0, L, i))
                except Exception as e:
                    log(f'palma_conta_{i.get("id")}_{ly["id"]}', f'ERRO {type(e).__name__}: {str(e)[:100]}')
        except Exception as e:
            log(f'palma_servico_{i.get("id")}', f'ERRO {type(e).__name__}: {str(e)[:100]}')
    log('palma_camadas', [[n, L] for n, L, _ in camadas])
    if not camadas:
        raise RuntimeError('nenhuma camada pública do UML encontrada')
    n, L, it = max(camadas, key=lambda x: x[0])
    meta = json.loads(baixa(f'{L}?f=json', 60))
    out.update({'item': {'id': it.get('id'), 'title': it.get('title'), 'modified': dia(it.get('modified'))},
                'camada': L, 'campos': [f['name'] for f in meta.get('fields', [])], 'total': n, 'por_pais': {}, 'brasil': []})
    passo = min(int(meta.get('maxRecordCount') or 1000), 2000)
    feats = []
    for off in range(0, n + passo, passo):
        qq = urllib.parse.urlencode({'where': '1=1', 'outFields': '*', 'outSR': 4326, 'returnGeometry': 'true', 'resultOffset': off,
                                     'resultRecordCount': passo, 'orderByFields': meta.get('objectIdField') or 'OBJECTID', 'f': 'json'})
        lote = json.loads(baixa(f'{L}/query?{qq}', 180)).get('features', [])
        feats += lote
        if len(lote) < passo:
            break
    pais = next((c for c in out['campos'] if c.lower() in ('country', 'pais', 'país')), None)
    iso = next((c for c in out['campos'] if c.lower() in ('iso', 'iso3', 'country_iso', 'iso_code')), None)
    for f in feats:
        a, g = f.get('attributes', {}), f.get('geometry') or {}
        nome_pais = str(a.get(pais) or a.get(iso) or '?')
        out['por_pais'][nome_pais] = out['por_pais'].get(nome_pais, 0) + 1
        x, y = g.get('x'), g.get('y')
        no_br = (a.get(iso) == 'BRA') or (str(a.get(pais) or '').lower() in ('brazil', 'brasil')) or \
                (a.get(pais) is None and a.get(iso) is None and x is not None and -74 < x < -34 and -34 < y < 5.5)
        if no_br:
            out['brasil'].append({**{k: (v if not isinstance(v, float) else round(v, 6)) for k, v in a.items()}, 'lon': x, 'lat': y})
    out['por_pais'] = dict(sorted(out['por_pais'].items(), key=lambda kv: -kv[1]))
    log('palma_total', {'camada': L, 'baixados': len(feats), 'contagem': n, 'brasil': len(out['brasil'])})
    log('palma_por_pais', dict(list(out['por_pais'].items())[:15]))
    log('palma_campos', out['campos'])
    grava('palma_uml.json', out)


def criticos():
    # Minerais críticos (terras raras, nióbio, tântalo, escândio e urânio) para a página nova do Energia no Monitor.
    # 1) SIGMINE (ANM, dados abertos): processos minerários ativos dessas substâncias, SOMADOS por município, UF, fase e ano.
    #    Nome, CPF e CNPJ de titular não são gravados nem aparecem no log. A única exceção são os polígonos da Brazilian Rare
    #    Earths, empresa listada na bolsa australiana que publica os próprios mapas: entram com o rótulo da empresa e mais nada.
    # 2) Infraestrutura da região de Monte Alto (sul da Bahia): linhas de transmissão, subestações, gasodutos e terminais
    #    (Webmap da EPE) e ferrovias, rodovias, portos e aeroportos (Infra S.A.). Tudo dado público de infraestrutura.
    import shutil, unicodedata, zipfile
    subprocess.run([sys.executable, '-m', 'pip', 'install', '-q', 'pyshp'], check=False)
    import shapefile
    ascii_ = lambda t: unicodedata.normalize('NFKD', str(t or '')).encode('ascii', 'ignore').decode().upper().strip()
    agora = dt.datetime.now(dt.timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')
    GR = {'tr': r'TERRAS? RARAS?|MONAZIT|XENOTIM|BASTN|\bITRIO\b|LANTAN|\bCERIO\b|NEODIM|PRASEOD|DISPROS|\bTERBIO\b|GADOLIN|SAMARIO|EUROPIO',
          'nb': r'NIOBIO|COLUMBIT|PIROCLOR', 'ta': r'TANTAL|COLUMBIT', 'sc': r'ESCANDIO', 'u': r'URANI'}
    GRX = {g: re.compile(x) for g, x in GR.items()}
    FASES = [('REQUERIMENTO DE PESQUISA', 'rp'), ('AUTORIZACAO DE PESQUISA', 'ap'), ('REQUERIMENTO DE LAVRA GARIMPEIRA', 'lg'), ('LAVRA GARIMPEIRA', 'lg'),
             ('REQUERIMENTO DE LAVRA', 'rl'), ('CONCESSAO DE LAVRA', 'cl'), ('DIREITO DE REQUERER A LAVRA', 'dr'), ('DISPONIBILIDADE', 'di'), ('APTO PARA DISPONIBILIDADE', 'di'),
             ('REQUERIMENTO DE LICENCIAMENTO', 'li'), ('LICENCIAMENTO', 'li'), ('REQUERIMENTO DE REGISTRO DE EXTRACAO', 're'), ('REGISTRO DE EXTRACAO', 're')]
    fase_cod = lambda f: next((c for n, c in FASES if ascii_(f).startswith(n)), 'ou')
    EMPRESA = re.compile(r'\b(LTDA|S\.?A\.?|S/A|MINERA\w*|EIRELI|LIMITED|LTD|INC|CORP\w*|COMPANHIA|EMPRESA)\b')

    def stream(url, destino, timeout=1800):
        for k in range(3):
            try:
                with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=timeout) as r, open(destino, 'wb') as f:
                    shutil.copyfileobj(r, f, 1 << 20)
                return True
            except Exception as e:
                print(f'   download {k + 1} falhou ({type(e).__name__}: {str(e)[:80]}): {url}', flush=True); time.sleep(15 * (k + 1))
        return False

    def links(url):
        try:
            h = baixa(url, 120).decode('utf-8', 'ignore')
        except Exception as e:
            log(f'lista_erro_{url[-40:]}', f'{type(e).__name__}: {str(e)[:100]}'); return []
        return sorted(set(urllib.parse.urljoin(url, x) for x in re.findall(r'href="([^"?#]+)"', h, re.I) if not x.startswith('..') and x not in ('/', './')))   # listagem do IIS usa HREF maiúsculo

    # ---------- municípios do IBGE (para somar os processos pelo centro do polígono)
    def malha_ibge():
        # a API de malhas do IBGE às vezes responde 403 ao runner: espera e tenta de novo, depois a qualidade mínima,
        # e por fim o shapefile de municípios do geoftp do IBGE
        for q in ('intermediaria', 'intermediaria', 'minima'):
            try:
                m = json.loads(baixa(f'https://servicodados.ibge.gov.br/api/v3/malhas/paises/BR?formato=application/vnd.geo%2Bjson&qualidade={q}&intrarregiao=municipio', 600))
                log('ibge_malha', f'API v3, qualidade {q}')
                return [(str((f.get('properties') or {}).get('codarea') or ''), f.get('geometry') or {}) for f in m.get('features', [])]
            except Exception as e:
                print(f'   malha do IBGE ({q}): {type(e).__name__} {str(e)[:60]}; nova tentativa em 60 s', flush=True); time.sleep(60)
        for ano in (2024, 2023, 2022):
            u = f'https://geoftp.ibge.gov.br/organizacao_do_territorio/malhas_territoriais/malhas_municipais/municipio_{ano}/Brasil/BR_Municipios_{ano}.zip'
            z = f'/tmp/mun_{ano}.zip'
            if not stream(u, z):
                continue
            d_ = f'/tmp/mun_{ano}'; shutil.rmtree(d_, ignore_errors=True); zipfile.ZipFile(z).extractall(d_)
            shp = next((os.path.join(r_, f) for r_, _, fs in os.walk(d_) for f in fs if f.lower().endswith('.shp')), None)
            if not shp:
                continue
            rd = shapefile.Reader(shp, encoding='utf-8', encodingErrors='replace'); nm = [f[0].upper() for f in rd.fields[1:]]
            ic = next((i for i, n in enumerate(nm) if n.startswith('CD_MUN') or n == 'CD_GEOCMU'), 0)
            out = []
            for sr in rd.iterShapeRecords():
                pts = sr.shape.points; partes = list(sr.shape.parts) + [len(pts)]
                out.append((str(sr.record[ic]), {'type': 'Polygon', 'coordinates': [[list(c) for c in pts[partes[k]:partes[k + 1]]] for k in range(len(partes) - 1)]}))
            log('ibge_malha', f'geoftp, municípios {ano}')
            return out
        raise RuntimeError('malha municipal do IBGE indisponível')
    MUN, GRADE = [], {}
    for cod, g in malha_ibge():
        polys = g.get('coordinates', []) if g.get('type') == 'MultiPolygon' else [g.get('coordinates', [])]
        aneis = [a for pol in polys for a in pol if a]
        if not cod or not aneis:
            continue
        xs = [c[0] for a in aneis for c in a]; ys = [c[1] for a in aneis for c in a]
        i = len(MUN); MUN.append((cod, aneis, (min(xs), min(ys), max(xs), max(ys))))
        for gx in range(int((min(xs) + 180) // 0.5), int((max(xs) + 180) // 0.5) + 1):
            for gy in range(int((min(ys) + 90) // 0.5), int((max(ys) + 90) // 0.5) + 1):
                GRADE.setdefault((gx, gy), []).append(i)
    log('ibge_municipios', len(MUN))

    def dentro(x, y, anel):
        c = False; n = len(anel); j = n - 1
        for i in range(n):
            xi, yi = anel[i][0], anel[i][1]; xj, yj = anel[j][0], anel[j][1]
            if (yi > y) != (yj > y) and x < (xj - xi) * (y - yi) / ((yj - yi) or 1e-12) + xi:
                c = not c
            j = i
        return c

    def municipio(x, y):
        for i in GRADE.get((int((x + 180) // 0.5), int((y + 90) // 0.5)), []):
            cod, aneis, b = MUN[i]
            if b[0] <= x <= b[2] and b[1] <= y <= b[3] and sum(dentro(x, y, a) for a in aneis) % 2 == 1:
                return cod
        return None

    def centro(pts):
        a = cx = cy = 0.0
        for i in range(len(pts) - 1):
            x0, y0 = pts[i][0], pts[i][1]; x1, y1 = pts[i + 1][0], pts[i + 1][1]; k = x0 * y1 - x1 * y0
            a += k; cx += (x0 + x1) * k; cy += (y0 + y1) * k
        if abs(a) < 1e-14:
            return sum(p[0] for p in pts) / len(pts), sum(p[1] for p in pts) / len(pts)
        return cx / (3 * a), cy / (3 * a)

    # ---------- SIGMINE: acha o arquivo de processos ativos no portal de dados abertos da ANM
    ANM = 'https://dadosabertos.anm.gov.br'
    raiz = links(f'{ANM}/SIGMINE/')
    log('sigmine_raiz', [u.replace(ANM, '') for u in raiz][:40])
    pastas = [u for u in raiz if u.endswith('/')]
    cand = [u for u in raiz if u.lower().endswith('.zip')]
    for pz in pastas:
        if re.search(r'PROCESS|ATIV', pz, re.I) and not re.search(r'INATIV', pz, re.I):
            sub = links(pz); log(f'sigmine_pasta_{pz.rstrip("/").split("/")[-1]}', [u.split('/')[-1] for u in sub][:60]); cand += [u for u in sub if u.lower().endswith('.zip')]
    br = [u for u in cand if re.search(r'BRASIL', u.split('/')[-1], re.I) and not re.search(r'INATIV', u, re.I)]
    ufs = [u for u in cand if re.fullmatch(r'[A-Z]{2}\.zip', u.split('/')[-1], re.I)]
    arquivos = br[:1] or ufs or [f'{ANM}/SIGMINE/PROCESSOS_MINERARIOS/BRASIL.zip', 'https://app.anm.gov.br/dadosabertos/SIGMINE/PROCESSOS_MINERARIOS/BRASIL.zip'][:1]
    reserva = 'https://app.anm.gov.br/dadosabertos/SIGMINE/PROCESSOS_MINERARIOS/BRASIL.zip'   # endereço antigo, se o novo falhar
    log('sigmine_arquivos', [u.replace(ANM, '') for u in arquivos])
    if not arquivos:
        raise RuntimeError('SIGMINE: nenhum arquivo de processos ativos encontrado')

    por_mun, por_uf, por_ano, fases_g, subs_n, bre_nomes = {}, {}, {}, {}, {}, {}
    bre, total_ativos, casados, sem_mun, campos_vistos = [], 0, 0, 0, None
    for url in arquivos:
        z = f'/tmp/sig_{url.split("/")[-1]}'
        if not stream(url, z) and not (url.endswith('BRASIL.zip') and stream(reserva, z)):
            log(f'sigmine_falhou_{url.split("/")[-1]}', 'download'); continue
        d = z + '_x'; shutil.rmtree(d, ignore_errors=True); zipfile.ZipFile(z).extractall(d)
        shps = [os.path.join(r_, f) for r_, _, fs in os.walk(d) for f in fs if f.lower().endswith('.shp')]
        log(f'sigmine_zip_{url.split("/")[-1]}', {'mb': os.path.getsize(z) // 1_000_000, 'shp': [os.path.basename(x) for x in shps]})
        for shp in shps:
            base = shp[:-4]; cpg = next((base + e for e in ('.cpg', '.CPG') if os.path.exists(base + e)), None)
            enc = (open(cpg).read().strip() or 'latin-1') if cpg else 'latin-1'
            r = shapefile.Reader(shp, encoding=enc, encodingErrors='replace')
            nomes = [f[0] for f in r.fields[1:]]; up = {n.upper(): n for n in nomes}; campos_vistos = nomes
            def c(*ks):
                for k in ks:
                    if k in up: return nomes.index(up[k])
                return None
            iS, iF, iA, iY, iU, iN = c('SUBS', 'SUBSTANCIA'), c('FASE'), c('AREA_HA', 'AREA'), c('ANO'), c('UF'), c('NOME', 'TITULAR')
            for i, rec in enumerate(r.iterRecords()):
                total_ativos += 1
                sub = ascii_(rec[iS]) if iS is not None else ''
                gs = [g for g, rx in GRX.items() if rx.search(sub)]
                nome = ascii_(rec[iN]) if iN is not None else ''
                # Brazilian Rare Earths age no Brasil pela subsidiária integral Borborema Mineração Ltda (relatório anual da BRE)
                if 'BORBOREMA' in nome and EMPRESA.search(nome):
                    chave_b = f"{nome} | {(ascii_(rec[iU])[:2] if iU is not None else '')}"; bre_nomes[chave_b] = bre_nomes.get(chave_b, 0) + 1
                if 'BORBOREMA' in nome and EMPRESA.search(nome) and (ascii_(rec[iU])[:2] if iU is not None else '') == 'BA':
                    sh = r.shape(i); pts = sh.points; partes = list(sh.parts) + [len(pts)]
                    anel = pts[partes[0]:partes[1]] if pts else []
                    cx, cy = centro(anel) if len(anel) > 2 else (None, None)
                    aneis = [[[round(p_[0], 5), round(p_[1], 5)] for p_ in pts[partes[k]:partes[k + 1]]] for k in range(len(partes) - 1)]
                    bre.append({'fase': fase_cod(rec[iF] if iF is not None else ''), 'subs': sub[:60], 'g': gs, 'ha': round(float(rec[iA] or 0) if iA is not None else 0.0, 1),
                                'ano': str(rec[iY] or '')[:4] if iY is not None else '', 'mun': municipio(cx, cy) if cx is not None else None, 'aneis': aneis})
                if not gs:
                    continue
                casados += 1; subs_n[sub] = subs_n.get(sub, 0) + 1
                fz = fase_cod(rec[iF] if iF is not None else ''); ha = float(rec[iA] or 0) if iA is not None else 0.0
                ano = str(rec[iY] or '')[:4] if iY is not None else ''; uf = ascii_(rec[iU])[:2] if iU is not None else ''
                sh = r.shape(i); pts = sh.points; partes = list(sh.parts) + [len(pts)]
                anel = pts[partes[0]:partes[1]] if pts else []
                x, y = centro(anel) if len(anel) > 2 else ((pts[0][0], pts[0][1]) if pts else (None, None))
                cod = municipio(x, y) if x is not None else None
                if not cod:
                    sem_mun += 1
                for g in gs:
                    fases_g.setdefault(g, {}); fases_g[g][fz] = fases_g[g].get(fz, 0) + 1
                    por_ano.setdefault(g, {}); por_ano[g][ano] = por_ano[g].get(ano, 0) + 1
                    eu = por_uf.setdefault(uf, {}).setdefault(g, [0, 0.0]); eu[0] += 1; eu[1] += ha
                    if cod:
                        em = por_mun.setdefault(cod, {}).setdefault(g, [0, 0.0, {}]); em[0] += 1; em[1] += ha; em[2][fz] = em[2].get(fz, 0) + 1
                if re.search(r'BRAZILIAN RARE|RARE EARTH|TERRAS RARAS|CRITICAL MINERAL|MINERAIS CRITICOS', nome) and EMPRESA.search(nome):
                    bre_nomes[nome] = bre_nomes.get(nome, 0) + 1
        shutil.rmtree(d, ignore_errors=True); os.remove(z)
    for m in por_mun.values():
        for v in m.values():
            v[1] = round(v[1], 1)
    for m in por_uf.values():
        for v in m.values():
            v[1] = round(v[1], 1)
    tot = {g: sum(v[g][0] for v in por_uf.values() if g in v) for g in GR}
    log('sigmine_campos', campos_vistos)
    log('sigmine_totais', {'ativos': total_ativos, 'casados': casados, 'sem_municipio': sem_mun, 'por_grupo': tot, 'municipios': len(por_mun)})
    log('sigmine_substancias', dict(sorted(subs_n.items(), key=lambda kv: -kv[1])[:40]))
    log('sigmine_fases', fases_g)
    log('sigmine_uf_tr', dict(sorted(((u, v['tr'][0]) for u, v in por_uf.items() if 'tr' in v), key=lambda kv: -kv[1])))
    log('sigmine_ano_tr', dict(sorted(por_ano.get('tr', {}).items())))
    log('empresas_rare_earth', bre_nomes)   # só nomes de empresa (filtrados por LTDA, S.A., MINERAÇÃO...)
    log('bre_poligonos', {'n': len(bre), 'ha': round(sum(b['ha'] for b in bre), 1), 'municipios': sorted({b['mun'] for b in bre if b['mun']}),
                          'fases': {f: sum(1 for b in bre if b['fase'] == f) for f in {b['fase'] for b in bre}},
                          'substancias': {x: sum(1 for b in bre if b['subs'] == x) for x in {b['subs'] for b in bre}}})
    grava('criticos.json', {'gerado': agora, 'fonte': 'ANM, SIGMINE (processos minerários ativos), dados abertos', 'arquivos': [u.replace(ANM, '') for u in arquivos],
                            'grupos': GR, 'total_ativos': total_ativos, 'totais': tot, 'sem_municipio': sem_mun, 'fases': fases_g,
                            'por_ano': por_ano, 'por_uf': por_uf, 'por_mun': por_mun, 'bre': bre, 'substancias': subs_n})

    # ---------- infraestrutura da região de Monte Alto (recorte do sul e recôncavo da Bahia)
    BB = (-42.6, -16.6, -37.3, -10.8)
    def arcgis(url, chave, mao=None, lote=100):
        try:
            meta = None
            for k_ in range(4):   # o Webmap da EPE às vezes responde 503 por alguns minutos
                try:
                    meta = json.loads(baixa(f'{url}?f=json', 90)); break
                except Exception as e_:
                    if k_ == 3: raise
                    print(f'   {chave}: {type(e_).__name__} {str(e_)[:60]}; nova tentativa em {40 * (k_ + 1)} s', flush=True); time.sleep(40 * (k_ + 1))
            env = {'geometry': f'{BB[0]},{BB[1]},{BB[2]},{BB[3]}', 'geometryType': 'esriGeometryEnvelope', 'inSR': 4326, 'spatialRel': 'esriSpatialRelIntersects'}
            ids = json.loads(baixa(f'{url}/query?' + urllib.parse.urlencode({'where': '1=1', 'returnIdsOnly': 'true', 'f': 'json', **env}), 180)).get('objectIds') or []
            campos = [f['name'] for f in meta.get('fields') or [] if not re.match(r'(?i)^(shape|objectid|fid|globalid|created|last_edit|st_)', f['name'])]
            fs = []
            for k in range(0, len(ids), lote):
                q = {'objectIds': ','.join(map(str, sorted(ids)[k:k + lote])), 'outFields': ','.join(campos[:20]) or '*', 'outSR': 4326, 'returnGeometry': 'true'}
                if mao: q['maxAllowableOffset'] = mao
                try:
                    d = json.loads(baixa(f'{url}/query?' + urllib.parse.urlencode({**q, 'f': 'geojson'}), 300))
                    if d.get('type') != 'FeatureCollection':
                        raise ValueError('sem geojson')
                    fs += d.get('features') or []
                except Exception:   # servidor sem f=geojson: Esri JSON convertido
                    d = json.loads(baixa(f'{url}/query?' + urllib.parse.urlencode({**q, 'f': 'json'}), 300))
                    for ft in d.get('features') or []:
                        g = ft.get('geometry') or {}
                        geo = ({'type': 'Point', 'coordinates': [g['x'], g['y']]} if 'x' in g else {'type': 'MultiLineString', 'coordinates': g['paths']} if 'paths' in g
                               else {'type': 'Polygon', 'coordinates': g['rings']} if 'rings' in g else None)
                        fs.append({'type': 'Feature', 'properties': ft.get('attributes') or {}, 'geometry': geo})
            for f in fs:
                g = f.get('geometry') or {}
                if g.get('coordinates') is not None:
                    def r5(c):
                        return [round(c[0], 5), round(c[1], 5)] if c and isinstance(c[0], (int, float)) else [r5(x) for x in c]
                    g['coordinates'] = r5(g['coordinates'])
            print(f"{chave}: {meta.get('name')} · {meta.get('geometryType')} · {len(fs)} feições · campos {campos[:20]}", flush=True)
            return {'url': url, 'nome': meta.get('name'), 'campos': campos[:20], 'type': 'FeatureCollection', 'features': fs}
        except Exception as e:
            log(f'infra_erro_{chave}', f'{type(e).__name__}: {str(e)[:120]}'); return None
    EPE = 'https://gisepeprd2.epe.gov.br/arcgis/rest/services/WMS_Webmap_EPE_Data/MapServer'
    infra = {'gerado': agora, 'bbox': BB, 'camadas': {}}
    epe_ok = False
    for k_ in range(3):   # se o Webmap da EPE estiver fora do ar, não gasta tempo camada por camada
        try:
            epe_ok = bool(json.loads(baixa(f'{EPE}?f=json', 60, tentativas=1)).get('layers')); break
        except Exception as e:
            print(f'   EPE: {type(e).__name__} {str(e)[:60]}; nova tentativa em {45 * (k_ + 1)} s', flush=True); time.sleep(45 * (k_ + 1))
    log('epe_no_ar', epe_ok)
    for lid, ch, mao, lote in (() if not epe_ok else ((23, 'lt_operacao', 0.002, 25), (10, 'lt_planejada', 0.002, 25), (22, 'subestacoes', None, 200), (55, 'gasodutos_transporte', 0.002, 25),
                               (54, 'gasodutos_escoamento', 0.002, 25), (50, 'terminais_gnl', None, 100), (51, 'upgn', None, 100), (34, 'terminais_combustivel', None, 100),
                               (33, 'refino', None, 100), (21, 'nuclear', None, 50))):
        L = arcgis(f'{EPE}/{lid}', ch, mao, lote)
        if L: infra['camadas'][ch] = L
    if not infra['camadas'].get('lt_operacao') or not infra['camadas'].get('gasodutos_transporte'):
        # reserva: OpenStreetMap (ODbL) pela API Overpass, quando o Webmap da EPE está fora do ar
        def overpass(q, chave, filtro, props):
            # a API recusa (406) o cabeçalho de navegador do coletor: vai com identificação própria e Accept explícito; tenta outros espelhos
            for k_, base in enumerate(('https://overpass-api.de/api/interpreter', 'https://lz4.overpass-api.de/api/interpreter', 'https://overpass.kumi.systems/api/interpreter')):
                try:
                    req = urllib.request.Request(base, data=urllib.parse.urlencode({'data': q}).encode(),
                                                 headers={'User-Agent': 'GeoZion-radar/1.0 (+https://geozion.com.br; dados abertos)', 'Accept': 'application/json,*/*;q=0.8',
                                                          'Content-Type': 'application/x-www-form-urlencoded'})
                    with urllib.request.urlopen(req, timeout=300) as r_:
                        d = json.loads(r_.read())
                    fs = []
                    for el in d.get('elements', []):
                        t = el.get('tags') or {}
                        if el.get('type') != 'way' or not el.get('geometry') or not filtro(t):
                            continue
                        fs.append({'type': 'Feature', 'properties': props(t), 'geometry': {'type': 'LineString', 'coordinates': [[round(g['lon'], 5), round(g['lat'], 5)] for g in el['geometry']]}})
                    print(f'{chave}: OpenStreetMap · {len(fs)} vias', flush=True)
                    return {'url': 'https://www.openstreetmap.org', 'fonte': 'OpenStreetMap (ODbL)', 'nome': chave, 'campos': [], 'type': 'FeatureCollection', 'features': fs}
                except Exception as e:
                    print(f'   Overpass ({chave}, {base.split("/")[2]}): {type(e).__name__} {str(e)[:60]}; tentando outro espelho em 20 s', flush=True); time.sleep(20)
            return None
        bb_o = f'{BB[1]},{BB[0]},{BB[3]},{BB[2]}'
        def kv_osm(t):
            try: return max(int(x) for x in re.findall(r'\d+', t.get('voltage', '')) if int(x) >= 1000) // 1000
            except ValueError: return 0
        if not infra['camadas'].get('lt_operacao'):
            L = overpass(f'[out:json][timeout:240];way["power"="line"]["voltage"]({bb_o});out tags geom;', 'lt_operacao',
                         lambda t: kv_osm(t) >= 230, lambda t: {'tensao': kv_osm(t), 'nome': t.get('name') or t.get('ref') or '', 'operador': t.get('operator') or ''})
            if L and L['features']: infra['camadas']['lt_operacao'] = L
        if not infra['camadas'].get('gasodutos_transporte'):
            L = overpass(f'[out:json][timeout:240];way["man_made"="pipeline"]({bb_o});out tags geom;', 'gasodutos_transporte',
                         lambda t: re.search(r'gas', (t.get('substance', '') + ' ' + t.get('type', '') + ' ' + t.get('name', '')).lower()) is not None,
                         lambda t: {'nome': t.get('name') or '', 'operador': t.get('operator') or '', 'substancia': t.get('substance') or ''})
            if L and L['features']: infra['camadas']['gasodutos_transporte'] = L
    lt = (infra['camadas'].get('lt_operacao') or {}).get('features') or []
    if lt:
        kv = {}
        for f in lt:
            for k_, v in (f.get('properties') or {}).items():
                if re.search(r'(?i)tens|kv|volt', k_): kv[str(v)] = kv.get(str(v), 0) + 1
        log('lt_tensoes', kv)
    INFRA = 'https://geo.infrasa.gov.br/server/rest/services'
    q_ = urllib.parse.quote
    for nome, ch, mao in (('Ferrovias_Concedidas_em_operação', 'ferrovias', 0.002), ('Terminais_Portuárias', 'portos', None), ('Aeroportos', 'aeroportos', None)):
        L = arcgis(f'{INFRA}/{q_(nome)}/FeatureServer/0', ch, mao)
        if L: infra['camadas'][ch] = L
    try:   # rodovias: procura o serviço na Infra S.A. pelo nome
        cat = json.loads(baixa(f'{INFRA}?f=json', 90)); svs = list(cat.get('services') or [])
        for pz in cat.get('folders') or []:
            try: svs += json.loads(baixa(f'{INFRA}/{q_(pz)}?f=json', 60)).get('services') or []
            except Exception: pass
        rod = [s_ for s_ in svs if re.search(r'(?i)rodov|snv', s_.get('name', '')) and s_.get('type') in ('FeatureServer', 'MapServer')]
        rod.sort(key=lambda s_: (0 if re.search(r'(?i)federa', s_['name']) else 1 if re.search(r'(?i)estadua', s_['name']) else 2, s_['type'] != 'FeatureServer'))
        log('infra_rodovias_servicos', [f"{s_['name']} ({s_['type']})" for s_ in rod][:20])
        for s_ in rod[:6]:
            u = f"{INFRA}/{q_(s_['name'])}/{s_['type']}"; ls = json.loads(baixa(f'{u}?f=json', 60)).get('layers') or []
            lin = [l for l in ls if 'olyline' in str(l.get('geometryType'))] or ls
            log(f"infra_rodovias_camadas_{s_['name'][:30]}", [f"{l['id']}:{l.get('name')}:{l.get('geometryType')}" for l in ls][:15])
            if lin:
                ch = 'rodovias' if re.search(r'(?i)federa', s_['name']) else 'rodovias_estaduais' if re.search(r'(?i)estadua', s_['name']) else None
                if not ch or ch in infra['camadas']: continue
                L = arcgis(f"{u}/{lin[0]['id']}", ch, 0.003, 50)
                if L and L['features']:
                    infra['camadas'][ch] = L
                if 'rodovias' in infra['camadas'] and 'rodovias_estaduais' in infra['camadas']: break
    except Exception as e:
        log('infra_rodovias_erro', f'{type(e).__name__}: {str(e)[:120]}')
    log('infra_camadas', {k: len(v['features']) for k, v in infra['camadas'].items()})
    with open(os.path.join(OUT, 'criticos_infra_ba.json'), 'w', encoding='utf-8') as f:
        json.dump(infra, f, ensure_ascii=False, separators=(',', ':'))


if __name__ == '__main__':
    parte = sys.argv[sys.argv.index('--parte') + 1]
    try:
        {'defeso': defeso, 'etanol': etanol, 'feijao': feijao, 'trigo': trigo, 'pessego': pessego, 'precos': precos, 'anp': anp, 'cidades': cidades, 'cidades2': cidades2, 'cidades3': cidades3, 'fao9': fao9, 'pab': pab, 'armaz': armaz, 'palma': palma, 'criticos': criticos}[parte]()
    finally:
        grava(f'log_{parte}.json', LOG)
