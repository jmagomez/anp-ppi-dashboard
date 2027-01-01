"""O e-mail semanal carrega a leitura historica sem reescreve-la.

O defeito que estes testes travam nao e uma excecao: e o e-mail voltar a
descrever a serie com texto escrito a mao, que envelhece em silencio, ou
repetir tres vezes o mesmo fato sobre o mesmo produto ate o leitor aprender a
pular a caixa de destaques inteira.
"""

import email_semanal as m


def linha(**kw):
    """Uma linha do resumo, no formato que `resumo()` monta."""
    base = {
        "key": "gasolina", "titulo": "Gasolina A", "unidade": "R$/litro",
        "casas": 4, "semana_ppi": "x", "fim_ppi": "2026-12-04", "ppi": 3.5,
        "var": 0.4, "semana_def": "x", "fim_def": "2026-12-04",
        "ppi_na_semana_def": 3.5, "realizacao": 2.21, "defasagem": -1.29,
        "defasagem_pct": -36.9, "defasagem_ant": -35.0, "estatistica": None,
    }
    base.update(kw)
    return base


def bloco(**kw):
    base = {
        "semanas_na_serie": 170, "inicio": "2023-09-08", "atual_pct": -36.9,
        "percentil": 2.9, "z_score": -2.55, "extremo": "minimo",
        "persistencia": {"sinal": "abaixo", "semanas": 24, "recorde": 24,
                         "e_recorde": True},
        "media_por_janela": {}, "meia_vida_semanas": 5.5,
        "leitura": "24 semanas seguidas abaixo da paridade.",
    }
    base.update(kw)
    return base


class TestContextoHistorico:
    def test_sem_bloco_nao_inventa_contexto(self):
        """Artefato de execucao anterior ao modulo: a frase some, nao erra."""
        assert m._contexto_historico(None) == ""
        assert m._contexto_historico({}) == ""

    def test_semana_comum_nao_vira_destaque(self):
        est = bloco(percentil=48.0, extremo=None,
                    persistencia={"sinal": "abaixo", "semanas": 3,
                                  "recorde": 24, "e_recorde": False})
        assert m._contexto_historico(est) == ""

    def test_recorde_e_extremo_cabem_na_mesma_oracao(self):
        texto = m._contexto_historico(bloco())
        assert texto.count(" e ") == 1, texto
        assert "maior sequência desde 08/09/2023" in texto
        assert "percentil 2,9 de 170 semanas" in texto


class TestDestaques:
    def test_um_item_por_produto_em_vez_de_tres(self):
        """Defasagem, recorde e percentil sao o mesmo fato visto de tres lados."""
        itens = m.alertas([linha(estatistica=bloco())])
        da_defasagem = [i for i in itens if "paridade de importação" in i]
        assert len(da_defasagem) == 1, itens
        assert "maior sequência" in da_defasagem[0]

    def test_extremo_aparece_mesmo_abaixo_do_limiar_de_quinze_por_cento(self):
        """O limiar de 15% nao sabe nada sobre a serie.

        Uma defasagem de 4% pode ser o maximo historico de um produto que
        costuma andar colado na paridade -- e isso e noticia.
        """
        est = bloco(atual_pct=4.0, percentil=99.4, extremo="maximo",
                    persistencia={"sinal": "acima", "semanas": 2,
                                  "recorde": 9, "e_recorde": False})
        itens = m.alertas([linha(defasagem_pct=4.0, defasagem_ant=3.5,
                                var=0.4, estatistica=est)])
        assert any("percentil 99,4" in i for i in itens), itens

    def test_produto_sem_estatistica_mantem_o_alerta_antigo(self):
        itens = m.alertas([linha()])
        assert any(i.endswith("(semana de 04/12/2026).") for i in itens), itens


class TestRender:
    def test_texto_traz_a_leitura_pronta_do_artefato(self):
        txt = m.render_texto([linha(estatistica=bloco())], [], [], [], "x", "y")
        assert "Histórico ......... 24 semanas seguidas abaixo da paridade." in txt

    def test_texto_sem_bloco_nao_ganha_linha_de_historico(self):
        txt = m.render_texto([linha()], [], [], [], "x", "y")
        assert "Histórico" not in txt

    def test_html_traz_a_leitura_e_sobrevive_a_ausencia_dela(self):
        html = m.render_html([linha(estatistica=bloco())], [], [], [], "x", "y")
        assert "24 semanas seguidas abaixo da paridade." in html
        assert "<b>Histórico:</b>" in html
        assert m._leitura_html(linha(), "#000") == ""


class TestResumo:
    def test_resumo_repassa_o_bloco_do_artefato(self):
        ppi = {
            "order": ["gasolina"], "latest_week_end": "2026-12-04",
            "products": {"gasolina": {
                "title": "Gasolina A", "unit": "R$/litro",
                "weeks": [{"end": "2026-11-27", "label": "a", "v": [3.4]},
                          {"end": "2026-12-04", "label": "b", "v": [3.5]}],
            }},
        }
        defas = {"products": {"gasolina": {
            "estatistica": bloco(),
            "weeks": [{"end": "2026-12-04", "label": "b", "ppi": 3.5,
                       "real": 2.21, "gap": -1.29, "gap_pct": -36.9}],
        }}}
        assert m.resumo(ppi, defas)[0]["estatistica"]["leitura"]

    def test_sem_semana_de_defasagem_o_bloco_nao_e_repassado(self):
        """Sem semana pareada nao ha o que contextualizar."""
        ppi = {
            "order": ["gasolina"], "latest_week_end": "2026-12-04",
            "products": {"gasolina": {
                "title": "Gasolina A", "unit": "R$/litro",
                "weeks": [{"end": "2026-12-04", "label": "b", "v": [3.5]}],
            }},
        }
        defas = {"products": {"gasolina": {"estatistica": bloco(), "weeks": []}}}
        assert m.resumo(ppi, defas)[0]["estatistica"] is None

    def test_rotulo_da_semana_sai_em_caixa_de_texto_corrido(self):
        """A ANP escreve "14/12/2026 A 18/12/2026"; o leitor le " a "."""
        semana = {"end": "2026-12-18", "label": "14/12/2026 A 18/12/2026"}
        ppi = {
            "order": ["gasolina"], "latest_week_end": "2026-12-18",
            "products": {"gasolina": {
                "title": "Gasolina A", "unit": "R$/litro",
                "weeks": [{**semana, "v": [3.5]}],
            }},
        }
        defas = {"products": {"gasolina": {"weeks": [
            {**semana, "ppi": 3.5, "real": 2.21, "gap": -1.29, "gap_pct": -36.9},
        ]}}}
        saida = m.resumo(ppi, defas)[0]
        assert saida["semana_ppi"] == "14/12/2026 a 18/12/2026"
        assert saida["semana_def"] == "14/12/2026 a 18/12/2026"


def test_sem_ppi_a_rotina_falha_em_vez_de_sair_verde(tmp_path, monkeypatch, capsys):
    """Saia com 0: a semana ficava sem e-mail e com o job verde."""
    monkeypatch.setattr(m, "DATA", tmp_path)
    assert m.main() == 1
    (tmp_path / "ppi.json").write_text("{truncado", encoding="utf-8")
    assert m.main() == 1
    assert "::error::" in capsys.readouterr().out


def test_texto_do_alerta_nao_vira_html():
    assert "&lt;b&gt; &amp; 5%" in m._caixa("Avisos", ["<b> & 5%"], "#fff", "#fff", "#000", "#000")
