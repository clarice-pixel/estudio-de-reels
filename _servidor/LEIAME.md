# Servidor do Estúdio de Reels

O servidor junta a interface web e a fila de edição. Ele não muda o fluxo de sempre: o Claude Code
continua editando pelos mesmos comandos de `_ferramentas/`. O servidor só chama esses comandos na ordem,
um vídeo por vez, e mostra o andamento na tela.

## Peças

| Arquivo | Para que serve |
|---|---|
| `servidor.py` | Interface web, login, envio do bruto, revisão do storyboard, download, link para o cliente |
| `fila.py` | Processa um vídeo por vez: preparar → plano → storyboard → (revisão) → render |
| `banco.py` | Banco SQLite em `dados/reels.db`: contas, trabalhos, kits, notas |
| `usuarios.py` | Criar contas, trocar senha, desativar |
| `web/index.html` | A interface (a mesma do piloto, agora com dados reais) |
| `config.exemplo.json` | Modelo de configuração. Copie para `config.json` para mudar algo |
| `instalar/` | Instalador do VPS e guia |
| `iniciar_no_pc.bat` | Liga o servidor no seu PC para testar (http://localhost:8000) |
| `motor_original/` | Cópia dos arquivos do motor antes das mudanças (pode apagar depois de testar) |

## O que mudou no motor (`_ferramentas/`)

Mudanças pequenas e opcionais. Sem os arquivos novos, tudo funciona exatamente como antes.

- `render.py`: lê `kit.json` do trabalho (cor de destaque e fontes do kit). Sem `kit.json`, usa a ESTILO.md.
  A quantidade de blocos do render pode ser ajustada com a variável `REELS_BLOCOS`.
- `cortes.py`: soma o glossário do kit ao glossário geral.
- `planejar.py`: manda à IA as regras do kit e, se houver `ajustes.txt`, as notas da revisão com o plano anterior.
- `audio.py`: deixa explícito o formato estéreo no último passo da mixagem (o ffmpeg do Ubuntu exige).

## Vários vídeos num trabalho só

Quando o cliente grava em pedaços, a equipe escolhe todos os arquivos de uma vez (até 30) e acerta a ordem na
tela. Cada pedaço sobe separado para `Bruto/.<nome>.partes/`. Quando o último chega, a fila padroniza todos
(vertical 1080×1920, 30 fps, áudio 48 kHz; pedaço sem som ganha silêncio; vídeo deitado é cortado no centro)
e emenda tudo em `Bruto/<nome>.mp4`. Daí em diante é um trabalho normal: a transcrição e os cortes de pausa
tratam as emendas como qualquer outra pausa.

## Arquivos que o servidor grava em cada `_trabalhos/<nome>/`

- `kit.json`: o kit escolhido (cor, fontes, regras, glossário)
- `briefing.txt`: etiqueta, CTA, cliente, b-roll e observações preenchidos na tela
- `ajustes.txt`: notas da revisão, enquanto o plano não é refeito (depois vira `ajustes_aplicados_vN.txt`)
- `servidor.log`: tudo o que cada etapa escreveu

## Com ou sem a API do Claude

- **Com chave** (`anthropic_api_key` no `config.json`): o plano sai sozinho com `editar.py planejar`.
- **Sem chave**: o trabalho fica em "Aguardando plano". Dá para resolver de dois jeitos: pedir ao Claude Code
  (se o servidor estiver no mesmo computador) ou colar o plano.json na tela do trabalho.
  O servidor percebe o plano novo, confere e gera o storyboard.

## Fontes dos kits

Só Bricolage Grotesque e Inter estão em `_assets/fonts`. Para usar as outras fontes nos kits, baixe do
Google Fonts e coloque os arquivos `.ttf` em `_assets/fonts` (ex.: `Anton-Regular.ttf`,
`ArchivoBlack-Regular.ttf`, `Montserrat-ExtraBold.ttf` + `Montserrat-SemiBold.ttf` + `Montserrat-Bold.ttf`).
Enquanto a fonte não estiver lá, o vídeo sai com Bricolage/Inter e a tela do kit avisa.
