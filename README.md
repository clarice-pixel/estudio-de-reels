# Estúdio de Reels

Sistema interno de edição de reels. A equipe envia pelo navegador os vídeos gravados no celular (um ou
vários pedaços) e o sistema transcreve a fala, corta as pausas, monta o plano de edição (títulos,
palavras-chave, cartões, preto e branco, CTA e trilha), gera um storyboard para revisão e, depois de
aprovado, renderiza o reel final em MP4 (1080×1920, −14 LUFS).

Toda edição segue a folha de estilo aprovada em [ESTILO.md](ESTILO.md).

## Como está organizado

| Pasta | O que tem |
|---|---|
| `_ferramentas/` | O motor de edição em Python: transcrição (faster-whisper), cortes, plano, render e áudio. Ponto de entrada: `editar.py` |
| `_servidor/` | Interface web, login, fila de vídeos e banco SQLite. Detalhes em [_servidor/LEIAME.md](_servidor/LEIAME.md) |
| `_servidor/instalar/` | Instalador do VPS (Ubuntu) e o guia [GUIA-VPS.md](_servidor/instalar/GUIA-VPS.md) |
| `_assets/` | Fontes, trilhas, efeitos sonoros e o glossário de correções da transcrição |
| `_trabalhos/Convite BP Cruzeiros/` | Plano de exemplo aprovado, usado como referência pela IA |
| `CLAUDE.md` e `.claude/skills/` | Instruções para editar pelo Claude Code, sem o servidor |

Ficam **fora** do repositório: vídeos (`Bruto/`, `Vídeos prontos/`, `Referências/`), trabalhos,
o banco de dados e o `config.json` (que pode ter a chave da API).

## Rodar no próprio computador (teste)

Precisa de Python 3.10+ e do ffmpeg instalados.

```bash
pip install -r _servidor/instalar/requirements.txt
python _servidor/usuarios.py criar seu@email.com "Seu Nome" --admin
python _servidor/servidor.py
```

Abra http://localhost:8000. No Windows, dá para usar só o `_servidor/iniciar_no_pc.bat`.

## Colocar no VPS

Requisitos: Ubuntu 22.04/24.04, 4 vCPUs, 8 GB de RAM, 60 GB livres, acesso SSH com `sudo` e um subdomínio
apontando para o IP do servidor. O passo a passo está em [_servidor/instalar/GUIA-VPS.md](_servidor/instalar/GUIA-VPS.md).

## Com ou sem a API do Claude

Com uma chave da API (`anthropic_api_key` no `_servidor/config.json`), o plano de edição sai sozinho.
Sem a chave, o trabalho fica em "Aguardando plano" e o plano é escrito pelo Claude Code ou colado na tela.
