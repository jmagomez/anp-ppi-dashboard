"""Subvencao do diesel e semanas em que a media nacional da ANP nao fecha.

Os precos por regiao abaixo sao os publicados pela ANP (planilha atualizada em
18/12/2026), arredondados a quatro casas. Ordem: N, NE, CO, S, SE, Brasil.
"""

import json
from datetime import date
from pathlib import Path

import pytest

import defasagem as d
import estatistica

RAIZ = Path(__file__).resolve().parents[1]

DIESEL = {
    "2026-02-16": (3.6446, 3.8990, 3.6366, 3.6327, 3.8642, 3.8513),
    "2026-02-23": (3.7807, 3.9672, 3.9760, 3.6390, 3.9343, 3.9452),
    "2026-03-02": (3.5367, 4.7552, 4.6658, 4.1797, 4.7252, 4.7076),
    "2026-03-16": (3.9555, 5.3350, 4.6029, 5.4476, 5.4481, 5.2929),
    "2026-03-23": (4.4718, 5.7492, 3.7766, 5.4674, 4.8234, 5.4333),
    "2026-03-30": (5.5270, 5.7108, 5.2814, 5.4344, 5.3909, 5.4536),
    "2026-04-06": (4.8079, 5.5355, 4.7892, 5.3559, 5.1431, 5.4400),
    "2026-04-13": (4.2962, 5.3163, 3.7898, 3.7707, 5.3030, 5.2676),
    "2026-04-20": (3.7267, 5.1896, 3.7870, 3.6603, 3.8165, 4.2120),
    "2026-04-27": (4.4316, 4.5590, 3.7831, 4.0058, 3.8105, 4.0248),
    "2026-05-04": (3.8317, 5.2474, 3.7890, 3.6524, 5.7419, 5.4361),
    "2026-07-13": (3.8633, 4.1881, 3.7801, 3.6570, 3.7042, 3.8076),
    "2026-07-20": (4.6455, 5.5500, 3.9325, 3.7481, 3.8857, 5.3202),
    "2026-08-03": (4.0832, 3.9466, 3.7826, 3.6528, 3.7050, 3.7666),
    "2026-09-21": (4.8504, 4.8154, 3.7844, 3.6547, 3.7027, 4.1495),
    "2026-12-07": (3.7374, 3.9471, 3.8223, 3.6971, 3.6969, 3.7768),
}


@pytest.fixture(scope="module")
def subv():
    return d.carregar_subvencoes()


class TestValores:
    @pytest.mark.parametrize("semana, esperado", [
        ("2025-01-06", 0.0),
        ("2026-03-02", 0.0),
        ("2026-03-09", None),    # comeca em 12/03, quinta-feira
        ("2026-03-16", 0.32),
        ("2026-04-06", None),    # muda em 07/04, terca-feira
        ("2026-04-13", 1.12),
        ("2026-06-01", 1.4715),
        ("2026-06-29", None),    # muda em 01/07, quarta-feira
        ("2026-07-06", 1.12),
        ("2026-09-14", None),    # muda em 16/09, quarta-feira
        ("2026-09-21", 2.12),
        ("2026-12-21", 2.12),
        ("2026-12-28", 2.12),    # Portaria MF 3.832/2026, ate 25/01/2027
        ("2027-01-18", 2.12),
        ("2027-01-25", None),    # vence na segunda-feira: semana mista
    ])
    def test_valor_da_semana(self, subv, semana, esperado):
        assert d.subvencao(subv, "diesel", semana) == esperado

    @pytest.mark.parametrize("semana, esperado", [
        ("2026-05-18", 0.0),
        ("2026-05-25", 0.44),    # comecou na propria segunda-feira
        ("2026-08-31", 0.44),
        ("2026-09-07", None),    # acabou em 09/09, quarta-feira
        ("2026-09-14", 0.0),
        ("2027-06-07", 0.0),     # encerrada por ato: zero, e nao "nao sei"
    ])
    def test_gasolina_por_semana(self, subv, semana, esperado):
        assert d.subvencao(subv, "gasolina", semana) == esperado

    def test_produto_sem_programa_devolve_none(self, subv):
        assert d.subvencao(subv, "glp", "2026-10-05") is None

    def test_faixas_comecam_na_segunda_nao_se_sobrepoem_e_tem_fonte(self):
        with open(RAIZ / "scripts" / "subvencoes.json", encoding="utf-8") as fh:
            faixas = json.load(fh)["faixas"]
        for f in faixas:
            assert date.fromisoformat(f["de"]).weekday() == 0, f
            assert f["fonte"]
            if f["ate"] is None:
                assert f["valor"] == 0, "faixa aberta so para programa encerrado"
            else:
                assert date.fromisoformat(f["ate"]).weekday() == 6, f
        for a, b in zip(faixas, faixas[1:]):
            if a["produto"] == b["produto"]:
                assert a["ate"] and a["ate"] < b["de"]


class TestTributoDoDieselDepoisDeMaio:
    @pytest.mark.parametrize("semana, esperado", [
        ("2026-05-25", 0.0), ("2026-06-01", 0.3515), ("2026-12-28", 0.3515),
        ("2027-02-22", 0.3515), ("2027-03-01", None),
    ])
    def test_deducao(self, semana, esperado):
        assert d.deducao(d.carregar_tributos(), "diesel", semana) == esperado


class TestAmostra:
    def test_separa_as_semanas_incompletas_das_integras(self):
        brasil = {k: v[5] for k, v in DIESEL.items()}
        regioes = {k: list(v[:5]) for k, v in DIESEL.items()}
        assert d.semanas_atipicas(brasil, regioes) == {
            "2026-03-02", "2026-03-16", "2026-03-23", "2026-03-30", "2026-04-06",
            "2026-04-13", "2026-05-04", "2026-07-20",
        }

    def test_sem_regiao_nao_acusa(self):
        assert d.semanas_atipicas({"2026-05-04": 5.4}, {}) == set()

    def test_semana_incompleta_nao_conta_na_estatistica(self):
        semanas = [
            {"end": "2026-07-17", "gap": -1.8, "gap_pct": -34.0},
            {"end": "2026-07-24", "gap": 0.5, "gap_pct": 9.0, "amostra_atipica": True},
            {"end": "2026-08-07", "gap": -1.9, "gap_pct": -36.0},
        ]
        r = estatistica.resumir({"weeks": semanas, "unit": "R$/litro"})
        assert r["semanas_na_serie"] == 2
        assert r["maximo_pct"] == -34.0
        assert r["persistencia"]["semanas"] == 2


def _build(subv, semanas):
    pkey = "oleo diesel s-10 (r$/litro)"
    ppi = {"diesel": {"label": "Diesel A S10", "unit": "R$/litro", "weeks": [
        {"end": date.fromordinal(date.fromisoformat(k).toordinal() + 4).isoformat(),
         "label": k, "v": [ppi_]} for k, ppi_ in semanas.items()]}}
    raw = {"series": {pkey: {k: DIESEL[k][5] for k in semanas}},
           "rotulos": {pkey: "Oleo Diesel S-10"},
           "regioes": {pkey: {k: list(DIESEL[k][:5]) for k in semanas}}}
    return d.build(ppi, raw, d.carregar_tributos(), subv)[0]["diesel"]["weeks"]


class TestSerieComSubvencao:
    def test_soma_a_subvencao_ao_preco_sem_tributo(self, subv):
        w = _build(subv, {"2026-12-07": 5.599476})[0]
        assert w["real"] == pytest.approx(3.7768 - 0.3515)
        assert w["real_sub"] == pytest.approx(3.7768 - 0.3515 + 2.12)
        assert w["gap_pct"] == pytest.approx(-38.83, abs=0.01)
        assert w["gap_sub_pct"] == pytest.approx(-0.97, abs=0.01)

    def test_nao_soma_em_semana_de_amostra_incompleta(self, subv):
        w = _build(subv, {"2026-07-13": 5.28, "2026-07-20": 5.61})
        assert "real_sub" in w[0]
        assert w[1]["amostra_atipica"] is True
        assert "real_sub" not in w[1]


class TestAlertas:
    @pytest.mark.parametrize("hoje, n", [("2027-01-08", 0), ("2027-01-09", 1), ("2027-02-07", 1)])
    def test_avisa_o_vencimento_da_portaria(self, subv, hoje, n):
        dados = {"diesel": {"label": "Diesel A S10"}}
        assert len(d.alertas_subvencao(dados, subv, date.fromisoformat(hoje))) == n

    def test_programa_encerrado_nao_gera_aviso(self, subv):
        dados = {"gasolina": {"label": "Gasolina A"}}
        assert d.alertas_subvencao(dados, subv, date(2027, 1, 10)) == []

    def test_avisa_quando_a_ultima_semana_e_incompleta(self):
        dados = {"diesel": {"label": "D", "weeks": [{"end": "2026-07-24", "amostra_atipica": True}]}}
        assert [a["codigo"] for a in d.alertas_amostra(dados)] == ["amostra_atipica"]


class TestEmail:
    LINHA = {"titulo": "Diesel A S10", "fim_def": "2026-12-11", "defasagem_pct": -38.83,
             "defasagem_ant": -40.77, "var": None, "fim_ppi": "2026-12-18",
             "estatistica": None, "subvencao": 2.12, "defasagem_sub_pct": -0.97,
             "amostra_atipica": False}

    def test_manchete_traz_a_defasagem_com_subvencao(self):
        import email_semanal as e
        texto = e.alertas([self.LINHA])[0]
        assert "38,8% abaixo" in texto
        assert "com a subvenção federal" in texto and "0,97" in texto

    def test_semana_de_amostra_incompleta_nao_vira_manchete(self):
        import email_semanal as e
        assert e.alertas([{**self.LINHA, "amostra_atipica": True}]) == []
