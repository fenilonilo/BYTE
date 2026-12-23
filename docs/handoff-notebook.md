# Passagem para o notebook

Para a sessão do Claude Code no notebook Windows. Cada etapa de trabalho tem a sua seção; as
próximas entram no fim.

## Antes de começar

- O trabalho está na branch `feat/proactive`, que contém tudo o que havia em `feat/voice-fixes`
  (etapas 1 e 2). Quando este texto foi escrito ela **não aparecia no GitHub** (pelas referências
  do clone do servidor): o dono faz o push no servidor. Depois, no notebook: `git fetch` e
  `git switch feat/proactive`.
- O `.claude/hooks/env_guard.py` deixa o notebook editar só as pastas dele (`frontend/`, `app/`,
  `voice/training/`, `voice/models/`) e os arquivos compartilhados (`docs/`, `CLAUDE.md`, ...).
  `backend/`, `voice/` (o resto), `firmware/` e `deploy/` mudam só no servidor. Se algo lá precisar
  mudar, anote e avise o dono.

## Etapa 1: correções de voz (Spec 13)

Desenho: `docs/superpowers/specs/2026-12-22-voice-fixes-design.md`. A parte do servidor está
escrita e testada em software. Nada foi implantado nem testado à mão: nem conversa real com o
Gemini, nem a placa. O filtro do dono não foi treinado no serviço. As linhas citadas abaixo são as
desta branch.

### A. Regra de despertar do painel

Hoje `onWakeChunk` (`frontend/live.js`, linha 278) abre a conversa com **um** resultado acima de
`WAKE_THRESHOLD` (0,5, em `frontend/wake.js`). O servidor (`_heard_wake` em
`voice/voice/session.py`) usa esta regra:

1. Conte os quadros **seguidos** com score `> 0,5` e guarde o maior score dessa sequência.
2. Abra no primeiro quadro em que a sequência tem **3 ou mais** quadros **e** o maior é
   `>= 0,87`. Não é uma checagem única no terceiro quadro: a sequência pode passar de 3 e abrir
   depois.
3. Um quadro `<= 0,5` zera a contagem e o maior. Abrir a conversa também zera.

No painel, um quadro é um `wake.push` (o worklet entrega 1280 amostras, 80 ms). Zere a contagem
também onde há `wake.reset()`: no descarte por atraso dentro de `onWakeChunk`, em `setWake` e em
`settle`.

- Onde: uma função pura exportada em `frontend/wake.js` (recebe os scores um a um e diz se abre),
  usada por `onWakeChunk`.
- Testes (`frontend/tests/`): `0,6 0,9 0,6` abre no terceiro; `0,6 0,6 0,6` não abre, e um `0,88`
  em seguida abre; um pico antes de um quadro baixo não vale para a sequência seguinte; `0,5`
  exato zera; `0,87` exato passa.
- **Antes de fixar o 0,87, meça com a voz do dono.** O modelo é o mesmo, o caminho do áudio não:
  o navegador aplica ganho automático, redução de ruído e cancelamento de eco, a reamostragem é
  outra, e o servidor ainda zera o score sem voz (VAD do openWakeWord, `vad_threshold` 0,5), o que
  o painel não faz. Registre no console o tamanho e o pico de cada sequência em várias chamadas
  reais e com a TV ligada, escolha o valor e tire o registro antes do commit.
- No mesmo commit, atualize a linha "threshold 0.5" de `docs/web-api-contract.md` (seção Voice).

### B. Botão "só a minha voz" (painel e app)

Rotas (Bearer como as outras; detalhes em `docs/web-api-contract.md`):

- `GET /api/v1/voice/owner-only` → `200 {linked, on, ready}`.
- `POST /api/v1/voice/owner-only` com `{"on": true|false}` → `200` (`ActionSchema`) ou erro com
  `detail` em pt-BR.

| Resposta | O que o botão mostra |
|---|---|
| `GET` com `linked: false` | desabilitado, "O cliente de voz do servidor está desligado." |
| `GET` com `linked: true, ready: false` | desligado e desabilitado, "Ainda não treinei com a sua voz." |
| `GET` com `linked: true, ready: true` | habilitado, posição = `on` |
| `POST` 200 | a mensagem da resposta; releia o `GET` |
| `POST` 503 (voz desligada) | o `detail`; releia o `GET` |
| `POST` 409 (sem treino, só ao ligar) | o `detail`; fica desligado |
| `POST` 504 (sem confirmação em 2 s) | estado desconhecido; releia o `GET` e mostre o que vier |

Logo depois que o cliente de voz conecta, `ready` e `on` vêm `false` até ele informar.

O filtro vale só para o microfone do servidor, não para a "Escuta ativa" do painel. Ele é uma
comodidade contra TV e visitas, não uma tranca. A rota só existe no servidor depois que esta
branch for implantada; até lá, teste com o mock do painel.

Painel, na tela Ajustes (`#sec-settings` em `frontend/index.html`), perto do volume do servidor:

- Use o `button.sw` com `aria-pressed`, como o `#wake-toggle`.
- `frontend/api.js`: as duas chamadas e o ramo no mock (ao lado do de `speaker`).
- `frontend/app.js`: uma função de carga como `loadSpeaker`, chamada nos mesmos dois lugares, um
  ramo em `refreshAll` e um elemento `data-note` para a seção (sem ele `note()` não mostra nada).
- **Armadilha:** `handleError` troca o `detail` de todo erro 5xx por texto genérico. Com
  `runAction` puro, o 503 viraria "O servidor falhou ao executar." Trate o 503 desta rota.

App (`app/android/`):

- `Api.kt` e `Models.kt`: como `speaker()` / `setSpeaker()` / `Speaker`.
- `ui/HouseTab.kt`: um `Switch` junto de `ServerSpeakerCard` ("Voz do Byte no servidor").
- **Armadilha:** `ui.run` (`ui/Components.kt`) só recarrega no sucesso e no 504. Ligue o `Switch`
  ao `on` do servidor, não a um estado otimista, ou ele fica na posição errada após 503 ou 409.

### C. A conversa do painel e do app fecha enquanto o dono fala?

O defeito do cliente do servidor (fechar 8 s depois, com o dono ainda falando) **não aparece igual
em nenhum dos dois**. Isto vem da leitura do código; não foi testado.

- **Painel:** o relógio próprio é de 12 s (`IDLE_SECONDS`) e `onLiveChunk` (`frontend/live.js`,
  linhas 458 a 460) o reinicia a cada quadro com voz. Limite: "voz" é um volume fixo
  (`SPEECH_ON_RMS` 0,03, `SPEECH_OFF_RMS` 0,015). Fala baixa pode não contar; ruído constante pode
  segurar a sessão.
- **App:** `Live.kt` não tem relógio de silêncio. A sessão acaba por toque, pelo servidor ou por
  falha.
- **Nos dois:** nenhum manda `{"type":"speaking"}`, então dependem do relógio do servidor (30 s,
  `BYTE_LIVE_IDLE_SECONDS`). Com Gemini, cada pedaço de transcrição agora reinicia esse relógio
  (`backend/app/adapters/gemini/live_events.py`). Com OpenAI o adaptador só informa o início da
  fala e a transcrição final, então uma fala de mais de 30 s pode ser cortada. Não conferi qual
  provedor o servidor usa.

Correção recomendada: enquanto o dono fala, mandar `{"type":"speaking"}` no máximo a cada 2 s. O
servidor segura o relógio dele por até 120 s por vez de fala.

- Painel: em `onLiveChunk`, quando `voiced === 'speech'` e o player não está tocando. Teste em
  `frontend/tests/live.test.mjs` uma função pura que limita o envio (primeiro na hora, nada antes
  de 2 s, outro depois).
- App: `record()` em `Live.kt` não mede volume. É preciso medir (RMS) antes, calibrar no celular,
  e testar o limitador num teste JVM em `app/android/app/src/test/`.

### D. Treinar o novo "Ei Byte"

1. No servidor, o dono rotula as gravações (`docs/VOICE.md`, "Labelling the recordings"): no
   mínimo 20 "era eu" e 10 "não era".
2. No servidor, gera o pacote. O serviço real de lá roda como `master` em
   `/home/master/byte/voice` (o `docs/VOICE.md` descreve a instalação em `/opt/byte`), e precisa
   do código desta branch. Comando não executado:

   ```bash
   cd /home/master/byte/voice
   STATE_DIRECTORY=/var/lib/byte-voice .venv/bin/python -m voice.pack --out ~/treino-ei-byte.zip
   ```

3. Copie o zip para o notebook. O `LEIA-ME.md` dentro dele tem os passos do treino; siga-os (o
   texto vem de `voice/voice/pack.py`). Eles não foram testados no Windows.
4. **Prova:** `python -m voice.replay` na pasta `teste/`, com o modelo atual e com o novo (os
   comandos estão no `LEIA-ME.md`). **Aceite só se** o novo não perder mais chamadas do dono e
   abrir menos conversas falsas. Cada gravação termina onde o modelo atual disparou, então o
   número de chamadas mantidas é um mínimo.
5. O 0,87 foi medido com o modelo atual. Rode o replay do novo também com outros `--min-peak`. Se
   o valor mudar, mude `BYTE_VOICE_MIN_PEAK` no servidor e a constante do painel.
6. Arquivos: o `.onnx`, renomeado `ei_byte.onnx`, vai para `voice/models/` **e**
   `frontend/models/` (hoje são idênticos), com commit no notebook. O `.tflite` é entregue a uma
   sessão do servidor; o firmware ainda não o usa.
7. Depois de implantar o modelo novo, no servidor: treine de novo o filtro do dono, se ele for
   usado (`python -m voice.owner train`), e reinicie o `byte-voice`.

### Checklist da etapa 1

- [ ] Branch `feat/proactive` baixada
- [ ] A: medição com a voz do dono, regra, testes (`node --test frontend/tests/*.test.mjs`),
      `docs/web-api-contract.md`
- [ ] B: botão no painel (e mock)
- [ ] B: botão no app
- [ ] C: `speaking` no painel
- [ ] C: `speaking` no app
- [ ] D: pacote gerado no servidor, treino, replay, decisão
- [ ] D: modelo em `voice/models/` e `frontend/models/` (só se aceito)
- [ ] Avisar o dono do que o servidor precisa fazer (implantar, `min_peak`, filtro, `.tflite`)

## Etapa 2: um Byte que fala primeiro (Spec 14)

Desenho: `docs/superpowers/specs/2026-12-22-proactive-design.md`. O servidor está escrito e testado
em software; nada foi implantado. As rotas abaixo só existem no servidor depois do deploy desta
branch; até lá, use o mock do painel. Contratos completos: `docs/byte-api.md` e
`docs/web-api-contract.md`.

### A. App: presença por geofence

O app diz ao Byte se o dono está em casa ou fora. Fora de casa, o que o Byte puxa sozinho vai para
o celular em vez do alto-falante, os lembretes do dono são copiados para o celular, sair com o ar
ligado gera um aviso e voltar roda a cena `chegada`, se ela existir.

**Contrato** (Bearer como as outras rotas):

| Chamada | Resposta |
|---|---|
| `POST /api/v1/presence` com `{"state": "home"}` ou `{"state": "away"}` | `204` sem corpo |
| Qualquer outro valor ou campo a mais (latitude, horário, ...) | `422`, nada é guardado |
| Sem token ou token vencido | `401` (o `Api.call` já renova e repete) |

A presença **nunca leva coordenadas**. O `PUT /phone/location` que o app já usa (`Where.kt`, só
com o app aberto) continua igual e é outra coisa.

**Quando enviar, e por que repetir** (de `backend/app/application/presence.py`):

- Em cada entrada e saída.
- De novo a cada 3 horas, mais ou menos, com o estado atual. Um relato com mais de **24 h** vale
  como "em casa": sem repetir, o Byte voltaria a falar para a casa vazia. O `home` seguinte não
  contaria como mudança (a cena `chegada` não rodaria), e um `away` repetido depois de vencido
  conta como uma nova saída (avisa outra vez do ar ligado). O limite é 24 h; as 3 horas são
  recomendação, para sobrar folga com o Doze e com o Tailscale desligado.
- Um envio que falhou precisa ser refeito, **principalmente o `home`**: enquanto ele não chega, o
  servidor continua achando que o dono está fora, por até 24 h. Refaça com o estado atual, nunca
  com um antigo guardado em fila.
- Repetir o mesmo estado dentro das 24 h não dispara nada; só renova o prazo.

**Permissões** (`AndroidManifest.xml`): `ACCESS_FINE_LOCATION` e `ACCESS_COARSE_LOCATION` já
existem. Faltam `ACCESS_BACKGROUND_LOCATION` e `RECEIVE_BOOT_COMPLETED`; troque também o
comentário "foreground only" que está lá.

- **Desligado de fábrica.** Um `Switch` "Avisar o Byte quando eu saio de casa".
- Ao ligar, primeiro uma tela explicando: o que é enviado (só "em casa" ou "fora"), que o ponto de
  casa fica só no celular e que o Android vai pedir "Permitir o tempo todo".
- O Android 11 ou mais novo (o `minSdk` é 30) não dá a localização em segundo plano junto com a
  outra: peça primeiro a de primeiro plano (precisa ser a **precisa**) e depois, sozinha, a
  `ACCESS_BACKGROUND_LOCATION`, que leva o dono aos ajustes do sistema. Sem ela, o `Switch` fica
  desligado e diz o que falta.

**Sem dependência nova.** O app não tem a geofence do Google (`play-services-location`), só o
Firebase. Use o que é da própria plataforma:

- `LocationManager.addProximityAlert(lat, lon, raio, -1, pendingIntent)` para a transição na hora.
  O `PendingIntent` aponta para um `BroadcastReceiver` seu, precisa de `FLAG_MUTABLE` (o sistema
  acrescenta `KEY_PROXIMITY_ENTERING`) e some no reinício e na atualização do app.
- Um `JobScheduler` periódico (3 h, com rede, `setPersisted(true)`) que lê a posição, calcula a
  distância até a casa e envia o estado. Ele cobre a repetição, o envio que falhou e um alerta que
  não veio. Para a falha na hora da transição, agende também um job único com rede e backoff.
- Se os testes no celular mostrarem que o alerta da plataforma falha muito, a alternativa é
  `com.google.android.gms:play-services-location` (`GeofencingClient`). **É dependência nova: só
  com o aceite do dono.**

**Onde, no código** (`app/android/app/src/main/java/dev/bytehome/app/`):

- Arquivo novo, por exemplo `Presence.kt`: o receiver, o job e o registro, no estilo do `Where.kt`
  (mesma lista de provedores).
- `Api.kt`: `suspend fun reportPresence(state: String) { call("POST", url("presence"),
  buildJsonObject { put("state", state) }) }`, ao lado de `reportLocation`.
- `Vault.kt`: ligado/desligado, o ponto de casa e o último estado. O ponto é gravado por um botão
  "Estou em casa agora"; raio sugerido de 200 m.
- `ui/HouseTab.kt`: o `Switch` e o botão, junto de `ServerSpeakerCard`.
- Registre de novo em `BOOT_COMPLETED`, em `MY_PACKAGE_REPLACED` e ao abrir o app (um "forçar
  parada" cancela tudo).

O token não impede o envio em segundo plano: a chave do Keystore em `Vault.kt` não exige
biometria (o bloqueio é só da tela, em `MainActivity`), e `ByteApp.onCreate` monta o `Api` em
qualquer processo, como o `ByteMessaging` já usa. No receiver use `goAsync()` com um limite de uns
8 s, como o `FETCH_MS` do `Push.kt`. A VPN do Tailscale precisa estar ligada.

Para não ficar piscando na borda: conte como fora só se a distância menos a precisão passar do
raio. Ao desligar o `Switch` (ou sair da conta), remova o alerta e o job; se o último estado
enviado foi `away`, mande `home` uma vez, senão o Byte fica até 24 h sem falar em casa. Esse
`home` roda a cena `chegada`, se existir. Ao sair da conta, faça isso **antes** de `api.logout()`: ele
apaga o token primeiro, e um `home` enviado depois leva `401`.

**Conferir à mão** (servidor implantado, celular com o app):

1. Ligue, grave o ponto de casa e rode `GET /api/v1/presence`: `state` `home`.
2. Afaste-se com o app fechado: `away` em poucos minutos, com `since` novo.
3. Com o ar ligado, saia: chega "Você saiu e o ar ficou ligado: ...".
4. Volte depois de 10 min ou mais: `home`; se houver cena `chegada`, ela roda.
5. Reinicie o celular sem abrir o app, saia e confira de novo.
6. Saia com o Tailscale desligado e religue: o estado chega sozinho.

### B. Painel e app: `holiday` no Hoje

`GET /api/v1/today` pode trazer um item
`{"time": null, "kind": "holiday", "title": "<nome>", "detail": null, "status": null, "id": null}`,
o primeiro da lista. No feriado não vêm os itens `alert` dos blocos de Go e corrida. `unavailable`
pode trazer `"holidays"`. O feriado não é tarefa: não entra em "Falta:" nem em contagem nenhuma.

Painel:

- `frontend/today.js`, `KIND`: `holiday: { icon: 'flag', word: 'feriado' }`. Hoje ele cairia no
  ícone `dot` com a palavra "holiday".
- `frontend/app.js`: o desenho `flag` em `ICON`, uma cor em `KIND_RGB`, `holidays: 'feriados'` em
  `SOURCE_WORD`.
- `frontend/app.js`: tire `kind === 'holiday'` de `renderProgress` (total, feitos e "Falta:"), do
  `setCount('today', ...)` e do "N itens" de `#today-sub` em `renderToday`, e da contagem de
  `PREVIEW.today`. Hoje ele apareceria
  como "Falta: <nome do feriado>." o dia inteiro. Um dia só com o feriado é "Dia livre".
- `frontend/api.js`, mock de `/today`: um item `holiday` para ver a tela.
- Teste em `frontend/tests/today.test.mjs`: `KIND.holiday` e a função que filtra o que conta.

App:

- `ui/Round2Ui.kt`: `"holiday" -> Icons.Filled.Celebration` em `kindIcon` e uma cor em
  `kindTint`. O app não mostra a palavra do tipo, então em `TodayPanel` use
  `item.detail ?: "feriado"` para esse item.
- `ui/Round2Ui.kt`, linha "Sem resposta:": traduza `holidays` para "feriados" (hoje os nomes
  saem crus). O app não tem "Falta:" e o widget não mostra o Hoje.

Conferir: ensine um feriado para hoje ("hoje é feriado aqui, chama Teste"), abra o Hoje nos dois
e depois "esquece o feriado Teste".

### C. Painel e app: perguntas do Byte

O Byte pode perguntar algo ("Terminou: ...?", "Amanhã é feriado, ... Pulo as ações de dias
úteis?", "Quer que eu faça isso sozinho?"). O que chega a cada cliente hoje:

- **App:** só pela notificação, quando o dono está fora, ou 60 s depois da hora se o cliente de
  voz do servidor estiver desligado. `GET /phone/notices/{id}` traz o texto em `body` e `link: "agenda"`. **Não há
  marca de pergunta nem as opções**, e o `id` não é o do lembrete. Não invente botões de "sim" e
  "não": o servidor ainda não diz o que é pergunta.
- **Painel:** nada. O `GET /reminders` não lista os avisos `auto-` e o `/ws/panel` não avisa.
- O `"ask": true` vai só em `/ws/notifications`, que é do cliente de voz do servidor. **Não
  conecte o painel nem o app nesse socket**: ele tem um ouvinte só, e um novo derruba a voz.

A resposta vai pelo chat que já existe: `POST /api/v1/messages` com `{"content": "sim"}` (ou
"não", "só o mínimo"), em qualquer `conversation_id`, até **15 minutos** depois de a notificação
sair. O servidor conta ao modelo o que foi perguntado, e ele aplica a resposta. Uma conversa
`/live` aberta nesse prazo também sabe da pergunta. Se a conversa tiver uma ação esperando
confirmação, o "sim" vale para a ação.

**Nada a construir por enquanto.** Botões de resposta exigem que o servidor mande a marca e as
opções no aviso; se o dono quiser, é pedido para uma sessão do servidor.

Conferir: com o celular fora ou o cliente de voz parado, espere uma pergunta, abra o chat do app
ou do painel e responda; a resposta deve dizer o que foi feito.

### D. Linha de presença no painel ou no app

`GET /api/v1/presence` → `200 {"state": "home" | "away" | "unknown", "since": "<ISO 8601>" | null}`.
`since` é quando o estado mudou. `unknown` (com `since: null`): nunca houve relato, o último tem
mais de 24 h ou não deu para ler. `401` sem token.

| `state` | Linha |
|---|---|
| `home` | "Em casa desde 18:40" |
| `away` | "Fora desde 08:15" |
| `unknown` | nada (o Byte trata como em casa) |

Se `since` não for de hoje, mostre também o dia.

- Painel: `presence: () => request('GET', '/presence')` em `frontend/api.js` (com o ramo no mock,
  ao lado do de `speaker`); um `<p class="muted" id="presence-line">` em `#sec-settings`
  (`frontend/index.html`); uma `loadPresence` em `frontend/app.js`, chamada onde `loadSpeaker` é
  chamada no início e no intervalo de 60 s. Erro esconde a linha.
- App: `@Serializable data class Presence(val state: String = "unknown", val since: String? =
  null)` em `Models.kt`, `suspend fun presence(): Presence = get("presence")` em `Api.kt`, a linha
  em `ui/HouseTab.kt`.

Conferir: compare com o que o app de presença enviou por último.

### Checklist da etapa 2

- [ ] B: `holiday` no painel (com teste e mock)
- [ ] B: `holiday` no app
- [ ] A: presença no app (permissões, desligado de fábrica, repetição)
- [ ] A: conferido no celular; decidir com o dono se o alerta da plataforma basta
- [ ] D: linha de presença (opcional)
- [ ] C: nada a construir; conferir a resposta pelo chat
