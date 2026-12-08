# Editor de vídeo com IA

## Regra principal
Toda edição de vídeo segue a folha de estilo aprovada em [ESTILO.md](ESTILO.md).
Leia antes de editar e rode o checklist da seção 6 antes de entregar.
Só fuja dela se o pedido disser explicitamente outra coisa.

## Pastas
- `Bruto/` — material gravado (entrada)
- `Vídeos prontos/` — vídeos finalizados (saída)
- `Referências/` — vídeos de inspiração (`Estudo de estilo/` é a base da ESTILO.md)

- `_trabalhos/<nome>/` — um por vídeo: transcricao.json, cortes.json, texto_com_tempos.txt, plano.json, storyboard/, tmp/

## Como editar um reel (use sempre este fluxo, não reescreva os programas)
1. `python -I _ferramentas/editar.py preparar "Bruto/<arquivo>" [pausa_max=0.15]`
   — transcreve (se ainda não tiver), aplica `_assets/glossario.json`, calcula os cortes e gera `texto_com_tempos.txt` (tempos já do vídeo final).
2. O próprio Claude Code escreve `_trabalhos/<nome>/plano.json` (a equipe NÃO usa chave de API — não sugerir criar uma). Siga a skill `/editar-reel`: ler ESTILO.md, o bloco `INSTRUCOES` de `_ferramentas/planejar.py`, o formato em `_ferramentas/plano.py`, o exemplo aprovado `_trabalhos/Convite BP Cruzeiros/plano.json`, o `texto_com_tempos.txt` e o `briefing.txt`; depois `python -I _ferramentas/editar.py conferir "_trabalhos/<nome>"` até sair "plano ok", e escrever `observacoes_ia.txt`.
   - `briefing.txt` (opcional): episódio e tema da etiqueta, palavra do CTA, nomes/marcas com a grafia certa, e b-roll (arquivo, recorte e trechos limpos em segundos do arquivo).
   - `editar.py planejar` (pela API, com `ANTHROPIC_API_KEY`) existe mas fica sem uso enquanto não houver chave.
3. `python -I _ferramentas/editar.py storyboard "_trabalhos/<nome>"` → mostrar `Vídeos prontos/<nome> - storyboard.jpg` e esperar aprovação.
4. `python -I _ferramentas/editar.py render "_trabalhos/<nome>"` (em segundo plano) → `Vídeos prontos/<nome> - reel.mp4` + checklist automático da ESTILO.md §6.

Erros de transcrição recorrentes (nomes, marcas) vão em `_assets/glossario.json`, não no plano.

## Ferramentas em `_ferramentas/`
- `transcrever.py` — faster-whisper medium int8 (o Windows bloqueia a lib PyAV; o script decodifica com ffmpeg).
- `cortes.py` — remove pausas (palavras + energia do áudio), glossário, junta "%" ao número.
- `plano.py` — lê/valida o plano.json e gera os efeitos sonoros automáticos.
- `planejar.py` — gera o plano.json pela API do Claude (saída estruturada + validação). O Windows bloqueia a DLL `jiter` do SDK; o script troca por json padrão.
- `render.py` — monta os quadros (zoom, legenda, palavras-chave, cartões, tela dividida, cálculo, aparte, P&B, CTA) em blocos paralelos.
- `audio.py` — voz cortada + trilha + efeitos, −14 LUFS.
- `sintetizar_audio.py` — regera trilha e efeitos de `_assets/audio/`.
- `sintetizar_trilhas.py` — gera `curiosa.wav` e `emocionante.wav` (trilhas de vendas). A música de cada vídeo é escolhida no plano.json: `"trilha": "curiosa.wav"` (padrão `trilha.wav`), volume opcional `"trilha_db"`.
- Recorte de silhueta (texto atrás da pessoa): rembg, ligado por `"atras_da_pessoa": true` no gancho. Só funciona com enquadramento aberto (com fundo dos lados).
- Fontes em `_assets/fonts/`; ffmpeg/ffprobe e yt-dlp no sistema.

## Servidor (`_servidor/`)
Interface web + fila que chama estes mesmos comandos, um vídeo por vez (ver `_servidor/LEIAME.md`).
Trabalhos criados pelo servidor têm `kit.json` (kit de estilo) e, depois de uma revisão, `ajustes.txt` (notas).
Quando um trabalho está "Aguardando plano", escreva o `plano.json` pela skill `/editar-reel` (passos 2 a 4);
o servidor percebe o arquivo novo, confere e gera o storyboard sozinho. Não rode o storyboard nem o render
desses trabalhos à mão: o servidor faz isso.
