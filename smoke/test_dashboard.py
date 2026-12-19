"""Teste de fumaca do painel: a pagina carrega, monta e nao reclama.

O buraco que este arquivo fecha estava escrito no proprio CLAUDE.md: 167
testes cobriam o Python e zero cobriam o JavaScript. Uma excecao dentro de
`renderKPIs` ou `renderHistDef` para o desenho na metade, nao levanta nada no
pytest, nao aparece no diff e so e vista por quem abre a pagina.

Nao e teste visual: nao confere pixel, cor nem posicao. Confere que o painel
sai do estado "Carregando", que os blocos principais tem conteudo, que os
numeros publicados chegam na tela sem passar por uma segunda formatacao, e
que o console fica limpo.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

DADOS = Path(__file__).resolve().parents[1] / "docs" / "data"


def artefato(nome):
    caminho = DADOS / nome
    if not caminho.exists():
        pytest.skip(f"{nome} ausente: rode o workflow Atualizar PPI antes")
    return json.loads(caminho.read_text(encoding="utf-8"))


class TestPainelMonta:
    def test_sai_do_carregando_e_mostra_os_quatro_produtos(self, abrir):
        p = abrir()
        assert p.page.query_selector("#app").is_visible()
        assert not p.page.query_selector("#loading").is_visible()
        abas = p.page.query_selector_all("#tabs button")
        assert len(abas) == len(artefato("ppi.json")["order"])
        p.sem_erro()

    def test_os_blocos_principais_tem_conteudo(self, abrir):
        """Elemento presente e vazio e o sintoma de render interrompido."""
        p = abrir()
        assert len(p.page.query_selector_all("#kpis .kpi")) >= 4
        assert len(p.page.query_selector_all("#tbl tbody tr")) >= 1
        assert len(p.page.query_selector_all("#chips button")) >= 1
        assert p.texto("#meto").strip()
        p.sem_erro()

    def test_cabecalho_traz_as_duas_semanas(self, abrir):
        """As duas fontes da ANP nao andam juntas, e a pagina nunca pode
        apresentar os dois numeros como se fossem da mesma semana."""
        p = abrir()
        assert p.texto("#b-week").strip()
        assert p.texto("#b-updated").strip()
        p.sem_erro()


class TestLeituraHistorica:
    def test_cartao_lista_os_produtos_com_bloco_de_estatistica(self, abrir):
        defas = artefato("defasagem.json")
        com_bloco = [k for k, v in defas["products"].items() if v.get("estatistica")]
        if not com_bloco:
            pytest.skip("artefato anterior ao modulo de estatistica")
        p = abrir()
        linhas = p.page.query_selector_all("#histdef-tbl tbody tr")
        assert len(linhas) == len(com_bloco)
        p.sem_erro()

    def test_a_frase_na_tela_e_a_do_artefato_sem_reescrita(self, abrir):
        """O invariante da camada: a frase e gerada do numero e gravada no
        artefato; o painel imprime. Se alguem reescrever a leitura no HTML,
        este teste cai."""
        defas = artefato("defasagem.json")
        primeiro = defas["order"][0]
        leitura = (defas["products"][primeiro].get("estatistica") or {}).get("leitura")
        if not leitura:
            pytest.skip("artefato anterior ao modulo de estatistica")
        p = abrir()
        assert leitura in p.texto("#histdef-leitura")
        p.sem_erro()

    def test_cartao_some_quando_o_artefato_nao_tem_estatistica(self, abrir):
        """Painel novo com artefato velho: esconder, nunca mostrar celula vazia."""
        defas = artefato("defasagem.json")
        for prod in defas["products"].values():
            prod.pop("estatistica", None)
        rotas = {"**/data/defasagem.json": lambda r: r.fulfill(
            status=200, content_type="application/json", body=json.dumps(defas))}
        p = abrir(rotas=rotas)
        assert p.page.query_selector("#card-histdef").is_hidden()
        p.sem_erro()


class TestInteracao:
    def test_trocar_de_produto_redesenha_sem_excecao(self, abrir):
        """Cada clique chama a cadeia inteira de render de novo, e e ali que
        aparece o `undefined` de um produto sem defasagem publicada."""
        p = abrir()
        # Re-consulta a cada volta: renderTabs() recria os botoes, e um handle
        # guardado antes do clique aponta para um elemento que saiu do DOM.
        total = len(p.page.query_selector_all("#tabs button"))
        for i in range(total):
            p.page.query_selector_all("#tabs button")[i].click()
            p.page.wait_for_timeout(150)
            assert p.texto("#kpis").strip()
        p.sem_erro()

    def test_trocar_periodo_e_tema_nao_quebra(self, abrir):
        p = abrir()
        for botao in p.page.query_selector_all("#range button"):
            botao.click()
            p.page.wait_for_timeout(80)
        p.page.click("#theme-btn")
        p.page.wait_for_timeout(80)
        assert p.page.query_selector("#app").is_visible()
        p.sem_erro()


class TestDegradacao:
    def test_sem_chartjs_a_pagina_explica_e_mantem_os_numeros(self, abrir):
        """O CDN do Chart.js cai, muda de hash ou e bloqueado por rede
        corporativa. Nesse dia a pagina tem de dizer o que aconteceu e
        continuar mostrando numero, em vez de caixas vazias."""
        p = abrir(bloquear_cdn=True)
        assert p.page.query_selector("#sem-graficos").is_visible()
        assert "Chart.js" in p.texto("#sem-graficos")
        assert len(p.page.query_selector_all("#kpis .kpi")) >= 4
        assert len(p.page.query_selector_all("#tbl tbody tr")) >= 1
        p.sem_erro()

    def test_sem_ppi_json_a_pagina_diz_o_que_fazer(self, abrir):
        """Repositorio recem-clonado, antes da primeira execucao do workflow."""
        rotas = {"**/data/ppi.json": lambda r: r.fulfill(status=404, body="")}
        # O 404 e produzido por este teste; o console registra-lo nao e defeito
        # da pagina. Declarado aqui, e nao na lista global, para um 404 de
        # verdade continuar derrubando os outros testes.
        p = abrir(rotas=rotas, ruido_esperado=("404 (Not Found)",))
        texto = p.texto("#loading")
        assert "Dados ainda não gerados" in texto
        assert "Atualizar PPI" in texto
        p.sem_erro()
