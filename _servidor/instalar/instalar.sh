#!/usr/bin/env bash
# Instala o Estúdio de Reels num VPS Ubuntu (22.04 ou 24.04).
#
# Uso (como root, de dentro da pasta do projeto já copiada para o VPS):
#   sudo bash _servidor/instalar/instalar.sh reels.suaempresa.com.br seu@email.com
#
# O que ele faz: instala Python, ffmpeg e Nginx; copia o projeto para /opt/estudio-reels;
# cria o usuário de sistema "reels"; instala as bibliotecas; liga o serviço; configura o
# endereço com HTTPS (Let's Encrypt). Pode rodar de novo para atualizar.
set -euo pipefail

DOMINIO="${1:-}"
EMAIL="${2:-}"
DESTINO=/opt/estudio-reels
ORIGEM="$(cd "$(dirname "$0")/../.." && pwd)"

if [[ $EUID -ne 0 ]]; then echo "Rode com sudo."; exit 1; fi
if [[ -z "$DOMINIO" || -z "$EMAIL" ]]; then
  echo "Uso: sudo bash _servidor/instalar/instalar.sh reels.suaempresa.com.br seu@email.com"; exit 1
fi
if [[ ! -f "$ORIGEM/_ferramentas/editar.py" ]]; then
  echo "Não achei _ferramentas/editar.py em $ORIGEM. Rode de dentro da pasta do projeto."; exit 1
fi

echo "==> 1/7 Pacotes do sistema"
apt-get update -y
DEBIAN_FRONTEND=noninteractive apt-get install -y python3 python3-venv python3-pip ffmpeg nginx certbot python3-certbot-nginx rsync

echo "==> 2/7 Usuário de sistema 'reels'"
id reels &>/dev/null || useradd --system --create-home --home-dir /var/lib/reels --shell /usr/sbin/nologin reels

echo "==> 3/7 Copiando o projeto para $DESTINO"
mkdir -p "$DESTINO"
if [[ "$ORIGEM" != "$DESTINO" ]]; then
  # não sobrescreve dados do servidor (banco, config) nem vídeos que já estão lá
  rsync -a --exclude '_servidor/dados/' --exclude '_servidor/config.json' --exclude '_servidor/motor_original/' \
        --exclude 'Bruto/' --exclude 'Vídeos prontos/' --exclude '_trabalhos/' --exclude '.venv/' \
        "$ORIGEM/" "$DESTINO/"
fi
mkdir -p "$DESTINO/Bruto" "$DESTINO/_trabalhos" "$DESTINO/Vídeos prontos" "$DESTINO/Referências" "$DESTINO/_servidor/dados"
# o exemplo aprovado usado pelo plano via API
if [[ -d "$ORIGEM/_trabalhos/Convite BP Cruzeiros" && ! -d "$DESTINO/_trabalhos/Convite BP Cruzeiros" ]]; then
  mkdir -p "$DESTINO/_trabalhos/Convite BP Cruzeiros"
  cp "$ORIGEM/_trabalhos/Convite BP Cruzeiros/"{cortes.json,plano.json} "$DESTINO/_trabalhos/Convite BP Cruzeiros/" 2>/dev/null || true
fi

echo "==> 4/7 Bibliotecas Python (pode levar alguns minutos)"
python3 -m venv "$DESTINO/.venv"
"$DESTINO/.venv/bin/pip" install --upgrade pip -q
"$DESTINO/.venv/bin/pip" install -q -r "$DESTINO/_servidor/instalar/requirements.txt"
read -r -p "Instalar o recorte de silhueta (texto atrás da pessoa, ~500 MB a mais)? [s/N] " RB || true
if [[ "${RB,,}" == "s" ]]; then "$DESTINO/.venv/bin/pip" install -q "rembg[cpu]"; fi

echo "==> 5/7 Configuração"
CFG="$DESTINO/_servidor/config.json"
if [[ ! -f "$CFG" ]]; then
  read -r -p "Chave da API do Claude (deixe vazio para usar sem API): " CHAVE || true
  python3 - "$CFG" "$DOMINIO" "${CHAVE:-}" <<'EOF'
import json, sys
cfg = {"host": "127.0.0.1", "porta": 8000, "https": True, "anthropic_api_key": sys.argv[3].strip(),
       "blocos_render": 0, "limpeza_ativa": True, "dias_bruto": 30, "dias_pronto": 90,
       "tamanho_max_mb": 3000, "endereco_publico": "https://" + sys.argv[2]}
json.dump(cfg, open(sys.argv[1], "w"), indent=2)
EOF
fi
chown -R reels:reels "$DESTINO"
chmod 600 "$CFG"

echo "==> 6/7 Serviço (liga sozinho quando o VPS reinicia)"
cp "$DESTINO/_servidor/instalar/estudio-reels.service" /etc/systemd/system/estudio-reels.service
systemctl daemon-reload
systemctl enable --now estudio-reels
systemctl restart estudio-reels

echo "==> 7/7 Endereço e HTTPS"
sed "s/DOMINIO/$DOMINIO/g" "$DESTINO/_servidor/instalar/nginx-estudio-reels.conf" > /etc/nginx/sites-available/estudio-reels
ln -sf /etc/nginx/sites-available/estudio-reels /etc/nginx/sites-enabled/estudio-reels
nginx -t && systemctl reload nginx
certbot --nginx -d "$DOMINIO" -m "$EMAIL" --agree-tos --non-interactive --redirect || \
  echo "AVISO: o HTTPS não foi ativado. Confira se o DNS de $DOMINIO já aponta para este VPS e rode: certbot --nginx -d $DOMINIO"

echo
echo "Pronto. Falta criar as contas da equipe:"
echo "  sudo -u reels $DESTINO/.venv/bin/python $DESTINO/_servidor/usuarios.py criar seu@email.com \"Seu Nome\" --admin"
echo "Depois abra https://$DOMINIO"
echo "Ver o que o servidor está fazendo:  journalctl -u estudio-reels -f"
