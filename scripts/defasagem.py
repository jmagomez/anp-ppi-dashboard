#!/usr/bin/env python3
"""
Defasagem PPI x preco de realizacao.

Preco interno: ANP, "Precos Medios Ponderados Semanais" praticados por
produtores e importadores de derivados de petroleo e biodiesel (serie semanal
a partir de 2013), coluna Brasil.

Compatibilizacao de base tributaria
-----------------------------------
O PPI da ANP e publicado sem tributos. A planilha de produtores inclui Cide,
PIS/Pasep e Cofins (exclui ICMS). Para comparar as duas series deduzimos os
tributos federais ad rem definidos em scripts/tributos.json.

A premissa e conferida a cada execucao contra os valores de REALIZACAO
publicados pela propria ANP na Sintese Semanal de Precos (ver a secao
validacao_sintese em docs/data/diagnostico.json). Semanas anteriores ao
inicio da serie de aliquotas ficam sem defasagem, em vez de receberem um
numero calculado sobre base desconhecida.

O QAV entra na serie: ao contrario do que este arquivo afirmava, seus tributos
federais TAMBEM sao ad rem -- o Decreto 5.059/2004, art. 2o, IV, fixa PIS/Pasep
em R$ 12,69/m3 e Cofins em R$ 58,51/m3 (R$ 0,0712/l somados), e o Decreto
5.060/2004 zera a Cide do querosene de aviacao. A diferenca em relacao aos
outros produtos e que a Sintese Semanal nao cobre QAV, entao nao ha valor de
realizacao publicado pela ANP para conferir a deducao; a checagem possivel e a
transicao de abril/2026, quando a aliquota foi a zero.

Saidas em docs/data/:
  defasagem.json     series pareadas PPI x realizacao + resumo da conferencia
  defasagem.csv      mesma coisa em formato longo
  diagnostico.json   rastro da extracao e validacao ponto a ponto

Os alertas de cobertura de aliquota nao sao publicados aqui: run() os devolve
e quem monta a lista unica do projeto e o qualidade.py.
"""

from __future__ import annotations

import json
import re
from datetime import date, timedelta
from pathlib import Path

import requests

import estatistica
from comum import (
    HEADERS, agora_br, as_number, contar, escrever_csv, escrever_json, fmt_data, fmt_num, hoje_br,
    norm, semana_chave, baixar,
)

PPIDP_URL = (
    "https://www.gov.br/anp/pt-br/assuntos/precos-e-defesa-da-concorrencia/"
    "precos/ppidp/precos-medios-ponderados-semanais-2013.xls"
)
PPIDP_PAGE = (
    "https://www.gov.br/anp/pt-br/assuntos/precos-e-defesa-da-concorrencia/"
    "precos/precos-de-produtores-e-importadores-de-derivados-de-petroleo-e-biodiesel"
)
# A ANP renomeou esta pagina: o endereco antigo (.../sintese-semanal-de-precos)
# passou a responder 404. O link e so referencia no JSON e no dashboard, entao a
# quebra nao derruba nada -- por isso ficou tempo no ar apontando para lugar
# nenhum. Agora `checar_links` confere o endereco a cada execucao.
SINTESE_PAGE = (
    "https://www.gov.br/anp/pt-br/assuntos/precos-e-defesa-da-concorrencia/"
    "precos/sintese-semanal-do-comportamento-dos-precos-dos-combustiveis"
)
# Indice de todas as edicoes, usado como alternativa se a pagina acima mudar
# de novo. Mais estavel porque nao carrega o nome da publicacao na URL.
SINTESE_FALLBACK = "https://www.gov.br/anp/pt-br/centrais-de-conteudo/publicacoes/sinteses"

# Antecedencia com que a expiracao de uma faixa de aliquota passa a ser avisada.
AVISO_VIGENCIA_DIAS = 45
# Prazo para reconferir a legislacao de cada produto na fonte primaria. Em 2026
# os decretos de combustiveis sairam a cada 30 dias, em media; 35 pega o proximo
# sem pedir conferencia toda semana.
RECONFERIR_DIAS = 35

# --- semanas em que a "media Brasil" da ANP nao representa o Brasil ---------
#
# Entre marco e agosto de 2026 a media nacional do diesel oscilou entre R$ 3,80
# e R$ 5,40 de uma semana para a outra, e a da gasolina fez o mesmo. Nao foi
# preco nem subvencao (a gasolina saltou em 04/05, antes de ter subvencao). Na
# semana de 20/07, Centro-Oeste, Sul e Sudeste estavam entre 3,75 e 3,93, o
# Nordeste em 5,55, e a media ponderada saiu 5,32: so fecha se o volume vendido
# a preco de Petrobras quase nao entrou na ponderacao. A propria planilha avisa
# que o dado e preliminar e sujeito a reprocessamento.
#
# Regra: a media nacional fica mais de 20% acima da regiao mais barata, na
# semana ou nas duas vizinhas de cada lado. De set/2023 a fev/2026 isso nunca
# aconteceu com diesel nem gasolina. As vizinhas entram porque em 30/03 as cinco
# regioes subiram juntas e a comparacao dentro da semana nao acusaria nada.
#
# So diesel e gasolina: no QAV e no GLP o preco regional varia por motivo real.
AMOSTRA_PRODUTOS = ("gasolina", "diesel")
AMOSTRA_LIMITE = 1.20
AMOSTRA_VIZINHAS = 2

# O QAV tem outra checagem. A Petrobras o reajusta no dia 1o de cada mes; fora da
# virada o preco quase nao anda: de set/2023 a 11/12/2026, em 103 pares de semanas
# sem dia 1o no meio, a maior variacao foi 4,4%. Na semana de 14 a 18/12/2026 foi
# 10,4%, com reajuste de so 0,8% no mes, e virou a maior defasagem da serie.
QAV_SALTO = 0.08

# A planilha de produtores sai cerca de dez dias depois do fim da semana: uma ou
# duas semanas atras do PPI e normal. Acima disso, ela parou.
DEFASAGEM_ATRASO_DIAS = 14

# As portarias da subvencao valem 30 dias; avisar com 15 da tempo de conferir.
AVISO_SUBVENCAO_DIAS = 15
COL_PRODUTO, COL_INI, COL_FIM, COL_BRASIL = 0, 1, 2, 8
COLS_REGIAO = range(3, 8)   # Norte, Nordeste, Centro-Oeste, Sul, Sudeste

# chave do PPI -> (regex do produto na planilha de produtores, fator de unidade)
MATCH = {
    "gasolina": (r"^gasolina a comum", 1.0),
    "diesel": (r"^oleo diesel s-?10", 1.0),
    "qav": (r"^querosene de aviacao", 1.0),
    "glp": (r"^gas liquefeito de petroleo", 13.0),
}

# Valores de REALIZACAO publicados pela ANP na Sintese Semanal de Precos,
# edicao 13/2026. Usados para conferir base tributaria e ordem de grandeza.
#
# LIMITE DESTA CONFERENCIA, dito aqui para nao ser esquecido: sao pontos fixos
# de marco de 2026. Ela e um teste de regressao contra um instante conhecido --
# pega aliquota errada e erro de pareamento -- e NAO uma validacao continua do
# dado mais recente. Para isso seria preciso ler a Sintese de cada semana, que
# a ANP publica so em PDF. O QAV nao aparece porque a Sintese nao o cobre.
#
# chave -> {segunda-feira da semana ISO: valor}
SINTESE_REF = {
    "gasolina": {"2026-02-23": 2.70, "2026-03-02": 2.85,
                 "2026-03-09": 2.68, "2026-03-16": 3.58},
    "diesel": {"2026-02-23": 3.59, "2026-03-02": 4.71,
               "2026-03-09": 5.36, "2026-03-16": 5.29},
    "glp": {"2026-02-23": 36.71, "2026-03-02": 39.03,
            "2026-03-09": 36.02, "2026-03-16": 35.91},
}
SINTESE_PPI_REF = {
    "gasolina": {"2026-03-16": 3.92},
    "diesel": {"2026-03-16": 6.01},
    "glp": {"2026-03-16": 48.02},
}
SINTESE_EDICAO = "13/2026"


# --------------------------------------------------------------------------- #
# tributos
# --------------------------------------------------------------------------- #
def carregar_tributos(path: Path | None = None) -> dict:
    path = path or Path(__file__).resolve().parent / "tributos.json"
    with open(path, encoding="utf-8") as fh:
        cfg = json.load(fh)
    faixas = {}
    for f in cfg["faixas"]:
        if "total" in f:
            total = round(float(f["total"]), 6)
        else:
            total = round(f.get("pis", 0) + f.get("cofins", 0) + f.get("cide", 0), 6)
        faixas.setdefault(f["produto"], []).append({
            "de": f["de"], "ate": f.get("ate"), "total": total,
            "fonte": f.get("fonte"), "presumido": bool(f.get("presumido")),
        })
    for v in faixas.values():
        v.sort(key=lambda x: x["de"])
    return {"inicio_serie": cfg["inicio_serie"], "faixas": faixas,
            "verificado_em": cfg.get("verificado_em", {})}


def carregar_subvencoes(path: Path | None = None) -> dict:
    """Subvencao por produto, no mesmo formato de carregar_tributos()."""
    path = path or Path(__file__).resolve().parent / "subvencoes.json"
    with open(path, encoding="utf-8") as fh:
        cfg = json.load(fh)
    faixas = {}
    for f in cfg["faixas"]:
        faixas.setdefault(f["produto"], []).append({
            "de": f["de"], "ate": f["ate"], "total": round(float(f["valor"]), 6),
            "fonte": f["fonte"],
        })
    for v in faixas.values():
        v.sort(key=lambda x: x["de"])
    return {"faixas": faixas, "inicio": cfg["inicio"], "verificado_em": cfg["verificado_em"]}


def subvencao(subv: dict, produto: str, semana_iso: str):
    """Subvencao da semana: valor, 0 antes da primeira, None se nao ha valor unico.

    O zero so vale ANTES do inicio do programa. Depois da ultima faixa devolve
    None: "nao sei se foi prorrogada" nao e "acabou".
    """
    faixas = subv["faixas"].get(produto)
    if not faixas:
        return None
    # Zero so se a semana INTEIRA e anterior ao programa. A semana em que ele
    # comeca no meio e mista, e deducao() devolve None para ela.
    domingo = date.fromisoformat(semana_iso).toordinal() + 6
    if domingo < date.fromisoformat(subv["inicio"][produto]).toordinal():
        return 0.0
    return deducao(subv, produto, semana_iso)


def alertas_subvencao(data: dict, subv: dict, hoje: date) -> list:
    """Avisa antes de a ultima faixa de subvencao vencer, e quando ja venceu."""
    avisos = []
    for key, faixas in subv["faixas"].items():
        # ate None = programa encerrado por ato: nao ha o que vencer.
        if key not in data or faixas[-1]["ate"] is None:
            continue
        rotulo, ate = data[key]["label"], faixas[-1]["ate"]
        faltam = (date.fromisoformat(ate) - hoje).days
        if faltam > AVISO_SUBVENCAO_DIAS:
            continue
        quando = f"vence em {fmt_data(ate)}" if faltam >= 0 else f"venceu em {fmt_data(ate)}"
        avisos.append({
            "codigo": "subvencao_a_vencer", "produto": key, "label": rotulo, "nivel": "aviso",
            "texto": (f"{rotulo}: a subvenção registrada {quando}. Sem prorrogação em "
                      f"scripts/subvencoes.json, a série com subvenção para nessa data; "
                      f"a série sem ela continua."),
        })
    return avisos


def alertas_amostra(data: dict) -> list:
    """Diz quando a ultima semana saiu de uma media nacional que nao fecha."""
    avisos = []
    for key, p in data.items():
        if p["weeks"] and p["weeks"][-1].get("amostra_atipica"):
            avisos.append({
                "codigo": "amostra_atipica", "produto": key, "label": p["label"],
                "nivel": "aviso",
                "texto": (f"{p['label']}: na semana encerrada em {fmt_data(p['weeks'][-1]['end'])} a média "
                          f"nacional da ANP está mais de {AMOSTRA_LIMITE - 1:.0%} acima da região "
                          f"mais barata, sinal de volume incompleto. Não leia a defasagem dessa "
                          f"semana como preço."),
            })
    return avisos


def alertas_salto_qav(data: dict) -> list:
    """Avisa quando o QAV salta no meio do mes, o que o reajuste mensal nao explica.

    So avisa: a causa nao e conhecida, entao o dado da ANP continua na serie.
    """
    p = data.get("qav")
    if not p or len(p["weeks"]) < 2:
        return []
    antes, atual = p["weeks"][-2], p["weeks"][-1]
    fim = date.fromisoformat(atual["end"])
    dia = date.fromisoformat(antes["end"]) - timedelta(days=4)
    while dia <= fim:
        if dia.day == 1:
            return []
        dia += timedelta(days=1)
    var = atual["real"] / antes["real"] - 1
    if abs(var) < QAV_SALTO:
        return []
    return [{
        "codigo": "salto_qav", "produto": "qav", "label": p["label"], "nivel": "aviso",
        "texto": (f"{p['label']}: o preço de realização {'subiu' if var > 0 else 'caiu'} "
                  f"{fmt_num(abs(var) * 100, 1)}% na semana encerrada em {fmt_data(atual['end'])}, no meio "
                  f"do mês. A Petrobras reajusta o QAV no dia 1º, então o reajuste não explica a "
                  f"variação: pode ser dado preliminar ou mudança em quem vendeu na semana. Leia "
                  f"a defasagem dessa semana com cautela."),
    }]


def alertas_ausencia(products: dict, data: dict, checks: dict) -> list:
    """Avisa quando um produto saiu da defasagem ou parou enquanto o PPI anda.

    Os dois casos eram mudos: produto renomeado na planilha sumia do painel, e
    planilha parada so deixava a ultima semana cada vez mais velha. A semana sem
    aliquota tem alerta proprio (`cobertura_parada`) e nao entra aqui.
    """
    avisos = []
    for key in MATCH:
        ppi = products.get(key)
        if not ppi or not ppi["weeks"]:
            continue
        rotulo = ppi["label"]
        if key not in data:
            avisos.append({
                "codigo": "defasagem_ausente", "produto": key, "label": rotulo, "nivel": "erro",
                "texto": (f"{rotulo}: sem defasagem nesta execução ({checks.get(key, {}).get('status', 'sem dado')}). "
                          f"O produto pode ter mudado de nome na planilha de produtores da ANP."),
            })
            continue
        if data[key].get("cobertura", {}).get("sem_faixa_recente"):
            continue
        fim_ppi, fim_def = ppi["weeks"][-1]["end"], data[key]["weeks"][-1]["end"]
        atraso = (date.fromisoformat(fim_ppi) - date.fromisoformat(fim_def)).days
        if atraso > DEFASAGEM_ATRASO_DIAS:
            avisos.append({
                "codigo": "defasagem_atrasada", "produto": key, "label": rotulo, "nivel": "aviso",
                "texto": (f"{rotulo}: a defasagem parou na semana encerrada em {fmt_data(fim_def)}, e o PPI já "
                          f"está em {fmt_data(fim_ppi)}. A planilha de produtores da ANP costuma sair cerca de "
                          f"dez dias depois do fim da semana; o atraso está em {atraso} dias."),
            })
    return avisos


def semanas_atipicas(brasil: dict, regioes: dict) -> set:
    """Semanas em que a media nacional nao e compativel com as regioes."""
    ordem = sorted(brasil)
    fora = set()
    for i, chave in enumerate(ordem):
        # Vizinhanca por DATA, nao por posicao: numa serie com semana faltando,
        # a linha ao lado pode ser de meses antes.
        dia = date.fromisoformat(chave).toordinal()
        viz = [c for c in ordem[max(0, i - AMOSTRA_VIZINHAS): i + AMOSTRA_VIZINHAS + 1]
               if abs(date.fromisoformat(c).toordinal() - dia) <= 7 * AMOSTRA_VIZINHAS]
        baratas = [min(regioes[c]) for c in viz if regioes.get(c)]
        if baratas and brasil[chave] > AMOSTRA_LIMITE * min(baratas):
            fora.add(chave)
    return fora


def checar_links() -> dict:
    """Confere os enderecos que o dashboard publica como fonte.

    O link da Sintese ficou apontando para uma pagina 404 sem que nada
    quebrasse, porque ele so e exibido. Uma checagem barata a cada execucao
    evita que a proxima mudanca de endereco passe despercebida do mesmo jeito.
    """
    res = {}
    for nome, url in (("sintese", SINTESE_PAGE),
                      ("sintese_fallback", SINTESE_FALLBACK),
                      ("ppidp", PPIDP_PAGE)):
        try:
            r = requests.head(url, headers=HEADERS, timeout=30, allow_redirects=True)
            if r.status_code >= 400:
                r = requests.get(url, headers=HEADERS, timeout=30)
            res[nome] = {"url": url, "status": r.status_code, "ok": r.status_code < 400}
        except Exception as exc:  # noqa: BLE001
            res[nome] = {"url": url, "status": None, "ok": False,
                         "erro": f"{type(exc).__name__}: {str(exc)[:120]}"}
        if not res[nome]["ok"]:
            print(f"[ppidp] AVISO: link de {nome} nao responde ({res[nome].get('status')}): {url}")
    return res


def validade_faixa(trib: dict, produto: str):
    """Data final da ultima faixa do produto, ou None se ela for aberta.

    Uma faixa com prazo (uma desoneracao temporaria, por exemplo) e uma bomba
    relogio silenciosa: passada a data, deducao() devolve None e as semanas
    somem do painel sem erro nenhum.
    """
    faixas = trib["faixas"].get(produto, [])
    return faixas[-1].get("ate") if faixas else None


def alertas_cobertura(data: dict, trib: dict, hoje: date) -> list:
    """Alertas sobre aliquotas: as que ja venceram e as que estao para vencer.

    Devolve no mesmo formato dos alertas de qualidade.py -- {nivel, codigo,
    produto, label, texto} -- porque o projeto tem UMA lista de alertas, e ela
    e montada la. Antes eram dois sistemas paralelos, com schemas diferentes,
    publicados em arquivos diferentes e renderizados em dois paineis separados
    do dashboard, para a mesma finalidade.
    """
    avisos = []
    for key, p in data.items():
        cob = p.get("cobertura", {})
        rotulo = p["label"]

        # 1. A serie parou: ha dado da ANP mais novo que a ultima semana
        # publicada, e ele nao entra por falta de aliquota.
        n_rec = cob.get("sem_faixa_recente", 0)
        if n_rec:
            avisos.append({
                "codigo": "cobertura_parada", "produto": key, "label": rotulo, "nivel": "erro",
                "texto": (f"{rotulo}: {contar(n_rec, 'semana')} com dado da ANP {'não entrou' if n_rec == 1 else 'não entraram'} na "
                          f"série por falta de alíquota em tributos.json "
                          f"({fmt_data(cob['recente_de'])} a {fmt_data(cob['recente_ate'])}). A defasagem "
                          f"parou em {fmt_data(p['weeks'][-1]['end'])} e só volta a andar quando "
                          f"o arquivo for atualizado."),
            })

        # 2. A vigencia da ultima faixa. Avaliada mesmo quando ja ha buraco --
        # antes ela ficava suprimida por um buraco historico e o alarme que
        # importava nunca saia.
        ate = cob.get("vigencia_ate")
        if ate:
            faltam = (date.fromisoformat(ate) - hoje).days
            if faltam < 0 and not n_rec:
                avisos.append({
                    "codigo": "cobertura_vencida", "produto": key, "label": rotulo, "nivel": "erro",
                    "texto": (f"{rotulo}: a alíquota vigente venceu em {fmt_data(ate)} e não há "
                              f"prorrogação em tributos.json. A série ainda está "
                              f"completa porque o dado da ANP não passou dessa data, "
                              f"mas a próxima semana publicada ficará de fora."),
                })
            elif 0 <= faltam <= AVISO_VIGENCIA_DIAS:
                avisos.append({
                    "codigo": "cobertura_a_vencer", "produto": key, "label": rotulo, "nivel": "aviso",
                    "texto": (f"{rotulo}: a alíquota vigente expira em {fmt_data(ate)}, "
                              f"{'hoje' if faltam == 0 else 'daqui a ' + contar(faltam, 'dia')}. Confirme se houve prorrogação antes "
                              f"que as semanas comecem a sair da série."),
                })

        # 3. Legislacao sem conferencia recente. A faixa aberta nunca vence, e
        # por isso o item 2 nao enxerga um decreto novo que a torne falsa.
        visto = trib.get("verificado_em", {}).get(key)
        if visto:
            idade = (hoje - date.fromisoformat(visto)).days
            if idade > RECONFERIR_DIAS:
                avisos.append({
                    "codigo": "aliquota_reconferir", "produto": key, "label": rotulo,
                    "nivel": "aviso",
                    "texto": (f"{rotulo}: a alíquota foi conferida na legislação pela "
                              f"última vez em {fmt_data(visto)}, há {idade} dias. Confira os "
                              f"Decretos 5.059 e 5.060/2004 no Planalto e atualize "
                              f"verificado_em em tributos.json."),
                })

        # 4. Buraco no meio da serie: informativo, nao alarme.
        interior = cob.get("sem_faixa", 0) - n_rec
        if interior > 0 and cob.get("de"):
            de, ate = fmt_data(cob["de"]), fmt_data(cob["ate"])
            quando = f"semana de {de}" if de == ate else f"{de} a {ate}"
            avisos.append({
                "codigo": "cobertura_buraco", "produto": key, "label": rotulo, "nivel": "info",
                "texto": (f"{rotulo}: {contar(interior, 'semana')} no meio da série {'fica' if interior == 1 else 'ficam'} de fora "
                          f"por não haver alíquota única no período ({quando}) — "
                          "exclusão deliberada, não falta de dado."),
            })
    return avisos


def deducao(trib: dict, produto: str, semana_iso: str):
    """Tributo federal ad rem vigente na semana, ou None se fora de cobertura."""
    for f in trib["faixas"].get(produto, []):
        if semana_iso >= f["de"] and (f["ate"] is None or semana_iso <= f["ate"]):
            return f["total"]
    return None


# --------------------------------------------------------------------------- #
# parsing
# --------------------------------------------------------------------------- #
def parse_ppidp(blob: bytes) -> tuple[dict, dict]:
    import xlrd

    wb = xlrd.open_workbook(file_contents=blob)
    ws = wb.sheet_by_index(0)
    datemode = wb.datemode

    def to_iso(v):
        n = as_number(v)
        if n is None or n < 20000:
            return None
        try:
            y, m, d, *_ = xlrd.xldate_as_tuple(n, datemode)
            return date(y, m, d).isoformat()
        except Exception:  # noqa: BLE001
            return None

    produtos: dict[str, dict[str, float]] = {}
    rotulos: dict[str, str] = {}
    regioes: dict[str, dict[str, list]] = {}

    for r in range(9, ws.nrows):
        raw = ws.cell_value(r, COL_PRODUTO)
        label = str(raw).strip() if raw is not None else ""
        if not label:
            continue
        key = norm(label)
        fim = to_iso(ws.cell_value(r, COL_FIM))
        if not fim:
            continue
        val = as_number(ws.cell_value(r, COL_BRASIL))
        if val is None:
            continue
        produtos.setdefault(key, {})[semana_chave(fim)] = val
        # "***" e regiao sem comercializacao: as_number devolve None e ela sai.
        por_regiao = [as_number(ws.cell_value(r, c)) for c in COLS_REGIAO if c < ws.ncols]
        regioes.setdefault(key, {})[semana_chave(fim)] = [v for v in por_regiao if v]
        rotulos.setdefault(key, label)

    return ({"series": produtos, "rotulos": rotulos, "regioes": regioes},
            {"linhas": ws.nrows, "produtos_encontrados": sorted(rotulos.values())})


def escolher(produtos: dict, pattern: str) -> str | None:
    rx = re.compile(pattern)
    hits = [k for k in produtos if rx.search(k)]
    return sorted(hits, key=len)[0] if hits else None


def build(products: dict, raw: dict, trib: dict,
          subv: dict | None = None) -> tuple[dict, dict]:
    series, rotulos = raw["series"], raw["rotulos"]
    out, checks = {}, {}
    inicio = trib["inicio_serie"]

    for key, (pattern, fator) in MATCH.items():
        ppi = products.get(key)
        if not ppi:
            continue
        pkey = escolher(series, pattern)
        if not pkey:
            checks[key] = {"status": "produto nao encontrado na planilha"}
            continue

        real = series[pkey]
        atipicas = (semanas_atipicas(real, raw.get("regioes", {}).get(pkey, {}))
                    if key in AMOSTRA_PRODUTOS else set())
        weeks, sem_cobertura, sem_faixa = [], 0, []

        for w in ppi["weeks"]:
            chave = semana_chave(w["end"])
            bruto = real.get(chave)
            if bruto is None:
                continue
            vals = [v for v in w["v"] if v is not None]
            if not vals:
                continue
            ppi_med = sum(vals) / len(vals)

            ded = deducao(trib, key, chave) if chave >= inicio else None
            if ded is None:
                sem_cobertura += 1
                # Semana com PPI e com preco de produtor, dentro do periodo da
                # serie, mas sem aliquota declarada: e o caso que precisa gritar.
                # Sem isso o produto simplesmente encolhe no grafico e ninguem
                # percebe que a vigencia de uma faixa venceu.
                if chave >= inicio:
                    sem_faixa.append(chave)
                continue

            r = (bruto - ded) * fator
            semana = {
                "end": w["end"],
                "label": w["label"],
                "ppi": round(ppi_med, 6),
                "real": round(r, 6),
                "bruto": round(bruto * fator, 6),
                "gap": round(r - ppi_med, 6),
                "gap_pct": round((r / ppi_med - 1) * 100, 4) if ppi_med else None,
            }
            if chave in atipicas:
                semana["amostra_atipica"] = True
            elif subv and key in subv["faixas"]:
                # So em semana de amostra integra: somar subvencao a uma media
                # sem a Petrobras daria uma receita que ninguem recebeu.
                sv = subvencao(subv, key, chave)
                if sv is not None:
                    rs = r + sv * fator
                    semana["subvencao"] = round(sv * fator, 6)
                    semana["real_sub"] = round(rs, 6)
                    semana["gap_sub"] = round(rs - ppi_med, 6)
                    semana["gap_sub_pct"] = (round((rs / ppi_med - 1) * 100, 4)
                                             if ppi_med else None)
            weeks.append(semana)

        weeks.sort(key=lambda x: x["end"])
        if not weeks:
            checks[key] = {"status": "sem semanas cobertas", "produto": rotulos[pkey]}
            continue

        # Buraco no meio da serie (a semana mista do QAV em abril/2026, por
        # exemplo) e uma exclusao deliberada e historica: nao adianta alertar
        # toda semana. O que precisa de alarme e o buraco NO FIM -- quando as
        # semanas mais recentes nao podem ser publicadas e a serie para de andar.
        ultima_pub = semana_chave(weeks[-1]["end"])
        recentes = [c for c in sem_faixa if c > ultima_pub]
        interior = [c for c in sem_faixa if c <= ultima_pub]
        cobertura = {"sem_faixa": len(sem_faixa), "sem_faixa_recente": len(recentes)}
        if interior:
            cobertura["de"] = min(interior)
            cobertura["ate"] = max(interior)
        if recentes:
            cobertura["recente_de"] = min(recentes)
            cobertura["recente_ate"] = max(recentes)
        vence = validade_faixa(trib, key)
        if vence:
            cobertura["vigencia_ate"] = vence

        out[key] = {
            "key": key,
            "label": ppi["label"],
            "unit": ppi["unit"],
            "fonte_realizacao": rotulos[pkey],
            "fator": fator,
            "cobertura": cobertura,
            "weeks": weeks,
        }
        last = weeks[-1]
        checks[key] = {
            "status": "ok",
            "produto": rotulos[pkey],
            "semanas": len(weeks),
            "semanas_sem_cobertura": sem_cobertura,
            "semanas_sem_faixa": len(sem_faixa),
            "semanas_amostra_atipica": sum(1 for w in weeks if w.get("amostra_atipica")),
            "cobertura": cobertura,
            "ultima": last["end"],
            "ppi": last["ppi"],
            "realizacao": last["real"],
            "defasagem_pct": last["gap_pct"],
        }

    return out, checks


def validar(data: dict, raw: dict, trib: dict) -> dict:
    """Confere contra os valores publicados pela ANP e mede o tributo implicito."""
    res = {}
    for key, refs in SINTESE_REF.items():
        pkey = escolher(raw["series"], MATCH[key][0]) if key in MATCH else None
        if not pkey:
            res[key] = {"status": "produto ausente"}
            continue
        fator = MATCH[key][1]
        itens = []
        for semana, esperado in sorted(refs.items()):
            bruto = raw["series"][pkey].get(semana)
            if bruto is None:
                itens.append({"semana": semana, "status": "semana ausente"})
                continue
            ded = deducao(trib, key, semana)
            calc = (bruto - (ded or 0)) * fator
            itens.append({
                "semana": semana,
                "anp": esperado,
                "calculado": round(calc, 4),
                "erro_pct": round((calc / esperado - 1) * 100, 2) if esperado else None,
                "tributo_aplicado": ded,
                "tributo_implicito": round(bruto - esperado / fator, 4),
            })
        ppi_chk = []
        p = data.get(key)
        if p:
            for semana, esperado in SINTESE_PPI_REF.get(key, {}).items():
                w = next((x for x in p["weeks"] if semana_chave(x["end"]) == semana), None)
                if w:
                    ppi_chk.append({
                        "semana": semana, "anp": esperado, "calculado": w["ppi"],
                        "erro_pct": round((w["ppi"] / esperado - 1) * 100, 2),
                    })
        res[key] = {"realizacao": itens, "ppi": ppi_chk}
    return res


def resumo_validacao(val: dict) -> dict:
    """Agrega a conferencia num punhado de numeros publicaveis.

    Existe porque o dashboard e o README traziam "erro maximo de 0,12%" como
    texto fixo. O numero estava certo no dia em que foi escrito e ninguem o
    recalculava -- uma afirmacao de verificacao que nao e reverificada envelhece
    mal e ninguem percebe. Agora o painel le daqui.

    Devolve tambem o que a conferencia NAO cobre, que e a parte que o texto
    fixo escondia: sao pontos de uma edicao especifica da Sintese, nao uma
    validacao da semana corrente.
    """
    erros, semanas, produtos, faltando = [], set(), set(), []
    for key, v in (val or {}).items():
        if not isinstance(v, dict) or "realizacao" not in v:
            faltando.append(key)
            continue
        houve = False
        for item in v.get("realizacao", []) + v.get("ppi", []):
            e = item.get("erro_pct")
            if isinstance(e, (int, float)):
                erros.append(abs(e))
                semanas.add(item["semana"])
                houve = True
            elif item.get("status"):
                faltando.append(f"{key}/{item['semana']}")
        if houve:
            produtos.add(key)

    return {
        "edicao_sintese": SINTESE_EDICAO,
        "n_pontos": len(erros),
        "erro_max_pct": round(max(erros), 2) if erros else None,
        "erro_medio_pct": round(sum(erros) / len(erros), 3) if erros else None,
        "produtos": sorted(produtos),
        "semana_de": min(semanas) if semanas else None,
        "semana_ate": max(semanas) if semanas else None,
        "sem_conferencia": sorted(set(MATCH) - produtos),
        "pontos_ausentes": faltando,
        "natureza": (
            "Teste de regressão contra pontos fixos da Síntese Semanal, não "
            "validação contínua da semana mais recente: a ANP publica a Síntese "
            "só em PDF."
        ),
    }


def write_outputs(data: dict, trib: dict, out_dir: Path, resumo: dict | None = None) -> None:
    payload = {
        "generated_at": agora_br().isoformat(timespec="seconds"),
        "source_file": PPIDP_URL,
        "source_page": PPIDP_PAGE,
        "sintese_page": SINTESE_PAGE,
        "sintese_fallback": SINTESE_FALLBACK,
        "inicio_serie": trib["inicio_serie"],
        "metodologia": (
            "Defasagem = preço de realização menos PPI, ambos sem tributos. "
            "O preço de realização é o preço médio ponderado semanal de produtores "
            "e importadores publicado pela ANP (coluna Brasil), do qual são "
            "deduzidos os tributos federais ad rem (PIS/Pasep, Cofins e Cide) "
            "listados em scripts/tributos.json. Valor negativo indica preço interno "
            "abaixo da paridade de importação."
        ),
        "order": [k for k in MATCH if k in data],
        "validacao": resumo,
        # Leitura historica: percentil, persistencia, media por janela e
        # meia-vida de reversao. E aritmetica sobre as semanas que ja estao
        # aqui -- nenhuma fonte nova --, e responde a pergunta que o numero da
        # semana sozinho nao responde: isto e muito ou pouco, e ha quanto
        # tempo. Ver scripts/estatistica.py.
        "products": estatistica.aplicar({"products": data})["products"],
    }
    # Os alertas saem daqui: eles iam para este arquivo E para o diagnostico,
    # byte a byte iguais, e ainda havia a lista de qualidade.json em paralelo.
    escrever_json(out_dir / "defasagem.json", payload)

    rows = [("produto", "unidade", "semana_fim", "ppi", "realizacao",
             "defasagem_abs", "defasagem_pct", "subvencao",
             "defasagem_com_subvencao_pct", "amostra")]
    for p in data.values():
        for w in p["weeks"]:
            rows.append((p["label"], p["unit"], w["end"],
                         f"{w['ppi']:.6f}", f"{w['real']:.6f}", f"{w['gap']:.6f}",
                         "" if w["gap_pct"] is None else f"{w['gap_pct']:.4f}",
                         "" if w.get("subvencao") is None else f"{w['subvencao']:.6f}",
                         "" if w.get("gap_sub_pct") is None else f"{w['gap_sub_pct']:.4f}",
                         "atipica" if w.get("amostra_atipica") else "ok"))
    escrever_csv(out_dir / "defasagem.csv", rows)


def run(products: dict, out_dir: Path) -> list:
    """Executado pelo build principal.

    Se algo falhar, grava o diagnostico e LEVANTA: quem publica o alerta de
    defasagem parada e o build_data. Ate 25/12/2026 a excecao morria aqui, a
    funcao devolvia lista vazia e a defasagem velha ficava no ar sem aviso.

    Devolve a lista de alertas de cobertura de aliquota, que quem publica e o
    qualidade.py. Escreve defasagem.json (serie + conferencia) e
    diagnostico.json (rastro da extracao, para quem for investigar).
    """
    diag = {"source_file": PPIDP_URL, "source_page": PPIDP_PAGE}
    alertas, falha = [], None
    try:
        trib = carregar_tributos()
        subv = carregar_subvencoes()
        print(f"[ppidp] baixando {PPIDP_URL}")
        blob = baixar(PPIDP_URL)
        print(f"[ppidp] {len(blob):,} bytes")

        raw, extracao = parse_ppidp(blob)
        diag.update(extracao)

        data, checks = build(products, raw, trib, subv)
        val = validar(data, raw, trib)
        resumo = resumo_validacao(val)

        diag["inicio_serie"] = trib["inicio_serie"]
        diag["checagens"] = checks
        # So o detalhe ponto a ponto fica aqui. O resumo agregado vai para
        # defasagem.json, que e quem o dashboard le -- publicar os dois era ter
        # a mesma informacao em dois arquivos, divergindo no dia em que um deles
        # deixasse de ser escrito.
        diag["validacao_sintese"] = val
        diag["links"] = checar_links()

        alertas = (alertas_cobertura(data, trib, hoje_br())
                   + alertas_ausencia(products, data, checks)
                   + alertas_subvencao(data, subv, hoje_br())
                   + alertas_amostra(data)
                   + alertas_salto_qav(data))
        for a in alertas:
            print(f"[ppidp] {a['nivel'].upper()}: {a['texto']}")

        if resumo["erro_max_pct"] is not None:
            print(f"[ppidp] conferencia: {resumo['n_pontos']} pontos da Sintese "
                  f"{resumo['edicao_sintese']}, erro maximo {resumo['erro_max_pct']:.2f}%"
                  + (f", sem conferencia para {', '.join(resumo['sem_conferencia'])}"
                     if resumo["sem_conferencia"] else ""))

        if data:
            write_outputs(data, trib, out_dir, resumo)
            for k, c in checks.items():
                if c.get("status") == "ok":
                    print(f"[ppidp] {k:<9} {c['semanas']:>4} semanas | ate {c['ultima']} "
                          f"| PPI {c['ppi']:.4f} vs realizacao {c['realizacao']:.4f} "
                          f"| defasagem {c['defasagem_pct']:+.2f}%")
                else:
                    print(f"[ppidp] {k:<9} {c['status']}")
        else:
            raise RuntimeError("nenhum produto pareado")
    except Exception as exc:  # noqa: BLE001
        falha = exc
        diag["error"] = f"{type(exc).__name__}: {exc}"
        print(f"[ppidp] ERRO: {diag['error']}")

    escrever_json(out_dir / "diagnostico.json", diag, ignorar=())
    if falha:
        raise falha
    return alertas
