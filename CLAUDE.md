# Instruções para quem mexe no código

O `README.md` explica **o produto**: o que é o PPI, por que a defasagem dá trabalho,
a metodologia e os limites dos números. Não repita nada disso aqui.

Este arquivo é a outra metade: **o fluxo do processo, os invariantes e as armadilhas**.
Leia antes de alterar qualquer coisa em `scripts/`.

---

## O fluxo, de ponta a ponta

Um único ponto de entrada. `build_data.py` é o orquestrador e também o parser do PPI.

```
GitHub Actions (atualizar-ppi.yml)
   │
   └─► scripts/build_data.py
         │
         │  1. baixa ppi.xlsx da ANP, parseia as 4 abas semanais
         │     grava: ppi.json, meta.json, ppi_long.csv
         │
         ├─► defasagem.run(products, out_dir)  ──► devolve lista de alertas
         │     baixa a planilha de produtores (.xls, via xlrd)
         │     deduz tributos de tributos.json, pareia por semana ISO
         │     confere contra pontos fixos da Síntese Semanal
         │     estatistica.aplicar(): percentil, z, persistência, média por
         │        janela, meia-vida e a frase de leitura, por produto
         │     grava: defasagem.json, defasagem.csv, diagnostico.json
         │
         └─► qualidade.run(products, anterior, out_dir, alertas_da_defasagem)
               compara com a execução anterior, checa plausibilidade
               detecta degrau artificial na virada de alíquota
               grava: qualidade.json  ◄── a lista ÚNICA de alertas do projeto

GitHub Pages serve docs/ ──► docs/index.html lê os .json em runtime
scripts/email_semanal.py  ──► só no cron de segunda e no disparo manual
```

**Quem escreve o quê** — nenhum dado aparece em dois arquivos:

| arquivo | conteúdo | quem lê |
|---|---|---|
| `ppi.json` | série completa do PPI | dashboard |
| `defasagem.json` | série pareada + resumo da conferência + bloco `estatistica` por produto | dashboard, e-mail |
| `qualidade.json` | **todos** os alertas + degraus | dashboard, e-mail |
| `diagnostico.json` | rastro da extração, validação ponto a ponto, links | humano investigando |
| `meta.json` | metadados enxutos | testes |
| `coleta.json` | **só existe quando a coleta está falhando** | dashboard, humano |
| `ppi_long.csv`, `defasagem.csv` | download do usuário | ninguém no código |

---

## Invariantes

Quebrar qualquer um destes produz número errado com cara de certo. São os que o
projeto já quebrou alguma vez.

0. **A leitura histórica é gerada do número, nunca escrita à mão.** `estatistica.frase()`
   monta a sentença e `aplicar()` a grava em `estatistica.leitura` dentro do artefato.
   Painel e e-mail **imprimem** esse texto; não o reescrevem. Afirmação sobre a série
   digitada no HTML ou no corpo do e-mail envelhece em silêncio — este conjunto de
   repositórios já pagou esse defeito uma vez. A camada também não coleta nada: é
   aritmética sobre as semanas que já estão no artefato, e por isso não pode inventar
   dado, só interpretá-lo errado.

1. **Nunca publicar sobre base tributária desconhecida.** Se não há faixa vigente em
   `tributos.json` para a semana, `deducao()` devolve `None` e a semana fica **fora**
   da série. Não invente tributo zero por omissão.

2. **PPI e realização quase nunca são da mesma semana.** O PPI sai poucos dias depois
   do fim da semana; a planilha de produtores, cerca de dez dias. Todo lugar que mostra
   os dois **carimba a semana de cada um**. Nunca apresente os dois sob um rótulo só.

3. **O pareamento é pela segunda-feira da semana ISO** (`comum.semana_chave`). As duas
   fontes fecham a semana em dias diferentes. Comparar as datas finais diretamente
   desloca as séries em uma semana, silenciosamente.

4. **Uma lista de alertas, um schema:** `{nivel, codigo, produto, label, texto}`,
   `nivel ∈ {erro, aviso, info}`, publicada em `qualidade.json`. Alertas nascidos em
   `defasagem.py` são **devolvidos**, não publicados por lá.

5. **Escrita é idempotente** (`comum.escrever_json` / `escrever_csv`). Arquivo cujo
   conteúdo não mudou não é tocado, e `generated_at` passa a significar *quando este
   dado foi gerado*. Sem isso o pipeline diário gerava um commit por dia sem dado novo.

6. **Afirmação de verificação é recalculada, nunca escrita à mão.** O erro da conferência
   vem de `defasagem.json → validacao`. Já houve um "erro máximo de 0,12%" fixo no HTML.

7. **Nível `info` não vai para o e-mail.** São fatos permanentes da série; repetidos toda
   semana, ensinam o leitor a ignorar a seção de avisos.

8. **"Não consegui coletar" não é "coletei e o dado está errado".** Erro de rede e
   HTTP 5xx viram `comum.FonteIndisponivel`: o painel segue com o dado que tem,
   `coleta.json` registra desde quando, e entra o alerta `fonte_indisponivel`.
   HTTP 4xx e arquivo truncado continuam derrubando na hora, **sem retry** — 404 é
   arquivo que mudou de lugar e 403 é bloqueio declarado, e os dois precisam de
   gente, não de paciência. A severidade escala: 1 ou 2 dias é `aviso` e o job
   termina verde; do terceiro em diante é `erro` e o job fica vermelho. Alarme que
   toca todo dia sem exigir ação ensina a ignorar o alarme, e o próximo — que
   exigir — vai parecer igual aos anteriores. A conta é de **dias**, não de execuções:
   todo merge em `scripts/` dispara uma coleta. E vale para as **duas** planilhas:
   `defasagem.run()` levanta quando a de produtores falha, e `build_data.py` publica
   `defasagem_indisponivel` ou `defasagem_falhou`. Engolir a exceção ali deixava a
   defasagem velha no ar sem aviso.

9. **Série que encolhe não substitui a publicada.** `build_data.preservar_encolhidas()`
   mantém a série maior e publica `serie_preservada` a cada execução. Gravar a truncada
   fazia o alerta durar um dia: na coleta seguinte ela já era a "anterior" e a comparação
   batia. Encolhimento conferido na ANP se aceita em `SERIES_ACEITAS`.

---

## Workflows

| arquivo | o que faz | quando roda | escreve no repo |
|---|---|---|---|
| `ci.yml` | lint, testes e teste de fumaça do painel | push, pull request, manual | não (`contents: read`) |
| `atualizar-ppi.yml` | coleta o PPI, reconstrói o painel e commita | `0 23 * * 1` (20h BRT de segunda) e retentativa `0 11 * * *`; push em `scripts/`; manual | **sim** |
| `sincronizar-convencoes.yml` | traz o `CONVENCOES-COMUNS.md` canônico | `17 8 * * 1`; manual | **sim** (via PR) |
| `pages-build-deployment` | publicação do Pages, gerida pelo GitHub | push na `main` | não |

A segunda agenda do `atualizar-ppi.yml` é retentativa diária, não uma segunda
coleta: a ANP publica na segunda, e quando o arquivo não aparece a rodada
degrada com aviso em vez de falhar. Quem decide erro contra aviso é o
`coleta.json`, pela insistência da falha.

## Antes de commitar

```bash
pip install -r requirements.txt pytest ruff
pytest tests -q                       # 221 testes, todos offline
ruff check --select E9,F scripts tests smoke
```

O CI roda exatamente isso, e mais um job separado com o **teste de fumaça do painel**:

```bash
pip install pytest playwright && playwright install chromium
pytest smoke -q                       # 10 testes, precisam de navegador
```

**`smoke/` fica fora de `tests/` de propósito.** A suíte de `tests/` é offline e roda em
segundos, e essa propriedade é invariante: quem só vai mexer no parser não precisa de
Chromium instalado. Sem o navegador, `pytest smoke` **pula** com a receita de instalação
em vez de falhar.

---

## Armadilhas (todas já custaram tempo)

- **Somar R$/litro ao longo de semanas não dá dinheiro nenhum.** A primeira versão de
  `estatistica.py` publicava a soma da defasagem em 52 semanas: `-26,8231 R$/litro`, e
  para o GLP `-412 R$/13kg`. O número é dimensionalmente vazio — defasagem acumulada em
  dinheiro exige **volume**, e nem a planilha de PPI nem a de produtores publica volume.
  Por isso a janela publica **média por semana**, não acumulado. Se alguém quiser o
  acumulado, a conversa começa por onde buscar volume, não por mudar esta função.
- **Série quase com raiz unitária devolve meia-vida que parece informação.** Uma
  tendência linear de 40 pontos dá φ = 0,9961 e meia-vida de 175,6 semanas — mais longa
  que a série inteira, isto é, "não reverte" escrito como se fosse previsão. Daí o teto
  `MEIA_VIDA_MAX_SEMANAS = 104`: acima dele a função devolve `None`, e painel e e-mail
  mostram "não reverte". Mexer nesse teto muda o que a página afirma.
- **O editor web do GitHub duplica arquivos ao colar via script.** Já triplicou o
  `index.html` e quebrou o `build_data.py`. Prefira a API (`create_or_update_file`).
  Para `.github/workflows/`, que a API do app não pode escrever, use o editor e
  **confira o resultado pela API depois** — ou apague e recrie o arquivo, que é o
  caminho que não duplica.
- **Reescrever um arquivo inteiro pela API perde caractere invisível.** O `index.html`
  usa **espaço inseparável** depois da seta (`▲`, `▼`) para o sinal não se separar do
  número na quebra de linha. Numa reescrita ele virou espaço comum: nenhum teste pega,
  o diff não mostra e o sintoma só apareceria em tela estreita. Vale para NBSP, hífen
  não separável e aspas tipográficas.
- **Confronte o blob depois de todo push.** `git hash-object <arquivo>` local contra o
  `sha` que a API devolve. Igual, a transcrição foi fiel; diferente, há divergência
  **mesmo quando o tamanho bate** — foi assim que o espaço inseparável apareceu, com
  dois bytes trocados que se anulavam na contagem.
- **`raw.githubusercontent.com` serve conteúdo velho por minutos.** Para conferir o que
  foi realmente commitado, use a API de contents ou fixe o SHA do commit.
- **Dois-pontos seguido de espaço dentro de escalar YAML sem aspas quebra o parse.**
  Derrubou o `ci.yml` em `print('JSON publicados: ok')`.
- **O shell do sandbox não alcança `gov.br`, mas o `web_fetch` do Claude alcança.**
  O pipeline só roda de verdade no runner, e para testar offline carregue os `.json`
  de `docs/data/`. Mas dá para **conferir se a origem está no ar** buscando a URL pelo
  `web_fetch` — foi assim que se descobriu, nos runs #155-#157, que o arquivo estava
  servindo normalmente e quem recusava era a origem, só para o runner.
- **Falha de download no runner com a origem no ar é bloqueio de borda, não queda.**
  Sintoma: `ConnectionResetError(104)` em todas as tentativas, segundos de duração,
  dias seguidos. Antes de mexer no parser, confirme a URL pelo `web_fetch`: se ela
  responde, o problema é o cliente, não o endereço. Daí o modo degradado: contra
  bloqueio de IP nenhuma quantidade de paciência resolve.
- **Cabeçalho de navegador não resolve bloqueio de borda.** O run #158 (24/11/2026)
  rodou com UA de Chrome, `Referer` e `Accept-Language` e tomou o mesmo
  `ConnectionResetError(104)` nas cinco tentativas. A hipótese do User-Agent está
  **testada e refutada**: não gaste tempo refinando cabeçalho. Desde 01/01/2027 a
  coleta volta a se identificar como robô, com nome e endereço do projeto: a ANP
  respondeu 200 a 6 de 6 pedidos do runner. Se voltar a recusar, não imite
  navegador: o modo degradado segura o painel e o caminho é falar com a ANP.
- **O pior caso da espera tem de caber no `timeout-minutes`.** Com 180 s por tentativa, as
  duas planilhas somadas podiam passar dos 20 minutos do job, que morreria antes de gravar a
  falha e avisar. No run #204 (25/12/2026) a ANP não aceitou conexão e só a primeira planilha
  consumiu 12min20s. Quem mexer em `TIMEOUT` ou `TENTATIVAS` tem um teste que faz essa conta.
- **Erro técnico não vai para a tela.** O alerta do painel trazia a exceção do `requests`, em
  inglês e cortada no meio. O detalhe fica em `coleta.json` e no log do Actions.
- **Não existe espelho do PPI.** Levantamento de 23/11/2026, registrado aqui para
  ninguém refazer a busca:

  | onde | resultado |
  |---|---|
  | `dados.gov.br` | **não tem o PPI.** A busca por "paridade" devolve 7 conjuntos, todos de paridade do poder de compra do IPEA. Conferi que a busca funciona antes de concluir. |
  | `anp.gov.br` (host legado) | **redireciona** para `www.gov.br/anp`. Mesma borda, mesmo bloqueio. |
  | redistribuidores (ABICOM e afins) | publicam a **defasagem calculada**, não a planilha bruta. Trocaria a procedência do dado por uma de terceiro, que este projeto trata como propriedade de primeira classe. |

  Se a coleta voltar a ser bloqueada, a escada de escalada, do mais barato ao mais caro:

  1. **esperar.** Bloqueio de reputação costuma ser temporário, e o painel aguenta
     esperar sem mentir: ele diz há quantos dias não coleta e de quando é o número na
     tela. Foi o que bastou em 2026 — a coleta parou depois de 16/11 e voltou em
     09/12, sem que nenhum dos degraus abaixo fosse necessário;
  2. **reclamar à ANP.** É a única correção de verdade se o bloqueio for permanente:
     somos um cliente legítimo, uma requisição por dia, de dado público;
  3. **mover só o download** para um host fora da faixa da Azure (worker, VPS pequeno)
     que empurre o arquivo para o repositório, deixando o resto do pipeline no Actions.
     Custa infraestrutura para manter e depende de acertar um IP que não esteja
     bloqueado — só vale se (1) e (2) falharem;
  4. **proxy público** (`r.jina.ai` e similares): resolve em cinco minutos e **não é
     recomendado**. Um painel cuja proposta é integridade do dado passaria a depender
     de um terceiro que pode cair, mudar o conteúdo ou sumir, e nada no artefato
     registraria isso. Está escrito aqui para a tentação vir com a contraindicação
     junto.
- **O teste de fumaça não vale por teste visual.** Ele confere que a página sai do
  "Carregando", que os blocos têm conteúdo, que a frase do artefato chega à tela sem
  reescrita e que o console fica limpo. Não confere pixel, cor nem posição: um gráfico
  desenhado no lugar errado passa.
- **Esperar pelo evento `load` pode ser esperar para sempre.** O `boot()` aguardava o
  Chart.js com `window.addEventListener('load', ...)`. Quando o `load` já tinha disparado —
  o que acontece justamente quando o CDN **falha rápido** e os `fetch` dos JSON demoram —, o
  listener entrava tarde, a promessa nunca resolvia e a página ficava em "Carregando" para
  sempre. Hoje a espera também olha `document.readyState`. Foi o teste de fumaça, com o CDN
  bloqueado, que encontrou isso: nenhum teste de Python pegaria.
- **Handle de elemento guardado antes de um render vira pó.** `renderTabs()` recria os
  botões; clicar num handle obtido antes do clique anterior dá "Element is not attached to
  the DOM". No `smoke/`, re-consulte o seletor a cada volta.
- **Página servida por HTTP, nunca `file://`.** O painel busca os JSON com `fetch`, e o
  navegador bloqueia `fetch` de origem `file://`. O `conftest.py` do `smoke/` sobe um
  `http.server` em porta efêmera por isso.
- **`xlrd` lê o `.xls` da planilha de produtores; `openpyxl` lê o `.xlsx` do PPI.** São
  formatos diferentes e bibliotecas diferentes. Não troque.

---

## Quando um decreto mudar alíquota

1. Edite a faixa em `scripts/tributos.json`. Faixa nova fecha a anterior com `ate`;
   `de` começa na **primeira segunda-feira inteiramente sob o novo regime** — semana
   mista fica de fora, não entra pela metade.
2. Sem fonte oficial confirmada, marque `"presumido": true` e explique em `_obs`.
3. `pytest tests/test_tributos_config.py` acusa sobreposição, faixa aberta fora do fim
   e buraco de cobertura entre o início da série e hoje.
4. Na execução seguinte, confira `qualidade.json → degraus`: `razao_residuo` perto de
   zero é assinatura de alíquota errada; muito acima de 1 significa que o mercado se
   moveu demais e o teste **não conclui nada** — e ele diz isso, em vez de chutar.
5. **O que fecha a presunção é a fonte, não o degrau.** O QAV é o caso de referência:
   entre 03/08/2026 e 21/12/2026 a alíquota ficou marcada `presumido`, e o teste de
   continuidade nunca concluiu nada — no período o preço se moveu **sete vezes mais** que
   a mudança de alíquota, e o detector disse exatamente isso. A confirmação veio do texto
   **consolidado** do Decreto 5.059/2004 no Planalto: o art. 1º, § 2º (redação do Decreto
   12.991/2026) fixa o coeficiente 0,99987 para o QAV de 08/04 **até 31/07/2026** e nenhum
   ato posterior o alterou — os decretos seguintes de 2026 (13.116, 13.134, 13.159 e
   13.200) mexem no § 3º, das gasolinas, e o 13.200 exclui expressamente a gasolina de
   aviação. Vencido o prazo, vale o art. 2º, IV: R$ 12,69 de PIS/Pasep + R$ 58,51 de
   Cofins por m³ = **R$ 0,0712/l**, exatamente o valor que estava presumido. Lição de
   método: o texto consolidado no Planalto mostra o que **continua** valendo; notícia de
   prorrogação mostra o que valia no dia da notícia.

6. **Faixa aberta não vence, então nada avisa quando um decreto a torna falsa.** Foi o
   caso da gasolina: PIS/Cofins caíram em 10/09/2026 (Decreto 13.116) e foram a zero com a
   CIDE em 10/10 (Decreto 13.134), e o painel seguiu deduzindo R$ 0,8925/l até 23/12/2026,
   exagerando a defasagem. Os decretos já estavam citados aqui, no item do QAV, e ninguém
   ligou uma coisa à outra. Por isso existe `verificado_em` em `tributos.json`: passados
   `RECONFERIR_DIAS`, o pipeline pede nova conferência. Só mude a data depois de abrir o
   texto consolidado dos Decretos 5.059 e 5.060/2004.
7. **Prazo de subvenção não é prazo de desoneração.** O diesel ficou com tributo zero até
   31/12/2026 na tabela porque alguém leu o prazo da MP 1.340 (subvenção). A desoneração do
   Decreto 5.059, art. 1º, § 1º, acabou em 31/05/2026, e desde 01/06 há R$ 0,3515/l. Leia o
   artigo que fixa a **alíquota**, não o que fixa o pagamento.
8. **PIS/Cofins valem até 28/02/2027; a CBS começa em 01/03/2027** (liminar do STF,
   homologação de 21/12/2026, sujeita ao plenário). A gasolina vence antes: o
   Decreto 13.226/2026 fixa R$ 0,10/l de PIS/Cofins e CIDE zero só até 31/01/2027. Sem decreto
   novo, em 01/02 volta ao art. 2º, I (R$ 0,7925 de PIS/Cofins + R$ 0,10 de CIDE). Confirme no Planalto e só então crie a faixa. As faixas dos quatro produtos terminam
   até 28/02/2027; sem faixa nova, a série para em vez de sair com o imposto antigo. A tabela da
   CBS é a da Portaria MF 3.543/2026, com efeitos em 01/03/2027 e lida em segunda mão em
   29/12/2026: gasolina R$ 0,8404/l, diesel R$ 0,3771/l, QAV R$ 0,0826/l e GLP R$ 0,1840/kg.
   Antes de usar, abra a portaria e confira se o botijão de até 13 kg tem exceção (as fontes
   divergem) e se a CIDE da gasolina continua.

## Subvenção e amostra da ANP

- `scripts/subvencoes.json` guarda a subvenção do diesel e da gasolina por período. As portarias valem
  30 dias: quando sair a prorrogação, estenda o `ate` e atualize `verificado_em`. Sem isso
  a série com subvenção para, e a outra continua.
- **A portaria que prorroga não repete o valor.** A 3.832/2026 só remete à Portaria 2.813, com
  a redação da 2.946, e é nela que estão os R$ 2,12. Confira o valor no ato que o fixa e, na
  prorrogação, se a remissão ainda é a mesma: remissão a outra portaria indica valor novo.
- **A planilha de produtores traz semanas em que a média Brasil não fecha com as regiões**
  (`amostra_atipica`). Antes de explicar um salto por preço, tributo ou subvenção, olhe as
  colunas D a H do `.xls`. O salto de R$ 1,40 no diesel em maio parecia subvenção; a
  gasolina, então sem subvenção, saltou igual na mesma semana.
- **O QAV é reajustado no dia 1º de cada mês**, então salto no meio do mês não é reajuste
  (`salto_qav`, 8%). Em 103 pares de semanas sem dia 1º, até 11/12/2026, a maior variação foi
  4,4%; na semana de 14 a 18/12/2026 foi 10,4%, com causa desconhecida. O alerta só avisa: o
  dado da ANP fica na série.

---

## Em aberto

- **A conferência cobre 15 pontos de uma edição só** (13/2026) e não inclui QAV. É teste
  de regressão contra um instante conhecido, não validação da semana corrente.
- **Percentil e sequência são da série, não da história do setor.** A série de
  defasagem começa em 04/09/2023 (170 semanas). "Recorde" e "percentil 3" valem dentro
  dessa janela, e o painel e o e-mail dizem isso explicitamente. Estender a série para
  trás depende de PPI anterior a nov/2018, que a ANP não publica.

## Convenções comuns a todos os pipelines

@CONVENCOES-COMUNS.md

Esse arquivo é uma cópia sincronizada de
https://github.com/jmagomez/convencoes-claude. Não edite a cópia daqui: a
próxima sincronização a sobrescreve sem avisar. Mude a fonte, e o workflow
"Sincronizar convenções" traz a mudança de volta.
