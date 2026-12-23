# Pendências do Byte (23/12/2026)

A API com as quatro etapas está **no ar** no servidor desde 23/12/2026. Este arquivo lista o que
ainda depende de você, na ordem.

## O que muda em cada queixa sua

| Queixa | O que muda | Ainda depende de você |
|---|---|---|
| 1. Acorda sem ser chamado | Modelo novo (`novo2`) e pico mínimo de 0,87. Nas gravações de teste, as conversas falsas caem de 6 para 1 em 10, sem perder chamada sua | Ligar o modelo e reiniciar a voz (passo 1); confirmar no uso real |
| 2. Falha em conversa longa | O microfone detecta voz de verdade, a conversa não fecha com você falando, e avisos longos voltam a tocar em casa | Provar numa conversa real com o Gemini: só foi testado em software |
| 3. Mais proativo e útil | Perguntas do Byte, feriados, contas, foco, "algo que eu deva saber?", encomendas | Horário de silêncio, contas e chaves (passos 2 e 3) |
| 4. Personalidade e funções | Frases variadas, humor, diário, recado de voz, "cadê meu celular?" | Escrever a persona, telas do painel e do app (passo 6) |

Defeito achado no caminho: de 16 a 21/12 o resumo das 9:30, o lembrete das 21:45 e o relatório
semanal **nunca tocaram em casa**. A mensagem passava do limite da conexão da voz e a conexão caía.
Em 23/12 às 9:30 aconteceu de novo. Só o reinício da voz (passo 1) aplica a correção.

## 1. Terminar a publicação

Já feito: código na `main` local do servidor, API reconstruída, imagem antiga guardada como
`byte-api:antes`, branch `feat/parcels` no GitHub. Falta:

1. **Ligar o modelo novo e reiniciar a voz.** No arquivo de configuração da raiz do projeto
   (`/home/master/byte`), deixe **as duas linhas juntas** e rode `sudo systemctl restart byte-voice`:

   ```
   BYTE_VOICE_WAKE_MODEL=/home/master/ei_byte_novo2.onnx
   BYTE_VOICE_PATIENCE=2
   ```

   Só o modelo, sem a segunda linha, perde 2 de cada 9 chamadas suas. Reiniciar sem nenhuma das
   duas também funciona: código novo com o modelo de outubro.
2. **Juntar o PR** de `feat/parcels` na `main` do GitHub com "Create a merge commit". O notebook
   depende disso.

Se o modelo novo piorar: volte a primeira linha para `models/ei_byte.onnx`, apague a segunda e
reinicie a voz. Não apague `/home/master/ei_byte_novo2.onnx` enquanto a configuração apontar para ele.

Cuidado: `/home/master/byte/android/` não está no git nem é ignorada, e tem um arquivo de segredos
(`byte.secrets.properties`). Não use `git add -A` nessa pasta.

Primeiro teste, por voz: faça uma pergunta de resposta longa, espere acabar e responda em seguida.
Depois espere uma pergunta do Byte, responda "sim" e veja se ele aplicou.

Para voltar atrás, nesta ordem (depois da troca de branch o `docker compose` não funciona, porque
a branch antiga não tem o `docker-compose.muse.yml`):

```bash
docker tag byte-api:antes byte-api && docker compose up -d --no-build api
git switch feat/esp32-firmware && sudo systemctl restart byte-voice
```

## 2. Decisões suas

- **Horário de silêncio.** Vem desligado, então o Byte pode puxar assunto de madrugada. Sugestão:
  `BYTE_QUIET_HOURS=23:00-08:00`. Lembretes e alarmes seus tocam do mesmo jeito.
- **Persona.** Copie um exemplo de `docs/persona-example.md` para um arquivo `persona.md`, ajuste e
  rode `docker compose cp persona.md api:/app/data/persona.md`. Vale na hora.
- **Voz dos lembretes.** Piper (local) continua. Para ouvir a do Gemini:
  `cd /home/master/byte/backend && .venv/bin/python scripts/voice_samples.py`. É cobrada por uso, o
  texto vai para o Google, e o preço dobra em 01/01/2027. Liga com `BYTE_SPEECH_PROVIDER=gemini`.
- **Placa ou voz do servidor.** As duas usam as mesmas duas conexões e só cabe uma. Veja o passo 7.

Toda mudança de configuração vale depois de `docker compose up -d api`.

## 3. Contas e chaves

| Para quê | Onde | Variável | Sem ela |
|---|---|---|---|
| Rastrear por código | conta grátis em <https://pacotevicio.dev> | `BYTE_PACOTEVICIO_KEY` | o código só fica na lista |
| Ler e-mails de pedidos | Google Cloud Console, no projeto da Agenda | `BYTE_GMAIL_REFRESH_TOKEN` | nenhum e-mail é lido |

O passo a passo do Gmail está em `docs/jarvis/FEATURES.md`, seção Encomendas: ligar a API, dar o
escopo só de leitura, tirar o app de "Testing" (senão o login vence em 7 dias) e rodar
`backend/scripts/gmail_login.py`.

**Amostras das lojas.** Os padrões da Amazon, do Mercado Livre e do Magalu foram escritos sem
nenhuma mensagem real. Separe dois ou três e-mails de cada loja (enviado, saiu para entrega,
entregue), com assunto, remetente completo e texto. Tire nome, endereço, CPF e pagamento. O mesmo
vale para os avisos dos apps no celular.

Links públicos de rastreio já funcionam sem conta.

## 4. Rotular e treinar de novo (só se precisar)

O `novo2` foi treinado com 117 chamadas suas e testado em só 19 gravações. Se ele ainda acordar
sozinho ou não ouvir você, rotule as gravações novas: no mínimo 20 "era eu" e 10 "não era". Num
terminal do servidor:

```bash
cd /home/master/byte/voice
STATE_DIRECTORY=/var/lib/byte-voice .venv/bin/python -m voice.review --host-name server.tail000a86.ts.net
```

Em outro terminal, abra a página para o celular ou o notebook:

```bash
tailscale serve --bg --https=8445 http://127.0.0.1:8099
```

Endereço: <https://server.tail000a86.ts.net:8445>. A página não tem senha: enquanto estiver aberta,
qualquer aparelho da sua Tailscale ouve as gravações. Ao terminar, pare o programa com Ctrl+C e
rode `tailscale serve --https=8445 off`.

Depois gere o pacote (inclui as gravações de outubro), copie para o notebook e siga o `LEIA-ME.md`:

```bash
cd /home/master/byte/voice
STATE_DIRECTORY=/var/lib/byte-voice .venv/bin/python -m voice.pack \
    --october /home/master/Projetos/byte-extras/BYTE/wakeword_data --out ~/treino-ei-byte.zip
```

Ouça também `20261221T141557Z_0.94.wav`, em `/var/lib/byte-voice/voice_clips`: é a única falsa que
passa em todos os modelos e pode estar marcada errada.

## 5. Filtro de voz

**Filtro "só a minha voz"** (opcional): `STATE_DIRECTORY=/var/lib/byte-voice .venv/bin/python -m
voice.owner train`, depois reinicie a voz. Deixe desligado se o teste reconhecer menos de 9 em cada
10 chamadas. Ele barra cerca de metade das outras vozes. Treine de novo se o modelo mudar.

## 6. Painel e app, no notebook

Tudo está em `docs/handoff-notebook.md`, com ordem de trabalho, rotas, permissões do Android e
listas. Comece depois de juntar o PR, numa branch nova. Principais itens: modelo novo e regra de
despertar do painel, presença em casa ou fora, telas de status, foco e diário, recado de voz, celular tocando,
compartilhar com o Byte, modo mesa e Encomendas.

## 7. Corpo (ESP32-S3)

| O quê | Valor |
|---|---|
| Servidor | `192.168.0.44`, porta 443 (já aberta na rede de casa) |
| Conversa | `wss://192.168.0.44/api/v1/live` |
| Lembretes e status | `wss://192.168.0.44/api/v1/ws/notifications` |
| Login | `https://192.168.0.44/api/v1/auth/refresh` |
| Certificado | raiz local do Caddy, gravada na placa |

Nada disso é digitado na placa. `firmware/tools/provision.sh` pede o Wi-Fi (só 2,4 GHz) e o token
mestre, busca o certificado e gera `out/nvs.bin`. Rode depois do passo 1. Compilação e gravação
estão em `firmware/README.md`. Reserve o IP `192.168.0.44` no roteador: se ele mudar, a placa perde
o servidor.

- Antes de usar a placa, desligue a voz do servidor: `sudo systemctl disable --now byte-voice`.
- A placa ainda não ouve "Ei Byte": a conversa começa com um toque na tela. Falta treinar um modelo
  microWakeWord, diferente do `novo2`.
- O firmware compila, mas nunca rodou na placa.

Endereço para o painel e o app fora de casa: `https://server.tail000a86.ts.net` (só na Tailscale).

## 8. O que não foi testado de verdade

Gemini ao vivo com as mudanças, microfone, placa, celular, Notion, FinFlow, ar-condicionado, Google
Tasks, PacoteVício, Gmail e página de rastreio de loja. Os testes usaram substitutos. Duas exceções
reais: a consulta de feriados e a leitura de uma página pública comum.

## 9. Limites conhecidos

- Aviso longo leva até uns 30 s para começar, e um alarme pode esperar atrás dele.
- Página com login ou montada por scripts não dá para acompanhar. Só os 10 primeiros links são
  lidos. Páginas que mudam a cada leitura podem gastar as 20 leituras diárias do modelo, e o
  diagnóstico não mostra isso.
- Um link que aponte para o IP público da sua própria casa passa na checagem de segurança.
- Aviso de loja sem número de pedido vai para a única encomenda aberta daquela loja, mesmo que seja
  de outra compra. Dois avisos idênticos em 24 h contam como um.
- Encomenda não entregue fica na lista até você apagar. Não dá para apagar por voz.
- Com você fora de casa, os seus lembretes também vão para o celular.
- "Menos disso" não silencia o aviso de ar ligado ao sair.
- As palavras ditas ao diário passam pelo provedor do modelo e ficam no histórico do chat. O resumo
  é falado no relatório semanal.
- O sinal "Lynus terminou" fica vazio neste servidor: o terminal de projetos só funciona no Windows.
- `CalendarError` apareceu 12 vezes em 7 dias nos registros de produção. O Byte tenta de novo
  sozinho; a causa não foi investigada.
- A trava que protege o arquivo de segredos bloqueou alguns comandos inofensivos só por citarem o
  nome dele. Nenhum segredo foi lido.
