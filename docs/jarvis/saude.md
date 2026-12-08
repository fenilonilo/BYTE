# Saúde: exames no Byte

O Byte lê os exames do app Saúde (`~/Projetos/Saude`, container `saude`, porta 8100) por HTTP
Basic, só leitura (`GET /api/analitos`). Sem configuração, as ferramentas de saúde não existem.

## Configurar (uma vez)

1. Copie `SAUDE_SENHA` do `.env` do Saúde para o `.env` do Byte como `BYTE_SAUDE_PASSWORD`
   (nunca no git).
2. No `.env` do Byte, ligue o override:
   `COMPOSE_FILE=docker-compose.yml:docker-compose.saude.yml`. Ele põe o `api` na rede
   `saude_default` e define `BYTE_SAUDE_URL=http://saude:8100`. Se também usa o FinFlow:
   `COMPOSE_FILE=docker-compose.yml:docker-compose.finflow.yml:docker-compose.saude.yml`.
3. O Saúde precisa estar de pé (projeto `saude`) antes do `docker compose up -d` do Byte, porque
   a rede é externa. Sem o override, o Byte sobe normalmente.
4. Fora do Docker: `BYTE_SAUDE_URL=http://127.0.0.1:8100`.

Cada chamada tem 5 s de limite. Saúde fora do ar só deixa os exames indisponíveis.

## O que o Byte faz

- `health_exam(name)`: último valor, unidade, data, faixa de referência e tendência desde o
  resultado anterior (subindo, caindo, estável). Aceita apelidos: colesterol, glicose, ldl, hdl,
  triglicerídeos, vitamina D, TSH. Nome ambíguo lista as opções.
- `health_alerts()`: até 6 exames fora da referência no último resultado.

Valores e nomes de exames nunca vão para o log.
