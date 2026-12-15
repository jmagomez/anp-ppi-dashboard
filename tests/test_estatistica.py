"""Leitura historica da defasagem: percentil, persistencia, media e reversao.

Cada teste trava uma decisao de metodo que, tomada ao contrario, produz um
numero que PARECE certo. E o risco especifico desta camada: ela nao coleta
nada, so interpreta -- e interpretacao errada nao levanta excecao.
"""

import pytest

import estatistica as e


def semanas(pcts, gaps=None, inicio="2023-09-08"):
    """Lista de semanas no formato que `defasagem.build` produz."""
    gaps = gaps if gaps is not None else [p / 100 for p in pcts]
    return [{"end": inicio, "label": "x", "ppi": 1.0, "real": 1.0,
             "gap": g, "gap_pct": p}
            for p, g in zip(pcts, gaps)]


# --------------------------------------------------------------------------- #
# percentil
# --------------------------------------------------------------------------- #
class TestPercentil:
    def test_conta_quantas_semanas_foram_mais_negativas(self):
        assert e.percentil([-10, -5, 0, 5], -5) == 25.0

    def test_empate_nao_entra_no_numerador(self):
        """A ANP publica com poucas casas e empate acontece.

        Com `<=`, a propria semana entraria na conta e o percentil subiria
        sozinho -- a leitura "foi pior que X% das semanas" deixaria de ser
        verdade.
        """
        assert e.percentil([-5, -5, -5, -5], -5) == 0.0

    def test_minimo_da_serie_da_zero_e_maximo_da_quase_cem(self):
        vals = [-10, -5, 0, 5]
        assert e.percentil(vals, -10) == 0.0
        assert e.percentil(vals, 5) == 75.0

    def test_serie_vazia_devolve_none_em_vez_de_zero(self):
        """Zero seria "o pior da serie", que e afirmacao sobre dado ausente."""
        assert e.percentil([], -5) is None


# --------------------------------------------------------------------------- #
# z-score
# --------------------------------------------------------------------------- #
class TestZScore:
    def test_distancia_em_desvios_da_media(self):
        assert e.z_score([0, 10, 20], 20) == pytest.approx(1.22, abs=0.01)

    def test_serie_constante_nao_tem_z(self):
        """Desvio zero daria divisao por zero; None e a resposta honesta."""
        assert e.z_score([5, 5, 5], 5) is None

    def test_um_ponto_so_nao_tem_z(self):
        assert e.z_score([5], 5) is None


# --------------------------------------------------------------------------- #
# persistencia
# --------------------------------------------------------------------------- #
class TestPersistencia:
    def test_conta_a_sequencia_do_sinal_atual(self):
        p = e.persistencia([5, 5, -1, -2, -3])
        assert p["sinal"] == "abaixo"
        assert p["semanas"] == 3

    def test_recorde_olha_a_serie_inteira_do_mesmo_sinal(self):
        p = e.persistencia([-1, -2, -3, -4, 5, -6, -7])
        assert p["semanas"] == 2
        assert p["recorde"] == 4
        assert p["e_recorde"] is False

    def test_sequencia_corrente_que_e_o_recorde_vira_manchete(self):
        """O caso de 13/12/2026: gasolina e diesel na maior sequencia da serie
        e nada na tela dizendo isso."""
        p = e.persistencia([5, -1, -2, -3])
        assert p["e_recorde"] is True

    def test_uma_semana_so_nao_e_recorde(self):
        """Serie nova ou sinal que acabou de virar nao e "historico"."""
        p = e.persistencia([5, -1])
        assert p["semanas"] == 1
        assert p["e_recorde"] is False

    def test_zero_conta_como_acima_da_paridade(self):
        assert e.persistencia([0.0])["sinal"] == "acima"

    def test_serie_vazia_nao_quebra(self):
        assert e.persistencia([])["semanas"] == 0


# --------------------------------------------------------------------------- #
# media por janela
# --------------------------------------------------------------------------- #
class TestMediaPorJanela:
    def test_media_e_nao_soma(self):
        """A primeira versao somava e dava "-26,8231 R$/litro em 52 semanas",
        que nao e um preco. Somar R$/litro ao longo do tempo nao produz
        R$/litro; o acumulado em dinheiro exigiria volume, que nao esta em
        nenhuma das duas planilhas."""
        r = e.media_por_janela(semanas([-10] * 52), janelas=(52,))
        assert r["52s"]["media"] == pytest.approx(-0.10)
        assert "soma" not in r["52s"]

    def test_janela_incompleta_reporta_o_que_tem(self):
        """Preencher com zero afirmaria "semana sem defasagem", e e falso."""
        r = e.media_por_janela(semanas([-10] * 5), janelas=(52,))
        assert r["52s"]["semanas"] == 5

    def test_so_as_ultimas_semanas_da_janela_entram(self):
        pcts = [-100] * 40 + [-10] * 12
        r = e.media_por_janela(semanas(pcts), janelas=(12,))
        assert r["12s"]["media"] == pytest.approx(-0.10)

    def test_sem_semana_valida_devolve_none(self):
        r = e.media_por_janela([], janelas=(12,))
        assert r["12s"]["media"] is None


# --------------------------------------------------------------------------- #
# meia-vida
# --------------------------------------------------------------------------- #
class TestMeiaVida:
    def test_serie_com_reversao_tem_meia_vida_positiva(self):
        """AR(1) com phi=0,5 tem meia-vida de exatamente 1 periodo."""
        serie, x = [], 10.0
        for _ in range(60):
            serie.append(x)
            x = 0.5 * x
        assert e.meia_vida(serie) == pytest.approx(1.0, abs=0.2)

    def test_serie_explosiva_nao_tem_meia_vida(self):
        """phi > 1: nao ha reversao a media para medir."""
        serie, x = [], 1.0
        for _ in range(40):
            serie.append(x)
            x *= 1.1
        assert e.meia_vida(serie) is None

    def test_serie_alternante_nao_tem_meia_vida(self):
        """phi < 0 e oscilacao de sinal, nao reversao."""
        assert e.meia_vida([10.0 if i % 2 else -10.0 for i in range(40)]) is None

    def test_tendencia_quase_unitaria_devolve_none_e_nao_um_numero_enorme(self):
        """Achado ao escrever este arquivo: uma tendencia linear de 40 pontos
        da phi = 0,9961 e meia-vida de 175,6 semanas. A serie real tem 170
        semanas no total -- o numero diz "nao reverte", e dizer isso com None
        e mais honesto do que com 175,6."""
        assert e.meia_vida([float(i) for i in range(40)]) is None

    def test_serie_curta_nao_estima(self):
        assert e.meia_vida([1, 2, 3]) is None

    def test_serie_constante_nao_estima(self):
        assert e.meia_vida([7.0] * 40) is None


# --------------------------------------------------------------------------- #
# resumo e frase
# --------------------------------------------------------------------------- #
class TestResumo:
    def test_extremo_marcado_nos_dois_lados(self):
        baixo = e.resumir({"unit": "R$/litro", "weeks": semanas([-1] * 99 + [-50])})
        alto = e.resumir({"unit": "R$/litro", "weeks": semanas([-1] * 99 + [50])})
        assert baixo["extremo"] == "minimo"
        assert alto["extremo"] == "maximo"

    def test_semana_comum_nao_e_extremo(self):
        """A ultima semana no meio da distribuicao, e nao na ponta."""
        pcts = list(range(-50, 50))
        pcts.append(0)                      # a semana atual, mediana da serie
        r = e.resumir({"unit": "R$/litro", "weeks": semanas(pcts)})
        assert 5 < r["percentil"] < 95
        assert r["extremo"] is None

    def test_produto_sem_semana_devolve_none(self):
        assert e.resumir({"unit": "R$/litro", "weeks": []}) is None

    def test_aplicar_nao_remove_nada_do_contrato(self):
        data = {"products": {"gasolina": {"key": "gasolina", "unit": "R$/litro",
                                          "weeks": semanas([-1, -2, -3])}}}
        antes = set(data["products"]["gasolina"])
        depois = set(e.aplicar(data)["products"]["gasolina"])
        assert antes < depois
        assert depois - antes == {"estatistica"}

    def test_frase_sai_do_numero_e_nao_e_escrita_a_mao(self):
        p = {"unit": "R$/litro", "weeks": semanas([5, -1, -2, -3])}
        p["estatistica"] = e.resumir(p)
        texto = e.frase(p)
        assert "3 semana(s) seguidas abaixo da paridade" in texto
        assert "maior sequência da série" in texto

    def test_frase_em_portugues_com_numero_brasileiro(self):
        p = {"unit": "R$/13kg", "weeks": semanas([-10] * 60, gaps=[-7.93] * 60)}
        p["estatistica"] = e.resumir(p)
        assert "-7,93 R$/13kg" in e.frase(p)

    def test_sem_estatistica_a_frase_e_none(self):
        assert e.frase({"unit": "R$/litro"}) is None


def test_semana_sem_par_nao_vira_zero():
    """Semana em que so uma das duas fontes publicou nao e defasagem zero."""
    ws = semanas([-1, -2])
    ws.append({"end": "x", "label": "x", "ppi": 1.0, "real": None,
               "gap": None, "gap_pct": None})
    r = e.resumir({"unit": "R$/litro", "weeks": ws})
    assert r["semanas_na_serie"] == 2
    assert r["atual_pct"] == -2


class TestLeituraNoArtefato:
    """`aplicar` grava a frase junto do bloco, para painel e e-mail lerem."""

    def test_aplicar_grava_leitura(self):
        produto = {"unit": "R$/litro", "weeks": semanas([-10.0] * 12)}
        e.aplicar({"products": {"gasolina": produto}})
        assert produto["estatistica"]["leitura"] == e.frase(produto)
        assert "12 semana(s) seguidas abaixo da paridade" in produto["estatistica"]["leitura"]

    def test_produto_sem_semana_valida_nao_ganha_bloco(self):
        produto = {"unit": "R$/litro", "weeks": [{"end": "2023-09-08", "gap_pct": None}]}
        e.aplicar({"products": {"gasolina": produto}})
        assert "estatistica" not in produto
