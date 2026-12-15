"""Infra do teste de fumaca: servidor local, navegador e coleta de erro.

Por que `smoke/` e nao `tests/`: a suite de `tests/` e offline e roda em
segundos, e essa propriedade e invariante do repositorio. Este arquivo precisa
de um Chromium instalado e, no cenario principal, de rede para o CDN do
Chart.js. Misturar os dois faria `pytest tests -q` deixar de ser executavel na
maquina de quem so quer mexer no parser.
"""
from __future__ import annotations

import http.server
import socketserver
import threading
from pathlib import Path

import pytest

DOCS = Path(__file__).resolve().parents[1] / "docs"
CDN = "**cdnjs.cloudflare.com**"

# Ruido de console que nao e defeito do painel. Lista fechada e curta de
# proposito: toda entrada aqui e um erro que deixamos de ver.
RUIDO = (
    "favicon",
    "Failed to load resource: net::ERR_FAILED",   # pedido abortado pelo teste
)


class _Silencioso(http.server.SimpleHTTPRequestHandler):
    def __init__(self, *a, **kw):
        super().__init__(*a, directory=str(DOCS), **kw)

    def log_message(self, *a):   # noqa: A003
        pass


@pytest.fixture(scope="session")
def base_url():
    """Serve `docs/` por HTTP.

    `file://` nao serve: o painel busca os JSON com fetch, e o navegador
    bloqueia fetch de origem `file://`. O painel so se comporta como em
    producao atras de um servidor.
    """
    with socketserver.TCPServer(("127.0.0.1", 0), _Silencioso) as httpd:
        porta = httpd.server_address[1]
        t = threading.Thread(target=httpd.serve_forever, daemon=True)
        t.start()
        yield f"http://127.0.0.1:{porta}"
        httpd.shutdown()


@pytest.fixture(scope="session")
def navegador():
    pw = pytest.importorskip(
        "playwright.sync_api",
        reason="playwright nao instalado; o teste de fumaca roda no job 'fumaca' do CI",
    )
    with pw.sync_playwright() as p:
        try:
            browser = p.chromium.launch()
        except Exception as exc:   # noqa: BLE001
            # Playwright instalado sem o binario do navegador e o estado mais
            # comum numa maquina nova. Pular com a receita e melhor do que dez
            # tracebacks identicos de dentro do driver.
            pytest.skip(f"Chromium indisponivel ({type(exc).__name__}). "
                        f"Rode: playwright install chromium")
        yield browser
        browser.close()


class Pagina:
    """Pagina aberta com o que ela reclamou no console, junto.

    Um teste de fumaca que so confere elemento presente deixa passar o defeito
    mais comum do painel: excecao no meio de uma funcao de render, que para o
    desenho na metade e nao aparece em nenhum seletor.
    """

    def __init__(self, page):
        self.page = page
        self.erros: list[str] = []
        page.on("pageerror", lambda e: self.erros.append(f"pageerror: {e}"))
        page.on("console", self._console)

    def _console(self, msg):
        if msg.type == "error" and not any(r in msg.text for r in RUIDO):
            self.erros.append(f"console: {msg.text}")

    def texto(self, seletor):
        return self.page.inner_text(seletor)

    def sem_erro(self):
        assert not self.erros, "a pagina reclamou:\n  " + "\n  ".join(self.erros)


@pytest.fixture
def abrir(navegador, base_url):
    """Abre o painel e espera ele terminar de montar (ou desistir)."""
    contextos = []

    def _abrir(bloquear_cdn=False, rotas=None):
        ctx = navegador.new_context(viewport={"width": 1400, "height": 1000})
        contextos.append(ctx)
        page = ctx.new_page()
        if bloquear_cdn:
            page.route(CDN, lambda r: r.abort())
        for padrao, acao in (rotas or {}).items():
            page.route(padrao, acao)
        p = Pagina(page)
        page.goto(base_url + "/index.html", wait_until="load")
        # O painel mostra #app no fim do boot; sem dado, mostra a mensagem
        # dentro de #loading. Esperar por "um dos dois" evita tanto o sleep
        # arbitrario quanto o travamento de 30s no cenario sem dado.
        page.wait_for_function(
            "() => !document.querySelector('#app').hidden"
            " || document.querySelector('#loading').innerText.includes('Dados ainda')",
            timeout=20000,
        )
        return p

    yield _abrir
    for ctx in contextos:
        ctx.close()
