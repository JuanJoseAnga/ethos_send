"""Quién hace la petición, ya verificado.

Un `Solicitante` solo se construye a partir de un testigo cuya firma ya fue
verificada. Nunca a partir de una cabecera, del cuerpo o de la ruta.
"""

from __future__ import annotations

from dataclasses import dataclass

from identidad.permisos import NIVELES, niveles_visibles, permisos_de


@dataclass(frozen=True)
class Solicitante:
    usuario_id: str
    empresa_id: str
    empresa_slug: str
    rol: str
    habilitacion: str = "interno"
    areas: tuple[str, ...] = ()

    def puede(self, permiso: str) -> bool:
        """Único modo válido de decidir si alguien puede hacer algo."""
        return permiso in self.permisos

    @property
    def permisos(self) -> frozenset[str]:
        return permisos_de(self.rol)

    def alcanza(self, clasificacion: str) -> bool:
        techo, piso = NIVELES.get(self.habilitacion), NIVELES.get(clasificacion)
        return techo is not None and piso is not None and techo >= piso

    @property
    def niveles_visibles(self) -> list[str]:
        return niveles_visibles(self.habilitacion)
