"""Validacao do proprio scripts/tributos.json.

Este arquivo e editado a mao sempre que a legislacao muda. Um erro aqui nao
levanta excecao nem aparece no painel: apenas troca a aliquota de um periodo
inteiro, e a defasagem sai errada com aparencia de certa. Estes testes rodam
contra o arquivo de verdade, nao contra um exemplo.
"""

import json
from datetime import date
from pathlib import Path

import pytest

import defasagem as d

CAMINHO = Path(__file__).resolve().parents[1] / "scripts" / "tributos.json"


@pytest.fixture(scope="module")
def cfg():
    with open(CAMINHO, encoding="utf-8") as fh:
        return json.load(fh)


@pytest.fixture(scope="module")
def por_produto(cfg):
    agrupado = {}
    for f in cfg["faixas"]:
        agrupado.setdefault(f["produto"], []).append(f)
    for v in agrupado.values():
        v.sort(key=lambda x: x["de"])
    return agrupado


class TestEstrutura:
    def test_inicio_serie_e_data_valida(self, cfg):
        date.fromisoformat(cfg["inicio_serie"])

    def test_toda_faixa_tem_produto_data_e_fonte(self, cfg):
        for f in cfg["faixas"]:
            assert f.get("produto"), f
            assert f.get("de"), f
            # Sem fonte, ninguem consegue auditar de onde veio o numero.
            assert f.get("fonte"), f

    def test_datas_sao_iso_e_coerentes(self, cfg):
        for f in cfg["faixas"]:
            de = date.fromisoformat(f["de"])
            if f.get("ate"):
                assert date.fromisoformat(f["ate"]) >= de, f

    def test_valor_declarado_e_nao_negativo(self, cfg):
        for f in cfg["faixas"]:
            tem_total = "total" in f
            tem_partes = any(k in f for k in ("pis", "cofins", "cide"))
            assert tem_total or tem_partes, f
            valor = (float(f["total"]) if tem_total
                     else f.get("pis", 0) + f.get("cofins", 0) + f.get("cide", 0))
            assert valor >= 0, f

    def test_produtos_sao_os_que_o_pipeline_conhece(self, por_produto):
        assert set(por_produto) <= set(d.MATCH)


class TestVigencias:
    def test_faixas_do_mesmo_produto_nao_se_sobrepoem(self, por_produto):
        # Sobreposicao e o erro mais perigoso: deducao() devolve a primeira
        # faixa que casa, entao a segunda vira letra morta sem aviso nenhum.
        for produto, faixas in por_produto.items():
            for anterior, atual in zip(faixas, faixas[1:]):
                assert anterior.get("ate"), (
                    f"{produto}: faixa iniciada em {anterior['de']} nao tem fim "
                    f"mas nao e a ultima")
                assert anterior["ate"] < atual["de"], (
                    f"{produto}: faixa de {anterior['de']} vai ate {anterior['ate']} "
                    f"e a seguinte comeca em {atual['de']}")

    def test_so_a_ultima_faixa_pode_ser_aberta(self, por_produto):
        for produto, faixas in por_produto.items():
            for f in faixas[:-1]:
                assert f.get("ate") is not None, f"{produto}: {f['de']}"

    def test_cobertura_comeca_no_inicio_da_serie(self, cfg, por_produto):
        inicio = cfg["inicio_serie"]
        for produto, faixas in por_produto.items():
            # O QAV so passa a ser calculado depois; os demais tem de cobrir
            # a serie inteira desde o inicio declarado.
            assert faixas[0]["de"] <= inicio or produto == "qav", (
                f"{produto}: primeira faixa comeca em {faixas[0]['de']}, "
                f"depois do inicio da serie {inicio}")


class TestPresuncao:
    def test_faixa_presumida_explica_a_presuncao(self, cfg):
        # Um numero presumido sem justificativa escrita e indistinguivel de um
        # numero conferido depois de alguns meses.
        for f in cfg["faixas"]:
            if f.get("presumido"):
                texto = " ".join(str(f.get(k, "")) for k in ("_obs", "_atencao", "fonte"))
                assert len(texto.strip()) > 60, f

    def test_carregar_tributos_preserva_a_marca(self):
        trib = d.carregar_tributos(CAMINHO)
        for faixas in trib["faixas"].values():
            for f in faixas:
                assert isinstance(f["presumido"], bool)


class TestConsistenciaComOCodigo:
    def test_deducao_cobre_toda_semana_da_serie_ate_hoje(self, cfg):
        """Nao pode haver semana sem aliquota entre o inicio e hoje.

        Excecoes conhecidas e deliberadas: as semanas mistas do QAV (abril/2026,
        desoneracao numa quarta-feira) e da gasolina (setembro/2026, reducao
        numa quinta-feira). Qualquer outro buraco
        significa que uma vigencia venceu sem prorrogacao -- o produto some do
        grafico e este teste e o que avisa antes de chegar ao painel.
        """
        trib = d.carregar_tributos(CAMINHO)
        buracos = {}
        for produto in trib["faixas"]:
            inicio = date.fromisoformat(trib["faixas"][produto][0]["de"])
            semana = inicio
            hoje = date.today()
            faltando = []
            while semana <= hoje:
                if d.deducao(trib, produto, semana.isoformat()) is None:
                    faltando.append(semana.isoformat())
                semana = date.fromordinal(semana.toordinal() + 7)
            if faltando:
                buracos[produto] = faltando
        mistas = {"qav": ["2026-04-06"], "gasolina": ["2026-09-07"]}
        assert buracos == mistas, buracos


class TestGasolina2026:
    """Os valores dos decretos, um por regime. Ate 23/12/2026 o pipeline
    deduzia R$ 0,8925/l em todas estas semanas."""

    @pytest.mark.parametrize("semana, esperado", [
        ("2026-08-31", 0.8925),
        ("2026-09-07", None),
        ("2026-09-14", 0.26),
        ("2026-10-05", 0.26),
        ("2026-10-12", 0.0),
        ("2026-12-28", 0.0),
        ("2027-01-04", 0.10002),  # Decreto 13.226/2026
        ("2027-01-25", 0.10002),
        ("2027-02-01", None),
    ])
    def test_deducao_por_semana(self, semana, esperado):
        valor = d.deducao(d.carregar_tributos(CAMINHO), "gasolina", semana)
        assert valor == (None if esperado is None else pytest.approx(esperado))


class TestCbs2027:
    """A CBS substitui PIS/Cofins em 01/03/2027, uma segunda-feira. Ate 29/12/2026
    as faixas de QAV e GLP eram abertas e entrariam em marco com o imposto antigo,
    sem aviso; as de gasolina e diesel ja tinham fim."""

    def test_nenhuma_faixa_antiga_atravessa_o_inicio_da_cbs(self, cfg):
        for f in cfg["faixas"]:
            if f.get("ate") is None or f["ate"] >= "2027-03-01":
                assert "CBS" in f["fonte"], f

    @pytest.mark.parametrize("produto, esperado", [("qav", 0.0712), ("glp", 0.0)])
    def test_ultima_semana_do_regime_antigo_continua_coberta(self, produto, esperado):
        valor = d.deducao(d.carregar_tributos(CAMINHO), produto, "2027-02-22")
        assert valor == pytest.approx(esperado)


class TestReconferencia:
    def test_todo_produto_declara_quando_foi_conferido(self, cfg, por_produto):
        assert set(cfg["verificado_em"]) == set(por_produto)
        for v in cfg["verificado_em"].values():
            date.fromisoformat(v)

    @pytest.mark.parametrize("dias, avisa", [(d.RECONFERIR_DIAS, False),
                                             (d.RECONFERIR_DIAS + 1, True)])
    def test_avisa_so_depois_do_prazo(self, dias, avisa):
        visto = date(2026, 1, 1)
        trib = {"faixas": {}, "verificado_em": {"glp": visto.isoformat()}}
        dados = {"glp": {"label": "GLP", "cobertura": {}, "weeks": [{"end": "2026-01-02"}]}}
        hoje = date.fromordinal(visto.toordinal() + dias)
        codigos = [a["codigo"] for a in d.alertas_cobertura(dados, trib, hoje)]
        assert ("aliquota_reconferir" in codigos) is avisa
