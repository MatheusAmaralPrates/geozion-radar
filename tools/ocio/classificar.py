"""Monitor de ociosidade (GeoZion) · passo 2: uso anual, abandono e alertas de mudança.

1. Um classificador (gradient boosting) aprende, pixel a pixel (40 m), a reconhecer lavoura, campo/pasto
   e cobertura arbórea a partir do perfil mensal de NDVI do Sentinel-2. Treino: mapas anuais do Impact
   Observatory (10 m) nos pixels em que o rótulo é o mesmo em dois anos seguidos.
2. O classificador estima a probabilidade de lavoura e de arbórea em cada ano agrícola (julho a junho)
   e nas janelas móveis de 12 meses; as probabilidades são suavizadas na vizinhança de 3 x 3 pixels.
3. Regras de situação (critério do estudo Embrapa/UnB: área antes produtiva, sem uso por 3 anos ou mais):
     abandonada         lavoura clara em ao menos 2 anos e nenhum sinal de lavoura nos 3 anos mais recentes
     ociosa             lavoura clara em ao menos 2 anos, a última há 1 ou 2 anos, e nenhum sinal no último ano
     floresta_cortada   arbórea clara no início, corte raso (queda forte do NDVI de seca) e 3 anos sem fechar o dossel
     floresta_degradada arbórea clara no início e NDVI de seca caindo 0,15 ou mais nos 3 últimos anos, sem corte
   Alertas (últimos 12 meses x os mesmos 12 meses do ano anterior):
     parou      lavoura clara antes, nenhum sinal agora
     corte_raso arbórea clara antes, dossel removido agora
     retomada   área ociosa ou abandonada com lavoura clara agora

uso: python classificar.py --dir fenos/ --rotulos rotulos/ --aoi aoi.json --saida ocio/
"""
import argparse, glob, json, os, re, warnings
import numpy as np
import rasterio
from rasterio import features
from scipy.ndimage import uniform_filter
from shapely.geometry import shape, mapping
from shapely.ops import transform as stransform
from pyproj import Transformer
from sklearn.ensemble import HistGradientBoostingClassifier

warnings.filterwarnings('ignore')
p = argparse.ArgumentParser()
p.add_argument('--dir', required=True); p.add_argument('--rotulos', required=True); p.add_argument('--aoi', required=True); p.add_argument('--saida', required=True)
p.add_argument('--min-ha', type=float, default=2.0); p.add_argument('--terraclass', required=True); p.add_argument('--amostra', type=int, default=250000)
a = p.parse_args()
os.makedirs(a.saida, exist_ok=True)
FORTE, FRACO = 0.60, 0.25            # probabilidade de lavoura "clara" e "nenhum sinal"

arqs = sorted(glob.glob(os.path.join(a.dir, '**', 'feno_*.tif'), recursive=True))
anos = sorted({int(m.group(1)) for f in arqs if (m := re.search(r'feno_(\d{4})\.tif$', f))})
achar = lambda nome: next((f for f in arqs if f.endswith(nome)), None)
print('anos', anos, flush=True)

def ler(f):
    with rasterio.open(f) as s:
        x = s.read().astype('float32'); x[x == -128] = np.nan
        return x / 100, s.profile, json.loads(s.tags().get('meses', '[]'))

def atributos(nd):
    """nd: 12 x H x W (julho a junho) -> 17 x H x W."""
    v = np.isfinite(nd).sum(0)
    srt = np.sort(nd, axis=0)
    def q(f):
        i = np.clip(np.floor(f * (v - 1)).astype(np.int64), 0, 11)[None]
        r = np.take_along_axis(srt, i, 0)[0]; r[v == 0] = np.nan; return r
    q90, q10 = q(0.9), q(0.1); del srt
    dif = np.diff(nd, axis=0)
    sub, desc = np.nanmax(dif, axis=0), -np.nanmin(dif, axis=0); del dif
    return np.concatenate([nd, np.stack([q90, q10, q90 - q10, desc, sub])]).astype('float32'), v

# 1ª passada: só o que precisa ficar em memória para todos os anos (a grade tem dezenas de milhões de pixels)
perfil = None; VAL, SECA, CT = {}, {}, {}
for y in anos:
    nd, perfil, _ = ler(achar(f'feno_{y}.tif'))
    at, VAL[y] = atributos(nd); SECA[y] = np.nanmean(nd[1:4], axis=0).astype('float16'); del nd
    CT[y] = at[13:16].astype('float16'); del at
H, W = perfil['height'], perfil['width']; T = anos[-1]; pix_ha = (perfil['transform'].a ** 2) / 1e4
# contexto de vários anos: média e desvio da amplitude, do q10 e da queda máxima
ctx = []
for k in range(3):
    s = np.stack([CT[y][k] for y in anos]).astype('float32'); ctx += [np.nanmean(s, 0), np.nanstd(s, 0)]; del s
CTX = np.stack(ctx).astype('float32'); del ctx, CT
def atr_ano(y):
    nd, _, _ = ler(achar(f'feno_{y}.tif')); at, _ = atributos(nd); return at

# --- municípios na mesma grade
aoi = json.load(open(a.aoi)); mfeat = aoi['municipios']['features']
to_utm = Transformer.from_crs(4326, 31983, always_xy=True).transform
to_geo = Transformer.from_crs(31983, 4326, always_xy=True).transform
mun_r = features.rasterize([(stransform(to_utm, shape(f['geometry'])), i + 1) for i, f in enumerate(mfeat)],
                           out_shape=(H, W), transform=perfil['transform'], dtype='uint16')
NOMES = {i + 1: (f['properties']['cod'], f['properties']['nome']) for i, f in enumerate(mfeat)}
DENTRO = features.rasterize([(stransform(to_utm, shape(f['geometry'])).buffer(200), 1) for f in mfeat], out_shape=(H, W), transform=perfil['transform'], dtype='uint8').astype(bool)

def matriz(at, idx=None):
    X = np.concatenate([at, CTX])
    X = X.reshape(X.shape[0], -1).T
    return X if idx is None else X[idx]

# --- treino com rótulos estáveis do Impact Observatory
rng = np.random.default_rng(42); Xs, ys = [], []
for y in anos:
    f0, f1 = os.path.join(a.rotulos, f'io_{y - 1}.tif'), os.path.join(a.rotulos, f'io_{y}.tif')
    if not (os.path.exists(f0) and os.path.exists(f1)): continue
    r0, r1 = rasterio.open(f0).read(1).ravel(), rasterio.open(f1).read(1).ravel()
    ok = np.flatnonzero((r0 == r1) & np.isin(r1, [2, 5, 11]) & (VAL[y].ravel() >= 6))
    por = []
    for c in (2, 5, 11):   # classes equilibradas
        ids = ok[r1[ok] == c]; por.append(rng.choice(ids, min(len(ids), a.amostra // 12), replace=False))
    idx = np.concatenate(por); at = atr_ano(y); Xs.append(matriz(at, idx)); ys.append(r1[idx]); del at
    print('treino', y, {c: int((r1[idx] == c).sum()) for c in (2, 5, 11)}, flush=True)
X, Y = np.nan_to_num(np.concatenate(Xs), nan=-1), np.concatenate(ys); del Xs, ys
clf = HistGradientBoostingClassifier(max_iter=150, learning_rate=0.12, max_leaf_nodes=31, random_state=0).fit(X, Y)
CL = list(clf.classes_); iL, iA = CL.index(5), CL.index(2)
print('classificador treinado', X.shape, 'acerto no treino', round(clf.score(X, Y), 3), flush=True); del X, Y

import time
def prob(at, v):
    t0 = time.time()
    out_l = np.zeros(H * W, 'float32'); out_a = np.zeros(H * W, 'float32')
    sel = np.flatnonzero(DENTRO.ravel() & (v.ravel() >= 6))      # só pixels dentro dos municípios e com dado
    Xf = matriz(at); passo = 1_000_000
    for i in range(0, len(sel), passo):
        j = sel[i:i + passo]
        pr = clf.predict_proba(np.nan_to_num(Xf[j], nan=-1))
        out_l[j], out_a[j] = pr[:, iL], pr[:, iA]
    del Xf
    print(f'  previsão {len(sel)/1e6:.1f} mi px em {time.time()-t0:.0f}s', flush=True)
    pl, pa = uniform_filter(out_l.reshape(H, W), 3), uniform_filter(out_a.reshape(H, W), 3)   # suaviza pixel isolado
    pl[v < 6] = np.nan; pa[v < 6] = np.nan
    return pl, pa

PL, PA, usos = {}, {}, {}
for y in anos:
    at = atr_ano(y); PL[y], PA[y] = prob(at, VAL[y])
    u = np.full((H, W), 4, np.uint8)
    u[at[12] < 0.35] = 3                         # solo exposto o ano todo
    del at
    PL[y], PA[y] = PL[y].astype('float16'), PA[y].astype('float16')
    u[PA[y] >= 0.5] = 2; u[(PL[y] >= 0.5) & (PA[y] < 0.5)] = 1; u[np.isnan(PL[y])] = 0
    usos[y] = u
    print('ano', y, 'lavoura', int((u == 1).sum() * pix_ha), 'ha · arbórea', int((u == 2).sum() * pix_ha), 'ha', flush=True)
L = np.stack([PL[y] for y in anos]).astype('float32'); A = np.stack([PA[y] for y in anos]).astype('float32'); S_ = np.stack([SECA[y] for y in anos]).astype('float32')
del PA

# --- TerraClass Cerrado (INPE/Embrapa, 10 m) na grade de 40 m: classe dominante de cada pixel em 2018, 2020, 2022 e 2024
from rasterio.warp import reproject, Resampling
TCA = []
with rasterio.open(a.terraclass) as tcs:
    tc_anos = json.loads(tcs.tags().get('anos', '[2018,2020,2022,2024]'))
    for b in range(1, tcs.count + 1):
        dst = np.zeros((H, W), np.uint8)
        reproject(rasterio.band(tcs, b), dst, dst_transform=perfil['transform'], dst_crs=perfil['crs'], resampling=Resampling.mode)
        TCA.append(dst)
TC = dict(zip(tc_anos, TCA)); tc18, tc20, tc22, tc24 = (TC.get(y, np.zeros((H, W), np.uint8)) for y in (2018, 2020, 2022, 2024))
NAT, LAV = [1, 2], [12, 13, 14, 15]
print('TerraClass na grade', {y: {k: int((v == k).sum() * pix_ha) for k in (2, 9, 11, 14, 15)} for y, v in TC.items()}, flush=True)

# --- Sentinel-2 dos últimos 12 meses (e dos mesmos 12 meses do ano anterior)
meses_mov = []
fa, fp = achar('feno_atual.tif'), achar('feno_anterior.tif')
if fa:
    nd, _, meses_mov = ler(fa); at, v = atributos(nd); sa = np.nanmean(nd[1:4], axis=0); del nd
    la, aa = prob(at, v); del at
else:
    la, aa, sa = L[-1], A[-1], S_[-1]
if fp:
    nd, _, _ = ler(fp); at, v = atributos(nd); sp = np.nanmean(nd[1:4], axis=0); del nd
    lp, ap = prob(at, v); del at
else:
    lp, ap, sp = L[-1], A[-1], S_[-1]
sem_cultivo = np.nan_to_num(la, nan=1) < 0.5         # nenhum ciclo claro de lavoura nos últimos 12 meses
sem_dossel = np.nan_to_num(aa, nan=1) < 0.5          # sem dossel arbóreo fechado (não replantado)

# --- situação: o TerraClass diz o que a área era e no que virou; o Sentinel-2 confirma que segue sem uso hoje
sit = np.zeros((H, W), np.uint8); desde = np.zeros((H, W), np.int16)
silv_antes = (tc18 == 9) | (tc20 == 9)
saiu_silv = silv_antes & (tc22 != 9) & (tc24 != 9)
def quando(*pares):   # primeiro ano do TerraClass em que a área já não estava em uso
    d = np.zeros((H, W), np.int16)
    for y, m in pares: d[(d == 0) & m] = y
    return d
# 1 lavoura ociosa: lavoura no TerraClass 2024 e nenhum ciclo de cultivo no Sentinel-2 nos últimos 12 meses
m1 = np.isin(tc24, LAV) & (np.nan_to_num(la, nan=1) <= FRACO) & sem_dossel
# 2 lavoura abandonada: lavoura em 2018/2020, vegetação natural em 2022 e 2024, e sem cultivo hoje
m2 = (np.isin(tc18, LAV) | np.isin(tc20, LAV)) & np.isin(tc22, NAT) & np.isin(tc24, NAT) & sem_cultivo
# 3 floresta plantada que virou pasto ou campo e não foi replantada (abandono ou conversão para pecuária)
m3 = saiu_silv & (tc24 == 11) & sem_dossel & sem_cultivo
# 4 floresta plantada em regeneração natural (abandono com rebrota do cerrado)
m4 = saiu_silv & np.isin(tc24, NAT) & sem_cultivo
# 5 pastagem em regeneração natural (pasto abandonado)
m5 = (tc18 == 11) & np.isin(tc22, NAT) & np.isin(tc24, NAT) & sem_cultivo
for k, m in ((5, m5), (4, m4), (3, m3), (2, m2), (1, m1)): sit[m] = k
d_silv = quando((2022, (tc22 != 9) & silv_antes), (2024, tc24 != 9))
d_nat = quando((2020, np.isin(tc20, NAT)), (2022, np.isin(tc22, NAT)), (2024, np.isin(tc24, NAT)))
desde[np.isin(sit, [3, 4])] = d_silv[np.isin(sit, [3, 4])]; desde[np.isin(sit, [2, 5])] = d_nat[np.isin(sit, [2, 5])]; desde[sit == 1] = 2025
# indicador comparável ao estudo Embrapa/UnB (2018–2022): silvicultura em 2018 que em 2022 era pasto ou vegetação natural
silv_saiu_1822 = (tc18 == 9) & (np.isin(tc22, NAT) | (tc22 == 11))

# --- alertas do Sentinel-2 (estação contra estação), só onde o TerraClass 2024 diz que havia uso
alerta = np.zeros((H, W), np.uint8)
alerta[np.isin(tc24, LAV) & (lp >= FORTE) & (np.nan_to_num(la, nan=1) <= FRACO) & (aa < 0.5)] = 1
alerta[(tc24 == 9) & (ap >= 0.5) & (aa < 0.3) & ((sp - sa) >= 0.2)] = 2
alerta[(sit >= 2) & (la >= FORTE)] = 3
U = np.stack([TC[y] for y in tc_anos])

MINPX = max(2, int(round(a.min_ha / pix_ha)))

from scipy.ndimage import binary_closing
def limpo(r):   # fora dos municípios zera; junta pixels do mesmo talhão; manchas menores que o mínimo somem
    r = r.copy(); r[mun_r == 0] = 0
    for k in [k for k in np.unique(r) if k > 0]:
        m = binary_closing(r == k, structure=np.ones((3, 3), bool)) & (r == 0); r[m] = k
    return features.sieve(r, size=MINPX, connectivity=8)
sit, alerta = limpo(sit), limpo(alerta)
from scipy.ndimage import maximum_filter
_d = maximum_filter(desde, size=5); desde[(sit > 0) & (desde == 0)] = _d[(sit > 0) & (desde == 0)]; desde[sit == 0] = 0

def poligonos(r, rotulos, extra=None, pref='p'):
    out = []
    for g, v in features.shapes(r, mask=r > 0, transform=perfil['transform'], connectivity=8):
        geo = shape(g); ha = geo.area / 1e4
        if ha < a.min_ha: continue
        c = geo.representative_point()
        r_, c_ = rasterio.transform.rowcol(perfil['transform'], c.x, c.y)
        cod, nome = NOMES.get(int(mun_r[r_, c_]), ('', ''))
        props = {'id': f'{pref}{len(out) + 1}', 'tipo': rotulos[int(v)], 'ha': round(ha, 1), 'mun': nome, 'cod': cod}
        if extra: props.update(extra(r_, c_))
        out.append({'type': 'Feature', 'properties': props, 'geometry': mapping(stransform(to_geo, geo.simplify(20)).buffer(0))})
    return out

SIT = {1: 'ociosa', 2: 'abandonada', 3: 'silv_pasto', 4: 'silv_regen', 5: 'pasto_regen'}
ALE = {1: 'parou', 2: 'corte_raso', 3: 'retomada'}
pol_sit = poligonos(sit, SIT, lambda r, c: {'desde': int(desde[r, c]) or None}, 's')
pol_ale = poligonos(alerta, ALE, None, 'a')
arred = lambda fc: json.loads(json.dumps(fc), parse_float=lambda x: round(float(x), 5))
json.dump(arred({'type': 'FeatureCollection', 'features': pol_sit}), open(os.path.join(a.saida, 'situacao.geojson'), 'w'), separators=(',', ':'))
json.dump(arred({'type': 'FeatureCollection', 'features': pol_ale}), open(os.path.join(a.saida, 'alertas.geojson'), 'w'), separators=(',', ':'))

est = {'anos': anos, 'anos_terraclass': tc_anos, 'ultimo_ano': T, 'janela_movel': [meses_mov[0], meses_mov[-1]] if meses_mov else None,
       'res_m': perfil['transform'].a, 'min_ha': a.min_ha, 'metodo': 'v3-terraclass-s2', 'municipios': {}}
for i, (cod, nome) in NOMES.items():
    m = mun_r == i
    hh = lambda q: round(float((q & m).sum() * pix_ha))
    serie = {str(y): {'lavoura': hh(np.isin(TC[y], LAV)), 'silvicultura': hh(TC[y] == 9), 'pastagem': hh(TC[y] == 11), 'veg_secundaria': hh(TC[y] == 2)} for y in tc_anos}
    base = hh(np.isin(tc18, LAV + [9, 11]))
    est['municipios'][cod] = {'nome': nome, 'area_ha': round(float(m.sum() * pix_ha)), 'base_produtiva_ha': base, 'serie': serie,
        'situacao_ha': {SIT[k]: round(float(((sit == k) & m).sum() * pix_ha)) for k in SIT},
        'alertas_ha': {ALE[k]: round(float(((alerta == k) & m).sum() * pix_ha)) for k in ALE},
        'silv_saiu_2018_2022_ha': hh(silv_saiu_1822), 'silv_saiu_2018_2022_regen_ha': hh((tc18 == 9) & np.isin(tc22, NAT)),
        'abandono_por_ano': {str(y): hh((sit >= 2) & (desde == y)) for y in (2020, 2022, 2024)}}
json.dump(est, open(os.path.join(a.saida, 'estatistica.json'), 'w'), ensure_ascii=False, indent=1)
for cod, e in est['municipios'].items(): print(e['nome'], e['base_produtiva_ha'], e['situacao_ha'], e['alertas_ha'], flush=True)

pu = dict(perfil); pu.update(count=len(tc_anos), dtype='uint8', nodata=0, compress='deflate')
with rasterio.open(os.path.join(a.saida, 'usos.tif'), 'w', **pu) as d:
    d.write(U); d.update_tags(anos=json.dumps(tc_anos))
ps = dict(perfil); ps.update(count=3, dtype='int16', nodata=0, compress='deflate')
with rasterio.open(os.path.join(a.saida, 'situacao.tif'), 'w', **ps) as d:
    d.write(sit.astype('int16'), 1); d.write(desde, 2); d.write(alerta.astype('int16'), 3)
print('polígonos', len(pol_sit), 'alertas', len(pol_ale))
