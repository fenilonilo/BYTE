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
- `MUSE_BRIDGE_PUBLIC_HOST`: o host público do Funnel, sem esquema, por exemplo
  `<host>.ts.net:10000`.

## 3. Ativar o override e subir

No `.env` da raiz: `COMPOSE_FILE=docker-compose.yml:docker-compose.muse.yml`. Depois:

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

```bash
docker compose exec muse-bridge python -c "
import sqlite3, uuid
from datetime import datetime, timedelta, timezone
now = datetime.now(timezone.utc)
c = sqlite3.connect('/data/muse/queue.db')
c.execute(
    \"INSERT INTO tasks (id, instruction, status, created_at, expires_at, attempts) \"
    \"VALUES (?, ?, 'pending', ?, ?, 0)\",
    (uuid.uuid4().hex[:12], 'Responda apenas: teste ok',
     now.isoformat(timespec='seconds'),
     (now + timedelta(hours=24)).isoformat(timespec='seconds')),
)
c.commit()
"
```

Se o schema tiver colunas diferentes, confira `deploy/muse-bridge/schema.sql`.

## 6. Conectar a Muse

Prompt de conexão (guia da spec, seção 11.2): peça à Muse para adicionar um conector MCP
personalizado com a URL `https://<host>.ts.net:10000/mcp`. O token vai **somente** pela tela
segura de credenciais da Muse, nunca no chat nem na URL.

## 7. Tarefa recorrente (a cada 15 min)

Peça à Muse: "A cada 15 minutos, use o conector da bridge: chame as tarefas pendentes, execute
cada uma (no máximo 5 por execução) e devolva o resultado de cada tarefa pela própria bridge."

Confirme com `queue_status`: depois de a Muse processar a tarefa de teste, deve aparecer
`done: 1`.

## 8. Desligar (kill switch)

```bash
tailscale funnel --https=10000 off
```

Para parar a bridge: `docker compose stop muse-bridge`.
