#!/usr/bin/env python3
"""
Checagens de sanidade do dado de entrada da ANP.

O pipeline confiava na fonte: o que a ANP publicasse entrava direto no painel.
Este modulo roda depois do build e compara o resultado com a execucao anterior
e com o que e plausivel, sinalizando o que precisa de olho humano.

E tambem onde a lista UNICA de alertas do projeto e montada: os alertas de
cobertura de aliquota nascem em defasagem.py e chegam aqui por parametro.
Nada aqui interrompe o pipeline. O resultado vai para docs/data/qualidade.json
e e consumido pelo dashboard e pelo e-mail semanal.

Niveis:
  erro   quebra de integridade -- serie que encolhe, valor impossivel,
         degrau com assinatura de aliquota errada, aliquota vencida
  aviso  algo fora do esperado que pode ser real -- variacao extrema,
         terminal que some, cobertura baixa, aliquota presumida
  info   comportamento normal que vale registrar -- ANP nao publicou
         semana nova, buraco conhecido na serie
"""

from __future__ import annotations

import json
from datetime import date, timedelta
from pathlib import Path
from statistics import median

from comum import (
    agora_br, contar, escrever_json, fmt_data, fmt_num, fmt_pct, hoje_br, media,
)

# limiares
VAR_AVISO = 20.0        # % de variacao semanal da media que merece aviso
VAR_ERRO = 60.0         # % que so pode ser erro de publicacao
DESVIO_TERMINAL = 15.0  # % de desvio de um terminal contra a media da semana
COBERTURA_MIN = 0.80    # fracao minima de terminais com dado na ultima semana
PRAZO_PUBLICACAO = 5    # dias que a ANP costuma levar para publicar a semana encerrada
JANELA_DEGRAU = 6       # semanas de cada lado na deteccao de degrau
RESIDUO_ACUSA = 0.5     # |salto + d_taxa| / |d_taxa| abaixo disso acusa erro
RESIDUO_INCONCLUSIVO = 2.0  # acima disso o mercado se moveu demais para concluir


class Alertas:
    def __init__(self):
        self.itens = []

    def add(self, nivel, codigo, produto, label, texto):
        self.itens.append({
            "nivel": nivel, "codigo": codigo,
            "produto": produto, "label": label, "texto": texto,
        })

    def erro(self, *a):
        self.add("erro", *a)

    def aviso(self, *a):
        self.add("aviso", *a)

    def info(self, *a):
        self.add("info", *a)

    def codigos(self, nivel=None):
        return [i["codigo"] for i in self.itens if nivel is None or i["nivel"] == nivel]


# --------------------------------------------------------------------------- #
# checagens sobre o PPI
# --------------------------------------------------------------------------- #
def checar_ppi(products: dict, anterior: dict | None, ach: Alertas,
               hoje: date | None = None) -> None:
    hoje = hoje or hoje_br()
    ant_prod = (anterior or {}).get("products", {})
    parados = []

    for key, p in products.items():
        label = p.get("label") or p.get("title") or key
        weeks = p.get("weeks", [])
        locs = p.get("locations", [])
        if not weeks:
            ach.erro("sem_semanas", key, label, f"{label}: nenhuma semana lida da planilha.")
            continue

        # --- integridade contra a execucao anterior ---------------------------
        ant = ant_prod.get(key)
        if ant:
            n_ant, n_now = len(ant.get("weeks", [])), len(weeks)
            if n_now < n_ant:
                ach.erro(
                    "serie_encolheu", key, label,
                    f"{label}: a série encolheu de {n_ant} para {n_now} semanas. "
                    f"A planilha da ANP pode ter sido republicada incompleta — "
                    f"conferir antes de aceitar este dado."
                )
            fim_ant = ant["weeks"][-1]["end"] if ant.get("weeks") else None
            if fim_ant and weeks[-1]["end"] < fim_ant:
                ach.erro(
                    "serie_retrocedeu", key, label,
                    f"{label}: a última semana retrocedeu de {fmt_data(fim_ant)} para "
                    f"{fmt_data(weeks[-1]['end'])}."
                )
            elif fim_ant and weeks[-1]["end"] == fim_ant:
                parados.append((label, fim_ant))
            n_loc_ant = len(ant.get("locations", []))
            if n_loc_ant and len(locs) < n_loc_ant:
                sumidos = sorted(set(ant.get("locations", [])) - set(locs))
                ach.aviso(
                    "terminal_sumiu", key, label,
                    f"{label}: {n_loc_ant - len(locs)} terminal(is) saíram da planilha"
                    + (f" ({', '.join(sumidos)})" if sumidos else "") + "."
                )

        # --- integridade interna ---------------------------------------------
        ends = [w["end"] for w in weeks]
        dup = sorted({e for e in ends if ends.count(e) > 1})
        if dup:
            ach.erro(
                "semana_duplicada", key, label,
                f"{label}: {'semana repetida' if len(dup) == 1 else 'semanas repetidas'} na série: "
                f"{', '.join(fmt_data(d) for d in dup[:5])}."
            )

        limite = hoje - timedelta(days=365)
        recentes = []
        for a, b in zip(weeks, weeks[1:]):
            fim = date.fromisoformat(b["end"])
            delta = (fim - date.fromisoformat(a["end"])).days
            if delta > 7 and fim >= limite:
                recentes.append((a["end"], b["end"], delta // 7))
        if recentes:
            ult = recentes[-1]
            ach.aviso(
                "buraco_calendario", key, label,
                f"{label}: {contar(len(recentes), 'intervalo')} sem publicação no último ano; "
                f"o mais recente entre {fmt_data(ult[0])} e {fmt_data(ult[1])} "
                f"({contar(ult[2], 'semana')} sem dado)."
            )

        negativos = sum(1 for w in weeks for v in w["v"] if v is not None and v <= 0)
        if negativos:
            ach.erro(
                "valor_nao_positivo", key, label,
                f"{label}: {contar(negativos, 'valor zerado ou negativo', 'valores zerados ou negativos')} na série."
            )

        # --- ultima semana ----------------------------------------------------
        last = weeks[-1]
        com_dado = sum(1 for v in last["v"] if v is not None)
        if locs and com_dado / len(locs) < COBERTURA_MIN:
            ach.aviso(
                "cobertura_baixa", key, label,
                f"{label}: só {com_dado} de {len(locs)} terminais têm dado na semana "
                f"de {fmt_data(last['end'])} ({com_dado / len(locs):.0%} de cobertura)."
            )

        med = media(last["v"])
        if med:
            fora = [(locs[i], v) for i, v in enumerate(last["v"])
                    if v is not None and i < len(locs)
                    and abs(v / med - 1) * 100 > DESVIO_TERMINAL]
            if fora:
                pior = max(fora, key=lambda x: abs(x[1] / med - 1))
                ach.aviso(
                    "terminal_fora_da_faixa", key, label,
                    f"{label}: {len(fora)} terminal(is) a mais de {DESVIO_TERMINAL:.0f}% "
                    f"da média na semana de {fmt_data(last['end'])}; o maior desvio é "
                    f"{pior[0]} ({fmt_pct((pior[1] / med - 1) * 100)})."
                )

        if len(weeks) > 1:
            ant_med = media(weeks[-2]["v"])
            if med and ant_med:
                var = (med / ant_med - 1) * 100
                if abs(var) >= VAR_ERRO:
                    ach.erro(
                        "variacao_impossivel", key, label,
                        f"{label}: PPI médio variou {fmt_pct(var)} em uma semana "
                        f"({fmt_num(ant_med, 4)} para {fmt_num(med, 4)}). Variação dessa ordem "
                        f"costuma ser erro de publicação, não mercado."
                    )
                elif abs(var) >= VAR_AVISO:
                    ach.aviso(
                        "variacao_extrema", key, label,
                        f"{label}: PPI médio variou {fmt_pct(var)} em uma semana "
                        f"({fmt_num(ant_med, 4)} para {fmt_num(med, 4)})."
                    )

    # A coleta e diaria e a planilha, semanal: sem o prazo, a nota "nao publicou
    # semana nova" saia em quase todo dia, inclusive antes de a semana seguinte
    # terminar (29/12/2026, com a semana de 25/12 publicada na vespera).
    fim = date.fromisoformat(parados[0][1]) if parados else None
    if fim and (hoje - fim).days > 7 + PRAZO_PUBLICACAO:
        quando = fmt_data(parados[0][1])
        seguinte = fmt_data((fim + timedelta(days=7)).isoformat())
        quais = "todos os produtos" if len(parados) == len(products) \
            else ", ".join(l for l, _ in parados)
        ach.info(
            "sem_semana_nova", None, None,
            f"A ANP não publicou semana nova desde {quando} ({quais}); "
            f"a seguinte terminou em {seguinte}. O painel segue mostrando a última semana disponível."
        )


# --------------------------------------------------------------------------- #
# degrau artificial na virada de aliquota
# --------------------------------------------------------------------------- #
def total_faixa(f: dict) -> float:
    return round(float(f["total"]) if "total" in f
                 else f.get("pis", 0) + f.get("cofins", 0) + f.get("cide", 0), 6)


def checar_degraus(out_dir: Path, ach: Alertas,
                   defas: dict | None = None, cfg: dict | None = None) -> list:
    """Procura a assinatura de aliquota errada na virada de faixa.

    Se aplicamos a aliquota nova quando a antiga ainda valia, o preco de
    realizacao reconstruido erra por exatamente a diferenca entre as duas, e a
    defasagem da um salto de -d_taxa na data do corte. O teste mede o quanto o
    salto observado se parece com esse valor:

        residuo = |salto + d_taxa|      razao = residuo / |d_taxa|

    Perto de zero, a assinatura bate e a aliquota provavelmente esta errada.
    Muito acima de 1, o mercado se moveu tanto no periodo que o teste nao
    consegue concluir nada -- e isso e dito, em vez de virar um falso positivo.
    E a unica conferencia disponivel para o QAV, que a Sintese nao cobre.

    defas e cfg podem ser injetados; sem eles, sao lidos do disco.
    """
    degraus = []
    if defas is None or cfg is None:
        try:
            with open(out_dir / "defasagem.json", encoding="utf-8") as fh:
                defas = json.load(fh)
            with open(Path(__file__).resolve().parent / "tributos.json",
                      encoding="utf-8") as fh:
                cfg = json.load(fh)
        except (FileNotFoundError, json.JSONDecodeError):
            return degraus

    por_produto = {}
    for f in cfg["faixas"]:
        por_produto.setdefault(f["produto"], []).append(f)
    for v in por_produto.values():
        v.sort(key=lambda x: x["de"])

    for key, faixas in por_produto.items():
        p = (defas.get("products") or {}).get(key)
        if not p or len(faixas) < 2:
            continue
        weeks = [w for w in p["weeks"] if not w.get("amostra_atipica")]
        label = p.get("label", key)

        for anterior, atual in zip(faixas, faixas[1:]):
            corte = atual["de"]
            d_taxa = total_faixa(atual) - total_faixa(anterior)
            if abs(d_taxa) < 1e-6:
                continue

            antes = [w["gap"] for w in weeks if w["end"] < corte][-JANELA_DEGRAU:]
            depois = [w["gap"] for w in weeks if w["end"] >= corte][:JANELA_DEGRAU]
            if len(antes) < 2 or len(depois) < 2:
                if atual.get("presumido"):
                    ach.aviso(
                        "aliquota_presumida", key, label,
                        f"{label}: a alíquota vigente desde {fmt_data(corte)} é presumida e "
                        f"ainda não há semanas suficientes depois do corte para o teste "
                        f"de continuidade rodar. Confirmar em fonte oficial."
                    )
                continue

            salto = median(depois) - median(antes)
            residuo = abs(salto + d_taxa)
            razao = residuo / abs(d_taxa)
            reg = {
                "produto": key, "label": label, "corte": corte,
                "taxa_antes": total_faixa(anterior), "taxa_depois": total_faixa(atual),
                "mudanca_taxa": round(d_taxa, 6),
                "salto_defasagem": round(salto, 6),
                "residuo": round(residuo, 6),
                "razao_residuo": round(razao, 3),
                "semanas_antes": len(antes), "semanas_depois": len(depois),
                "presumida": bool(atual.get("presumido")),
            }
            degraus.append(reg)

            if razao <= RESIDUO_ACUSA:
                ach.erro(
                    "degrau_aliquota", key, label,
                    f"{label}: na virada de alíquota de {fmt_data(corte)} a defasagem saltou "
                    f"{fmt_num(salto, 4)} R$, que é quase exatamente o oposto da mudança de "
                    f"alíquota ({fmt_num(d_taxa, 4)} R$). Essa é a assinatura de alíquota "
                    f"errada em scripts/tributos.json — resíduo de {fmt_num(residuo, 4)} R$, "
                    f"{razao:.0%} da mudança."
                )
            elif atual.get("presumido"):
                if razao >= RESIDUO_INCONCLUSIVO:
                    ach.aviso(
                        "aliquota_presumida", key, label,
                        f"{label}: a alíquota vigente desde {fmt_data(corte)} é presumida, não "
                        f"confirmada em fonte oficial. O teste de continuidade é "
                        f"inconclusivo: o preço se moveu {razao:.0f} vezes mais que a "
                        f"mudança de alíquota no período, então ele não confirma nem "
                        f"desmente a presunção."
                    )
                else:
                    ach.aviso(
                        "aliquota_presumida", key, label,
                        f"{label}: a alíquota vigente desde {fmt_data(corte)} é presumida, não "
                        f"confirmada em fonte oficial. O teste de continuidade não acusou "
                        f"a assinatura de erro (resíduo de {fmt_num(residuo, 4)} R$), o que "
                        f"sustenta a presunção sem confirmá-la."
                    )
    return degraus


# --------------------------------------------------------------------------- #
def run(products: dict, anterior: dict | None, out_dir: Path,
        externos=()) -> dict:
    """Monta a lista unica de alertas do projeto.

    `externos` recebe os alertas de cobertura de aliquota, que nascem em
    defasagem.py porque dependem das faixas de tributos.json. Eles chegam aqui
    no mesmo formato dos daqui e saem num unico lugar: antes havia dois
    sistemas paralelos -- `avisos_cobertura` em defasagem.json e `achados` em
    qualidade.json -- com schemas diferentes, dois paineis no dashboard e uma
    costura ad hoc no e-mail para juntar os dois.
    """
    ach = Alertas()
    checar_ppi(products, anterior, ach)
    degraus = checar_degraus(out_dir, ach)
    ach.itens.extend(externos)

    ordem = {"erro": 0, "aviso": 1, "info": 2}
    ach.itens.sort(key=lambda x: (ordem[x["nivel"]], x.get("produto") or ""))
    resumo = {n: sum(1 for i in ach.itens if i["nivel"] == n)
              for n in ("erro", "aviso", "info")}

    payload = {
        "generated_at": agora_br().isoformat(timespec="seconds"),
        "comparado_com": (anterior or {}).get("generated_at"),
        "limiares": {
            "variacao_aviso_pct": VAR_AVISO, "variacao_erro_pct": VAR_ERRO,
            "desvio_terminal_pct": DESVIO_TERMINAL,
            "cobertura_minima": COBERTURA_MIN,
            "residuo_acusa": RESIDUO_ACUSA,
        },
        "resumo": resumo,
        "alertas": ach.itens,
        "degraus": degraus,
    }
    escrever_json(out_dir / "qualidade.json", payload)

    print(f"[qualidade] {contar(resumo['erro'], 'erro')}, {contar(resumo['aviso'], 'aviso')}, "
          f"{resumo['info']} info")
    for i in ach.itens:
        if i["nivel"] != "info":
            print(f"[qualidade]   {i['nivel'].upper():<5} {i['texto']}")
    return payload
