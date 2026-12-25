# Dashboard PPI — ANP

Dashboard interativo dos **Preços de Paridade de Importação (PPI)** publicados pela ANP e
da **defasagem** entre o preço interno e a paridade de importação, com coleta, cálculo e
envio de e-mail automáticos.

**Dashboard:** https://jmagomez.github.io/anp-ppi-dashboard/

---

## O que o projeto faz

1. Baixa o arquivo oficial [`ppi.xlsx`](https://www.gov.br/anp/pt-br/assuntos/precos-e-defesa-da-concorrencia/precos/arq-ppi/ppi.xlsx) da ANP e normaliza as 4 abas semanais:

   | Aba | Produto | Unidade | Terminais |
   |---|---|---|---|
   | `Gasolina R$ semanal` | Gasolina A Comum | R$/litro | 16 |
   | `Diesel R$ semanal` | Diesel A S10 | R$/litro | 16 |
   | `QAV R$ semanal` | QAV | R$/litro | 16 |
   | `GLP R$ kg semanal` | GLP | R$/13kg | 2 (Suape, Santos) |

   Série semanal desde **novembro/2018**.

2. Baixa a planilha de [Preços Médios Ponderados Semanais de produtores e importadores](https://www.gov.br/anp/pt-br/assuntos/precos-e-defesa-da-concorrencia/precos/precos-de-produtores-e-importadores-de-derivados-de-petroleo-e-biodiesel) e calcula a **defasagem PPI × preço de realização**.

3. Roda as **checagens de sanidade** sobre o que a ANP publicou.

4. Publica os dados no GitHub Pages e envia o **e-mail semanal** toda segunda-feira.

## As duas séries não andam juntas

O PPI é publicado poucos dias depois do fim da semana; a planilha de produtores sai cerca de
dez dias depois. A defasagem só existe para semanas em que as duas pontas estão disponíveis,
então ela é normalmente **de uma semana anterior à do PPI**.

Isso não é um defeito, é o ritmo da fonte — mas apresentar os dois números como se fossem da
mesma semana é. Dashboard e e-mail carimbam a semana em cada bloco: o cabeçalho traz as duas
datas, os KPIs dizem a que semana pertencem e a tabela põe a data no cabeçalho de cada coluna.

## A defasagem, e por que ela dá trabalho

As duas séries da ANP **não estão na mesma base tributária**:

- o **PPI** é publicado sem tributos — “Todos os preços divulgados não incluem tributos”;
- a planilha de **produtores e importadores** inclui Cide, PIS/Pasep e Cofins (só exclui ICMS).

Comparar as duas diretamente infla a defasagem por um valor que é imposto federal, não margem.
O pipeline resolve isso deduzindo as alíquotas *ad rem* declaradas em
[`scripts/tributos.json`](scripts/tributos.json), um arquivo versionado e auditável, com
data de vigência e fonte em cada faixa.

**As duas séries também usam calendários diferentes**: o PPI fecha a semana na sexta e a
planilha de produtores usa outro fechamento. O pareamento é feito pela segunda-feira da
semana ISO de cada data final.

### Diesel e gasolina com subvenção, e as semanas que a ANP publicou incompletas

Desde 12/03/2026 a União paga uma subvenção por litro a quem vende diesel (e pagou a quem
vendeu gasolina, de 25/05 a 09/09/2026), e obriga o
desconto do mesmo valor no preço de venda. O preço da planilha já vem descontado, então a
defasagem simples mede o preço, não a receita. A série **com subvenção** soma o valor de
volta, por período, a partir de [`scripts/subvencoes.json`](scripts/subvencoes.json). Só entra
a parcela comum a produtor e importador; os adicionais de importador ficam de fora.

Entre março e agosto de 2026 a média Brasil da planilha, para diesel e gasolina, saiu em
várias semanas mais de 20% acima da região mais barata do país. Essas semanas recebem
`amostra_atipica`: aparecem como pontos soltos no painel e não entram nas estatísticas nem na
soma da subvenção. O critério e a evidência estão em `AMOSTRA_LIMITE`, em `scripts/defasagem.py`.

### Conferência: o que ela é e o que não é

A cada execução o resultado é comparado com valores que a própria ANP publicou na
[Síntese Semanal de Preços](https://www.gov.br/anp/pt-br/assuntos/precos-e-defesa-da-concorrencia/precos/sintese-semanal-do-comportamento-dos-precos-dos-combustiveis).
O resultado — número de pontos, erro máximo e erro médio — vai para o campo `validacao` de
`docs/data/defasagem.json` e é exibido no dashboard. **Não há número fixo no texto**: uma
afirmação de verificação que não é reverificada envelhece mal e ninguém percebe.

O que ela **é**: um teste de regressão contra pontos conhecidos (15 valores da edição 13/2026,
gasolina, diesel e GLP). Pega alíquota errada, erro de pareamento de semana e troca de unidade.

O que ela **não é**: validação contínua do dado mais recente. A ANP publica a Síntese só em PDF,
então não dá para conferir a semana corrente automaticamente. E **não cobre QAV**, que não
aparece na Síntese.

Para o QAV, a checagem possível é o **teste de degrau** (abaixo). O diagnóstico completo fica
em `docs/data/diagnostico.json`, seção `validacao_sintese`. Se o **tributo implícito** divergir
do **aplicado**, a alíquota mudou — corrija `scripts/tributos.json`.

### Limites conhecidos

- A série de defasagem começa em **04/09/2023**, quando passa a valer o regime de alíquotas
  conferido. Semanas anteriores ficam de fora em vez de receberem um número calculado sobre
  base tributária incerta.
- A alíquota do QAV voltou a **R$ 0,0712/l em 03/08/2026**, com o fim da desoneração dos
  Decretos 12.924 e 12.991/2026 em 31/07. O valor foi confirmado em 21/12/2026 no texto
  consolidado do Decreto 5.059/2004.
- O preço de realização é a média ponderada de **todos os produtores e importadores** do país,
  não apenas da Petrobras.
- A defasagem **não é margem nem lucro**: ignora custos logísticos, tributos estaduais e a
  estrutura comercial de cada agente.

## Leitura histórica: isto é muito ou pouco, e há quanto tempo?

A defasagem da semana, sozinha, não responde à pergunta que se faz ao olhar para ela.
`−36,9%` é ruim? É pior do que o normal? Está assim desde quando? O pipeline responde a
essas três perguntas com aritmética sobre as semanas que já estão no artefato — nenhuma
fonte nova — em [`scripts/estatistica.py`](scripts/estatistica.py). O resultado vai para o
bloco `estatistica` de cada produto em `docs/data/defasagem.json`, aparece no cartão
**Leitura histórica da defasagem** do dashboard e em uma linha por produto no e-mail.

| medida | o que é | o que **não** é |
|---|---|---|
| **percentil** | quantas semanas da série foram mais negativas que esta, em % | probabilidade; não diz nada sobre a semana que vem |
| **z** | distância da média em desvios-padrão da própria série | teste de hipótese; a série não é normal nem independente |
| **sequência** | semanas consecutivas do mesmo lado da paridade, e o recorde da série | previsão de quanto tempo ainda falta |
| **média por janela** (12 e 52 semanas) | média simples da defasagem por semana, na unidade do produto | defasagem acumulada em dinheiro — isso exige **volume**, e nenhuma das duas planilhas da ANP publica volume |
| **meia-vida** | φ de um AR(1) estimado por mínimos quadrados, convertido em `ln(0,5)/ln(φ)` | previsão; é ordem de grandeza, e some quando a série não reverte em até dois anos ou quando φ sai de (0,1) |

Dois limites valem para tudo nesse bloco:

- **A janela é a série, não a história do setor.** Ela começa em 04/09/2023 (170 semanas).
  "Recorde" e "percentil 3" valem dentro dessa janela, e o painel diz isso na legenda.
- **A frase é gerada do número.** O texto que aparece no painel e no e-mail é montado por
  `estatistica.frase()` e gravado no próprio artefato; nenhuma afirmação sobre a série é
  digitada no HTML ou no corpo do e-mail, onde envelheceria em silêncio.

## Alertas sobre o dado

Uma lista só, em `docs/data/qualidade.json`, consumida pelo painel **Qualidade do dado** do
dashboard e pelo e-mail. Reúne o que `scripts/qualidade.py` encontra comparando a execução
com a anterior e com o que é plausível, mais os alertas de cobertura de alíquota, que nascem
em `scripts/defasagem.py` porque dependem das faixas de `tributos.json`.

| nível | checagem |
|---|---|
| `erro` | série encolheu ou retrocedeu entre execuções |
| `erro` | semana duplicada; valor zerado ou negativo |
| `erro` | variação semanal ≥ 60% — ordem de grandeza de erro de publicação |
| `erro` | degrau com assinatura de alíquota errada na virada de faixa |
| `erro` | alíquota vencida, ou semanas paradas por falta de faixa em `tributos.json` |
| `aviso` | variação semanal ≥ 20%; terminal a mais de 15% da média |
| `aviso` | terminal sumiu da planilha; cobertura abaixo de 80% |
| `aviso` | buraco no calendário no último ano; alíquota presumida |
| `aviso` | alíquota vigente expira em até 45 dias |
| `aviso` | a ANP não respondeu: PPI ou defasagem são da coleta anterior (`erro` a partir do 3º dia sem PPI) |
| `erro` | o cálculo da defasagem falhou; os números são da execução anterior |
| `info` | a ANP não publicou semana nova; buraco deliberado no meio da série |

Nível `info` fica só no dashboard: são fatos permanentes da série e, repetidos toda semana no
e-mail, ensinam o leitor a ignorar a seção.

Uma faixa de `tributos.json` com prazo é uma bomba-relógio silenciosa: passada a data, a semana
é descartada e o produto **encolhe no gráfico sem erro nenhum**. Os alertas de cobertura
existem para que isso não passe despercebido.

### O teste de degrau

É a única conferência disponível para o QAV. Se aplicamos a alíquota nova quando a antiga ainda
valia, o preço de realização reconstruído erra pela diferença entre as duas e a defasagem dá um
salto de exatamente `-Δtaxa` na data do corte. O teste mede o quanto o salto observado se parece
com essa assinatura:

```
resíduo = |salto + Δtaxa|        razão = resíduo / |Δtaxa|
```

Perto de zero, a alíquota provavelmente está errada. Muito acima de 1, o mercado se moveu tanto
no período que o teste **não conclui nada** — e isso é dito, em vez de virar falso positivo. Foi
o que aconteceu na virada do QAV em abril/2026: o preço subiu 2,79 R$, 39 vezes a mudança de
alíquota de 0,07 R$. A primeira versão do detector chamou isso de erro; hoje há um teste de
regressão para esse caso exato.

## Testes e CI

```bash
pip install -r requirements.txt pytest
pytest tests -q
```

O workflow **CI** roda lint e a suíte a cada push e pull request. Antes disso, um erro de
sintaxe em `scripts/` só aparecia às 8h da manhã, na execução agendada.

| arquivo | o que cobre |
|---|---|
| `tests/test_defasagem.py` | pareamento de semana ISO entre fontes com fechamentos diferentes, bordas de vigência das faixas, leitura de número em formato brasileiro, agregação da conferência |
| `tests/test_qualidade.py` | cada checagem de sanidade e cada resultado possível do detector de degrau, incluindo a regressão do falso positivo |
| `tests/test_tributos_config.py` | o próprio `tributos.json`: faixas sobrepostas, faixa aberta fora do fim, buraco de cobertura entre o início da série e hoje |
| `tests/test_json_publicado.py` | contrato dos JSON que o dashboard busca em runtime, incluindo a identidade `defasagem = realização − PPI` |
| `tests/test_comum.py` | escrita idempotente e formatação pt-BR |
| `tests/test_alertas.py` | schema único dos alertas e os níveis da cobertura de alíquota |
| `tests/test_estatistica.py` | cada decisão de método da leitura histórica: empate no percentil, zero como "acima", recorde, teto da meia-vida e série que não reverte |
| `tests/test_coleta.py` | ANP fora do ar: novas tentativas, contagem por dia, aviso no painel para as duas planilhas e espera que cabe no limite do job |
| `tests/test_subvencao.py` | valor da subvenção semana a semana, semanas de amostra incompleta e aviso de vencimento |
| `tests/test_email_semanal.py` | o e-mail imprime a frase pronta do artefato em vez de reescrevê-la, e um produto não vira três itens de destaque |

### Teste de fumaça do painel

A suíte acima cobre o Python. O JavaScript do dashboard é coberto por um segundo
conjunto, em `smoke/`, que abre a página num Chromium headless:

```bash
pip install pytest playwright && playwright install chromium
pytest smoke -q
```

Ele confere que a página sai do "Carregando", que KPIs, tabela, chips e o cartão de
leitura histórica têm conteúdo, que trocar de produto, de período e de tema não levanta
exceção, e que **o console fica limpo** — o defeito mais comum é uma exceção no meio de
uma função de render, que interrompe o desenho sem aparecer em nenhum seletor.

Dois cenários de degradação entram junto: com o **CDN do Chart.js bloqueado**, a página
precisa explicar o que aconteceu e continuar mostrando os números; **sem `ppi.json`**,
precisa dizer qual workflow rodar.

Fica fora de `tests/` de propósito: a suíte de `tests/` é offline e roda em segundos, e
quem só vai mexer no parser não precisa de Chromium. Sem o navegador instalado,
`pytest smoke` pula com a receita, em vez de falhar.

O lint usa `ruff check --select E9,F` — só sintaxe, nome indefinido e import morto. Um CI que
reclama de estilo no primeiro dia é um CI que todos aprendem a ignorar.

> Vai mexer no código? [`CLAUDE.md`](CLAUDE.md) traz o fluxo do processo em uma tela, os
> invariantes que não podem ser quebrados e as armadilhas que já custaram tempo.

## E-mail semanal

Toda segunda-feira, depois de atualizar os dados, o workflow envia um e-mail com:

- as **duas semanas** no cabeçalho — a do PPI e a da realização, com a distância entre elas;
- resumo do PPI por produto e variação sobre a semana anterior;
- defasagem em R$ e em %, sempre carimbada com a sua semana;
- **destaques**: defasagem acima de 15% em módulo, inversão de sinal e variação semanal
  acima de 5%, cada um já com o contexto histórico na mesma frase — sequência recorde e
  posição extrema entram como oração do próprio alerta, não como item separado. Uma
  defasagem **abaixo** dos 15% também vira destaque quando está num extremo da série: o
  limiar de 15% não sabe nada sobre o histórico do produto;
- **histórico**: uma linha por produto com a leitura da série (sequência, percentil e média
  de 52 semanas);
- **precisa de revisão** e **avisos e lacunas**: erros e avisos das checagens de qualidade e
  da cobertura de alíquotas. Se algum dado faltar, o e-mail sai assim mesmo e sinaliza o que
  faltou;
- link para o dashboard e o CSV da defasagem em anexo.

### Configurar o envio

O envio usa SMTP e depende de secrets do repositório. **Nenhuma credencial fica no código.**

1. Gere uma **senha de app** do Gmail em <https://myaccount.google.com/apppasswords>
   (requer verificação em duas etapas ativa). A senha da conta não funciona.
2. Em **Settings → Secrets and variables → Actions → New repository secret**, crie
   `MAIL_USERNAME` (endereço Gmail) e `MAIL_PASSWORD_ANP` (senha de app de 16 caracteres).
   Host e porta ficam fixos no workflow, por não serem sigilosos.
3. Teste em **Actions → Atualizar PPI (ANP) → Run workflow**.

Enquanto os secrets não existirem, o passo de e-mail roda e apenas gera a prévia, sem falhar.

## Dashboard

Página única, sem build. Notas de implementação que não são óbvias:

- O **Chart.js vem de CDN com hash de integridade** (SRI). Se o arquivo mudar ou o CDN cair,
  a página **degrada para os números** e diz o que aconteceu, em vez de mostrar caixas vazias.
- Alta e baixa não são codificadas só por cor: cada número com sinal leva **seta** (▲ ▼).
- O tema fica guardado entre visitas e, na primeira, segue a preferência do sistema.

## Estrutura

```
CLAUDE.md                             fluxo do processo, invariantes e armadilhas
scripts/comum.py                      parsing, formatacao, semana ISO e escrita idempotente
scripts/build_data.py                 coleta do PPI e orquestracao do pipeline
scripts/defasagem.py                  preco de realizacao, deducao de tributos e defasagem
scripts/estatistica.py                percentil, z, persistencia, media por janela e meia-vida
scripts/qualidade.py                  checagens de sanidade e lista unica de alertas
scripts/tributos.json                 aliquotas ad rem, com vigencia e fonte
scripts/email_semanal.py              montagem e envio do e-mail
tests/                                suite de testes offline (pytest)
smoke/                                teste de fumaca do painel (pytest + playwright)
.github/workflows/atualizar-ppi.yml   coleta diaria e e-mail semanal
.github/workflows/ci.yml              lint e testes a cada push
docs/index.html                       dashboard (pagina unica, Chart.js via CDN)
docs/data/ppi.json                    serie completa do PPI
docs/data/defasagem.json              serie pareada, resumo da conferencia e leitura historica
docs/data/qualidade.json              todos os alertas e os degraus de aliquota
docs/data/diagnostico.json            rastro da extracao e validacao ponto a ponto
docs/data/meta.json                   metadados da ultima execucao
docs/data/*.csv                       ppi_long e defasagem, para download
```

## Automação

O workflow `Atualizar PPI (ANP)` roda:

- **todo dia às 08:00 (America/Sao_Paulo)** — cron `0 11 * * *` em UTC. Só coleta: o commit
  sai apenas se o dado mudar, e nenhum e-mail é enviado;
- **toda segunda-feira às 20:00 (America/Sao_Paulo)** — cron `0 23 * * 1` em UTC. É a única
  execução agendada que dispara o e-mail;
- sob demanda, pelo botão **Run workflow** (envia e-mail);
- a cada push em `scripts/` ou `requirements.txt` (sem enviar e-mail).

### Por que segunda às 20h

A janela foi escolhida a partir do histórico das próprias execuções, não por convenção:

| Execução | PPI até | Realização até |
|---|---|---|
| dom 26/07 16h47 | 17/07 | 17/07 |
| seg 27/07 21h04 | **24/07** | 17/07 |
| seg 03/08 21h10 | 31/07 | **24/07** |
| qua 05/08 22h38 | 31/07 | 24/07 |
| seg 10/08 20h36 | **07/08** | **31/07** |

A ANP publica o PPI na própria segunda-feira — no domingo ainda não está lá. E a planilha de
produtores entra cerca de dez dias depois do fim da semana, ou seja, também numa segunda.
Rodar mais tarde na semana não traz nada: a execução de quarta 05/08 devolveu exatamente o
mesmo que a de segunda 03/08. A coleta diária existe só para cobrir o caso de a ANP publicar
depois das 20h, em vez de o painel ficar uma semana parado.

> Os horários agendados do GitHub Actions rodam em regime de melhor esforço e podem atrasar
> alguns minutos em janelas de alta demanda.

## Rodar localmente

```bash
pip install -r requirements.txt
python scripts/build_data.py
python scripts/email_semanal.py          # sem secrets, gera docs/_email_previa.html
python -m http.server 8000 --directory docs
```

## Licença

Código sob [MIT](LICENSE). Os dados são da ANP e seguem as regras de uso da própria agência;
este repositório apenas coleta, organiza e visualiza o que já é público.

## Fontes

- ANP — [Preços de Paridade de Importação](https://www.gov.br/anp/pt-br/assuntos/precos-e-defesa-da-concorrencia/precos/precos-de-paridade-de-importacao)
- ANP — [Preços de produtores e importadores de derivados de petróleo e biodiesel](https://www.gov.br/anp/pt-br/assuntos/precos-e-defesa-da-concorrencia/precos/precos-de-produtores-e-importadores-de-derivados-de-petroleo-e-biodiesel)
- ANP — [Síntese Semanal de Preços dos Combustíveis](https://www.gov.br/anp/pt-br/assuntos/precos-e-defesa-da-concorrencia/precos/sintese-semanal-do-comportamento-dos-precos-dos-combustiveis)
