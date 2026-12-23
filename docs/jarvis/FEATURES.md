# Byte JARVIS: o que mudou e como usar

Tudo continua rodando no servidor e acessível pelo Tailscale. Os arquivos novos ficam em
`data/` (volume `byte-data` no compose, persiste entre rebuilds).

## Casa

- **Cenas** — "Byte, boa noite", "modo cinema". Salve o estado atual por voz: "salva isso como
cena cinema". Ou edite `data/scenes.json` (`BYTE_SCENES_PATH`) à mão, sem reiniciar:
  ```json
  {"boa noite": [
    {"tool": "set_light", "args": {"power": false}},
    {"tool": "set_climate", "args": {"power": true, "mode": "cool", "target_temperature": 23}},
    {"tool": "control_music", "args": {"paused": true}}
  ]}
  ```
  Passos permitidos: `set_light`, `set_climate`, `control_music`, `play_music`, `queue_music`,
  `show_weather`, `say`. Painel: botões de cena acima das luzes. Apagar cena pede confirmação.
- **Estado da casa** — "como está a casa?" lê luzes, ar e música numa chamada só.
- **Ações agendadas e recorrentes** — "desliga a luz em 30 minutos", "liga o ar às 18h",
"todo dia útil às 6h50 acende a luz". Repetição: `daily`, `weekdays`, `weekends`. Disparam sem
chamar o modelo; atrasadas mais de 10 min (servidor desligado) são puladas. Painel: lista com
cancelar em "Lembretes e alarmes". `BYTE_ACTIONS_ANNOUNCE=true` faz o Byte avisar por voz.

## Rotinas acordar/dormir

- "Me acorda às 9:30 nos dias úteis" / "quero dormir à 1h" → `setup_routine` (kind `acordar` ou
`dormir`, `time` HH:MM, `days` `weekdays`/`weekends`/`daily`). Cria as cenas e agenda com
`run_scene`, sem chamar o modelo no disparo. Refazer substitui a anterior.
  - `acordar` (padrão dias úteis): luz 100% branca, ar desligado, fala "Bom dia! Daily em 30
  minutos." e o briefing do dia.
  - `dormir` (padrão todo dia): "pré-sono" 15 min antes (luz quente 20% + aviso falado) e
  "dormir" na hora (luz apagada, música pausada).
- `say(text)` fala um texto agora no dispositivo de voz (some da lista de lembretes). O texto
`{briefing}` vira o briefing do dia. `say` é passo permitido em cenas e ações agendadas.
- Música ao acordar: não vem por padrão; edite a cena "acordar" em `data/scenes.json` e some um
passo `play_music` com a playlist.
- Os passos usam as luzes/ar que existem na hora do `setup_routine`; ao trocar de lâmpada, rode de novo.

## Jeito de falar (persona)

- Escreva em `data/persona.md` (`BYTE_PERSONA_PATH`) como o Byte deve soar: tom, humor, bordões,
  opiniões. Exemplos prontos em `docs/persona-example.md`. Entram no máximo 600 caracteres; o
  arquivo é relido quando muda. Vale no chat e na voz, não no Lynus.
- Só muda o tom: não muda o que as ferramentas fazem nem pula confirmação, e as regras do Byte
  vencem. Sem o arquivo, ele fala como antes.
- As frases prontas (luz, ar, música, avisos guardados, "nada de novo") variam sozinhas e não
  seguem a persona.

## Foco e humor

"Foco por 25 minutos" (ou meia hora, uma hora; 1 a 180 min) roda a cena "foco", se existir, e
segura os avisos que o Byte puxaria sozinho. Alarmes, seus lembretes e avisos da agenda tocam
normalmente. No fim ele diz uma frase curta e depois o que ficou guardado. "Para o foco" ou "sai
do foco" encerra antes, sem a frase final, e o que ficou guardado sai em seguida. Painel, app e corpo recebem o mesmo status (`GET /status`): humor
(animado, normal, sonolento, preocupado, orgulhoso), até quando vai o foco e atenção (ver
abaixo). O humor só aparece; não muda o que o Byte faz.

No corpo (ESP32): um rosto por humor; no foco, rosto concentrado com os minutos que faltam; e um
quadradinho âmbar parado no canto quando há atenção (some durante conversa). Alarme, mudo, sem
Wi-Fi e sem configuração têm prioridade. Depois de uma pergunta do Byte, o corpo ouve a resposta
por 6 s sem precisar tocar. Só compilado e testado no servidor, ainda não na placa; painel e app
ainda não desenham o status.

## Recado de voz, achar o celular e aviso de término

- **Recado**: o app ou o painel gravam até 30 s e a caixa de som da casa toca uma vez
  (`POST /speaker/message`). No silêncio ou no foco ele espera, a não ser que você peça "agora";
  não interrompe conversa. Se não tocar em 10 minutos, é descartado (nada fica em disco). Falta o
  botão de gravar no painel e no app.
- **Achar o celular**: "cadê meu celular?" ou "acha meu celular" manda um alerta urgente para o
  celular. Por enquanto é uma notificação; o toque contínuo depende do app.
- **Atenção**: o status das telas avisa quando o Lynus ou o Claude Code terminaram ou falharam,
  até o painel marcar como visto ou começar outra tarefa.

## Diário

"Anota no diário...", "diário: ..." ou "quero desabafar e guardar": o Byte guarda o que você
disse e um resumo de uma linha, e responde só uma frase curta. Se ouvir tarefas, pergunta se põe
na lista "tarefas" (só com o Google Tasks configurado); essa pergunta passa na frente de qualquer
outra em aberto. O texto passa pelo provedor do modelo para ser entendido e fica guardado só no
servidor: arquivos privados em `data/diary/` (um por mês), que você pode ler e apagar
(`GET /api/v1/diary`, `DELETE /api/v1/diary/{id}`). O histórico da conversa, também no servidor,
guarda a mensagem como qualquer outra. O relatório semanal fala os três últimos resumos da semana
(e, como todo relatório não ouvido, pode ir para o celular).

## Memória

- "Lembra que eu prefiro o ar em 23" → guardado em `data/memory.json` e colocado em todo prompt
(chat e voz), mais novos primeiro, até `BYTE_MEMORY_PROMPT_CHARS` (1500).
- "O que você sabe sobre mim?", "esquece que...". Senhas e números de cartão são recusados.
- Painel: seção "Memória" com botão de apagar.
- Conversas do chat sobrevivem a restart (`data/conversations.json`, 0600).

## Voz dos lembretes (uma voz só, desligada por padrão)

Os lembretes saem na voz do Piper (local). Com `BYTE_SPEECH_PROVIDER=gemini` eles saem na mesma
voz da conversa ao vivo (`BYTE_GEMINI_VOICE`).

1. **Ouça antes.** No servidor, na pasta `backend/` (o script não vai na imagem Docker):
   `.venv/bin/python scripts/voice_samples.py`. Ele grava as mesmas três frases com o Piper e com o
   Gemini e mostra o caminho dos WAV. É a primeira chamada real a esse modelo: os testes não chamam
   o Google, então é aqui que se prova que funciona.
2. **Ligue.** No arquivo de configuração: `BYTE_SPEECH_PROVIDER=gemini` (precisa de
   `BYTE_GEMINI_API_KEY`); depois `docker compose up --build -d`. Modelo em
   `BYTE_GEMINI_TTS_MODEL` (`gemini-3.8-flash-lite-tts`; o `gemini-3.8-flash-tts` é o mais fino).
- **O que sai de casa:** o texto de cada lembrete falado vai para o Google (pedimos para não
  guardar a interação).
- **Preço** (até 31/12/2026, existe faixa grátis): US$ 0,50 por milhão de tokens de texto e
  US$ 6,00 por milhão de tokens de áudio, cerca de US$ 0,0015 a cada 10 s de fala; dobra em
  01/01/2027.
- O áudio fica em `data/speech` (`BYTE_SPEECH_CACHE_DIR`) por no máximo 7 dias, até 300 arquivos;
  frase repetida não paga de novo.
- O Piper fala quando o Gemini falha ou passa de 4 s (depois disso o Gemini descansa 1 minuto, ou
  10 minutos após 3 falhas seguidas). Alarme nunca espera a rede: cache ou Piper. Texto longo
  (briefing, relatório) pode passar dos 4 s e sair no Piper.
- Sem a chave, fica o Piper e o `/diagnostics` avisa.

## Proatividade

- **Briefing do dia** — `BYTE_BRIEFING_TIME=07:00` (e `BYTE_BRIEFING_DAYS`, `BYTE_OWNER_NAME`):
no horário o Byte fala saudação, data, clima (avisa chuva ≥ 50%), agenda, lembretes, tasks do
Notion e listas. Sem modelo: texto montado por código e falado pela voz dos lembretes. "Bom dia" no chat ou
voz também traz o briefing. Painel: botão "Briefing".
- **Relatório da semana** — `BYTE_WEEKLY_REPORT=6@15:45` (dia@HH:MM, domingo = 6): uma vez por
semana o Byte fala tarefas do Notion por Tipo (feitas, mínimas, furou, ainda planejadas),
sequência de dias em dia, corridas, gastos dos últimos 7 dias (top 2 categorias, saldo do mês)
e as 3 primeiras tarefas de segunda. Sem modelo. Chat/voz: `weekly_report`; HTTP:
`GET /api/v1/weekly-report`.
- **Hora de falar** — o que o Byte diz por conta própria (briefing, cobrança, blocos, relatório,
ações, Muse, documento pronto) espera o fim da conversa e do horário de silêncio (`BYTE_QUIET_HOURS=22:00-07:00`,
vazio = nunca) e sai junto, numa frase só. "Fica quieto hoje" silencia até as 5h (o que ficou
guardado não é falado depois); "pode falar" volta e também encerra o foco; "menos disso" cala por 30 dias o último
assunto que o Byte puxou sozinho (tool `quiet`). Seus lembretes, alarmes, avisos da agenda e
`say` passam sempre. Sem modelo.
- **Perguntas** — o Byte pode perguntar algo por conta própria ("Terminou o bloco de estudo?").
A resposta vale por 15 minutos (chat, app ou voz) e é aplicada pela tool `answer_question`. Uma
pergunta de cada vez: a próxima espera a resposta ou os 15 minutos, e é descartada se a hora
dela passar antes.
- **O Byte puxa assunto** (código puro, sem modelo; no máximo 3 por dia). "Menos disso" logo
  depois cala aquele assunto por 30 dias; integração não configurada não avisa nada.
  - *Estudo:* 5 a 30 min depois do fim de uma task de estudo ou Go do Notion (com horário e
    duração) ainda Planejada, pergunta "Terminou: ...?" (não em feriado). "Sim" marca Feita, "só o mínimo" marca
    Mínima, "não" deixa como está.
  - *Tempo da corrida:* até uma hora antes do aviso do bloco, só se a chance de chuva for de 50%
    ou mais, ou o índice UV de 8 ou mais. Precisa de `corrida@...` em `BYTE_BLOCK_ALERTS`.
  - *Conta do dia:* às 18h, se algo vence hoje e não foi pago (FinFlow).
  - *Véspera de feriado:* às 20h, se há ação de "dias úteis" para o feriado, pergunta se pula.
    Sem resposta, ela roda.
  - *Hábitos:* se você liga ou desliga luz ou ar, ou toca ou pausa música, a até 20 min do mesmo
    horário em 4 dos últimos 7 dias, e nada agendado já faz isso, às 19h ele pergunta se faz
    sozinho (no máximo uma oferta por dia). "Sim" cria uma ação diária agendada (cancele como
    qualquer outra); "não" cala aquele hábito por 30 dias; "menos disso" cala os hábitos todos.
    Sem resposta, só volta a perguntar daquele hábito depois de 7 dias. O que fica guardado: só a ação, o
    aparelho, ligado/desligado e o horário, por 14 dias, em arquivo privado no servidor. Só
    conta o que você pediu (chat, voz, painel), não o que o agendador, uma cena ou um aviso fez.
    A pergunta guarda a ação, o aparelho e a hora por 7 dias (30 depois de um "não"), para não
    repetir.
  - *Saiu com o ar ligado:* só notificação no celular, na hora, mesmo no silêncio; não desliga
    nada. "Menos disso" não vale para este aviso.
  - *Chegou em casa:* roda a cena `chegada`, se existir, quando você ficou 10 min ou mais fora.
    Para parar, apague a cena.
- **Notificações no celular** — app Byte (`docs/jarvis/push.md`) ou ntfy (`docs/jarvis/ntfy.md`).
- **"Algo que eu deva saber?"** (ou "alguma novidade", "o que eu perdi"; sem modelo no chat) — o
  que está com problema, contas que vencem em até 3 dias, avisos perdidos ou guardados, chuva
  que ainda vem hoje e o próximo feriado em até 7 dias. Sem nada disso, diz numa frase curta que não há nada.
  Aviso perdido dito na resposta não se repete (um com mais de 300 caracteres é lido cortado);
  o guardado ainda sai na hora dele.
- **"Atrasei uma hora, remaneja"** — empurra as tasks de hoje do Notion que estão Planejadas e
  ainda não começaram (de 5 min a 8 h). Ele responde "Empurrar 3 tarefas de hoje em 60
  minutos"; só com o seu "sim" muda. A que passaria das 23:59 fica onde está e é citada. Se o
  Notion falhar no meio, diz quantas mudaram e qual falhou, e pede para mover o resto pelo nome
  (outro "atrasei" empurraria de novo as já movidas).

- **Em casa ou fora** — o celular avisa só `home` ou `away` (`POST /presence`, nunca a posição).
  Fora, o que o Byte puxa sozinho vai para o celular e os seus lembretes são copiados para lá.
  Sem relato, ou com um de mais de 24 h, conta como em casa. O app Android ainda não envia isso
  (`docs/handoff-notebook.md`).
- **Feriados** — o Byte conhece os nacionais (BrasilAPI) e os locais que você ensinar: "dia 24
de outubro é feriado aqui, todo ano", "quais os próximos feriados?", "esquece o feriado da
padroeira" (tool `holidays`). O briefing e a tela "Hoje" mostram o feriado, e nele os avisos de
estudo e corrida ficam calados.

## Listas (Google Tasks)

- "Adiciona leite, café e pão na lista de compras", "o que tem na lista de compras", "risca o
leite". As listas são as do Google Tasks: edite também pelo celular. Painel: seção "Listas".

## Encomendas

- "Rastreia AB123456789BR, é o fone" (ou um link https) põe na lista; "cadê minhas encomendas?"
  diz as cinco mais perto de chegar, sem falar código nem link.
- Link público de rastreio: o Byte lê a página ao adicionar e depois a cada 3 h, e um modelo diz
  em que pé está. Funciona com página pública que já vem escrita. Não funciona com página que pede
  login, nem com página montada por scripts (vem quase vazia): o Byte avisa na hora e só guarda na
  lista. Só abre https com nome de domínio público; endereço da rede de casa, da tailnet ou IP é
  recusado.
- O que sai de casa com um link: o site recebe o pedido (sem cookies nem nada que identifique o
  Byte, além do IP de casa); o texto da página (até 4.000 caracteres) vai para o provedor do modelo
  de chat, só quando o texto muda, no máximo 20 vezes por dia somando todos os links. Só os 10
  primeiros links não entregues são acompanhados. Depois de 5 falhas seguidas, o link passa a ser
  tentado uma vez por dia; o diagnóstico conta os que não dão para ler.
- Rastreio por código (PacoteVício), uma vez: crie a conta grátis em pacotevicio.dev, ponha a
  chave na variável `BYTE_PACOTEVICIO_KEY` da configuração do servidor e reinicie o Byte. Sem a
  chave o código só fica na lista. Para o PacoteVício sai apenas o código de rastreio; o CPF nunca é enviado, então quando a transportadora (J&T) exige CPF o Byte anota e
  você acompanha pelo site.
- Limites: código novo é consultado em até meia hora; depois a cada 6 h (2 h quando saiu para
  entrega, menos quando aguarda retirada; 12 h se não encontrado, desistindo em 10 dias); no máximo 8 por vez, 30 por dia e 950
  em 30 dias (o plano grátis dá 1.000). Atualizar à mão não fura esses intervalos. O diagnóstico
  mostra se a chave foi recusada, se está descansando e quantas consultas já foram.
- O Byte avisa uma vez: saiu para entrega, entregue, problema, passou da data prometida e 7 dias
  sem novidade. "Menos disso" silencia por 30 dias. O que chega hoje aparece no Hoje, no resumo do
  dia e em "algo que eu deva saber?".
- **E-mails de loja (Amazon, Mercado Livre, Magalu)**: o Byte lê, a cada meia hora, os e-mails
  dos últimos 30 dias dessas três lojas e põe o pedido na lista. Só abre a mensagem se o Google
  confirmar (DKIM) que foi a loja que mandou. O corpo é lido na memória e descartado; ficam só
  loja, número do pedido, produto, situação, código de rastreio (se escrito) e data prevista.
  Nenhum modelo vê o e-mail. O que já era antigo na primeira leitura entra calado.
- **Os padrões das lojas foram escritos sem nenhum e-mail real.** É provável que muita mensagem
  não seja reconhecida (o diagnóstico "E-mails de loja (Gmail)" conta quantas). Para acertar,
  mande duas ou três amostras de cada loja (enviado, saiu para entrega, entregue), com o assunto,
  o endereço completo do remetente e o texto, **sem nome, endereço, CPF nem dados de pagamento**.
- Ligar o Gmail, uma vez:
  1. No Google Cloud Console, no mesmo projeto da Agenda, ative a **API do Gmail**.
  2. Na tela de consentimento OAuth, adicione o escopo `gmail.readonly` (só leitura).
  3. Publique o app (tire de "Testing"/"Teste": nesse modo o Google encerra o login em 7 dias).
     O Google avisa que o app não é verificado; é o seu próprio app.
  4. Numa máquina com navegador, rode `python backend/scripts/gmail_login.py` (com o
     `client_secret.json` baixado do Console como argumento, se a máquina não tiver a
     configuração do Byte). Ele mostra o token uma vez e não grava nada.
  5. Ponha o token na variável `BYTE_GMAIL_REFRESH_TOKEN` da configuração do servidor (o ID e o
     segredo do cliente são os mesmos da Agenda) e reinicie o Byte.
  - Se o login expirar ou for revogado (trocar a senha do Google pode fazer isso), o diagnóstico
    avisa: rode o script de novo. Agenda e Tarefas não são afetadas.
- **Avisos dos apps das lojas no celular** (precisa do app Android, ainda por fazer:
  `docs/handoff-notebook.md`, etapa 4): o celular repassa ao Byte os avisos da Amazon, do Mercado
  Livre e do Magalu. É a fonte mais rápida. Um aviso sem número de pedido só atualiza uma
  encomenda que já está na lista (pelo nome do produto, ou a única daquela loja ainda por
  chegar); nunca cria uma nova. Título e texto não são guardados. O diagnóstico "Avisos das lojas
  (celular)" conta os não reconhecidos; os padrões também foram escritos sem nenhum aviso real.
- Arquivo: `data/parcels.json` (`BYTE_PARCELS_PATH`). Entregues saem da lista em 14 dias; apagada
  não volta sozinha por 60.

## Dinheiro (FinFlow)

- Gastos e contas vêm do FinFlow (MCP): "gastei 50 no mercado", "quanto gastei esse mês",
"resumo de dezembro", "que contas faltam pagar", "paga a Unimed", "recebi 3000 de salário",
"como estão os cartões". Gravar gasto, pagar conta e registrar entrada pedem confirmação.
O briefing cita as contas que vencem nos próximos 3 dias. Configuração: `docs/jarvis/finflow.md`.
Sem `BYTE_FINFLOW_MCP_URL`, continua em memória.

## Saúde (exames)

- "Como está meu colesterol?", "algum exame fora da referência?": o Byte lê o app Saúde (só
leitura) e responde o último valor, a faixa do laudo e a tendência desde o anterior. Sem
`BYTE_SAUDE_URL` as ferramentas não existem. Configuração: `docs/jarvis/saude.md`.

## Plano do dia (Go e corrida)

- "Qual é o Go de hoje?", "o treino de hoje" lê o card do dia nos Markdown da pasta Organizacao
(`golang/PLANO-DIA-A-DIA.md`, `projetos-claude/corrida/conhecimento/plano-corrida.md`):
título, prática e versão mínima. "Troca o card de hoje por..." edita o arquivo (pede
confirmação; guarda `<arquivo>.AAAAMMDD-HHMMSS.bak` ao lado).
- Aviso antes do bloco, sem modelo: `BYTE_BLOCK_ALERTS=go@18:55@0-4,corrida@17:55@0,2,4`
(frente@HH:MM@dias, segunda = 0) fala "Go em 5 minutos: dia 7, contapalavras." Dia sem card
(fim de semana, feriado) não avisa. Se existir a cena `estudo` (Go) ou `corrida`, ela roda junto.
- Ligar: `BYTE_PLANS_DIR` (fora do Docker) ou, no servidor, `COMPOSE_FILE=docker-compose.yml:docker-compose.organizacao.yml`
e `BYTE_ORGANIZACAO_HOST=~/Projetos/Organizacao`. Pasta ausente: as ferramentas somem, o boot segue.
Para "muda o card" gravar, o usuário do container (uid 10001) precisa escrever nas duas pastas:
`setfacl -R -m u:10001:rwX -m d:u:10001:rwX ~/Projetos/Organizacao/golang ~/Projetos/Organizacao/projetos-claude/corrida/conhecimento`.

## Servidor (status e alertas)

- "Como está o servidor?": `server_status` responde numa linha (containers rodando, disco,
memória, backup) ou lista os problemas. O painel mostra o chip "Servidor" (`GET /server`).
- A cada 5 min o Byte checa o mesmo status e manda ao celular (app Byte ou ntfy, prioridade alta) cada
problema novo uma vez: container parado/unhealthy, disco >= 90%, memória disponível < 5%,
backup com mais de 26 h ou que falhou, status desatualizado (> 10 min), Tailscale offline.
Problema resolvido é esquecido; se voltar, avisa de novo. Sem modelo, sem voz.
- O Byte não monta o socket do Docker. Um timer de usuário no host (`deploy/host-status/`)
grava `~/byte/host-status/status.json` a cada 2 min; o container lê só esse arquivo.
- Configuração: (1) `bash deploy/host-status/install-host-status.sh`; (2) no `.env`,
`COMPOSE_FILE=docker-compose.yml:docker-compose.host.yml` (junte `:docker-compose.finflow.yml`
se usar); (3) `docker compose up -d`. Os alertas precisam do app Byte (Firebase) ou do ntfy configurado.

## Documentos (Claude Code)

- "Monta um relatório da minha semana", "cria um documento sobre a história do Brasil", "faz um
PDF sobre X": o Byte manda só um título e o pedido para o Claude Code (Opus) no servidor, que
pesquisa e escreve a página. Responde na hora "Pedido enviado; aviso quando ficar pronto."
No relatório da semana o Byte anexa os dados reais (tarefas do Notion, gastos, agenda,
corridas), montados por código. Usa a assinatura do Claude, não tokens do Gemini.
- Quando termina, pronto ou com falha, o Byte avisa uma vez: voz no dispositivo, notificação no
celular e a lista do painel atualiza. Até 5 pedidos em andamento; cada um tem até 20 min.
- Onde ver: seção "Documentos" no painel e no app (abrir, PDF, apagar). No servidor:
`/srv/byte-docs/<id>/index.html` e `documento.pdf`. Falhou? O motivo aparece na lista; a saída
do Claude fica em `/srv/byte-docs/<id>/claude.log` e o histórico em `journalctl -u byte-docs`.
- O Claude roda como o usuário `byte-docs`: não lê arquivo nenhum (nem os seus, nem o `.env`),
só escreve na pasta do pedido e pesquisa na web. Fila parada aparece em `/diagnostics`.
- Ligar, uma vez, no servidor:
  1. `sudo bash deploy/docs-worker/install-docs-worker.sh` (usuário `byte-docs`, pasta
  `/srv/byte-docs`, Chromium do PDF, units `byte-docs.path` e `byte-docs.service`). Rode de novo
  depois de mudar `deploy/docs-worker/`.
  2. `sudo -u byte-docs -i claude` e faça login uma vez (mesma conta do Claude); saia com `/exit`.
  3. No `.env`: `BYTE_DOCS_GID=<gid que o instalador mostrou>` e junte `:docker-compose.docs.yml`
  ao `COMPOSE_FILE`.
  4. `docker compose up -d --build`.

  Sem isso a ferramenta não aparece e o resto do Byte segue igual.
- Fila parada e `systemctl status byte-docs.path` em falha: `sudo systemctl reset-failed
byte-docs.path byte-docs.service && sudo systemctl restart byte-docs.path`.

## Só a minha voz

- **Filtro do dono** (desligado de fábrica): "só me escuta" liga, "escuta todo mundo" desliga
(também `set_owner_filter` e `POST /voice/owner-only`). Só funciona depois de treinar com as
gravações marcadas; passos em `docs/VOICE.md`, "Only my voice wakes it". Desligar um alarme e
cortar o Byte continuam valendo para qualquer voz.

## Economia de tokens

- **Atalho local** (`BYTE_FAST_PATH=true`): no chat, frases curtas rodam sem chamar o modelo —
"apaga/acende a luz", "liga/desliga o ar", "pausa", "continua", "próxima", "volume 30",
"bom dia", "algo que eu deva saber", "alguma novidade", "o que eu perdi", "cadê meu celular", "acha meu celular", "cadê minhas encomendas", "foco por 25 minutos", "para o foco", "fica quieto hoje", "pode
falar", "menos disso", "diagnóstico", "só me escuta", "escuta todo mundo", o nome de uma cena, "modo X", "ativa a cena X". Qualquer coisa a mais (horário,
condição, pergunta, "e", cômodo) vai para o modelo.

## O que você precisa fazer uma vez

1. No Google Cloud Console, ative a **Google Tasks API** no projeto do OAuth do Calendar.
2. Rode `python backend/scripts/google_login.py` de novo (agora pede o escopo de Tasks); sem
 isso, as listas respondem 403 e ficam fora do briefing.
3. Crie as listas "compras" e "tarefas" no Google Tasks (o Byte não cria listas).
4. No `.env` do Byte: `BYTE_FINFLOW_MCP_TOKEN` (= `FINFLOW_MCP_TOKEN` do FinFlow) e
 `BYTE_SAUDE_PASSWORD` (= `SAUDE_SENHA` do Saúde). Detalhes: `finflow.md`, `saude.md`.
5. Ligue os overrides de uma vez, no `.env`:
 `COMPOSE_FILE=docker-compose.yml:docker-compose.finflow.yml:docker-compose.saude.yml:docker-compose.organizacao.yml:docker-compose.host.yml`
 (tire o que não quiser; FinFlow e Saúde precisam estar no ar antes, por causa das redes).
6. Status do servidor: `bash deploy/host-status/install-host-status.sh` (timer de usuário).
7. Notion: dê à integração as permissões "Update content" e "Insert content" (check-in e edição).
8. Edição dos cards (opcional): o `setfacl` da seção "Plano do dia".
9. Horários, se quiser: `BYTE_BRIEFING_TIME=09:30`, `BYTE_ROUTINE_NUDGE_TIME=21:45`,
 `BYTE_BLOCK_ALERTS=go@18:55@0-4,corrida@17:55@0,2,4`, `BYTE_WEEKLY_REPORT=6@15:45`, `BYTE_OWNER_NAME`.
10. `docker compose up --build -d` no servidor. Depois, por voz: "me acorda às 9:30 nos dias
 úteis" e "quero dormir à 1h" criam as rotinas.
