# Notificações no app Byte (Firebase)

Os avisos do Byte (documento pronto, lembrete com a caixa de som desligada, alerta do servidor,
diagnóstico, Lynus terminou, "manda no meu celular") chegam como notificação do app Byte. Tocar
abre o documento, a Agenda, a tela Sistema ou o Início. Pelo Google passa só um código; o texto vem
do servidor pela Tailscale. Sem Tailscale, aparece "Novo aviso" e o toque abre o app.

Com a chave do Firebase presente, o ntfy deixa de ser usado (ele só segue como reserva enquanto a
chave não existe).

## Configuração (uma vez)

1. Em https://console.firebase.google.com crie um projeto (`byte`; Analytics pode ficar desligado).
2. Adicione um app **Android**: o menu lateral não tem essa opção. Use o botão **+ Adicionar app**
   no topo de **Visão geral do projeto**, ou ⚙ ao lado de Visão geral → **Configurações do
   projeto** → aba **Geral** → **Seus apps** → ícone do Android. Pacote `dev.bytehome.app`,
   apelido e SHA-1 em branco. Baixe `google-services.json` e ponha em `app/android/app/` (fora do
   git); pule os passos de "adicionar SDK" do assistente, o código já tem. O build do APK só liga
   o Firebase quando esse arquivo existe.
3. Configurações do projeto → aba **Cloud Messaging**: a "API Firebase Cloud Messaging (V1)" deve
   estar ativada (projeto novo já vem ativado). A API antiga (legada) não é usada.
4. Configurações do projeto → aba **Contas de serviço** → **Gerar nova chave privada**. Esse
   arquivo é secreto: nunca no git, nem em chat.
5. No servidor:

   ```
   mkdir -p ~/byte/secrets
   mv <chave>.json ~/byte/secrets/firebase.json
   # dono: o usuário do container (10001); grupo master (1000), para o backup conseguir ler
   sudo chown 10001:1000 ~/byte/secrets/firebase.json
   sudo chmod 440 ~/byte/secrets/firebase.json
   docker compose up -d api
   ```

6. Instale o APK novo e abra o app: ele pede permissão de notificação e registra o celular.

`/diagnostics` mostra "Notificação no celular: app Byte (Firebase)". Chave ilegível ou inválida:
aparece como degradado e o servidor segue no ntfy, se houver.

Depois, se quiser: `docker compose stop ntfy`, tire `BYTE_NTFY_TOKEN` do arquivo de ambiente e
desinstale o app ntfy do celular.
