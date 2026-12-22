"""Freno a quien prueba números de PIN. Cuenta los fallos de todas las sesiones juntas."""

from __future__ import annotations

import hmac
import threading
import time
from collections.abc import Callable


class PuertaPin:
    """Cinco fallos seguidos cierran la entrada un minuto; cada fallo más dobla la espera, hasta una hora.

    Vive en la memoria del proceso: quien ya ha entrado no nota nada y reiniciar la aplicación la abre.
    """

    LIBRES = 5
    PRIMERA_ESPERA = 60
    ESPERA_MAXIMA = 3600

    def __init__(self, reloj: Callable[[], float] = time.monotonic):
        self._reloj = reloj
        self._cerrojo = threading.Lock()
        self._fallos = 0
        self._hasta = 0.0

    def espera(self) -> int:
        """Segundos que faltan para poder probar otra vez."""
        return max(0, round(self._hasta - self._reloj()))

    def probar(self, intento: str, pin: str) -> bool:
        """Si el PIN es bueno. Con la entrada cerrada no se mira: contestar daría una pista."""
        with self._cerrojo:
            if self._reloj() < self._hasta:
                return False
            if hmac.compare_digest(intento.encode(), pin.encode()):
                self._fallos = 0
                return True
            self._fallos += 1
            if self._fallos >= self.LIBRES:
                self._hasta = self._reloj() + min(self.PRIMERA_ESPERA * 2 ** (self._fallos - self.LIBRES),
                                                  self.ESPERA_MAXIMA)
            return False
