"""Diagnóstico de indexação: sitemaps enviados e inspeção de URLs (Search Console).
Uso: diag.py [URLs...]  |  diag.py --amostra [N]  (inspeciona até N URLs de cada sitemap dos dois domínios)"""
import os, json, sys, urllib.parse, re, collections, time
from google.oauth2 import service_account
from google.auth.transport.requests import AuthorizedSession
cred = service_account.Credentials.from_service_account_info(json.loads(os.environ['GSC_SA_JSON']), scopes=['https://www.googleapis.com/auth/webmasters.readonly'])
s = AuthorizedSession(cred)
SITES = {'geozion.com.br': 'sc-domain:geozion.com.br', 'geozion.com': 'sc-domain:geozion.com'}
prop = lambda u: SITES[urllib.parse.urlparse(u).hostname.removeprefix('www.')]

def sitemaps(site):
    q = urllib.parse.quote(site, safe='')
    r = s.get(f'https://searchconsole.googleapis.com/webmasters/v3/sites/{q}/sitemaps'); print('SITEMAPS', site, r.status_code)
    out = []
    for x in r.json().get('sitemap', []):
        print(' ', x.get('path'), '| enviado', x.get('lastSubmitted'), '| lido', x.get('lastDownloaded'), '| erros', x.get('errors'), '| avisos', x.get('warnings'), '|', [(c.get('type'), c.get('submitted'), c.get('indexed')) for c in x.get('contents', [])])
        out.append(x.get('path'))
    return out

def inspect(u):
    r = s.post('https://searchconsole.googleapis.com/v1/urlInspection/index:inspect', json={'inspectionUrl': u, 'siteUrl': prop(u), 'languageCode': 'pt-BR'})
    if r.status_code != 200: return {'coverageState': f'ERRO {r.status_code}', 'verdict': r.text[:120]}
    return r.json()['inspectionResult'].get('indexStatusResult', {})

if sys.argv[1:2] == ['--amostra']:
    N = int(sys.argv[2]) if len(sys.argv) > 2 else 60
    for host, site in SITES.items():
        urls = []
        for sm in sitemaps(site):
            try:
                x = s.get(sm).text   # sitemap é público; a sessão autenticada também baixa
                for loc in re.findall(r'<loc>(.*?)</loc>', x):
                    if loc.endswith('.xml'): urls += re.findall(r'<loc>(.*?)</loc>', s.get(loc).text)
                    else: urls.append(loc)
            except Exception as e: print('  falha ao ler', sm, e)
        urls = list(dict.fromkeys(urls)); print(f'\n== {host}: {len(urls)} URLs nos sitemaps; inspecionando {min(N, len(urls))}')
        cont = collections.Counter(); ruins = []
        # amostra espalhada pelo sitemap inteiro
        passo = max(1, len(urls) // N)
        for u in urls[::passo][:N]:
            i = inspect(u); c = i.get('coverageState'); cont[c] += 1
            if i.get('verdict') != 'PASS': ruins.append((c, u, i.get('googleCanonical'), i.get('userCanonical'), i.get('robotsTxtState'), i.get('indexingState'), i.get('pageFetchState'), i.get('lastCrawlTime')))
            time.sleep(0.3)
        for c, n in cont.most_common(): print(f'  {n:3d}  {c}')
        for r in sorted(ruins): print('  NAO', ' | '.join(str(v) for v in r))
else:
    for site in SITES.values(): sitemaps(site)
    for u in sys.argv[1:]:
        i = inspect(u)
        print('INSPECT', u, '|', i.get('verdict'), '|', i.get('coverageState'), '|', i.get('lastCrawlTime'), '| canon google:', i.get('googleCanonical'), '| user:', i.get('userCanonical'), '| robots:', i.get('robotsTxtState'), '| fetch:', i.get('pageFetchState'), '| ref:', (i.get('referringUrls') or [])[:2])
