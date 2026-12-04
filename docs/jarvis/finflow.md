# FinFlow: dinheiro do Byte

O Byte lê e grava gastos, contas e entradas no FinFlow pelo servidor MCP dele (`mcp`, porta
8001, `/mcp`, Bearer). Sem configuração, o dinheiro fica em memória e some ao reiniciar.

## Configurar (uma vez)

1. Copie `FINFLOW_MCP_TOKEN` do `.env` do FinFlow para o `.env` do Byte como
   `BYTE_FINFLOW_MCP_TOKEN` (mínimo 32 caracteres, nunca no git).
2. No `.env` do Byte, ligue o override:
   `COMPOSE_FILE=docker-compose.yml:docker-compose.finflow.yml`.
   Ele põe o `api` na rede `finflow_default` e define
   `BYTE_FINFLOW_MCP_URL=http://mcp:8001/mcp`.
3. O FinFlow precisa estar de pé (projeto `finflow`) antes do `docker compose up -d` do Byte,
   porque a rede é externa. Sem o override, o Byte sobe normalmente.
4. Fora do Docker (uvicorn na máquina): `BYTE_FINFLOW_MCP_URL=http://127.0.0.1:8011/mcp` e
   `pip install -e ".[finflow]"`.

`BYTE_FINFLOW_TIMEOUT` (padrão 8 s) limita cada chamada. FinFlow fora do ar só deixa o dinheiro
indisponível: o resto do Byte segue funcionando.

## O que o Byte faz

`add_expense` (confirma), `month_total`, `finance_summary`, `pending_bills`, `pay_bill`
(confirma), `add_income` (confirma), `card_status`. O briefing cita as contas que vencem nos
próximos 3 dias. Gasto em cartão de crédito entra como não pago (a fatura paga depois); nos
demais, como pago. Categoria e forma de pagamento são nomes; se o nome não existir, o erro
lista as opções.
