"""O projeto tem UMA lista de alertas.

Havia dois sistemas paralelos: `avisos_cobertura`, nascido em defasagem.py e
publicado em defasagem.json, e `achados`, de qualidade.py, em qualidade.json.
Schemas diferentes, dois painéis no dashboard e uma costura ad hoc no e-mail
para juntar os dois. Estes testes impedem que voltem a divergir.
"""

from datetime import date

import defasagem as d
import qualidade as q

CHAVES = {"nivel", "codigo", "produto", "label", "texto"}
NIVEIS = {"erro", "aviso", "info"}


def trib_vencido():
    return {
        "inicio_serie": "2023-09-04",
        "faixas": {"qav": [{"de": "2023-09-04", "ate": "2026-07-31",
                            "total": 0.0712, "presumido": False}]},
    }


def produto_com_cobertura(**cob):
    base = {"sem_faixa": 0, "sem_faixa_recente": 0, "vigencia_ate": "2026-07-31"}
    base.update(cob)
    return {"qav": {"label": "QAV", "cobertura": base,
                    "weeks": [{"end": "2026-07-31", "gap": -1.0}]}}


class TestSchemaUnico:
    def test_alertas_de_cobertura_usam_o_schema_comum(self):
        alertas = d.alertas_cobertura(produto_com_cobertura(), trib_vencido(),
                                      date(2026, 10, 18))
        assert alertas, "vigencia vencida deveria alertar"
        for a in alertas:
            assert set(a) == CHAVES, a
            assert a["nivel"] in NIVEIS

    def test_alertas_de_qualidade_usam_o_schema_comum(self):
        ach = q.Alertas()
        ach.erro("codigo_x", "gasolina", "Gasolina A", "texto")
        ach.info("codigo_y", None, None, "texto")
        for a in ach.itens:
            assert set(a) == CHAVES, a
            assert a["nivel"] in NIVEIS

    def test_os_dois_se_misturam_sem_traducao(self):
        # É o ponto todo: qualidade.run() concatena as duas listas e ordena
        # por nível. Sem schema igual, isso exigiria um adaptador.
        externos = d.alertas_cobertura(produto_com_cobertura(), trib_vencido(),
                                       date(2026, 10, 18))
        ach = q.Alertas()
        ach.aviso("interno", "glp", "GLP", "texto")
        juntos = ach.itens + externos
        assert all(set(a) == CHAVES for a in juntos)
        ordem = {"erro": 0, "aviso": 1, "info": 2}
        juntos.sort(key=lambda x: (ordem[x["nivel"]], x.get("produto") or ""))
        assert [a["nivel"] for a in juntos] == sorted(
            [a["nivel"] for a in juntos], key=lambda n: ordem[n])


class TestCoberturaDeAliquota:
    def test_vigencia_vencida_e_erro(self):
        a = d.alertas_cobertura(produto_com_cobertura(), trib_vencido(),
                                date(2026, 10, 18))
        assert any(x["codigo"] == "cobertura_vencida" and x["nivel"] == "erro" for x in a)

    def test_vigencia_proxima_do_fim_e_aviso(self):
        a = d.alertas_cobertura(produto_com_cobertura(), trib_vencido(),
                                date(2026, 7, 20))
        assert any(x["codigo"] == "cobertura_a_vencer" and x["nivel"] == "aviso" for x in a)

    def test_serie_parada_por_falta_de_aliquota_e_erro(self):
        prod = produto_com_cobertura(sem_faixa=3, sem_faixa_recente=3,
                                     recente_de="2026-08-03", recente_ate="2026-08-17")
        a = d.alertas_cobertura(prod, trib_vencido(), date(2026, 8, 20))
        assert any(x["codigo"] == "cobertura_parada" and x["nivel"] == "erro" for x in a)

    def test_buraco_historico_e_so_info(self):
        # Exclusão deliberada (semana mista do QAV em abril/2026): não é alarme.
        prod = produto_com_cobertura(sem_faixa=1, sem_faixa_recente=0,
                                     de="2026-04-06", ate="2026-04-06",
                                     vigencia_ate=None)
        a = d.alertas_cobertura(prod, trib_vencido(), date(2026, 10, 18))
        assert [x["nivel"] for x in a] == ["info"]
        assert a[0]["codigo"] == "cobertura_buraco"


class TestSaltoDoQav:
    """14 a 18/12/2026: realizacao de 6,41 para 7,08 no meio do mes, com a Petrobras
    tendo reajustado so 0,8% em 01/12. Virou a maior defasagem da serie sem ressalva."""

    @staticmethod
    def dados(*semanas):
        return {"qav": {"label": "QAV", "weeks": [{"end": e, "real": r} for e, r in semanas]}}

    def test_salto_no_meio_do_mes_avisa(self):
        a = d.alertas_salto_qav(self.dados(("2026-12-11", 6.41322), ("2026-12-18", 7.08065)))
        assert [set(x) for x in a] == [CHAVES] and a[0]["nivel"] == "aviso"
        assert "subiu 10,4%" in a[0]["texto"] and "18/12/2026" in a[0]["texto"]

    def test_reajuste_na_virada_do_mes_nao_avisa(self):
        # 01/09/2026 caiu na semana; 01/05/2026, na sexta da semana anterior.
        for par in ((("2026-08-28", 4.93434), ("2026-09-04", 5.52534)),
                    (("2026-05-01", 5.99495), ("2026-05-08", 6.65412))):
            assert d.alertas_salto_qav(self.dados(*par)) == []

    def test_variacao_normal_e_falta_de_dado_nao_avisam(self):
        assert d.alertas_salto_qav(self.dados(("2025-01-24", 4.0), ("2025-01-31", 4.176))) == []
        assert d.alertas_salto_qav(self.dados(("2026-12-18", 7.0))) == []
        assert d.alertas_salto_qav({}) == []


def test_texto_do_leitor_nao_usa_plural_entre_parenteses():
    """"5 dia(s)" e texto de programador; `comum.contar` escolhe a forma."""
    import re
    from pathlib import Path

    from comum import contar
    assert (contar(1, "dia"), contar(5, "dia"), contar(2, "valor", "valores")) == ("1 dia", "5 dias", "2 valores")
    raiz = Path(__file__).resolve().parents[1]
    for rel in ("scripts/qualidade.py", "scripts/defasagem.py", "scripts/estatistica.py",
                "scripts/email_semanal.py", "docs/index.html"):
        achado = re.search(r"\b(erro|aviso|nota|dia|semana|intervalo|valor)\((s|es)\)",
                           (raiz / rel).read_text(encoding="utf-8"))
        assert not achado, f"{rel}: {achado}"
