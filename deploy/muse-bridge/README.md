# Muse bridge — runbook

Servidor MCP que a Muse consulta para pegar tarefas enfileiradas pelo Byte. Não guarda nenhum
segredo do Byte; só compartilha com ele a fila SQLite (volume `muse-queue`).

## 1. Gerar o token

```bash
python -c "import secrets; print(secrets.token_urlsafe(48))"
```

## 2. Configurar

Copie `deploy/muse-bridge/.env.example` para `deploy/muse-bridge/.env` (fora do git) e preencha:

- `MUSE_BRIDGE_TOKEN`: o token gerado acima (mínimo 32 caracteres, senão a bridge não sobe).
- `MUSE_BRIDGE_PUBLIC_HOST`: o host público do Funnel, sem esquema e sem porta (a bridge acrescenta
  `:10000`), por exemplo `<host>.ts.net`.

## 3. Ativar o override e subir

No `.env` da raiz, acrescente `:docker-compose.muse.yml` ao final da variável `COMPOSE_FILE` que já existe (ela já empilha outros overrides; não a substitua). Depois:

```bash
docker compose up -d --build muse-bridge
docker compose up -d api   # recria a api com o volume da fila
```

## 4. Funnel

**ATENÇÃO: o Funnel vai SOMENTE na porta 10000. A 443 é a API do Byte e a 8443 é outro serviço.
Nunca use `--https=443` nem `--https=8443`.**

```bash
tailscale funnel --bg --https=10000 http://127.0.0.1:8765
```

Teste de fora da rede (4G, sem Tailscale): abra `https://<host>.ts.net:10000/health` e espere
`{"status":"ok"}`.

## 5. Inserir uma tarefa de teste

O `connect()` da bridge cria a tabela se ela ainda não existir, então use-o (a pasta de trabalho
do container é `/app`, onde está o `task_queue.py`):

```bash
docker compose exec muse-bridge python -c "
import uuid
from datetime import datetime, timedelta, timezone
from task_queue import connect
now = datetime.now(timezone.utc)
con = connect('/data/muse/queue.db')
con.execute(
    \"INSERT INTO tasks (id, created_at, expires_at, instruction) VALUES (?, ?, ?, ?)\",
    (uuid.uuid4().hex[:12], now.isoformat(timespec='seconds'),
     (now + timedelta(hours=24)).isoformat(timespec='seconds'), 'Responda apenas: pong'),
)
"
```

## 6. Conectar a Muse

Mande este prompt no app da Muse (ou no muse.ai). Troque `<host>` pelo host do Tailscale:

```text
Crie uma integração personalizada com o meu servidor MCP.
- URL: https://<host>.ts.net:10000/mcp
- Transporte: HTTP (streamable HTTP), respostas em JSON
- Autenticação: bearer token no cabeçalho Authorization. Vou informar o token pela
  tela segura de credenciais, não pelo chat.
Depois de conectar:
1. Liste as ferramentas disponíveis.
2. Chame queue_status e me mostre o resultado.
3. Processe a tarefa pendente seguindo as instruções do servidor
   (take_next_task, executar, submit_result).
4. Salve a integração como uma skill reutilizável chamada "Ponte do agente".
Não chame nenhuma outra ferramenta além dessas.
```

Regras: o token só vai pela tela segura de credenciais, nunca no chat (fica no histórico). Se
a Muse perguntar, transporte é "HTTP" e autenticação é "bearer token". Se ela não conseguir
adicionar um conector personalizado, pare e avise.

## 7. Tarefa recorrente (a cada 15 min)

Peça à Muse: "A cada 15 minutos, use o conector da bridge: chame as tarefas pendentes, execute
cada uma (no máximo 5 por execução) e devolva o resultado de cada tarefa pela própria bridge."

Confirme com `queue_status`: depois de a Muse processar a tarefa de teste, deve aparecer
`done: 1`. Isso só vale enquanto a api do Byte ainda não roda com a fila do Muse; com ela rodando, o Byte anuncia "O Muse terminou: …" e remove a linha em até ~10 s, então `done` volta a 0.

## 8. Desligar (kill switch)

```bash
tailscale funnel --https=10000 off
```

Para parar a bridge: `docker compose stop muse-bridge`.
