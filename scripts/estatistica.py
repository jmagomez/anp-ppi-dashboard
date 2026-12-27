"""Leitura historica da defasagem: onde o numero de hoje esta na propria serie.

O painel e o e-mail diziam QUANTO a defasagem e nesta semana. Nao diziam se
esse quanto e grande ou pequeno para este produto, nem ha quanto tempo ele
dura, nem o que ja se acumulou. Sao tres perguntas diferentes, e as tres
mudam a leitura:

  - -36,9% parece muito, mas so vale alguma coisa contra a propria historia.
    Em 13/12/2026 esse numero estava no percentil 2,9 da serie da gasolina:
    so 2,9% das 170 semanas foram mais negativas.
  - a mesma defasagem por uma semana e por vinte e quatro sao fatos
    diferentes. Na mesma data, gasolina e diesel estavam na MAIOR sequencia
    negativa ja registrada, e nada na tela dizia isso.
  - uma semana e uma foto. A MEDIA da defasagem em 12 e em 52 semanas diz se
    a semana atual e episodio ou regime -- e e ela, nao a soma, que tem
    leitura. Ver `media_por_janela`.

Tudo aqui e funcao pura sobre a lista de semanas que `defasagem.build` ja
monta. Nenhuma fonte nova, nenhum IO, nenhuma dependencia alem da stdlib --
e por isso tudo e testavel offline, que e a regra do repositorio.

LIMITES, que a documentacao repete porque eles mudam a leitura:

  - a serie comeca em 2023-09-04. Percentil e recorde sao "da serie", e nao
    "da historia do setor". Tres anos de semanas nao cobrem um ciclo completo
    de preco de petroleo.
  - percentil e posicao, nao probabilidade. Dizer "percentil 3" nao e dizer
    que ha 3% de chance de algo; e dizer que 3% das semanas observadas foram
    mais negativas.
  - a meia-vida sai de uma AR(1) estimada por minimos quadrados na propria
    serie. Serve para ordem de grandeza ("semanas", nao "meses"), nao para
    projecao. Com coeficiente fora de (0, 1) ela nao existe, e devolvemos
    None em vez de um numero inventado.
"""
from __future__ import annotations

import math
import statistics as st

import comum

# Janelas de acumulacao, em semanas. 12 e um trimestre; 52, um ano.
JANELAS = (12, 52)

# Teto da meia-vida, em semanas. Uma serie quase com raiz unitaria devolve phi
# proximo de 1 e meia-vida enorme: uma tendencia linear de 40 pontos da
# phi = 0,9961 e 175,6 semanas. Esse numero nao e informacao -- a serie tem 170
# semanas no total, e dizer "metade do desvio some em 176 semanas" e dizer que
# nao reverte. Acima do teto devolvemos None, que e a leitura honesta.
MEIA_VIDA_MAX_SEMANAS = 104   # dois anos

# Abaixo/acima disto a semana e considerada extremo da serie, e o e-mail
# destaca. 5% dos dois lados: com 170 semanas sao ~8 de cada lado, raro o
# bastante para merecer manchete e frequente o bastante para nao virar
# alarme que nunca toca.
PERCENTIL_EXTREMO = 5.0


def _validos(semanas, campo="gap_pct"):
    """So as semanas com valor e com amostra integra.

    Semana sem par nas duas fontes nao e zero. E semana em que a media nacional
    da ANP saiu incompleta (ver AMOSTRA_LIMITE em defasagem.py) nao e
    observacao: contada, ela punha o diesel "acima da paridade" em junho de 2026
    e quebrava em pedacos uma sequencia que nunca foi interrompida.
    """
    return [w for w in semanas
            if w.get(campo) is not None and not w.get("amostra_atipica")]


def percentil(valores, alvo) -> float | None:
    """Fracao da serie estritamente abaixo de `alvo`, em porcentagem.

    Definicao deliberada: "quantas semanas foram MAIS negativas que esta".
    Usar <= colocaria a propria semana no numerador e deslocaria o resultado
    para cima quando ha empates -- e empate acontece, porque a ANP publica
    com poucas casas.
    """
    if not valores:
        return None
    menores = sum(1 for v in valores if v < alvo)
    return round(menores / len(valores) * 100, 1)


def z_score(valores, alvo) -> float | None:
    """Desvios-padrao entre `alvo` e a media da serie.

    Complementa o percentil: o percentil diz a posicao, o z diz a distancia.
    Numa serie com cauda, os dois discordam -- e e justamente essa discordancia
    que informa.
    """
    if len(valores) < 2:
        return None
    desvio = st.pstdev(valores)
    if desvio == 0:
        return None
    return round((alvo - st.fmean(valores)) / desvio, 2)


def persistencia(valores) -> dict:
    """Ha quantas semanas o sinal nao muda, e qual o recorde desse sinal.

    "Sinal" aqui e estar abaixo (negativo) ou acima (positivo) da paridade.
    Zero exato nao ocorre na pratica; se ocorrer, conta como positivo, que e
    a convencao de `>= 0` usada no resto do pipeline.
    """
    if not valores:
        return {"sinal": None, "semanas": 0, "recorde": 0, "e_recorde": False}
    negativo = valores[-1] < 0
    atual = 0
    for v in reversed(valores):
        if (v < 0) == negativo:
            atual += 1
        else:
            break
    recorde = corrente = 0
    for v in valores:
        if (v < 0) == negativo:
            corrente += 1
            recorde = max(recorde, corrente)
        else:
            corrente = 0
    return {
        "sinal": "abaixo" if negativo else "acima",
        "semanas": atual,
        "recorde": recorde,
        # A sequencia corrente e o recorde: a semana de hoje esta fazendo
        # historia, e e isso que vale manchete.
        "e_recorde": atual == recorde and atual > 1,
    }


def media_por_janela(semanas, janelas=JANELAS) -> dict:
    """Defasagem MEDIA por janela, na unidade do produto.

    Media, e nao soma. A primeira versao deste modulo publicava a soma das
    semanas e dava "-26,8231 R$/litro em 52 semanas" para a gasolina -- um
    numero sem leitura: somar um preco por litro ao longo do tempo nao produz
    um preco por litro. Em R$/13kg ficava pior ainda (-412).

    O acumulado EM DINHEIRO existe e e a pergunta certa para quem analisa a
    cadeia, mas ele e defasagem vezes VOLUME, e volume nao esta em nenhuma das
    duas planilhas que este pipeline le. Publicar a soma como se fosse esse
    acumulado seria inventar a conta pela metade.

    Janela incompleta e reportada com `semanas` menor que o pedido, em vez de
    ser preenchida com zero -- zero ali seria uma semana sem defasagem, que e
    uma afirmacao, e falsa.
    """
    com_gap = _validos(semanas, "gap")
    out = {}
    for n in janelas:
        trecho = com_gap[-n:]
        if not trecho:
            out[f"{n}s"] = {"semanas": 0, "media": None, "media_pct": None}
            continue
        pcts = [w["gap_pct"] for w in trecho if w.get("gap_pct") is not None]
        out[f"{n}s"] = {
            "semanas": len(trecho),
            "media": round(sum(w["gap"] for w in trecho) / len(trecho), 4),
            "media_pct": round(sum(pcts) / len(pcts), 2) if pcts else None,
        }
    return out


def meia_vida(valores) -> float | None:
    """Meia-vida da reversao a media, em semanas, por AR(1).

    Estima x_t - mu = phi * (x_{t-1} - mu) por minimos quadrados e devolve
    ln(0,5)/ln(phi). Le-se: quantas semanas para METADE do desvio atual
    desaparecer, se o comportamento passado continuar.

    Devolve None quando phi sai de (0, 1): phi >= 1 e serie sem reversao e
    phi <= 0 e alternancia, e nos dois casos "meia-vida" nao significa nada.
    Devolve None tambem acima de MEIA_VIDA_MAX_SEMANAS, porque phi proximo de
    1 produz um numero grande que diz exatamente "nao reverte" -- e e melhor
    dizer isso com None do que com 175,6.

    Melhor nao publicar numero do que publicar um que nao quer dizer o que o
    nome promete.
    """
    if len(valores) < 10:
        return None
    mu = st.fmean(valores)
    desvios = [v - mu for v in valores]
    x = desvios[:-1]
    y = desvios[1:]
    denom = sum(a * a for a in x)
    if denom == 0:
        return None
    phi = sum(a * b for a, b in zip(x, y)) / denom
    if not (0 < phi < 1):
        return None
    vida = math.log(0.5) / math.log(phi)
    if vida > MEIA_VIDA_MAX_SEMANAS:
        return None
    return round(vida, 1)


def resumir(produto: dict) -> dict | None:
    """Bloco de estatistica de um produto, pronto para o artefato.

    `produto` e o dicionario que `defasagem.build` monta: precisa de `weeks`
    com `gap` e `gap_pct`, e de `unit`.
    """
    semanas = _validos(produto.get("weeks") or [])
    if not semanas:
        return None
    pcts = [w["gap_pct"] for w in semanas]
    atual = pcts[-1]
    return {
        "semanas_na_serie": len(semanas),
        "inicio": semanas[0]["end"],
        "atual_pct": round(atual, 2),
        "percentil": percentil(pcts, atual),
        "z_score": z_score(pcts, atual),
        "minimo_pct": round(min(pcts), 2),
        "maximo_pct": round(max(pcts), 2),
        "mediana_pct": round(st.median(pcts), 2),
        "persistencia": persistencia(pcts),
        "media_por_janela": media_por_janela(semanas),
        "meia_vida_semanas": meia_vida(pcts),
        "extremo": _extremo(percentil(pcts, atual)),
    }


def _extremo(p) -> str | None:
    """Rotulo do extremo, ou None quando a semana e comum."""
    if p is None:
        return None
    if p <= PERCENTIL_EXTREMO:
        return "minimo"
    if p >= 100 - PERCENTIL_EXTREMO:
        return "maximo"
    return None


def aplicar(data: dict) -> dict:
    """Acrescenta `estatistica` a cada produto do artefato de defasagem.

    Nao remove nem renomeia nada: o contrato antigo continua valendo, e quem
    le o artefato sem conhecer este bloco nao quebra.
    """
    for p in (data.get("products") or {}).values():
        bloco = resumir(p)
        if bloco:
            p["estatistica"] = bloco
            # A frase vive no artefato, e nao no HTML nem no corpo do e-mail:
            # texto gerado do numero em um lugar so. Painel e e-mail imprimem
            # o que esta aqui em vez de reescrever a leitura cada um do seu
            # jeito -- e divergir quando um dos dois mudar.
            bloco["leitura"] = frase(p)
    return data


def frase(produto: dict) -> str | None:
    """Uma linha em portugues com a leitura historica, para e-mail e painel.

    Texto gerado do numero, nunca escrito a mao: afirmacao de verificacao que
    envelhece no HTML e o defeito que este conjunto de repositorios ja pagou
    uma vez.
    """
    e = produto.get("estatistica")
    if not e:
        return None
    pers = e["persistencia"]
    lado = "abaixo da paridade" if pers["sinal"] == "abaixo" else "acima da paridade"
    partes = [f"{comum.contar(pers['semanas'], 'semana seguida', 'semanas seguidas')} {lado}"]
    if pers["e_recorde"]:
        partes.append("a maior sequência da série")
    if e["percentil"] is not None:
        partes.append(f"percentil {e['percentil']:.0f} em {e['semanas_na_serie']} semanas")
    janela = e["media_por_janela"].get("52s") or {}
    if janela.get("media") is not None:
        unidade = produto.get("unit", "")
        casas = comum.casas_da_unidade(unidade)
        sinal = "+" if janela["media"] > 0 else ""
        partes.append(f"média de {sinal}{comum.fmt_num(janela['media'], casas)} "
                      f"{unidade} nas últimas {janela['semanas']} semanas")
    return "; ".join(partes) + "."
