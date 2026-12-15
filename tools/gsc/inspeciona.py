"""Inspeção de URL do Search Console (API urlInspection) para as páginas que perderam impressões em dez/2026.
Mostra, por página: estado no índice, última visita do Google, robots.txt, canonical escolhido pelo Google e pelo site.
Só metadados públicos das páginas do próprio site."""
import os, json
from google.oauth2 import service_account
from google.auth.transport.requests import AuthorizedSession
cred = service_account.Credentials.from_service_account_info(json.loads(os.environ['GSC_SA_JSON']), scopes=['https://www.googleapis.com/auth/webmasters.readonly'])
s = AuthorizedSession(cred)
URLS = {'sc-domain:geozion.com.br': ['https://geozion.com.br/dados/tomate/', 'https://geozion.com.br/dados/bovinos/', 'https://geozion.com.br/dados/coco/',
                                     'https://geozion.com.br/dados/banana/', 'https://geozion.com.br/dados/cafe/', 'https://geozion.com.br/',
                                     'https://geozion.com.br/blog/conab-e-usda-10-de-dezembro-o-que-observar/', 'https://geozion.com.br/guias/'],
        'sc-domain:geozion.com': ['https://geozion.com/data/soybeans/', 'https://geozion.com/data/coffee/', 'https://geozion.com/guides/safrinha-and-crop-year/', 'https://geozion.com/']}
for site, L in URLS.items():
    print(f'\n===== {site}', flush=True)
    for u in L:
        r = s.post('https://searchconsole.googleapis.com/v1/urlInspection/index:inspect', json={'inspectionUrl': u, 'siteUrl': site, 'languageCode': 'pt-BR'})
        if r.status_code != 200: print(f'{u}\n   ERRO {r.status_code}: {r.text[:200]}', flush=True); continue
        x = r.json().get('inspectionResult', {}).get('indexStatusResult', {})
        print(f"{u}\n   {x.get('verdict')} · {x.get('coverageState')} · indexação {x.get('indexingState')} · robots {x.get('robotsTxtState')} · busca {x.get('pageFetchState')}"
              f"\n   última visita {x.get('lastCrawlTime')} · canonical do Google {x.get('googleCanonical')} · do site {x.get('userCanonical')}", flush=True)
# sitemaps: quantas URLs enviadas e erros
for site in URLS:
    r = s.get(f'https://www.googleapis.com/webmasters/v3/sites/{site.replace(":", "%3A")}/sitemaps')
    if r.ok:
        for m in r.json().get('sitemap', []):
            print(f"sitemap {m.get('path')} · lido {m.get('lastDownloaded')} · erros {m.get('errors')} · avisos {m.get('warnings')} · " +
                  ', '.join(f"{c.get('type')}: {c.get('submitted')} enviadas" for c in m.get('contents', [])), flush=True)
