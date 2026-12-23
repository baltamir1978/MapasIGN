"""Las capas del IGN (WMTS, GoogleMapsCompatible, CC-BY 4.0). Mismas que GpsDroid; aquí los rótulos y el
callejero van en imagen (IGNBaseOrto, IGNBaseTodo) en lugar del vectorial."""
from dataclasses import dataclass

ATRIBUCION = "© Instituto Geográfico Nacional de España (CC BY 4.0 ign.es / scne.es)"


@dataclass(frozen=True)
class Capa:
    clave: str
    servicio: str
    nombre: str
    formato: str
    zmax: int
    kb: int                     # media por tesela, con margen

    def url(self, z, x, y):
        return (f"https://www.ign.es/wmts/{self.servicio}?service=WMTS&request=GetTile&version=1.0.0"
                f"&layer={self.nombre}&style=default&format=image/{self.formato}"
                f"&tilematrixset=GoogleMapsCompatible&tilematrix={z}&tilerow={y}&tilecol={x}")


TOPO = Capa("topo", "mapa-raster", "MTN", "jpeg", 17, 26)
ORTO = Capa("pnoa", "pnoa-ma", "OI.OrthoimageCoverage", "jpeg", 19, 22)
ROTULOS = Capa("rotulos", "ign-base", "IGNBaseOrto", "png", 18, 8)
BASE = Capa("base", "ign-base", "IGNBaseTodo", "jpeg", 18, 13)
CAPAS = {c.clave: c for c in (TOPO, ORTO, ROTULOS, BASE)}


@dataclass(frozen=True)
class Estilo:
    clave: str
    titulo: str
    capas: tuple                # de abajo arriba

    @property
    def zmax(self):
        return self.capas[0].zmax


ESTILOS = {e.clave: e for e in (
    Estilo("topo", "Topográfico", (TOPO,)),
    Estilo("pnoa", "Satélite", (ORTO,)),
    Estilo("hibrido", "Híbrido", (ORTO, ROTULOS)),
    Estilo("base", "Callejero", (BASE,)),
)}
