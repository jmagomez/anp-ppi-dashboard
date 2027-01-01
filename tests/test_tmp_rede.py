"""TEMPORARIO: a ANP aceita o robo identificado, a partir do servidor do GitHub?"""
import time

import build_data
import defasagem
import requests

ROBO = {"User-Agent": "anp-ppi-dashboard/1.1 (+https://github.com/jmagomez/anp-ppi-dashboard)",
        "Accept-Language": "pt-BR"}


def test_ensaio_de_rede():
    linhas = []
    for url in (build_data.XLSX_URL, defasagem.PPIDP_URL, build_data.PAGE_URL):
        for _ in range(2):
            t0 = time.time()
            try:
                r = requests.get(url, headers=ROBO, timeout=(10, 45))
                linhas.append(f"{r.status_code} {len(r.content)} bytes {time.time() - t0:.1f}s {url.rsplit('/', 1)[1]}")
            except requests.RequestException as exc:
                linhas.append(f"{type(exc).__name__} {time.time() - t0:.1f}s {url.rsplit('/', 1)[1]}")
            time.sleep(5)
    raise AssertionError("RESULTADO\n" + "\n".join(linhas))
