"""Dobles de prueba compartidos (sin red)."""

from pc_scraper.parsers.precios import TipoCambio
from pc_scraper.tipo_cambio import FuenteTCError


class RepoFalso:
    def __init__(self, filas=()):
        self.filas = {f.fecha: f for f in filas}

    def existe_desde(self, fecha):
        return any(d >= fecha for d in self.filas)

    def ultimo_hasta(self, fecha):
        ok = [f for f in self.filas.values() if f.fecha <= fecha]
        if not ok:
            return None
        f = max(ok, key=lambda x: x.fecha)
        return TipoCambio(f.venta, f.fecha)

    def insertar_faltantes(self, filas):
        n = 0
        for f in filas:
            if f.fecha not in self.filas:  # nunca modifica una fecha guardada
                self.filas[f.fecha] = f
                n += 1
        return n


class FuenteFalsa:
    def __init__(self, filas=None, falla=False):
        self.filas = filas or []
        self.falla = falla
        self.consultas = []

    def obtener_rango(self, desde, hasta):
        self.consultas.append((desde, hasta))
        if self.falla:
            raise FuenteTCError("BCRP caído")
        if not self.filas:
            raise FuenteTCError("vacío")
        return [f for f in self.filas if desde <= f.fecha <= hasta]
