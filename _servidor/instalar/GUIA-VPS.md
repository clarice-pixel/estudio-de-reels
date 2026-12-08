# Colocar o Estúdio de Reels no VPS

Tempo estimado: cerca de 1 hora, a maior parte esperando instalações.

## Antes de começar

Você vai precisar de:

1. **Acesso de administrador ao VPS (SSH)**: o endereço IP, um usuário com `sudo` e a senha ou a chave.
2. **Um endereço**: um subdomínio, como `reels.suaempresa.com.br`, apontando para o IP do VPS.
   Quem cuida do domínio cria um registro **A** com esse nome e o IP do VPS. Pode levar algumas horas para valer.
3. **Sistema**: Ubuntu 22.04 ou 24.04. O VPS precisa de pelo menos 4 vCPUs, 8 GB de RAM e 60 GB livres.
4. *(Opcional)* **Chave da API do Claude**, criada no Console da Anthropic, com um limite de gasto mensal.

## Passo 1 — Levar o projeto para o VPS

**Pelo GitHub (recomendado).** Entre no VPS e clone o repositório (se ele for privado, o GitHub pede um
login ou um token de acesso):

```bash
ssh usuario@IP-DO-VPS
git clone https://github.com/USUARIO/estudio-de-reels.git ~/estudio-reels
```

O repositório não tem os vídeos de `Referências/` (b-roll). Se a equipe usa b-roll, copie essa pasta à parte
para `/opt/estudio-reels/Referências/` depois da instalação.

**Ou direto do PC.** No PowerShell, na pasta `MRG` (troque usuário e IP):

```powershell
scp -r "Editor de vídeo com IA" usuario@IP-DO-VPS:~/estudio-reels
```

Isso leva a pasta inteira, incluindo as Referências. Os vídeos de `Bruto/` e `Vídeos prontos/` não são
usados no servidor; se quiser economizar tempo, mova-os para fora da pasta antes de copiar.

## Passo 2 — Rodar o instalador

Entre no VPS e rode:

```bash
ssh usuario@IP-DO-VPS
cd ~/estudio-reels
sudo bash _servidor/instalar/instalar.sh reels.suaempresa.com.br seu@email.com
```

Ele pergunta duas coisas:
- se quer instalar o recorte de silhueta (texto atrás da pessoa). Responda **s** se a equipe usa esse efeito;
- a chave da API do Claude. Deixe vazio para começar sem API.

O instalador instala Python, ffmpeg e Nginx, copia o projeto para `/opt/estudio-reels`, liga o serviço
e ativa o HTTPS.

## Passo 3 — Criar as contas da equipe

```bash
sudo -u reels /opt/estudio-reels/.venv/bin/python /opt/estudio-reels/_servidor/usuarios.py criar voce@empresa.com "Seu Nome" --admin
sudo -u reels /opt/estudio-reels/.venv/bin/python /opt/estudio-reels/_servidor/usuarios.py criar pessoa@empresa.com "Nome da Pessoa"
```

Cada comando pede a senha da conta.

## Passo 4 — Testar

1. Abra `https://reels.suaempresa.com.br` e entre.
2. Envie um vídeo curto. A **primeira** transcrição demora mais, porque o servidor baixa o modelo do Whisper (~1,5 GB) uma vez só.
3. Siga até o reel pronto e anote quanto tempo o render levou: a estimativa da tela se ajusta sozinha a cada vídeo.

## Depois de instalado

| Para… | Comando |
|---|---|
| Ver o que o servidor está fazendo | `journalctl -u estudio-reels -f` |
| Reiniciar | `sudo systemctl restart estudio-reels` |
| Ligar a API depois | edite `/opt/estudio-reels/_servidor/config.json` (campo `anthropic_api_key`) e reinicie |
| Atualizar o sistema com uma versão nova | copie a pasta de novo (passo 1) e rode o instalador de novo: ele não apaga banco, contas nem vídeos |
| Trocar a senha de alguém | `sudo -u reels /opt/estudio-reels/.venv/bin/python /opt/estudio-reels/_servidor/usuarios.py senha email@empresa.com` |

## Limpeza automática

No VPS ela já vem ligada: brutos são apagados 30 dias depois do reel ficar pronto, e os reels depois de 90 dias.
Os prazos ficam no `config.json` (`dias_bruto`, `dias_pronto`). Baixe os reels que quiser guardar.
