# Byte → JARVIS: mapa, referências e roadmap (2026-12-04)

Regra do dono (2026-12-04): as diretrizes antigas do `CLAUDE.md` são padrão, não trava. Única
restrição dura: o Byte roda no servidor de casa e continua acessível remotamente pelo Tailscale.
Economia de tokens continua valendo.

## Referências pesquisadas

| Projeto | O que tem de útil para o Byte |
|---|---|
| [OpenJarvis](https://github.com/open-jarvis/OpenJarvis) (Stanford, Apache-2.0) | `morning_digest` agendado por cron (agenda, mensagens, clima, notícias, TTS); scheduler `once/interval/cron` com tools para o agente criar tarefas; memória por documentos (BM25 + denso); persona em `SOUL.md`/`USER.md`; orçamento de tokens por agente. |
| [isair/jarvis](https://github.com/isair/jarvis) | Memória pessoal (diário + grafo) com redação de segredos antes de salvar; modelo rápido para roteamento de intenção; MCP para Home Assistant. |
| [ethanplusai/jarvis](https://github.com/ethanplusai/jarvis) | Memória em Markdown, um fato por arquivo + índice sempre no prompt; política de interrupção (urgente agora, rotina em lote, fallback quando ninguém está conectado); "taint gate" após ler conteúdo não confiável. |
| [PersonalJarvis / Dodaios](https://github.com/PersonalJarvis/PersonalJarvis) | Rotinas criadas a partir de pedidos repetidos, com "desfazer"; tarefas permanentes em segundo plano; confirmação só para dinheiro, credenciais e exclusão. |
| Home Assistant Assist / Leon / Khoj | Cenas e automações de casa; memória de preferências; respostas sobre os próprios documentos. |

## O que o Byte já tem

Chat (`POST /messages`) e voz (`WS /live`, OpenAI Realtime ou Gemini Live) com um agente e todas
as tools; luzes Tuya, ar LG ThinQ, Spotify, Google Calendar, lembretes e alarmes falados (Piper,
`/ws/notifications`, sem chamar o modelo), aviso 10 min antes de eventos, clima Open-Meteo,
rotina + tasks do Notion (RAG pgvector), projetos (RAG sobre `CLAUDE.md`, terminal `claude`),
Lynus dirigindo o Claude Code, painel web, app Android + widget via Tailscale, sessões por
dispositivo.

## O que falta ou pode melhorar

| Área | Lacuna |
|---|---|
| Casa | Um comando = uma tool por aparelho; sem cenas ("boa noite", "cinema"), sem visão geral da casa numa chamada. |
| Memória | O Byte esquece tudo sobre o dono entre conversas; histórico some no restart. |
| Proatividade | Só lembretes e avisos de evento; nenhum briefing do dia; nada chega ao celular quando o dispositivo de voz está offline. |
| Automação | Não dá para dizer "desliga a luz em 30 minutos" ou "liga o ar todo dia às 18h". |
| Listas | Não há lista de compras/tarefas editável pelo celular. |
| Finanças | `ExpensesPort` ainda é em memória: os gastos se perdem. |
| Custo/latência | Comandos curtos e óbvios ("apaga a luz") gastam uma ida ao modelo. |

## Roadmap (um plano por item, em `docs/jarvis/plans/`)

| # | Item | Tipo | Plano |
|---|---|---|---|
| 1 | Cenas da casa + estado geral (`run_scene`, `save_scene`, `home_status`) | novo | `01-scenes.md` |
| 2 | Memória de longo prazo do dono (`remember`, `forget`, injetada no prompt) | novo | `02-memory.md` |
| 3 | Briefing do dia (falado no horário e sob pedido, sem modelo) | novo | `03-briefing.md` |
| 4 | Ações agendadas e recorrentes ("desliga a luz em 30 min") | novo | `04-scheduled-actions.md` |
| 5 | Listas (compras/tarefas) no Google Tasks | novo | `05-lists.md` |
| 6 | Gastos reais no Google Sheets | melhoria | `06-sheets-expenses.md` |
| 7 | Conversas persistentes entre restarts | melhoria | `07-persistent-conversations.md` |
| 8 | Notificações no celular (ntfy via Tailscale) | novo | `08-push.md` |
| 9 | Atalho local para comandos curtos (zero tokens) | melhoria | `09-fast-path.md` |

Ordem de execução (2 agentes por rodada): 1+2, 3+5, 4+6, 7+8, 9.

**Status (2026-12-04): os 9 itens implementados, revisados e mergeados em `byte-jarvis`** (1126 testes, cobertura 94%). Guia de uso: `docs/jarvis/FEATURES.md`; push: `docs/jarvis/ntfy.md`.

## Rodada 2 (2026-12-04) — rotina, FinFlow, saúde, servidor

| # | Item | Plano |
|---|---|---|
| 10 | Gastos e dinheiro pelo FinFlow (MCP), sai a planilha | `10-finflow.md` |
| 11 | Check-in por voz, editar/reagendar/criar tasks no Notion, cobrança 21:45 | `11-routine-checkin.md` |
| 12 | Card do dia (Go/corrida), avisos de bloco, planos editáveis | `12-day-cards.md` |
| 13 | Relatório semanal de domingo | `13-weekly-report.md` |
| 14 | Painel "Hoje" (linha do tempo do dia com check-in) | `14-today-panel.md` |
| 15 | Exames do app Saúde | `15-health.md` |
| 16 | Rotinas acordar/dormir (`say` + presets) | `16-wake-sleep.md` |
| 17 | Status do servidor + alertas no celular | `17-server-status.md` |

Ordem: 10+11, 12+15, 16+17, 13, 14.

**Status (2026-12-04): os 8 itens da rodada 2 implementados, revisados e mergeados em `byte-jarvis`** (1303 testes, cobertura 95%). Ligar cada integração: `docs/jarvis/FEATURES.md`.

## Rodada 3 (2026-12-04) — diagnóstico, painel e app

| # | Item | Plano |
|---|---|---|
| 18 | Diagnóstico (rota, tool, fast path, alerta, painel) e boot que só para por `BYTE_API_TOKEN` | `18-diagnostics.md` |
| 19 | Painel: resumo do mês, contas (pagar), cartões, Saúde, semana, ícones do "Hoje" | `19-panel-round2.md` |
| 20 | App Android: Hoje com check-in, Dinheiro, Saúde, tela Sistema | `20-android-round2.md` |

**Status:** os 3 feitos e revisados (1350 testes, cobertura 95%; app: build + 10 testes unitários).
