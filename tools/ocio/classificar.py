"""Monitor de ociosidade (GeoZion) · passo 2: uso anual, abandono e alertas de mudança.

Lê os compostos mensais de NDVI (fenologia.py) de cada ano agrícola e da janela móvel dos últimos
12 meses e, pixel a pixel (40 m):

  uso do ano   1 lavoura (ciclo de cultivo: solo exposto e pico verde)
               2 arbórea perene (verde também no auge da seca: eucalipto, pínus ou mata)
               3 solo exposto o ano todo
               4 outra cobertura (pasto, cerrado, campo)
  situação     1 lavoura ociosa há 1 ou 2 anos (alerta)
               2 lavoura abandonada: 3 anos ou mais sem ciclo de cultivo, depois de ao menos 2 anos cultivada
               3 floresta plantada cortada e não replantada (3 anos ou mais sem voltar a fechar o dossel)
               4 floresta plantada degradada (dossel perdendo vigor por 3 anos ou mais, sem corte)
  alerta       1 parou: lavoura no ano anterior, nenhum ciclo nos últimos 12 meses
               2 corte raso: arbórea no ano anterior, dossel removido nos últimos 12 meses
               3 retomada: área ociosa ou abandonada voltou a ter ciclo de cultivo

Critério de abandono alinhado ao estudo Embrapa/UnB (área antes produtiva, sem uso produtivo por
3 anos ou mais). Gera GeoJSON de polígonos (mínimo 2 ha), estatística por município e por ano.

uso: python classificar.py --dir fenos/ --aoi aoi.json --saida ocio/
"""
import argparse, glob, json, os, re, warnings
import numpy as np
import rasterio
from rasterio import features
from shapely.geometry import shape, mapping
from shapely.ops import transform as stransform
from pyproj import Transformer

warnings.filterwarnings('ignore')
p = argparse.ArgumentParser()
p.add_argument('--dir', required=True); p.add_argument('--aoi', required=True); p.add_argument('--saida', required=True)
p.add_argument('--min-ha', type=float, default=2.0)
a = p.parse_args()
os.makedirs(a.saida, exist_ok=True)

arqs = sorted(glob.glob(os.path.join(a.dir, '**', 'feno_*.tif'), recursive=True))
anos = sorted({int(m.group(1)) for f in arqs if (m := re.search(r'feno_(\d{4})\.tif$', f))})
atual = next((f for f in arqs if f.endswith('feno_atual.tif')), None)
print('anos', anos, 'janela móvel' if atual else 'sem janela móvel')

def ler(f):
    with rasterio.open(f) as s:
        x = s.read().astype('float32'); x[x == -128] = np.nan
        return x / 100, s.profile, json.loads(s.tags().get('meses', '[]'))

def uso(nd):
    """nd: 12 x H x W, meses de julho a junho."""
    v = np.isfinite(nd).sum(0)
    # quantis rápidos: np.sort deixa os NaN no fim; pega a posição pelo número de meses válidos
    srt = np.sort(nd, axis=0)
    def q(f):
        i = np.clip(np.floor(f * (v - 1)).astype(np.int64), 0, 11)[None]
        r = np.take_along_axis(srt, i, 0)[0]; r[v == 0] = np.nan; return r
    q90, q10 = q(0.9), q(0.1)
    del srt
    seca = np.nanmean(nd[1:4], axis=0)            # agosto a outubro
    chuva = np.nanmax(nd[5:10], axis=0)           # dezembro a abril
    plantio = np.nanmin(nd[2:6], axis=0)          # setembro a dezembro: solo preparado/semeado
    c = np.full(nd.shape[1:], 4, np.uint8)
    c[(q90 < 0.35)] = 3
    arb = (seca >= 0.62) & (q10 >= 0.50)
    lav = (chuva >= 0.70) & (np.fmin(q10, plantio) <= 0.30) & ((q90 - q10) >= 0.40)
    c[arb] = 2; c[lav & ~arb] = 1
    c[v < 6] = 0
    return c, seca

usos, secas, perfil = {}, {}, None
for y in anos:
    f = next(f for f in arqs if f.endswith(f'feno_{y}.tif'))
    nd, perfil, _ = ler(f); usos[y], secas[y] = uso(nd)
    print(y, {k: int((usos[y] == k).sum()) for k in range(5)})
H, W = perfil['height'], perfil['width']; T = anos[-1]
pix_ha = (perfil['transform'].a ** 2) / 1e4

# --- situação no último ano completo
U = np.stack([usos[y] for y in anos]); S_ = np.stack([secas[y] for y in anos])
anosA = np.array(anos)[:, None, None]
lav = U == 1
n_lav = lav.sum(0)
ult_lav = np.where(lav.any(0), np.max(np.where(lav, anosA, 0), 0), 0)
ocioso_anos = np.where(ult_lav > 0, T - ult_lav, 0)
sit = np.zeros((H, W), np.uint8); desde = np.zeros((H, W), np.int16)
base_ok = U[:3] > 0
m_lav = (n_lav >= 2) & (U[-1] != 2) & (U[-1] != 0)
sit[m_lav & (ocioso_anos >= 1) & (ocioso_anos <= 2)] = 1
sit[m_lav & (ocioso_anos >= 3)] = 2
desde[sit > 0] = (ult_lav + 1)[sit > 0]

# floresta plantada: arbórea em ao menos 2 dos 3 primeiros anos
arb = U == 2
base_arb = (arb[:3].sum(0) >= 2)
seca_base = np.nanmedian(np.where(arb[:3], S_[:3], np.nan), axis=0)
corte = np.zeros((H, W), np.int16)
for i in range(1, len(anos)):
    queda = (U[i] != 2) & (U[i] > 0) & (arb[:i].any(0)) & ((seca_base - S_[i]) >= 0.25) & (corte == 0)
    corte[queda & base_arb] = anos[i]
voltou = np.zeros((H, W), bool)
for i in range(len(anos)):
    voltou |= (corte > 0) & (anos[i] > corte) & arb[i]
m_corte = base_arb & (corte > 0) & ~voltou & (T - corte >= 2) & (U[-1] != 1)
sit[m_corte & (sit == 0)] = 3; desde[(sit == 3)] = corte[(sit == 3)]
# degradação sem corte: seca caindo 0,15 ou mais e sem dossel fechado nos 3 últimos anos
ult3 = S_[-3:]
degr = base_arb & (corte == 0) & np.all((seca_base - ult3) >= 0.15, axis=0) & np.all(U[-3:] != 1, axis=0)
sit[degr & (sit == 0)] = 4; desde[(sit == 4)] = anos[-3]

# --- alertas da janela móvel (últimos 12 meses) contra o último ano completo
alerta = np.zeros((H, W), np.uint8); meses_mov = []
if atual:
    nd, _, meses_mov = ler(atual); ua, sa = uso(nd)
    alerta[(U[-1] == 1) & (ua != 1) & (ua > 0) & (ua != 2)] = 1
    alerta[(U[-1] == 2) & (ua != 2) & (ua > 0) & ((S_[-1] - sa) >= 0.25)] = 2
    alerta[(sit > 0) & (ua == 1)] = 3

# --- municípios (rasterizados na mesma grade)
aoi = json.load(open(a.aoi)); mfeat = aoi['municipios']['features']
to_utm = Transformer.from_crs(4326, 31983, always_xy=True).transform
to_geo = Transformer.from_crs(31983, 4326, always_xy=True).transform
mun_r = features.rasterize([(stransform(to_utm, shape(f['geometry'])), i + 1) for i, f in enumerate(mfeat)],
                           out_shape=(H, W), transform=perfil['transform'], dtype='uint16')
NOMES = {i + 1: (f['properties']['cod'], f['properties']['nome']) for i, f in enumerate(mfeat)}

def poligonos(r, rotulos, extra=None, pref='p'):
    r = r.copy(); r[mun_r == 0] = 0
    r = features.sieve(r, size=max(2, int(round(a.min_ha / pix_ha))), connectivity=8)
    out = []
    for g, v in features.shapes(r, mask=r > 0, transform=perfil['transform'], connectivity=8):
        geo = shape(g); ha = geo.area / 1e4
        if ha < a.min_ha: continue
        c = geo.representative_point()
        r_, c_ = rasterio.transform.rowcol(perfil['transform'], c.x, c.y)
        cod, nome = NOMES.get(int(mun_r[r_, c_]), ('', ''))
        props = {'id': f'{pref}{len(out) + 1}', 'tipo': rotulos[int(v)], 'ha': round(ha, 1), 'mun': nome, 'cod': cod}
        if extra: props.update(extra(r_, c_))
        gg = stransform(to_geo, geo.simplify(20)).buffer(0)
        out.append({'type': 'Feature', 'properties': props, 'geometry': mapping(gg)})
    return out

SIT = {1: 'ociosa', 2: 'abandonada', 3: 'floresta_cortada', 4: 'floresta_degradada'}
ALE = {1: 'parou', 2: 'corte_raso', 3: 'retomada'}
pol_sit = poligonos(sit, SIT, lambda r, c: {'desde': int(desde[r, c]) or None}, 's')
pol_ale = poligonos(alerta, ALE, None, 'a')
arred = lambda fc: json.loads(json.dumps(fc), parse_float=lambda x: round(float(x), 5))
json.dump(arred({'type': 'FeatureCollection', 'features': pol_sit}), open(os.path.join(a.saida, 'situacao.geojson'), 'w'), separators=(',', ':'))
json.dump(arred({'type': 'FeatureCollection', 'features': pol_ale}), open(os.path.join(a.saida, 'alertas.geojson'), 'w'), separators=(',', ':'))

# --- estatística por município
est = {'anos': anos, 'ultimo_ano': T, 'janela_movel': [meses_mov[0], meses_mov[-1]] if meses_mov else None,
       'res_m': perfil['transform'].a, 'min_ha': a.min_ha, 'municipios': {}}
for i, (cod, nome) in NOMES.items():
    m = mun_r == i
    serie = {str(y): {'lavoura': round(float(((usos[y] == 1) & m).sum() * pix_ha)), 'arborea': round(float(((usos[y] == 2) & m).sum() * pix_ha))} for y in anos}
    # Embrapa/UnB: abandono 2018–2022 sobre a área agrícola do início do período
    base = round(float(((U[:2] == 1).any(0) & m).sum() * pix_ha + (base_arb & m).sum() * pix_ha))
    est['municipios'][cod] = {'nome': nome, 'area_ha': round(float(m.sum() * pix_ha)), 'base_produtiva_ha': base, 'serie': serie,
        'situacao_ha': {SIT[k]: round(float(((sit == k) & m).sum() * pix_ha)) for k in SIT},
        'alertas_ha': {ALE[k]: round(float(((alerta == k) & m).sum() * pix_ha)) for k in ALE},
        'abandono_por_ano': {str(y): round(float(((sit >= 2) & (desde == y) & m).sum() * pix_ha)) for y in anos}}
json.dump(est, open(os.path.join(a.saida, 'estatistica.json'), 'w'), ensure_ascii=False, indent=1)
for cod, e in est['municipios'].items(): print(e['nome'], e['base_produtiva_ha'], e['situacao_ha'], e['alertas_ha'])

pu = dict(perfil); pu.update(count=len(anos), dtype='uint8', nodata=0, compress='deflate')
with rasterio.open(os.path.join(a.saida, 'usos.tif'), 'w', **pu) as d:
    d.write(U); d.update_tags(anos=json.dumps(anos))
perfil.update(count=3, dtype='int16', nodata=0, compress='deflate')
with rasterio.open(os.path.join(a.saida, 'situacao.tif'), 'w', **perfil) as d:
    d.write(sit.astype('int16'), 1); d.write(desde, 2); d.write(alerta.astype('int16'), 3)
print('polígonos', len(pol_sit), 'alertas', len(pol_ale))
