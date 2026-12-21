"""WhatsApp Web solo vive en una pestana: se reutiliza y las duplicadas se cierran."""
import navegador


class _Driver:
    def __init__(self, urls):
        self.urls, self.actual, self.cerradas, self.nuevas = dict(urls), None, [], 0
        self.switch_to = self
        self.window_handles = list(urls)

    # driver.switch_to.window / .new_window
    def window(self, h):
        if self.urls[h] is None:
            raise RuntimeError("pestana caida")
        self.actual = h

    def new_window(self, _):
        self.nuevas += 1
        self.actual = "nueva"

    @property
    def current_url(self):
        return self.urls[self.actual]

    def close(self):
        self.cerradas.append(self.actual)
        self.window_handles.remove(self.actual)


def test_reutiliza_una_y_cierra_las_duplicadas():
    d = _Driver({"a": "chrome://newtab/", "b": "https://web.whatsapp.com/", "c": "https://web.whatsapp.com/send?phone=1", "d": None,
                 "e": "https://web.whatsapp.com/"})
    navegador.pestana_unica(d)
    assert d.actual == "b" and d.cerradas == ["c", "e"] and d.nuevas == 0
    assert "a" in d.window_handles and "d" in d.window_handles           # no toca las que no son de WhatsApp ni las caidas


def test_sin_pestana_de_whatsapp_abre_una_sola():
    d = _Driver({"a": "https://www.google.com/"})
    navegador.pestana_unica(d)
    assert d.nuevas == 1 and d.cerradas == []


def test_la_unica_pestana_de_whatsapp_nunca_se_cierra():
    d = _Driver({"a": "https://web.whatsapp.com/"})
    navegador.pestana_unica(d)
    assert d.actual == "a" and d.cerradas == [] and d.nuevas == 0
