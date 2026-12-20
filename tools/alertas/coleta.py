"""GeoZion · alertas premium do Monitor (cotas, sanidade, mercados, clima, fogo, preços e etanol: MAPA, UNICA e ANP).

Junta fontes abertas, gera alertas novos, mistura com os que já estão no KV da Cloudflare e grava:
  alertas:lista  últimos 300 alertas (mais novo primeiro)
  alertas:snap   retrato atual para os gatilhos do plano Ativos (PTAX, Banco Mundial, focos por UF e município, avisos do INMET por UF, cotas)
  alertas:estado memória entre rodadas (limiares de cota já avisados, média de focos, meses de preço já vistos)
Depois avisa o site (/api/alertas/disparo), que manda os e-mails.
O repositório é público: o log mostra só contagens.

Uso: python tools/alertas/coleta.py [--resumo] [--so-admin] [--seco]
  --so-admin  e-mails só para os administradores (teste do envio)
  --resumo  pede ao site o resumo diário por e-mail
  --seco    não grava nada (teste); imprime contagens e grava alertas_teste.json
"""
import csv, datetime as dt, hashlib, html, io, json, os, re, sys, unicodedata, urllib.parse, urllib.request
import xml.etree.ElementTree as ET

UA = {'User-Agent': 'Mozilla/5.0 (GeoZion Monitor; alertas)'}
SITE = os.environ.get('SITE_URL', 'https://geozion.com.br')
AGORA = dt.datetime.now(dt.timezone.utc)
ISO = lambda d: d.strftime('%Y-%m-%dT%H:%MZ')
SECO = '--seco' in sys.argv
CONT = {}

def conta(k, n=1): CONT[k] = CONT.get(k, 0) + n

def baixa(url, timeout=60, dados=None, h=None):
    req = urllib.request.Request(url, data=dados, headers={**UA, **(h or {})})
    with urllib.request.urlopen(req, timeout=timeout) as r: return r.read()

def sem_acento(s): return ''.join(c for c in unicodedata.normalize('NFD', s) if unicodedata.category(c) != 'Mn')
def chave_txt(s): return re.sub(r'[^a-z0-9 ]', ' ', sem_acento(s.lower()))
def palavras(s): return {w for w in chave_txt(s).split() if len(w) > 3}
def hid(*p): return hashlib.sha1('|'.join(map(str, p)).encode()).hexdigest()[:14]

# ---------------------------------------------------------------- KV
def kv_url(chave):
    return f"https://api.cloudflare.com/client/v4/accounts/{os.environ['CF_ACCOUNT_ID']}/storage/kv/namespaces/{os.environ['CF_KV_ID']}/values/{urllib.parse.quote(chave, safe='')}"
def kv_get(chave):
    if SECO or 'CF_API_TOKEN' not in os.environ: return None
    try: return json.loads(baixa(kv_url(chave), h={'Authorization': 'Bearer ' + os.environ['CF_API_TOKEN']}))
    except urllib.error.HTTPError as e:
        if e.code == 404: return None
        raise
def kv_put(chave, obj, ttl=None):
    if SECO: return
    url = kv_url(chave) + (f'?expiration_ttl={ttl}' if ttl else '')
    req = urllib.request.Request(url, method='PUT', data=json.dumps(obj, ensure_ascii=False, separators=(',', ':')).encode(),
                                 headers={'Authorization': 'Bearer ' + os.environ['CF_API_TOKEN'], 'Content-Type': 'application/octet-stream'})
    with urllib.request.urlopen(req, timeout=60) as r: r.read()

# ---------------------------------------------------------------- notícias (Google Notícias RSS, título + link para a fonte)
# tema: (consultas PT, consultas EN, termos que o título precisa ter, termos que sobem a severidade, produtos)
NOTICIAS = {
  'sanidade': (['"gripe aviária" Brasil', '"influenza aviária" granja', '"febre aftosa" Brasil', '"peste suína" Brasil', '"doença de Newcastle"', '"vaca louca" OR "encefalopatia espongiforme" Brasil', 'MAPA foco doença animal',
                '"doença de Aujeszky"', 'Aujeszky OR pseudorraiva Argentina OR Paraguai OR Uruguai', '"gripe aviária" OR "influenza aviária" Argentina OR Paraguai OR Uruguai',
                '"peste suína" OR "febre aftosa" Argentina OR Paraguai OR Uruguai'],
               ['Brazil "bird flu"', 'Brazil "avian influenza"', 'Brazil "foot-and-mouth"', 'Brazil "swine fever"', 'Brazil "Newcastle disease"', 'Brazil "mad cow" OR "BSE"',
                'Aujeszky OR pseudorabies Argentina OR Paraguay OR Uruguay', '"bird flu" OR "avian influenza" Argentina OR Paraguay OR Uruguay',
                '"swine fever" OR "foot-and-mouth" Argentina OR Paraguay OR Uruguay'],
               ['aviar', 'aviaria', 'influenza', 'aftosa', 'suina', 'newcastle', 'vaca louca', 'encefalopatia', 'eeb', 'sanitari', 'foco', 'bird flu', 'avian', 'foot and mouth', 'swine fever', 'mad cow', 'bse', 'outbreak',
                'aujeszky', 'pseudorraiva', 'pseudo raiva', 'pseudorabies'],
               ['confirma', 'foco', 'caso', 'granja comercial', 'emergencia', 'confirm', 'outbreak', 'commercial farm', 'emergency'],
               {'aviar': 'frango', 'avian': 'frango', 'bird': 'frango', 'newcastle': 'frango', 'aftosa': 'boi', 'foot and mouth': 'boi', 'vaca': 'boi', 'bse': 'boi', 'mad cow': 'boi', 'encefalopatia': 'boi', 'suina': 'suino', 'swine': 'suino', 'aujeszky': 'suino', 'pseudorraiva': 'suino', 'pseudo raiva': 'suino', 'pseudorabies': 'suino'}),
  'mercados': (['tarifa Estados Unidos produtos agrícolas Brasil', 'suspende importação carne Brasil', 'embargo carne brasileira', 'habilitação frigoríficos exportação China', 'abertura de mercado agropecuária MAPA', 'suspensão exportação frigorífico Brasil', 'China suspende soja Brasil'],
               ['suspends imports Brazilian meat', 'ban Brazilian beef', 'China approves Brazilian meat plants', 'Brazil agriculture market access opened', 'suspends Brazilian chicken imports'],
               ['suspend', 'embargo', 'habilit', 'abertura de mercado', 'abre mercado', 'proib', 'veta', 'barra', 'retoma', 'ban', 'approv', 'lift', 'market access', 'reopen', 'halt', 'block', 'tarifa', 'tariff', 'sobretaxa'],
               ['suspende', 'suspensao', 'embargo', 'proibe', 'veta', 'barra', 'suspend', 'ban', 'halt', 'block'],
               {'carne bovina': 'boi', 'beef': 'boi', 'frango': 'frango', 'chicken': 'frango', 'poultry': 'frango', 'suin': 'suino', 'pork': 'suino', 'soja': 'soja', 'soy': 'soja', 'milho': 'milho', 'corn': 'milho', 'cafe': 'cafe', 'coffee': 'cafe'}),
  'cotas': (['cota China carne bovina', 'salvaguarda China carne', 'cota importação trigo TEC Mercosul', 'cota açúcar Estados Unidos Brasil', 'cota carne União Europeia Mercosul', 'cota Hilton carne'],
            ['China beef quota Brazil', 'China beef safeguard tariff', 'US beef tariff-rate quota Brazil', 'EU Mercosur beef quota', 'Brazil sugar quota United States'],
            ['cota', 'salvaguarda', 'quota', 'safeguard', 'trq'],
            ['esgot', 'atinge', 'sobretaxa', 'exhaust', 'reached', 'fills', 'surcharge'],
            {'carne': 'boi', 'beef': 'boi', 'trigo': 'trigo', 'wheat': 'trigo', 'acucar': 'acucar', 'sugar': 'acucar', 'frango': 'frango', 'chicken': 'frango'}),
}
GN = {'pt': 'hl=pt-BR&gl=BR&ceid=BR:pt-419', 'en': 'hl=en-US&gl=US&ceid=US:en'}

def rss_itens(xml):
    r = ET.fromstring(xml)
    for it in r.iter('item'):
        g = lambda t: (it.findtext(t) or '').strip()
        yield {'tit': html.unescape(g('title')), 'url': g('link'), 'data': g('pubDate'), 'desc': html.unescape(re.sub('<[^>]+>', ' ', g('description'))), 'fonte': (it.find('source').text if it.find('source') is not None else '')}

def quando(s):
    for f in ('%a, %d %b %Y %H:%M:%S %Z', '%a, %d %b %Y %H:%M:%S %z'):
        try: d = dt.datetime.strptime(s, f); return d if d.tzinfo else d.replace(tzinfo=dt.timezone.utc)
        except Exception: pass
    return AGORA

def noticias():
    out = []
    for tema, (qpt, qen, preciso, forte, prods) in NOTICIAS.items():
        for lang, Q in (('pt', qpt), ('en', qen)):
            for q in Q:
                url = f'https://news.google.com/rss/search?q={urllib.parse.quote(q + " when:3d")}&{GN[lang]}'
                try: itens = list(rss_itens(baixa(url, 30)))
                except Exception as e: conta('erro_noticias'); continue
                conta('noticias_lidas', len(itens))
                for it in itens[:15]:
                    tit = re.sub(r'\s+-\s+[^-]{2,60}$', '', it['tit']).strip()
                    k = chave_txt(tit)
                    if not any(p in k for p in preciso): continue
                    viz = r'|argentin|paragua|urugua' if tema == 'sanidade' else ''   # doença em país vizinho também interessa a quem cria no Sul e no Centro-Oeste
                    if lang == 'pt' and not re.search(r'brasil|brasileir|\bmapa\b|frigorific|granja|' + '|'.join(n for n in NOME_UF if n != 'para') + viz, k): continue
                    if lang == 'en' and not re.search(r'brazil' + viz, k): continue
                    d = quando(it['data'])
                    if (AGORA - d).days > 4: continue
                    sev = 1 if re.search(r'nao afeta|does not affect|descart|negativ|ruled out', k) else 2 if any(f in k for f in forte) else 1
                    out.append({'id': hid('gn', lang, k[:90]), 't': ISO(AGORA), 'd': ISO(d), 'tema': tema, 'sev': sev, 'lang': lang, 'tit': tit, 'txt': '',
                                'fonte': it['fonte'] or 'Google Notícias', 'url': it['url'], 'prod': sorted({v for kk, v in prods.items() if kk in k}), 'uf': ufs_no(k), '_w': palavras(tit)})
    return out

UFS = ['AC','AL','AM','AP','BA','CE','DF','ES','GO','MA','MG','MS','MT','PA','PB','PE','PI','PR','RJ','RN','RO','RR','RS','SC','SE','SP','TO']
NOME_UF = {'acre':'AC','alagoas':'AL','amazonas':'AM','amapa':'AP','bahia':'BA','ceara':'CE','distrito federal':'DF','espirito santo':'ES','goias':'GO','maranhao':'MA','minas gerais':'MG','mato grosso do sul':'MS','mato grosso':'MT','para':'PA','paraiba':'PB','pernambuco':'PE','piaui':'PI','parana':'PR','rio de janeiro':'RJ','rio grande do norte':'RN','rondonia':'RO','roraima':'RR','rio grande do sul':'RS','santa catarina':'SC','sergipe':'SE','sao paulo':'SP','tocantins':'TO'}
def ufs_no(k):
    s = set()
    for n, u in sorted(NOME_UF.items(), key=lambda x: -len(x[0])):
        pad = r'\b(?:do|no|ao) para\b' if n == 'para' else r'\b' + n + r'\b'   # "para" também é preposição
        if re.search(pad, k): s.add(u); k = re.sub(pad, ' ', k)
    return sorted(s)

# ---------------------------------------------------------------- MAPA (notícias oficiais do Ministério da Agricultura)
def mapa():
    out = []
    # o portal gov.br do MAPA não publica RSS; usa o índice do Google Notícias restrito ao site do ministério
    try: itens = list(rss_itens(baixa('https://news.google.com/rss/search?q=' + urllib.parse.quote('site:gov.br/agricultura when:7d') + '&' + GN['pt'], 40)))
    except Exception: conta('erro_mapa'); return out
    for it in itens: it['tit'] = re.sub(r'\s+-\s+[^-]{2,80}$', '', it['tit']).strip()
    conta('mapa_lidas', len(itens))
    for it in itens[:40]:
        k = chave_txt(it['tit'] + ' ' + it['desc'][:300])
        tema = 'sanidade' if re.search(r'influenza|aviaria|aftosa|peste suina|newcastle|aujeszky|pseudorraiva|sanitari|foco|emergencia zoo|encefalopatia', k) else \
               'mercados' if re.search(r'abertura de mercado|novos mercados|habilit|suspens|embargo|exportacao de|mercado para', k) else \
               'cotas' if re.search(r'\bcota|salvaguarda', k) else None
        if not tema: continue
        d = quando(it['data'])
        if (AGORA - d).days > 7: continue
        sev = 2 if re.search(r'confirma|foco|suspen|embargo|emergencia', k) else 1
        prod = sorted({v for kk, v in NOTICIAS[tema][4].items() if kk in k})
        out.append({'id': hid('mapa', it['url']), 't': ISO(AGORA), 'd': ISO(d), 'tema': tema, 'sev': sev, 'lang': 'pt', 'tit': it['tit'], 'txt': it['desc'][:280].strip(),
                    'fonte': 'MAPA', 'url': it['url'], 'prod': prod, 'uf': ufs_no(k), 'oficial': 1, '_w': palavras(it['tit'])})
    return out

# ---------------------------------------------------------------- INMET (avisos meteorológicos, RSS oficial)
def inmet(snap):
    out = []
    try: itens = list(rss_itens(baixa('https://apiprevmet3.inmet.gov.br/avisos/rss', 40)))
    except Exception: conta('erro_inmet'); return out
    conta('inmet_avisos', len(itens)); por_uf = {}; grupos = {}
    EN = {'Tempestade': 'Storm', 'Chuvas Intensas': 'Heavy rain', 'Acumulado de Chuva': 'Rainfall accumulation', 'Ventos Costeiros': 'Coastal winds', 'Baixa Umidade': 'Low humidity',
          'Onda de Calor': 'Heat wave', 'Declínio de Temperatura': 'Temperature drop', 'Geada': 'Frost', 'Vendaval': 'Gale', 'Ressaca': 'Storm surge'}
    for it in itens:
        k = chave_txt(it['tit'] + ' ' + it['desc'])
        grau = 3 if 'grande perigo' in k else 2 if 'perigo' in k else 1
        if grau < 2: continue
        ev = re.sub(r'(?i)^aviso de\s*', '', it['tit'].split('.')[0]).strip()
        ufs = set(re.findall(r'\b(' + '|'.join(UFS) + r')\b', it['desc'])) | set(ufs_no(k))
        if not ufs: continue
        for u in ufs: por_uf[u] = max(por_uf.get(u, 0), grau)
        g = grupos.setdefault((ev, grau), set()); g |= ufs
    hoje = AGORA.astimezone(dt.timezone(dt.timedelta(hours=-3))).date()
    for (ev, grau), ufs in grupos.items():
        ufs = sorted(ufs); en = EN.get(ev, ev)
        out.append({'id': hid('inmet', hoje, ev, grau), 't': ISO(AGORA), 'd': ISO(AGORA), 'tema': 'clima', 'sev': grau, 'lang': 'both',
                    'tit': [f"{'Grande perigo' if grau == 3 else 'Perigo'} de {ev.lower()}: {', '.join(ufs)}", f"{'Extreme danger' if grau == 3 else 'Danger'}, {en.lower()}: {', '.join(ufs)}"],
                    'txt': [f'Avisos ativos do INMET em {len(ufs)} estado{"s" if len(ufs) > 1 else ""}. Veja municípios e horários na fonte.', f'Active INMET warnings in {len(ufs)} state{"s" if len(ufs) > 1 else ""}. See counties and times at the source.'],
                    'fonte': 'INMET', 'url': 'https://alertas2.inmet.gov.br/', 'prod': [], 'uf': ufs, 'oficial': 1})
    snap['inmet_uf'] = por_uf
    return out

# ---------------------------------------------------------------- INPE (focos de queimada, satélite de referência)
def focos(snap, estado):
    out = []
    for atras in (1, 2, 3):
        dia = (AGORA - dt.timedelta(days=atras)).date()
        url = f'https://dataserver-coids.inpe.br/queimadas/queimadas/focos/csv/diario/Brasil/focos_diario_br_{dia:%Y%m%d}.csv'
        try: txt = baixa(url, 90).decode('utf-8', 'replace'); break
        except Exception: txt = None
    if not txt: conta('erro_inpe'); return out
    R = list(csv.DictReader(io.StringIO(txt)))
    sat = next((s for s in ('AQUA_M-T', 'AQUA_M-M') if any(r.get('satelite') == s for r in R)), None)
    R = [r for r in R if not sat or r.get('satelite') == sat]
    conta('inpe_focos', len(R))
    uf, mun = {}, {}
    for r in R:
        u = NOME_UF.get(chave_txt(r.get('estado', '')).strip()) or (r.get('estado') or '')[:2].upper()
        uf[u] = uf.get(u, 0) + 1
        m = r.get('municipio_id') or r.get('id_municipio') or ''
        if m: mun[m] = mun.get(m, 0) + 1
    snap['focos'] = {'dia': str(dia), 'sat': sat, 'uf': uf, 'mun': mun}
    hist = estado.setdefault('focos_hist', {})
    if str(dia) in hist: return out
    for u, n in uf.items():
        h = [v.get(u, 0) for k, v in sorted(hist.items())[-7:]]
        media = sum(h) / len(h) if h else 0
        if len(h) >= 3 and n >= 80 and n >= 2.5 * max(media, 10):
            out.append({'id': hid('focos', dia, u), 't': ISO(AGORA), 'd': f'{dia}T12:00Z', 'tema': 'fogo', 'sev': 3 if n >= 5 * max(media, 10) else 2, 'lang': 'both',
                        'tit': [f'Focos de queimada disparam em {u}: {n} em um dia', f'Fire hotspots spike in {u}: {n} in one day'],
                        'txt': [f'{n} focos em {dia:%d/%m} pelo satélite de referência ({sat}), contra média de {media:.0f} nos 7 dias anteriores.', f'{n} hotspots on {dia:%b %d} from the reference satellite ({sat}), vs a {media:.0f} average over the previous 7 days.'],
                        'fonte': 'INPE · Programa Queimadas', 'url': 'https://terrabrasilis.dpi.inpe.br/queimadas/situacao-atual/', 'prod': [], 'uf': [u], 'oficial': 1})
    hist[str(dia)] = uf
    for k in sorted(hist)[:-10]: hist.pop(k)
    return out

# ---------------------------------------------------------------- cotas (Comex Stat: embarques do Brasil como estimativa do consumo)
COTAS = [{'k': 'china_boi', 'nome': ['Carne bovina · China (salvaguarda)', 'Beef · China (safeguard)'], 'pais': '160', 'sh4': ['0201', '0202'],
          'limite': {2026: 1106000, 2027: 1128000, 2028: 1151000},
          'regra': ['Acima da cota, tarifa de 12% + sobretaxa de 55% (MOFCOM, anúncio 87/2025). A China conta pela chegada; o embarque no Brasil antecipa o consumo em 1 a 2 meses.',
                    'Above the quota: 12% tariff + 55% surcharge (MOFCOM notice 87/2025). China counts arrivals; Brazilian shipments lead quota use by 1 to 2 months.'],
          'url': 'https://www.mofcom.gov.cn/',
          # situação oficial anunciada pela China (prevalece sobre a estimativa pelo embarque)
          'oficial': {2026: {'pct': 100, 'data': '2026-09-29', 'txt': ['China declarou a cota de 2026 esgotada em 29/09/2026; desde então o excedente paga 67% (12% + 55%).',
                                                                          'China declared the 2026 quota used up on Sep 29, 2026; since then, extra volume pays 67% (12% + 55%).']}}}]

def comex(corpo):
    return json.loads(baixa('https://api-comexstat.mdic.gov.br/general', 300, json.dumps(corpo).encode(), {'Content-Type': 'application/json'}))['data']['list']

def cotas(snap, estado):
    out, res = [], []
    try:
        up = json.loads(baixa('https://api-comexstat.mdic.gov.br/general/dates/updated', 60))['data']; ano, mes = int(up['year']), int(up['monthNumber'])
    except Exception: conta('erro_comex'); return out
    for c in COTAS:
        lim = c['limite'].get(ano)
        if not lim: continue
        def embarques(de, ate):
            L = comex({'flow': 'export', 'monthDetail': True, 'period': {'from': de, 'to': ate},
                       'filters': [{'filter': 'country', 'values': [c['pais']]}, {'filter': 'heading', 'values': c['sh4']}], 'details': ['country'], 'metrics': ['metricKG']})
            mm = {}
            for r in L: m = f"{r.get('year') or r.get('coAno')}-{int(r.get('monthNumber') or r.get('coMes')):02d}"; mm[m] = mm.get(m, 0) + float(r['metricKG']) / 1000
            return mm
        try: mm = embarques(f'{ano}-01', f'{ano}-{mes:02d}'); mm.update(embarques(f'{ano - 1}-12', f'{ano - 1}-12'))
        except Exception: conta('erro_comex'); continue
        t = sum(v for k, v in mm.items() if k.startswith(str(ano)))
        chegada = sum(mm.values())          # a China conta na chegada: embarque de dez/(ano-1) a mês M ≈ chegadas até M+1
        pct = chegada / lim * 100; of = c.get('oficial', {}).get(ano)
        ritmo = t / mes if mes else 0; esgota = None
        if not of and pct < 100 and ritmo > 0:
            esgota = (dt.date(ano, mes, 1) + dt.timedelta(days=31 * ((lim - chegada) / ritmo) + 15)).strftime('%Y-%m')
        print('cota', c['k'], ano, 'embarque', round(t), 'chegada estimada', round(chegada), f'{pct:.0f}%', 'oficial' if of else '', flush=True)
        res.append({'k': c['k'], 'nome': c['nome'], 'ano': ano, 'ate_mes': mes, 't': round(t), 'chegada': round(chegada), 'limite': lim, 'pct': of['pct'] if of else round(pct, 1), 'pct_est': round(pct, 1),
                    'oficial': of, 'mensal': {k: round(v) for k, v in sorted(mm.items())}, 'esgota_prev': esgota, 'regra': c['regra'], 'proximos': {str(a): v for a, v in c['limite'].items() if a > ano}})
        if of: continue
        visto = estado.setdefault('cotas', {}).setdefault(f"{c['k']}:{ano}", [])
        for lim_p in (50, 75, 90, 100):
            if pct >= lim_p and lim_p not in visto:
                visto.append(lim_p)
                out.append({'id': hid('cota', c['k'], ano, lim_p), 't': ISO(AGORA), 'd': ISO(AGORA), 'tema': 'cotas', 'sev': 3 if lim_p >= 90 else 2, 'lang': 'both',
                            'tit': [f"{c['nome'][0]}: uso estimado chega a {lim_p}% da cota de {ano}", f"{c['nome'][1]}: estimated use reaches {lim_p}% of the {ano} quota"],
                            'txt': [f"Estimativa de chegada à China: {chegada/1e3:,.0f} mil t ({pct:.0f}% de {lim/1e3:,.0f} mil t), pelos embarques de dez/{ano-1} a {mes:02d}/{ano}. {c['regra'][0]}".replace(',', '.'),
                                    f"Estimated arrivals in China: {chegada*1.10231/1e3:,.0f}k short tons ({pct:.0f}% of {lim*1.10231/1e3:,.0f}k short tons), from shipments Dec {ano-1} to {dt.date(ano, mes, 1):%b %Y}. {c['regra'][1]}"],
                            'fonte': 'Comex Stat (MDIC)', 'url': 'https://comexstat.mdic.gov.br/', 'prod': ['boi'], 'uf': [], 'oficial': 1})
    snap['cotas'] = res
    return out

# ---------------------------------------------------------------- preços (PTAX diária, Banco Mundial mensal, fertilizantes mensal)
WB = {'soybeans': ['Soja', 'Soybeans'], 'maize': ['Milho', 'Corn'], 'wheat_hrw': ['Trigo HRW', 'HRW wheat'], 'coffee_arabica': ['Café arábica', 'Arabica coffee'], 'coffee_robusta': ['Café robusta', 'Robusta coffee'],
      'sugar': ['Açúcar', 'Sugar'], 'beef': ['Carne bovina', 'Beef'], 'chicken': ['Frango', 'Chicken'], 'cotton': ['Algodão', 'Cotton'], 'soy_meal': ['Farelo de soja', 'Soybean meal'],
      'soy_oil': ['Óleo de soja', 'Soybean oil'], 'cocoa': ['Cacau', 'Cocoa'], 'orange': ['Laranja', 'Orange'], 'rice_th': ['Arroz', 'Rice'], 'brent': ['Petróleo Brent', 'Brent crude']}
def precos(snap, estado):
    out = []
    try: P = json.loads(baixa(SITE + '/sidra/precos.json', 30))
    except Exception: conta('erro_precos'); return out
    px = P.get('ptax') or {}; snap['ptax'] = px; snap['wb'] = P.get('wb')
    if px.get('v') and px.get('pv') and estado.get('ptax_d') != px.get('d'):
        estado['ptax_d'] = px['d']; v = (px['v'] / px['pv'] - 1) * 100
        if abs(v) >= 1.5:
            out.append({'id': hid('ptax', px['d']), 't': ISO(AGORA), 'd': px['d'] + 'T18:00Z', 'tema': 'precos', 'sev': 2, 'lang': 'both',
                        'tit': [f"Dólar PTAX {'sobe' if v > 0 else 'cai'} {abs(v):.1f}% no dia: R$ {px['v']:.4f}".replace('.', ','), f"PTAX dollar {'up' if v > 0 else 'down'} {abs(v):.1f}% on the day: R${px['v']:.4f}"],
                        'txt': ['Variação diária acima de 1,5% mexe na receita de exportação e no custo de insumos importados.', 'A daily move above 1.5% shifts export revenue and imported input costs.'],
                        'fonte': 'Banco Central (PTAX)', 'url': 'https://www.bcb.gov.br/estabilidadefinanceira/historicocotacoes', 'prod': [], 'uf': [], 'oficial': 1})
    wb = P.get('wb') or {}
    if wb.get('m') and estado.get('wb_m') != wb['m']:
        estado['wb_m'] = wb['m']
        for k, (npt, nen) in WB.items():
            s = (wb.get('s') or {}).get(k)
            if not s or not s[0] or not s[1]: continue
            v = (s[0] / s[1] - 1) * 100
            if abs(v) >= 8:
                out.append({'id': hid('wb', wb['m'], k), 't': ISO(AGORA), 'd': ISO(AGORA), 'tema': 'precos', 'sev': 2 if abs(v) >= 12 else 1, 'lang': 'both',
                            'tit': [f"{npt}: preço internacional {'sobe' if v > 0 else 'cai'} {str(round(abs(v), 1)).replace('.', ',')}% em {wb['m'][5:]}/{wb['m'][:4]}", f"{nen}: world price {'up' if v > 0 else 'down'} {abs(v):.1f}% in {dt.date(int(wb['m'][:4]), int(wb['m'][5:]), 1):%b %Y}"],
                            'txt': ['Média mensal do Banco Mundial (Pink Sheet) contra o mês anterior.', 'World Bank monthly average (Pink Sheet) vs the previous month.'],
                            'fonte': 'Banco Mundial', 'url': 'https://www.worldbank.org/en/research/commodity-markets', 'prod': [], 'uf': [], 'oficial': 1})
    try:
        F = json.loads(baixa(SITE + '/sidra/fertilizantes.json', 30)); m = F['atualizado']
        if estado.get('fert_m') != m:
            estado['fert_m'] = m; ant = sorted(F['serie'])[-2]
            for k in ('ureia', 'kcl', 'map'):
                a, b = F['produtos'][k]['mensal'].get(m), F['produtos'][k]['mensal'].get(ant)
                if not a or not b or a[0] < 1000 or b[0] < 1000: continue
                v = (a[1] / a[0]) / (b[1] / b[0]) * 100 - 100
                if abs(v) >= 10:
                    nm = F['produtos'][k]['nome']
                    out.append({'id': hid('fert', m, k), 't': ISO(AGORA), 'd': ISO(AGORA), 'tema': 'precos', 'sev': 1, 'lang': 'both',
                                'tit': [f"{nm[0].split(' (')[0]}: preço de importação {'sobe' if v > 0 else 'cai'} {abs(v):.0f}% no mês", f"{nm[1].split(' (')[0]}: import price {'up' if v > 0 else 'down'} {abs(v):.0f}% on the month"],
                                'txt': ['Preço médio FOB das importações brasileiras (Comex Stat).', 'Average FOB price of Brazilian imports (Comex Stat).'],
                                'fonte': 'Comex Stat (MDIC)', 'url': SITE + '/pt/#fertilizantes', 'prod': ['fertilizantes'], 'uf': [], 'oficial': 1})
    except Exception: conta('erro_fert')
    return out

# ---------------------------------------------------------------- etanol (preço semanal do MAPA e vendas mensais da UNICA, lidos do JSON do site)
MESES = [('janeiro', 'January'), ('fevereiro', 'February'), ('março', 'March'), ('abril', 'April'), ('maio', 'May'), ('junho', 'June'), ('julho', 'July'),
         ('agosto', 'August'), ('setembro', 'September'), ('outubro', 'October'), ('novembro', 'November'), ('dezembro', 'December')]
GAL = 264.172   # galões por m³
def nbr(x, d=1): return f'{x:,.{d}f}'.replace(',', '§').replace('.', ',').replace('§', '.')
def pct(v, lang='pt'):
    if v is None: return '—'
    s = ('+' if v >= 0 else '−') + (nbr(abs(v)) if lang == 'pt' else f'{abs(v):.1f}')
    return s + '%'
def etanol(snap, estado):
    out = []
    try: E = json.loads(baixa(SITE + '/sidra/etanol.json', 30))
    except Exception: conta('erro_etanol'); return out
    # preço semanal: um alerta por planilha nova do MAPA, com a semana mais recente
    W = (E.get('mapa') or {}).get('semanas') or []
    if len(W) >= 2 and estado.get('etanol_mapa') != W[-1][0]:
        estado['etanol_mapa'] = W[-1][0]
        ini, fim, h, an = W[-1]
        d0 = dt.date.fromisoformat(ini)
        def perto(dias):    # semana mais próxima de N dias antes (tolerância de 4 dias)
            alvo = d0 - dt.timedelta(days=dias); c = [r for r in W[:-1] if r[2] and abs((dt.date.fromisoformat(r[0]) - alvo).days) <= 4]
            return min(c, key=lambda r: abs((dt.date.fromisoformat(r[0]) - alvo).days))[2] if c else None
        var = lambda b: (h / b - 1) * 100 if b else None
        v1, v4, v52 = var(perto(7)), var(perto(28)), var(perto(364))
        df = dt.date.fromisoformat(fim)
        sev = 2 if (v1 is not None and abs(v1) >= 5) or (v4 is not None and abs(v4) >= 10) else 1
        ptax = (snap.get('ptax') or {}).get('v') or 5.5    # precos() roda antes e guarda a PTAX do dia
        out.append({'id': hid('etanol_mapa', ini), 't': ISO(AGORA), 'd': fim + 'T18:00Z', 'tema': 'etanol', 'sev': sev, 'lang': 'both',
                    'tit': [f"Etanol hidratado em SP: R$ {nbr(h, 3)}/l ao produtor na semana de {d0:%d/%m} a {df:%d/%m}" + (f" ({pct(v1)} na semana)" if v1 is not None else ''),
                            f"Hydrous ethanol in São Paulo: US${h / ptax * 3.78541:.2f}/gal at the mill, week of {d0:%b} {d0.day}–" + (f"{df.day}" if df.month == d0.month else f"{df:%b} {df.day}") + (f" ({pct(v1, 'en')} w/w in BRL)" if v1 is not None else '')],
                    'txt': ['; '.join([f"Em 4 semanas: {pct(v4)}"] + ([f"em 12 meses: {pct(v52)}"] if v52 is not None else [])) + ". Preço médio pago ao produtor em São Paulo, sem frete e sem impostos (MAPA).",
                            'In BRL terms, ' + '; '.join([f"over 4 weeks: {pct(v4, 'en')}"] + ([f"over 12 months: {pct(v52, 'en')}"] if v52 is not None else [])) + ". Average mill price in São Paulo, excluding freight and taxes (Brazil's Agriculture Ministry, MAPA). Converted at the PTAX rate."],
                    'fonte': 'MAPA', 'url': (E['mapa'].get('url') or 'https://www.gov.br/agricultura/pt-br/assuntos/sustentabilidade/agroenergia/precos'),
                    'prod': ['etanol'], 'uf': ['SP'], 'oficial': 1})
    # nos postos: um alerta por semana nova do levantamento de preços da ANP (preço médio de revenda e paridade com a gasolina)
    try: A = json.loads(baixa(SITE + '/sidra/anp.json', 30))
    except Exception: A = None; conta('erro_anp')
    if A and len(A.get('semanas') or []) >= 2 and estado.get('etanol_anp') != A['semanas'][-1]:
        estado['etanol_anp'] = A['semanas'][-1]
        i = len(A['semanas']) - 1
        e, g = A['br']['e'], A['br']['g']
        par = lambda E, G, j: E[j] / G[j] * 100 if j >= 0 and E[j] and G[j] else None
        pU, pP = par(e, g, i), par(e, g, i - 1)
        if e[i] and pU is not None:
            v1 = (e[i] / e[i - 1] - 1) * 100 if e[i - 1] else None
            vg = (g[i] / g[i - 1] - 1) * 100 if g[i - 1] else None
            L = sorted((par(D['e'], D['g'], i), u) for u, D in A['uf'].items() if par(D['e'], D['g'], i) is not None)
            comp = [u for p, u in L if p < 70]
            cruzou = pP is not None and (pP < 70) != (pU < 70)
            d0 = dt.date.fromisoformat(A['semanas'][i]); df = dt.date.fromisoformat(A['fim'][i] or A['semanas'][i])
            ptax = (snap.get('ptax') or {}).get('v') or 5.5
            gal = lambda v: v / ptax * 3.78541
            out.append({'id': hid('etanol_anp', A['semanas'][i]), 't': ISO(AGORA), 'd': A['semanas'][i] + 'T18:00Z', 'tema': 'etanol',
                        'sev': 2 if cruzou or (v1 is not None and abs(v1) >= 3) else 1, 'lang': 'both',
                        'tit': [f"Etanol nos postos: R$ {nbr(e[i], 2)}/l na média do Brasil" + (f" ({pct(v1)} na semana)" if v1 is not None else '') + f"; paridade com a gasolina em {nbr(pU)}%"
                                + (' (passou a compensar)' if cruzou and pU < 70 else ' (deixou de compensar)' if cruzou else ''),
                                f"Ethanol at the pump: US${gal(e[i]):.2f}/gal national average" + (f" ({pct(v1, 'en')} w/w in BRL)" if v1 is not None else '') + f"; {pU:.1f}% of the gasoline price"
                                + (' (now pays off)' if cruzou and pU < 70 else ' (no longer pays off)' if cruzou else '')],
                        'txt': [f"O etanol compensa (paridade abaixo de 70%) em {len(comp)} de {len(L)} estados" + (f": {', '.join(comp)}" if comp else '') + f". Gasolina comum: R$ {nbr(g[i], 2)}/l" + (f" ({pct(vg)})" if vg is not None else '')
                                + f". Semana de {d0:%d/%m} a {df:%d/%m}, levantamento de preços da ANP nos postos.",
                                f"Ethanol beats gasoline (ratio below 70%) in {len(comp)} of {len(L)} states" + (f": {', '.join(comp)}" if comp else '') + f". Regular gasoline: US${gal(g[i]):.2f}/gal" + (f" ({pct(vg, 'en')} in BRL)" if vg is not None else '')
                                + f". Week of {d0:%b} {d0.day}–" + (f"{df.day}" if df.month == d0.month else f"{df:%b} {df.day}") + ", ANP retail fuel price survey (US$ at the PTAX rate)."],
                        'fonte': 'ANP', 'url': A.get('url') or 'https://www.gov.br/anp/pt-br/assuntos/precos-e-defesa-da-concorrencia/precos/levantamento-de-precos-de-combustiveis-ultimas-semanas-pesquisadas',
                        'prod': ['etanol'], 'uf': [], 'oficial': 1})
    # vendas: um alerta por relatório mensal novo da UNICA (mercado interno, Centro-Sul)
    U = E.get('unica') or {}
    sf = sorted((U.get('safras') or {}).keys())
    if U.get('posicao') and len(sf) >= 2 and estado.get('etanol_unica') != U['posicao']:
        estado['etanol_unica'] = U['posicao']
        cur, ant = U['safras'][sf[-1]]['hidratado']['int'], U['safras'][sf[-2]]['hidratado']['int']
        i = max([j for j, x in enumerate(cur) if x], default=-1)
        if i >= 0 and ant[i]:
            m = (i + 3) % 12; ano = int(sf[-1][:4]) + (1 if i >= 9 else 0)      # a safra começa em abril
            v = (cur[i] / ant[i] - 1) * 100
            ac, aa = sum(x or 0 for x in cur[:i + 1]), sum(x or 0 for x in ant[:i + 1])
            va = (ac / aa - 1) * 100 if aa else None
            out.append({'id': hid('etanol_unica', U['posicao']), 't': ISO(AGORA), 'd': (U.get('publicado') or U['posicao']) + 'T18:00Z', 'tema': 'etanol', 'sev': 2 if abs(v) >= 15 else 1, 'lang': 'both',
                        'tit': [f"Etanol hidratado: vendas no mercado interno somam {nbr(cur[i] / 1e6, 2)} bilhões de litros em {MESES[m][0]} de {ano} ({pct(v)} em 12 meses)",
                                f"Hydrous ethanol: domestic sales reach {cur[i] * GAL / 1e6:,.0f} million gallons in {MESES[m][1]} {ano} ({pct(v, 'en')} y/y)"],
                        'txt': [f"UNICA, unidades do Centro-Sul. Safra {sf[-1]} até {MESES[m][0]}: {nbr(ac / 1e6, 2)} bilhões de litros ({pct(va)}). A UNICA publica um relatório por mês, com cerca de dois meses e meio de atraso.",
                                f"UNICA, Center-South mills. {sf[-1]} season through {MESES[m][1]}: {ac * GAL / 1e9:.2f} billion gallons ({pct(va, 'en')}). UNICA publishes one report a month, about two and a half months after the period."],
                        'fonte': 'UNICA', 'url': U.get('url') or 'https://unicadata.com.br/listagem.php?idMn=63', 'prod': ['etanol'], 'uf': [], 'oficial': 1})
    return out

# ---------------------------------------------------------------- junta, tira repetidos e grava
def main():
    estado = kv_get('alertas:estado') or {}
    lista = kv_get('alertas:lista') or []
    primeira = not lista          # primeira rodada: guarda tudo sem mandar e-mail (não inunda a caixa de ninguém)
    resumo = '--resumo' in sys.argv
    hoje = (AGORA - dt.timedelta(hours=3)).date().isoformat()
    if resumo and estado.get('resumo_dia') == hoje and '--forca' not in sys.argv: resumo = False; conta('resumo_ja_enviado_hoje')
    if resumo and not primeira and not SECO and '--so-admin' not in sys.argv: estado['resumo_dia'] = hoje   # teste só para administradores não conta
    snap = {'gerado': ISO(AGORA)}
    novos = []
    for nome, f in (('noticias', lambda: noticias()), ('mapa', lambda: mapa()), ('inmet', lambda: inmet(snap)), ('focos', lambda: focos(snap, estado)),
                    ('cotas', lambda: cotas(snap, estado)), ('precos', lambda: precos(snap, estado)), ('etanol', lambda: etanol(snap, estado))):
        try: r = f(); conta('gerados_' + nome, len(r)); novos += r
        except Exception as e: conta('falha_' + nome); print('falha em', nome, type(e).__name__, flush=True)
    ids = {a['id'] for a in lista}
    recentes = [(a['tema'], a.get('lang'), palavras(a['tit'] if isinstance(a['tit'], str) else a['tit'][0])) for a in lista if a.get('url') and (AGORA - dt.datetime.strptime(a['t'], '%Y-%m-%dT%H:%MZ').replace(tzinfo=dt.timezone.utc)).days < 4]
    entram = []
    for a in sorted(novos, key=lambda x: (-x.get('oficial', 0), -x['sev'])):
        if a['id'] in ids: continue
        w = a.pop('_w', None)
        if w and any(t == a['tema'] and l == a['lang'] and len(w & x) / max(1, len(w | x)) > .45 for t, l, x in recentes): conta('repetidos'); continue
        ids.add(a['id']); entram.append(a)
        if w: recentes.append((a['tema'], a['lang'], w))
    lista = sorted(entram + lista, key=lambda a: a['t'] + a['d'], reverse=True)[:300]
    conta('novos', len(entram))
    if SECO:
        json.dump({'novos': entram, 'snap': snap}, open('alertas_teste.json', 'w'), ensure_ascii=False, indent=1, default=list)
    else:
        kv_put('alertas:lista', lista); kv_put('alertas:snap', snap); kv_put('alertas:estado', estado)
        n = hashlib.sha256(os.urandom(16)).hexdigest()[:32]
        kv_put('alertas:disparo:' + n, {'novos': [] if primeira else [a['id'] for a in entram], 'resumo': resumo and not primeira, 'so_admin': '--so-admin' in sys.argv}, ttl=600)
        try:
            r = json.loads(baixa(f'{SITE}/api/alertas/disparo?n={n}', 120, b'{}', {'Content-Type': 'application/json'}))
            conta('emails', r.get('enviados', 0))
        except Exception as e: print('disparo falhou:', type(e).__name__, flush=True); conta('erro_disparo')
    print(json.dumps(CONT, ensure_ascii=False), flush=True)

if __name__ == '__main__':
    main()
