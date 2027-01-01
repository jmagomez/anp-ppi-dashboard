"""Dado que some da fonte tem de virar aviso, e o aviso tem de durar.

Os tres casos eram mudos: serie truncada (o alerta sumia no dia seguinte),
produto renomeado na planilha de produtores e planilha de produtores parada.
"""
import copy
import json
from datetime import date
from pathlib import Path

import build_data as b
import comum
import defasagem as d
import pytest
import qualidade as q

NOMES = {"gasolina": "gasolina a comum", "diesel": "oleo diesel s-10",
         "qav": "querosene de aviacao", "glp": "gas liquefeito de petroleo"}


@pytest.fixture()
def publicado():
    raiz = Path(__file__).resolve().parents[1]
    return json.loads((raiz / "docs" / "data" / "ppi.json").read_text(encoding="utf-8"))


def _coleta(publicado, corta=0):
    novo = copy.deepcopy(publicado["products"])
    novo["gasolina"]["weeks"] = novo["gasolina"]["weeks"][corta:]
    return novo


def test_serie_truncada_nao_substitui_a_publicada_e_o_alerta_se_repete(publicado):
    for _dia in range(3):
        novo = _coleta(publicado, corta=200)
        alertas = b.preservar_encolhidas(novo, publicado)
        assert [(a["codigo"], a["produto"], a["nivel"]) for a in alertas] == [("serie_preservada", "gasolina", "erro")]
        assert novo["gasolina"] == publicado["products"]["gasolina"]
        publicado = {"products": novo}  # o que a execucao gravou vira a anterior


def test_serie_que_volta_no_tempo_tambem_e_preservada(publicado):
    novo = _coleta(publicado)
    novo["gasolina"]["weeks"] = novo["gasolina"]["weeks"][:-1]
    assert len(b.preservar_encolhidas(novo, publicado)) == 1


def test_serie_normal_e_encolhimento_aceito_passam(publicado, monkeypatch):
    assert b.preservar_encolhidas(_coleta(publicado), publicado) == []
    assert b.preservar_encolhidas(_coleta(publicado, corta=200), None) == []
    novo = _coleta(publicado, corta=200)
    monkeypatch.setitem(b.SERIES_ACEITAS, "gasolina", len(novo["gasolina"]["weeks"]))
    assert b.preservar_encolhidas(novo, publicado) == []
    assert len(novo["gasolina"]["weeks"]) < len(publicado["products"]["gasolina"]["weeks"])


def test_alerta_tem_o_schema_da_lista_unica(publicado, tmp_path):
    alertas = b.preservar_encolhidas(_coleta(publicado, corta=200), publicado)
    saida = q.run(publicado["products"], publicado, tmp_path, alertas)
    assert "serie_preservada" in [a["codigo"] for a in saida["alertas"]] and saida["resumo"]["erro"] == 1


def _defasagem(products, ate="9999", sem=()):
    series = {NOMES[k]: {comum.semana_chave(w["end"]): 3.0 for w in p["weeks"] if w["end"] <= ate}
              for k, p in products.items() if k not in sem}
    raw = {"series": series, "rotulos": {n: n for n in series}, "regioes": {}}
    data, checks = d.build(products, raw, d.carregar_tributos(), d.carregar_subvencoes())
    return d.alertas_ausencia(products, data, checks)


def _sexta_antes(publicado, semanas):
    return publicado["products"]["diesel"]["weeks"][-1 - semanas]["end"]


def test_produto_que_some_da_planilha_de_produtores_e_erro(publicado):
    assert [(a["codigo"], a["produto"]) for a in _defasagem(publicado["products"], sem=("diesel",))] \
        == [("defasagem_ausente", "diesel")]


def test_planilha_de_produtores_parada_avisa_e_o_atraso_normal_nao(publicado):
    products = publicado["products"]
    fins = [_sexta_antes(publicado, n) for n in (1, 2)]
    ultimo = date.fromisoformat(products["diesel"]["weeks"][-1]["end"])
    for fim in fins:
        if (ultimo - date.fromisoformat(fim)).days <= d.DEFASAGEM_ATRASO_DIAS:
            assert _defasagem(products, ate=fim) == []
    parada = _defasagem(products, ate=_sexta_antes(publicado, 8))
    assert parada and {a["codigo"] for a in parada} == {"defasagem_atrasada"}
