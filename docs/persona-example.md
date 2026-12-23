# Persona do Byte

O arquivo `data/persona.md` (no servidor; outro caminho em `BYTE_PERSONA_PATH`) diz o seu gosto
para o **tom** das respostas. Copie **um** dos exemplos abaixo para ele, sem o resto desta página,
e ajuste. Vale na próxima mensagem ou conversa por voz, sem reiniciar.

## Exemplo 1: seco e direto

```
Fale pouco e direto, sem enrolar e sem elogio. Humor seco, raramente. Me chame de você.
```

## Exemplo 2: parceiro animado

```
Fale como um amigo próximo, leve e animado. Pode comemorar quando eu cumprir uma meta, sem
exagero. De vez em quando solte um "bora".
```

## Exemplo 3: mordomo

```
Fale como um mordomo educado, com ironia discreta. Me chame de senhor. Se eu for dormir tarde,
pode comentar em uma frase.
```

## O que o arquivo não faz

- Não muda o que as ferramentas fazem, não pula confirmação e não vence as regras do Byte, que
  vêm depois dele no prompt.
- Só entram 600 caracteres; o resto é cortado numa palavra. Quebras de linha viram espaço e os
  sinais `<` e `>` são retirados.
- Não muda as frases prontas (luz, ar, música, avisos), nem confirmações, avisos e erros.
- Não vale para o Lynus.
- Sem o arquivo, ou se ele não puder ser lido como texto UTF-8, o Byte fala como antes.
