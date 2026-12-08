---
name: editar-reel
description: Edita um reel do Instagram de ponta a ponta seguindo a ESTILO.md — prepara o bruto, escreve o plano.json (o próprio Claude Code faz o papel do editor, sem chave de API), confere, mostra o storyboard e renderiza após aprovação. Use quando pedirem para editar um vídeo da pasta Bruto/.
argument-hint: "\"Bruto/<arquivo>\" [pausa_max]"
---

# Editar um reel

Argumentos: `$ARGUMENTS` — caminho do bruto (em `Bruto/`) e, opcionalmente, a pausa máxima (padrão 0,15 s).
Não reescreva os programas de `_ferramentas/`; use os comandos abaixo. Rode Python sempre com `-I`.

## 1. Preparar
`python -I _ferramentas/editar.py preparar "<bruto>" [pausa_max]`
Cria `_trabalhos/<nome>/` com `transcricao.json`, `cortes.json` e `texto_com_tempos.txt` (tempos do vídeo final).

## 2. Briefing
Leia `_trabalhos/<nome>/briefing.txt` se existir. Se não existir e o pedido não trouxer, pergunte em UMA mensagem só
o que faltar: episódio e tema da etiqueta (`EP. 04 · TEMA`), palavra do CTA, nomes/marcas com a grafia certa
e se há b-roll (arquivo, e trechos limpos em segundos do arquivo — você não enxerga o vídeo; confira quadros com
ffmpeg se precisar). Salve as respostas em `briefing.txt`.

## 3. Escrever o plano
Leia, nesta ordem:
- `ESTILO.md` (a folha aprovada — manda em tudo)
- o bloco `INSTRUCOES` de `_ferramentas/planejar.py` (as regras práticas de cada elemento; siga todas)
- o formato no topo de `_ferramentas/plano.py`
- o exemplo aprovado: `_trabalhos/Convite BP Cruzeiros/plano.json`
- `_trabalhos/<nome>/texto_com_tempos.txt` e o briefing
- `_trabalhos/<nome>/kit.json`, se existir (gravado pelo servidor): siga as `regras` do kit junto com a ESTILO.md; se conflitarem, vale o kit. Cor e fontes do kit o render aplica sozinho
- `_trabalhos/<nome>/ajustes.txt`, se existir: são as notas da revisão do storyboard. Parta do `plano.json` atual e mude só o que as notas pedem

Escreva `_trabalhos/<nome>/plano.json` (com o campo `"video": "Bruto/<arquivo>"`). Se já existir um plano,
copie-o antes para `plano.anterior.json`. Erros de transcrição recorrentes vão em `_assets/glossario.json`
(e rode o preparar de novo), não no plano.

## 4. Conferir
`python -I _ferramentas/editar.py conferir "_trabalhos/<nome>"`
Corrija até sair "plano ok". Depois escreva `_trabalhos/<nome>/observacoes_ia.txt` com o que uma pessoa deve
conferir (nomes incertos, contas que não fecham, trechos que parecem erro de transcrição).

## 5. Storyboard → aprovação
`python -I _ferramentas/editar.py storyboard "_trabalhos/<nome>"`
Mostre `Vídeos prontos/<nome> - storyboard.jpg` ao usuário, junto com as observações, e ESPERE a aprovação.
Ajustes pedidos: mude o plano.json, confira de novo e gere outro storyboard.

## 6. Render
Só depois de aprovado: `python -I _ferramentas/editar.py render "_trabalhos/<nome>"` em segundo plano.
Entregue `Vídeos prontos/<nome> - reel.mp4` com o resultado do checklist automático (ESTILO.md §6) e os itens manuais.
