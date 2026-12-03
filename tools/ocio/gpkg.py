"""Monta o GeoPackage para download: camadas situacao, alertas e imoveis_car (EPSG:4326)."""
import sys, os, geopandas as gpd
d = sys.argv[1]; out = os.path.join(d, 'ocio.gpkg')
if os.path.exists(out): os.remove(out)
for arq, camada in [('situacao.geojson', 'situacao'), ('alertas.geojson', 'alertas'), ('imoveis.geojson', 'imoveis_car')]:
    g = gpd.read_file(os.path.join(d, arq))
    if len(g): g.set_crs(4326, allow_override=True).to_file(out, layer=camada, driver='GPKG')
    print(camada, len(g))
print('gpkg', os.path.getsize(out) / 1e6, 'MB')
