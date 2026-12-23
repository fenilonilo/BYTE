# Passagem para o notebook

Para a sessão do Claude Code no notebook Windows. Cada etapa de trabalho tem a sua seção; as
próximas entram no fim.

## Antes de começar

- O trabalho está na branch `feat/voice-fixes`. Quando este texto foi escrito ela **não estava no
  GitHub**: o dono faz o push no servidor. Depois, no notebook: `git fetch` e
  `git switch feat/voice-fixes`.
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

- [ ] Branch `feat/voice-fixes` baixada
- [ ] A: medição com a voz do dono, regra, testes (`node --test frontend/tests/*.test.mjs`),
      `docs/web-api-contract.md`
- [ ] B: botão no painel (e mock)
- [ ] B: botão no app
- [ ] C: `speaking` no painel
- [ ] C: `speaking` no app
- [ ] D: pacote gerado no servidor, treino, replay, decisão
- [ ] D: modelo em `voice/models/` e `frontend/models/` (só se aceito)
- [ ] Avisar o dono do que o servidor precisa fazer (implantar, `min_peak`, filtro, `.tflite`)
