# Passagem para o painel web e o app

Para a sessão do Claude Code no notebook Windows: o que o painel (`frontend/`) e o app
(`app/android/`) ainda precisam fazer depois de quatro etapas de trabalho no servidor:

1. **Correções de voz** (Spec 13): regra de despertar, filtro "só a minha voz", modelo novo.
2. **Um Byte que fala primeiro** (Spec 14): presença, feriados, perguntas.
3. **Personalidade e pequenas alegrias** (Spec 15): humor, foco, diário, recados, atalhos.
4. **Encomendas** (Spec 16): lista de pedidos, rastreio e avisos das lojas.

**A API das quatro está no ar desde 23/12/2026**: todas as rotas daqui já respondem em
`https://server.tail000a86.ts.net` (só na Tailscale) e em `https://192.168.0.44` (rede de casa).
Contratos completos: `docs/byte-api.md` e `docs/web-api-contract.md`.

O modelo novo do "Ei Byte" (`novo2`) já foi treinado no notebook. Falta instalá-lo no repositório
(1.D).

## Ordem de trabalho

1. **1.D e 1.A no mesmo commit:** modelo novo e regra de 2 quadros no painel. A regra foi
   medida com esse modelo, então os dois mudam juntos.
2. 1.B e 1.C.
3. Etapas 2, 3 e 4, na ordem das seções; cada uma termina com a sua lista.

## Permissões

| Item | Permissão | Quem concede | Sem ela |
|---|---|---|---|
| 1.A e 1.C no painel, 3.E no painel | microfone do navegador | o dono, no navegador | não há escuta nem gravação |
| 1.C e 3.E no app | `RECORD_AUDIO` (já existe) | o dono, ao ser perguntado | não há conversa nem recado |
| 2.A presença | localização precisa (`ACCESS_FINE_LOCATION`, `ACCESS_COARSE_LOCATION`, já existem) | o dono, ao ser perguntado | não há presença |
| 2.A presença | `ACCESS_BACKGROUND_LOCATION` | o dono, nos ajustes ("Permitir o tempo todo") | o `Switch` fica desligado |
| 2.A presença | `RECEIVE_BOOT_COMPLETED` | só o manifesto | agendar o job com `setPersisted(true)` lança erro |
| 2.A presença | `ACCESS_NETWORK_STATE` (confira no manifesto final; o Android 14 a exige para job que pede rede) | só o manifesto | agendar o job que pede rede lança erro |
| 3.F tocar o celular | `POST_NOTIFICATIONS` (já existe) | o dono, ao ser perguntado | o celular não toca |
| 3.H bloco rápido | `BIND_QUICK_SETTINGS_TILE` no serviço | só o manifesto; o dono arrasta o bloco para a barra | não há bloco |
| 4.D avisos das lojas | `BIND_NOTIFICATION_LISTENER_SERVICE` no serviço, mais o "acesso a notificações" | o manifesto e o dono, à mão nos ajustes | nenhum aviso é repassado |

## Antes de começar

- Tudo (as quatro etapas) entra na `main` pelo PR de `feat/parcels`. Depois que o dono juntar o PR:
  `git switch main`, `git pull` e uma branch nova para este trabalho. Se o PR ainda estiver
  aberto, crie a branch nova a partir de `origin/feat/parcels`. Não faça commit na `feat/parcels`.
- O `.claude/hooks/env_guard.py` deixa o notebook editar só as pastas dele (`frontend/`, `app/`,
  `voice/training/`, `voice/models/`) e os arquivos compartilhados (`docs/`, `CLAUDE.md`, ...).
  `backend/`, `voice/` (o resto), `firmware/` e `deploy/` mudam só no servidor. Se algo lá precisar
  mudar, anote e avise o dono.

## Etapa 1: correções de voz (Spec 13)

Desenho: `docs/superpowers/specs/2026-12-22-voice-fixes-design.md`. Nada foi testado à mão: nem
conversa real com o Gemini, nem a placa. O filtro do dono não foi treinado no serviço. As linhas
citadas neste arquivo são as desta branch.

### A. Regra de despertar do painel

Hoje `onWakeChunk` (`frontend/live.js`, linha 278) abre a conversa com **um** resultado acima de
`WAKE_THRESHOLD` (0,5, em `frontend/wake.js`). O servidor (`_heard_wake` em
`voice/voice/session.py`) usa esta regra:

1. Conte os quadros **seguidos** com score `> 0,5` e guarde o maior score dessa sequência.
2. Abra no primeiro quadro em que a sequência tem **2 ou mais** quadros **e** o maior é
   `>= 0,87`. Não é uma checagem única no segundo quadro: a sequência pode passar de 2 e abrir
   depois. (O padrão do código do servidor é 3; o `novo2` pede `BYTE_VOICE_PATIENCE=2`, porque com 3
   ele perde 2 das 9 chamadas de teste do dono.)
3. Um quadro `<= 0,5` zera a contagem e o maior. Abrir a conversa também zera.

No painel, um quadro é um `wake.push` (o worklet entrega 1280 amostras, 80 ms). Zere a contagem
também onde há `wake.reset()`: no descarte por atraso dentro de `onWakeChunk`, em `setWake` e em
`settle`.

- Onde: uma função pura exportada em `frontend/wake.js` (recebe os scores um a um e diz se abre),
  usada por `onWakeChunk`.
- Testes (`frontend/tests/`): `0,6 0,9` abre no segundo; um `0,9` sozinho não abre; `0,6 0,6 0,6`
  não abre, e um `0,88` em seguida abre; `0,9 0,3 0,6 0,6` não abre (o pico antes de um quadro
  baixo não vale para a sequência seguinte); `0,5` exato zera; `0,87` exato passa.
- **Antes de fixar o 0,87, meça com a voz do dono e o `novo2`.** O modelo é o mesmo, o caminho do áudio não:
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
comodidade contra TV e visitas, não uma tranca.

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

### D. Instalar o modelo novo do "Ei Byte" (`novo2`)

Treinado em 23/12/2026 com as gravações do dono. Em 19 gravações de teste fora do treino (9 chamadas
do dono, 10 falsas), com pico mínimo de 0,87:

| Modelo | 3 quadros: chamadas / falsas | 2 quadros: chamadas / falsas |
|---|---|---|
| Outubro | 9 de 9 / 6 de 10 | 9 de 9 / 6 de 10 |
| **`novo2`** | 7 de 9 / 1 de 10 | **9 de 9 / 1 de 10** |

São poucas gravações, e os 2 quadros foram escolhidos olhando para elas: confirme no uso real.

1. Confira o arquivo `D:\Projetos\Byte\wakeword_train\ei_byte.onnx`: `Get-FileHash` deve dar
   `dedf36830a57188b0dcbb960a8f7bb3dd95ad563e7f9150aecce919a52eba1c0`.
2. Copie para `voice/models/ei_byte.onnx` **e** `frontend/models/ei_byte.onnx`. Os dois têm de ser
   idênticos.
3. Faça o commit junto com a regra de 2 quadros do painel (1.A).
4. Avise o dono quando isso chegar à `main`. No servidor, uma sessão de lá atualiza o código; o dono
   volta `BYTE_VOICE_WAKE_MODEL` para `models/ei_byte.onnx`, **mantém** `BYTE_VOICE_PATIENCE=2` e
   reinicia o `byte-voice`. Até lá o servidor usa a cópia `/home/master/ei_byte_novo2.onnx`: não a
   apague.
5. Se o dono usa o filtro "só a minha voz", ele precisa ser treinado de novo no servidor
   (`python -m voice.owner train`), porque depende do modelo.

Para voltar atrás: modelo de outubro nas duas pastas e `BYTE_VOICE_PATIENCE` removido, juntos.

### Checklist da etapa 1

- [ ] Branch nova criada a partir da `main` já com o PR
- [ ] D: `novo2` em `voice/models/` e `frontend/models/`, hash conferido
- [ ] A: medição com a voz do dono, regra de 2 quadros, testes (`node --test frontend/tests/*.test.mjs`),
      `docs/web-api-contract.md`
- [ ] B: botão no painel (e mock)
- [ ] B: botão no app
- [ ] C: `speaking` no painel
- [ ] C: `speaking` no app
- [ ] Avisar o dono do que o servidor precisa fazer (1.D, passo 4)

## Etapa 2: um Byte que fala primeiro (Spec 14)

Desenho: `docs/superpowers/specs/2026-12-22-proactive-design.md`.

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

## Etapa 3: personalidade e pequenas alegrias (Spec 15)

Desenho: `docs/superpowers/specs/2026-12-22-personality-design.md`. O corpo (ESP32) já mostra humor,
foco e atenção e abre o microfone depois de uma pergunta, mas isso só foi conferido pela
compilação e pelos testes no servidor, nunca na placa.

**Nenhum item abaixo precisa de nada novo no servidor.** A única ressalva está em "I. Modo mesa".

### O status das telas (vale para A, B, C e I)

`GET /api/v1/status` → `200`:

```json
{"mood": "normal", "focus_until": null, "attention": null}
```

| Campo | Valores |
|---|---|
| `mood` | `"animado"`, `"normal"`, `"sonolento"`, `"preocupado"`, `"orgulhoso"`. Valor desconhecido: trate como `normal`. |
| `focus_until` | `null` ou ISO 8601 com fuso, às vezes com microssegundos (`2026-12-23T14:05:00.123456-03:00`). |
| `attention` | `null`, `"lynus"` ou `"claude"`. |

- **Painel:** o `/ws/panel` já manda `{"type":"status","mood","focus_until","attention"}` ao
  conectar e a cada mudança, e hoje `frontend/panel-socket.js` ignora. Acrescente um `onStatus`
  que recebe a mensagem inteira (é o único tipo com dados) e teste em
  `frontend/tests/panel-socket.test.mjs`. Para o mock e o primeiro desenho:
  `status: () => request('GET', '/status')` em `frontend/api.js`.
- **App:** não tem `/ws/panel`. Leia `GET /status` ao voltar para a tela e depois de cada turno de
  chat ou voz, como já faz com a câmera ao vivo (`MainScreen` em `ui/Screens.kt`), e a cada 30 s
  com a tela aberta. Em `Models.kt`: `@Serializable data class Status(val mood: String = "normal",
  @SerialName("focus_until") val focusUntil: String? = null, val attention: String? = null)`; em
  `Api.kt`: `suspend fun status(): Status = get("status")`.
- **Nenhum dos dois** conecta em `/ws/notifications`: ele tem um ouvinte só e derruba a voz.

### A. Humor e atenção no átomo

- Humor: `createAtom` (`frontend/atom.js`) só tem `setState` e `setLevel`, com os estados `idle`,
  `listening`, `thinking` e `speaking`. Acrescente um `setMood(mood)` que muda só o jeito do
  repouso (cor, brilho, velocidade); `normal` é o átomo de hoje. No app, o `atom.js` de
  `app/android/app/src/main/assets/atom/` é cópia do painel: atualize, exponha
  `window.setAtomMood` em `index.html` e passe o humor pelo `Atom(...)` de `ui/Components.kt`.
- Atenção: um sinal pequeno e **parado** (sem piscar) junto do átomo, com texto para leitor de
  tela: "O Lynus terminou." ou "O Claude Code terminou." (pode ter sido falha; o status não diz
  qual). Não mostre durante uma conversa. No painel já existe `#attention-list`, que é outra coisa
  (contas a pagar); não misture.
- Pronto quando: mudando o mock, os cinco humores e o sinal aparecem nos dois; humor desconhecido
  mostra o átomo normal.

### B. Contagem do foco e começar ou parar

- Contagem: minutos que faltam = `focus_until` menos a hora do aparelho, arredondados para cima.
  Conte no cliente (não há aviso por minuto) e esconda assim que a hora passar, sem esperar o
  `null` do servidor, que pode vir até 5 s depois.
- Começar e parar: **não há rota própria**. Use `POST /api/v1/messages` com `content` igual a
  `"foco por 25 minutos"` (ou `"foco por N minutos"`, de 1 a 180, `"foco por meia hora"`,
  `"foco por uma hora"`) e `"para o foco"`. Essas frases são resolvidas sem modelo. Painel:
  `api.chat(...)`; app: `api.message(...)`. Depois releia o status.
- Onde: painel, ao lado do átomo na tela inicial; app, na `HomeTab`.
- Pronto quando: um toque começa, o número desce, outro toque encerra, e um valor de função pura
  (`focus_until`, agora → minutos) está testado em `frontend/tests/` e em
  `app/android/app/src/test/`.

### C. Marcar como visto

`POST /api/v1/status/attention/clear`, sem corpo → `200` com o mesmo objeto do `GET /status`.
`401` sem token. `GET /status` não limpa nada.

- Painel: chame quando o dono abrir a tela do Lynus (para `"lynus"`) ou tocar no sinal. Não limpe
  só porque a página está aberta: um tablet ligado o dia todo apagaria o aviso sem ninguém ver.
- App: ao tocar no sinal.
- Pronto quando: depois do toque o sinal some nos dois (o painel recebe o `status` novo).

### D. Tela do Diário (atrás do bloqueio do aparelho)

| Chamada | Resposta |
|---|---|
| `GET /api/v1/diary?days=30` | `{"entries": [{"id", "at", "text", "summary"}]}`, mais novas primeiro, no máximo 200. `days` de 1 a 366 (fora disso `422`). |
| `DELETE /api/v1/diary/{id}` | `204`; `id` desconhecido `404`. Apaga na hora, sem confirmação do servidor. |

Um mês ilegível no servidor responde `500`.

- App: tela nova, aberta por um botão na `HomeTab`, como `DocumentsScreen`. O app inteiro já fica
  atrás da `LockScreen` e do `FLAG_SECURE` (`MainActivity.kt`), inclusive ao voltar depois de um
  tempo. Peça confirmação antes de apagar.
- Widget, notificação e tela inicial **nunca** mostram texto nem resumo. Não guarde em disco.
- Painel: opcional, e só se o dono quiser, porque o painel não tem bloqueio próprio. **Nunca** no
  modo mesa.
- Pronto quando: lista, abre o texto, apaga, e nada do diário aparece com o app bloqueado.

### E. Botão de recado de voz

`POST /api/v1/speaker/message`, corpo cru `Content-Type: application/octet-stream`: **PCM16 mono
24 kHz**, little-endian, de 0,3 a **30 s** (14.400 a 1.440.000 bytes, número par). O servidor só
confere tamanho e paridade, então a conversão é do cliente: áudio em outro formato toca como ruído.
`?now=true` toca mesmo no horário de silêncio ou no foco.

`202 {"id": "voice-..."}`. Erros (mostre o `detail`, em pt-BR):

| Código | `detail` | O que fazer |
|---|---|---|
| `401` | | renove o token e repita |
| `413` | "Áudio passa de 30 s" | não deve acontecer: pare a gravação aos 30 s |
| `422` | "Áudio deve ser PCM16 mono 24 kHz, de 0,3 a 30 s" | curto demais: peça para gravar de novo |
| `429` | "Muitos recados na fila; espere tocar" | já há cinco esperando |
| `503` | "Nenhum alto-falante conectado" | avise que ninguém vai ouvir |

`202` não quer dizer que já tocou: no silêncio ou no foco ele espera, e é descartado se não tocar
em 10 minutos. Diga "Recado enviado", não "Recado tocado".

- Painel: segure para gravar; a captura de `frontend/live.js` já trabalha em 24 kHz
  (`LIVE_RATE`). **Armadilha:** `handleError` troca o `detail` de todo 5xx por texto genérico;
  trate o 503 desta rota. `request` em `api.js` manda JSON: faça um envio de bytes, com a mesma
  renovação em `401` que `fetchBlob` faz.
- App: `Live.kt` já grava em 24 kHz (`RATE`). `Api.call` manda JSON: faça um `POST` de bytes.
- Pronto quando: gravado no celular, o recado sai na caixa da casa; a conversão e o corte aos 30 s
  têm teste.

### F. Celular tocando quando o `link` é `ring`

"Cadê meu celular?" manda um push urgente com `link: "ring"`. Hoje o app só passa o `link`
adiante (`app/android/app/src/main/java/dev/bytehome/app/Push.kt`, linhas 38 e 39):

```kotlin
message.data["link"].orEmpty(),
message.data["priority"] == "urgent",
```

e, ao tocar na notificação, `ring` cai no ramo genérico (`ui/Screens.kt`, linha 232):

```kotlin
else -> tab = Tab.Home
```

Ou seja: hoje é um aviso alto, uma vez só.

- Faça tocar **até ser dispensado**: com `link == "ring"`, um canal novo (ex.: "achar"; o som de
  um canal já criado não muda) com o som de alarme (`AudioAttributes.USAGE_ALARM`) e
  `notification.flags or Notification.FLAG_INSISTENT`, que repete o som até a notificação ser
  aberta ou apagada. Sem limite de tempo; se o dono quiser um, é `setTimeoutAfter`.
- Mostre antes de buscar o texto: `api.notice` pode levar 8 s.
- Pronto quando: conferido no celular, com a tela apagada, no silencioso e no Não perturbe, o que
  toca e o que não toca; anote o resultado para o dono.

### G. Compartilhar com o Byte

Em outros apps, texto ou link vai para o Byte por uma de duas entradas: "Byte: conversar" (aqui) e
"Byte: rastrear" (4.C).

- `AndroidManifest.xml`: dois `activity-alias` da `MainActivity` (`targetActivity`), cada um com o
  seu `android:label` e um `intent-filter` com `android.intent.action.SEND`, a categoria `DEFAULT`
  e `text/plain`. Leia `Intent.EXTRA_TEXT` no `onCreate` e no `onNewIntent`, como o `Push.LINK`, e
  veja em `intent.component` qual entrada foi usada.
- Só depois do desbloqueio: abra o chat (`ByteSheet`) com o texto **no campo, sem enviar**. O dono
  completa ("anota no diário: ...", "põe na lista ...") e envia por `POST /api/v1/messages`
  (`content` de 1 a 4000 caracteres; corte antes). Texto de outro app nunca vai sozinho ao Byte.
- Pronto quando: compartilhar do navegador preenche o campo, com o app fechado e aberto.

### H. Bloco nos ajustes rápidos

Um `TileService` "Falar com o Byte".

- `AndroidManifest.xml`: serviço com `android.service.quicksettings.action.QS_TILE` e a permissão
  `android.permission.BIND_QUICK_SETTINGS_TILE`.
- O toque abre a `MainActivity` já na conversa (`talking = true` em `ui/Screens.kt`), passando
  pelo desbloqueio de sempre. Não grave com o aparelho bloqueado.
- Pronto quando: puxar a barra, tocar, desbloquear e falar.

### I. Modo mesa (o painel em tela cheia num tablet velho)

- Um modo do painel (ex.: `?mesa=1` ou um botão): tela cheia, átomo grande com humor e atenção,
  hora, contagem do foco e o que já houver no Hoje e no tempo. Sem diário, sem finanças, sem
  saúde, sem encomendas e sem terminal: o tablet fica à vista de quem passa. No Hoje, tire os
  itens `bill` e `parcel`.
- **Não abra o `/ws/panel` nesse modo:** ele tem um painel só, e o tablet e o PC se derrubariam
  (fechamento 4000). Consulte `GET /api/v1/status` a cada 15 a 30 s. Se o dono quiser aviso na
  hora nas duas telas, aí sim é pedido para uma sessão do servidor.
- Use `navigator.wakeLock` para a tela não apagar (só funciona em HTTPS ou `localhost`).
- O tablet faz o login dele (sessão própria, Spec 8); nunca copie o token mestre para uma URL.
- Pronto quando: aberto no tablet o dia todo, sem tirar o PC do ar.

### Checklist da etapa 3

- [ ] Status no painel (`onStatus`) e no app
- [ ] A: humor e atenção no átomo, nos dois
- [ ] B: contagem do foco e começar/parar
- [ ] C: marcar como visto
- [ ] D: tela do diário no app
- [ ] E: botão de recado no painel e no app
- [ ] F: celular tocando até dispensar, conferido no aparelho
- [ ] G: compartilhar com o Byte
- [ ] H: bloco nos ajustes rápidos
- [ ] I: modo mesa

## Etapa 4: encomendas (Spec 16)

Desenho: `docs/superpowers/specs/2026-12-22-parcels-design.md`. Os padrões que leem e-mails e
avisos das lojas foram escritos **sem nenhuma mensagem real**: espere avisos não reconhecidos.

Contratos (Bearer em todas; `Parcel` = `{id, label, product, store, order, code, url, status, eta,
updated, delivered_at, note, sources}`; detalhes em "Parcels" do `docs/web-api-contract.md`):

| Rota | Resposta e erros |
|---|---|
| `GET /api/v1/parcels` | `200 {items: Parcel[], sources: [{name, ok, checked_at}], attribution: {text, url} \| null}` |
| `POST /api/v1/parcels` `{value, label?}` | `200 Parcel`; `422` com `detail`. `value` até 2000, `label` até 80. Pode levar 6 s com link |
| `DELETE /api/v1/parcels/{id}` | `204`; `404` |
| `POST /api/v1/parcels/refresh` | igual ao `GET`, até 30 s; `429` menos de 1 min depois do anterior |
| `POST /api/v1/parcels/notification` | 4.D |

Sem token: `401`. Arquivo ilegível no servidor: `500`.

### A. Tela "Encomendas" (painel e app)

Mantenha a ordem de `items` (o servidor já põe a mais perto de chegar primeiro; entregues ficam 14
dias). `product`, `store` e `note` vêm de fora: mostre como texto, nunca como HTML. Qualquer texto
pode vir `""`.

Em cada encomenda, nesta ordem:

1. Nome: `label`, senão `product`, senão `store`, senão `code`, senão `url`.
2. Situação (tabela abaixo) e, se houver, `note` ("aguardando retirada", "essa página pede login").
3. "Previsto para <`eta`>" (só se não entregue) e "Última novidade: <`updated`>".
4. Loja (`store`: `amazon`, `mercadolivre`, `magalu` ou nome livre), pedido (`order`), código
   (`code`, copiável), "Abrir link" (`url`) e de onde veio (`sources`).

| `status` | Mostrar |
|---|---|
| `pedido` | Pedido feito |
| `enviado` | Enviada |
| `em_transito` | Em trânsito |
| `saiu_para_entrega` | Saiu para entrega, em destaque |
| `entregue` | Entregue, com a data de `delivered_at` |
| `problema` | Problema na entrega, em destaque de alerta |
| `desconhecido` ou outro valor | Sem informação ainda |

Nomes das origens: `manual` "digitado", `gmail` "e-mail", `pacotevicio` "PacoteVício", `link`
"link", `notificacao` "celular".

- Abaixo da lista, para cada item de `sources` com `ok: false`: "Sem resposta: <nome>". A lista
  continua valendo; `checked_at` é a última leitura boa (`null`: ainda não leu).
- Quando `attribution` não é `null`, mostre `text` como **link visível** para `url`. É exigência do
  plano gratuito do PacoteVício, em toda tela que mostra encomendas.
- Apagar: peça confirmação na tela (o servidor apaga na hora). `404`: só recarregue.
- Atualizar: `POST /parcels/refresh`, com indicador (até 30 s). No `429` mostre o `detail`. Pode não
  trazer nada novo: cada origem tem o seu intervalo.
- Painel: tela nova (`sec-parcels`, `data-screen="parcels"`) com item de menu como o de Listas, o
  ramo em `refreshAll` e em `SECTION_TAG`, as chamadas e o mock em `frontend/api.js`.
- App: tela nova aberta por um botão na `HomeTab`, como `DocumentsScreen`; `Parcel` em `Models.kt`,
  as chamadas em `Api.kt`.
- O push de um aviso de encomenda chega com `link: "agenda"`: tocar nele abre a Agenda, não esta
  tela. Abrir a tela certa pede mudança no servidor.

### B. Campo "Rastrear"

No alto da tela, nos dois: um campo para o código ou o link `https`, um campo opcional de nome
(`label`) e o botão. O servidor recusa texto em volta.

- `422`: mostre o `detail` (texto em pt-BR; corte o nome em 80 e o valor em 2000 no campo, senão o
  `detail` vem como lista técnica).
- `200` com `note` preenchida: o link entrou na lista mas não dá para ler. Mostre a `note` na hora:
  ela só vem nesta resposta.
- O mesmo código ou link de novo devolve a mesma encomenda.
- Pronto quando: um código e um link entram pelos dois, e os três erros aparecem.

### C. Compartilhar "Byte: rastrear" (app)

A segunda entrada do 3.G. Depois do desbloqueio, abre a tela Encomendas com o campo preenchido,
**sem enviar**. Extraia no celular o único link ou código do texto compartilhado:

- Um só `https://...` no texto: use o link (sem pontuação no fim).
- Sem link, um só código: 8 a 40 letras e dígitos com pelo menos 4 dígitos, ou o formato dos
  Correios com espaços (`AB 123 456 789 BR`).
- Nenhum ou mais de um: ponha o texto inteiro no campo e deixe o dono cortar.

Faça como função pura, com teste JVM em `app/android/app/src/test/`.

### D. Avisos das lojas (app, `NotificationListenerService`)

O app repassa ao Byte os avisos dos apps da Amazon, do Mercado Livre e do Magalu.

`POST /api/v1/parcels/notification` com
`{"store": "amazon"|"mercadolivre"|"magalu", "title": "...", "text": "...", "at": "<ISO 8601>"}`.
Os quatro campos são obrigatórios e não pode haver outro.

| Resposta | O que o app faz |
|---|---|
| `204` | nada; vale tanto para entendido quanto para não entendido |
| `422` (fora do formato, ou `at` com mais de 24 h ou 5 min adiantado) | descarta |
| `429` (mais de 60 na hora) | descarta |
| sem conexão ou `5xx` | descarta. **Não guarde nem reenvie aviso antigo** |

- **Só três pacotes.** O nome de cada um tem de ser conferido no celular do dono antes de entrar no
  código (ex.: `adb shell pm list packages` com os apps instalados). Todo outro pacote é ignorado
  antes de qualquer leitura.
- **Vai:** a loja (pelo pacote), `EXTRA_TITLE` cortado em 200, `EXTRA_BIG_TEXT` (senão
  `EXTRA_TEXT`) cortado em 500 e `at` = `sbn.postTime` com fuso
  (`Instant.ofEpochMilli(...).toString()`).
- **Nunca vai:** aviso de outro app, imagem, ação, outro campo do aviso. Nada é gravado no celular
  nem escrito em log.
- Ignore resumo de grupo (`FLAG_GROUP_SUMMARY`), aviso fixo (`FLAG_ONGOING_EVENT`) e os que já
  estavam na tela quando o serviço conectou. O mesmo aviso reenviado pelo sistema o servidor já
  descarta.
- **`Switch` "Repassar avisos de lojas" no app, desligado de fábrica** (`Vault.kt`,
  `ui/HouseTab.kt`). Desligado ou sem sessão, o serviço não lê nada. Ao ligar, explique o que é
  enviado (inclusive qualquer outro aviso desses três apps, como mensagem de vendedor, que o Byte
  descarta sem guardar) e abra `Settings.ACTION_NOTIFICATION_LISTENER_SETTINGS`: o dono concede o
  acesso à mão.
- Manifesto: serviço com `android:permission="android.permission.BIND_NOTIFICATION_LISTENER_SERVICE"`
  e o `intent-filter` `android.service.notification.NotificationListenerService`.
- Confira no celular se o Android bloqueia o acesso por ser um app instalado fora da loja
  ("configuração restrita"); se bloquear, o caminho está na tela "Informações do app".
- O Tailscale precisa estar ligado.
- Conferir: `GET /parcels` passa a listar `notificacao` em `sources` depois do primeiro aviso, e o
  diagnóstico "Avisos das lojas (celular)" conta os não reconhecidos. Peça ao dono que copie à
  mão (o app não grava nada) dois ou três avisos reais de cada loja, sem dados pessoais, para uma
  sessão do servidor acertar os padrões.

### E. Encomendas no Hoje

`GET /api/v1/today` pode trazer
`{"time": null, "kind": "parcel", "title": "<nome>", "detail": "<situação>", "status": null,
"id": "<id da encomenda>"}`, e `unavailable` pode trazer `"parcels"`. Não é tarefa: nos mesmos
lugares do `holiday` (2.B):

- Com item `parcel` na tela, vale a regra do `attribution` (4.A): `GET /today` não traz o campo,
  então leia-o em `GET /parcels` e, se não for `null`, mostre o link também no Hoje.
- Painel: `KIND.parcel` (`word: 'encomenda'`), um desenho em `ICON`, uma cor em `KIND_RGB`,
  `parcels: 'encomendas'` em `SOURCE_WORD`, fora do "Falta:", do progresso e das contagens. Item de
  mock em `/today`.
- App: `"parcel"` em `kindIcon` (`Icons.Filled.LocalShipping`) e em `kindTint`; "encomendas" na
  linha "Sem resposta:".

### Checklist da etapa 4

- [ ] A: tela Encomendas no painel (e mock)
- [ ] A: tela Encomendas no app
- [ ] B: campo Rastrear nos dois
- [ ] C: compartilhar para rastrear
- [ ] D: pacotes conferidos no celular
- [ ] D: repasse dos avisos, desligado de fábrica, acesso concedido e testado
- [ ] D: amostras reais copiadas pelo dono para o servidor
- [ ] E: `parcel` no Hoje, nos dois
