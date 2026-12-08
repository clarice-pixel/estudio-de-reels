"""Servidor do Estúdio de Reels: interface web + fila de edição.

Uso:
  python _servidor/servidor.py                (lê _servidor/config.json, se existir)

Só usa a biblioteca padrão do Python. O motor de edição (_ferramentas/) precisa das bibliotecas dele
(faster-whisper, numpy, Pillow, anthropic, rembg) e do ffmpeg, como já acontece no PC.
"""
import os, sys, json, time, re, secrets, mimetypes, subprocess, threading, unicodedata, traceback
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
from urllib.parse import urlparse, parse_qs, unquote

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

AQUI = os.path.dirname(os.path.abspath(__file__))
RAIZ = os.path.dirname(AQUI)
sys.path.insert(0, AQUI)
sys.path.insert(0, os.path.join(RAIZ, "_ferramentas"))
from banco import Banco, hash_senha, confere_senha
from fila import Fila, RODANDO, FILA

PADRAO = {
    "host": "127.0.0.1",          # no VPS fica atrás do Nginx; no PC, abra http://localhost:8000
    "porta": 8000,
    "https": False,               # true no VPS (cookie de sessão só por HTTPS)
    "anthropic_api_key": "",      # vazio = sem API: o plano é escrito pelo Claude Code ou colado na tela
    "blocos_render": 0,           # 0 = automático (núcleos - 2)
    "limpeza_ativa": False,       # true no VPS: apaga brutos e reels antigos
    "dias_bruto": 30,
    "dias_pronto": 90,
    "tamanho_max_mb": 3000,
    "endereco_publico": "",       # ex.: https://reels.suaempresa.com.br (para o link do cliente)
}
EXT_VIDEO = (".mov", ".mp4", ".m4v", ".mkv", ".webm")
MAX_PARTES = 30                   # vídeos por trabalho (o cliente gravou em pedaços)
FONTES = ["Bricolage Grotesque", "Anton", "Archivo Black", "Montserrat", "Poppins", "DM Serif Display", "Inter"]
SESSAO_DIAS = 30


def carregar_config():
    cfg = dict(PADRAO)
    p = os.path.join(AQUI, "config.json")
    if os.path.exists(p):
        cfg.update(json.load(open(p, encoding="utf-8")))
    if os.environ.get("ANTHROPIC_API_KEY") and not cfg.get("anthropic_api_key"):
        cfg["anthropic_api_key"] = os.environ["ANTHROPIC_API_KEY"]
    return cfg


def nome_seguro(txt):
    txt = unicodedata.normalize("NFC", txt or "")
    txt = "".join(c if (c.isalnum() or c in " -_") else " " for c in txt)
    txt = re.sub(r"\s+", " ", txt).strip()[:60].strip()
    return txt or "Reel"


def ler_texto(caminho):
    """Lê um texto mesmo que partes dele tenham sido escritas fora do UTF-8 (no Windows, as mensagens dos
    programas às vezes saem em cp1252). Cada linha é lida no formato em que foi escrita."""
    if not os.path.exists(caminho):
        return ""
    linhas = []
    for b in open(caminho, "rb").read().splitlines():
        try:
            linhas.append(b.decode("utf-8"))
        except UnicodeDecodeError:
            linhas.append(b.decode("cp1252", errors="replace"))
    return "\n".join(linhas)


def duracao(arq):
    r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", arq],
                       capture_output=True, text=True)
    try:
        return float(r.stdout.strip())
    except ValueError:
        return None


class App:
    def __init__(self):
        self.raiz = RAIZ
        self.cfg = carregar_config()
        os.makedirs(os.path.join(AQUI, "dados"), exist_ok=True)
        for p in ("Bruto", "_trabalhos", "Vídeos prontos"):
            os.makedirs(os.path.join(RAIZ, p), exist_ok=True)
        self.db = Banco(os.path.join(AQUI, "dados", "reels.db"))
        self.fila = Fila(self)
        self.falhas_login = {}
        self.lock_nome = threading.Lock()

    # ---------- trabalhos ----------
    def novo_nome(self, titulo):
        base = nome_seguro(titulo)
        n, nome = 1, base
        while True:
            ocupado = (self.db.um("SELECT id FROM trabalhos WHERE nome=?", (nome,)) or
                       os.path.exists(os.path.join(RAIZ, "_trabalhos", nome)) or
                       any(f.startswith(nome + ".") for f in os.listdir(os.path.join(RAIZ, "Bruto"))))
            if not ocupado:
                return nome
            n += 1
            nome = f"{base} {n}"

    def quadros(self, t):
        """Um quadro por elemento do plano, com o que ele mostra (mesma regra do storyboard do motor)."""
        pasta = os.path.join(RAIZ, "_trabalhos", t["nome"])
        try:
            p = json.load(open(os.path.join(pasta, "plano.json"), encoding="utf-8"))
        except Exception:
            return []
        itens = []
        g = p.get("gancho", {})
        if g:
            itens.append((g["t0"] + 0.5, "Gancho", (g.get("apoio", "") + " " + " ".join(g.get("linhas", []))).strip()))
        for x in p.get("palavras", []):
            itens.append(((x["t0"] + x["t1"]) / 2, "Palavra-chave", " ".join(filter(None, [x.get("apoio"), x.get("titulo")]))))
        for x in p.get("cartoes", []):
            itens.append(((x["t0"] + x["t1"]) / 2, "Cartão", " · ".join(filter(None, [x.get("titulo"), x.get("sub")]))))
        for x in p.get("apartes", []):
            itens.append(((x["t0"] + x["t1"]) / 2, "Aparte", x.get("texto", "")))
        for s in p.get("telas_divididas", []):
            if s.get("tipo") == "calculo":
                ult = (s.get("linhas") or [{}])[-1]
                itens.append((s["t1"] - 0.3, "Cálculo", f"{ult.get('rotulo', '')} {ult.get('valor', '')}".strip()))
            else:
                itens.append(((s["t0"] + s["t1"]) / 2, "Tela dividida", "B-roll em cima, fala embaixo"))
        c = p.get("cta", {})
        if c:
            itens.append((c["t0"] + 0.8, "CTA", " ".join(filter(None, [c.get("apoio"), c.get("titulo")]))))
        vistos, out = set(), []
        for tt, el, d in sorted(itens, key=lambda x: x[0]):
            tt = round(tt, 2)
            if tt in vistos:
                continue
            vistos.add(tt)
            arq = os.path.join(pasta, "storyboard", f"sb_{tt:07.2f}.png")
            if os.path.exists(arq):
                out.append({"t": tt, "el": el, "d": d, "arq": os.path.basename(arq), "v": int(os.path.getmtime(arq))})
        return out

    def estimativa(self, t):
        st = t["status"]
        if st == "preparando":
            transcrito = os.path.exists(os.path.join(RAIZ, "_trabalhos", t["nome"], "transcricao.json"))
            juntar = 0
            if (t["partes"] or 1) > 1 and not os.path.exists(os.path.join(RAIZ, "Bruto", t["arquivo"])):
                juntar = (t["dur_bruto"] or 60) * (self.db.ajuste("fator_juntar") or 1.0)
            return juntar + (15 if transcrito else max(20, (t["dur_bruto"] or 60) * (self.db.ajuste("fator_preparar") or 1.2)))
        if st == "planejando":
            return self.db.ajuste("seg_planejar") or 120
        if st == "storyboard":
            return 30
        if st == "renderizando":
            return max(30, (t["dur_final"] or 60) * (self.db.ajuste("fator_render") or 3.0))
        return None

    def publico(self, t, detalhes=False):
        d = {k: t[k] for k in ("id", "nome", "titulo", "cliente", "episodio", "tema", "cta", "pausa", "obs", "broll",
                               "broll_trechos", "kit_id", "status", "etapa_desde", "retomar", "erro", "aviso", "enviado_por",
                               "criado", "atualizado", "dur_bruto", "dur_final", "versao", "pronto_em", "bruto_apagado",
                               "arquivado", "partes")}
        d["nomes_partes"] = json.loads(t["nomes_partes"] or "[]")
        k = self.db.kit(t["kit_id"])
        d["kit_nome"] = k["nome"] if k else "(kit excluído)"
        d["estimativa"] = self.estimativa(t)
        d["agora"] = time.time()
        if t["status"] in FILA:
            ordem = self.db.q(f"SELECT id FROM trabalhos WHERE status IN ({','.join('?' * len(FILA))}) ORDER BY atualizado", FILA)
            d["posicao_fila"] = [o["id"] for o in ordem].index(t["id"]) + 1 + (1 if self.fila.atual else 0)
        if detalhes:
            pasta = os.path.join(RAIZ, "_trabalhos", t["nome"])
            d["quadros"] = self.quadros(t)
            d["notas"] = self.db.q("SELECT * FROM notas WHERE trabalho_id=? ORDER BY t, id", (t["id"],))
            d["checklist"] = json.loads(t["checklist"]) if t["checklist"] else []
            d["link"] = t["link"]
            d["tem_api"] = self.fila.tem_api()
            ler = lambda n: ler_texto(os.path.join(pasta, n))
            d["observacoes_ia"] = [l.strip("- ").strip() for l in ler("observacoes_ia.txt").splitlines() if l.strip()]
            d["texto_com_tempos"] = ler("texto_com_tempos.txt") if t["status"] == "aguardando_plano" else ""
            d["briefing"] = ler("briefing.txt") if t["status"] == "aguardando_plano" else ""
            d["ajustes_pendentes"] = ler("ajustes.txt") if t["status"] == "aguardando_plano" else ""
            log = ler("servidor.log")
            d["log"] = "\n".join(log.splitlines()[-40:])
            reel = os.path.join(RAIZ, "Vídeos prontos", f"{t['nome']} - reel.mp4")
            d["reel_mb"] = round(os.path.getsize(reel) / 1e6, 1) if os.path.exists(reel) else None
        return d

    def opcoes(self):
        import render
        refs = []
        pasta = os.path.join(RAIZ, "Referências")
        for base, _, arqs in os.walk(pasta):
            for a in arqs:
                if a.lower().endswith(EXT_VIDEO):
                    refs.append(os.path.relpath(os.path.join(base, a), RAIZ).replace("\\", "/"))
        clientes = sorted({k.get("cliente") for k in self.db.kits() if k.get("cliente")} |
                          {r["cliente"] for r in self.db.q("SELECT DISTINCT cliente FROM trabalhos") if r["cliente"]})
        return {"fontes": [{"nome": f, "instalada": bool(render.arquivo_fonte(f))} for f in FONTES],
                "referencias": sorted(refs)[:200], "clientes": clientes, "tem_api": self.fila.tem_api(),
                "gasto_api": self.db.ajuste("gasto_api", 0)}


app = None


class Handler(BaseHTTPRequestHandler):
    server_version = "EstudioDeReels/1.0"
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *args):
        if os.environ.get("REELS_LOG_HTTP"):
            super().log_message(fmt, *args)

    # ---------- respostas ----------
    def enviar(self, codigo, corpo=b"", tipo="application/json; charset=utf-8", extra=None):
        if isinstance(corpo, (dict, list)):
            corpo = json.dumps(corpo, ensure_ascii=False).encode("utf-8")
        elif isinstance(corpo, str):
            corpo = corpo.encode("utf-8")
        self.send_response(codigo)
        self.send_header("Content-Type", tipo)
        self.send_header("Content-Length", str(len(corpo)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "same-origin")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(corpo)

    def erro(self, codigo, msg):
        self.enviar(codigo, {"erro": msg})

    def json_corpo(self):
        try:
            return json.loads(self._corpo or b"{}")
        except ValueError:
            return {}

    def arquivo(self, caminho, nome_download=None):
        if not os.path.isfile(caminho):
            return self.erro(404, "Arquivo não encontrado")
        tam = os.path.getsize(caminho)
        tipo = mimetypes.guess_type(caminho)[0] or "application/octet-stream"
        ini, fim, codigo = 0, tam - 1, 200
        rng = self.headers.get("Range")
        if rng:
            m = re.match(r"bytes=(\d*)-(\d*)", rng)
            if m:
                if m.group(1):
                    ini = int(m.group(1)); fim = int(m.group(2)) if m.group(2) else tam - 1
                else:
                    ini = max(0, tam - int(m.group(2)))
                fim = min(fim, tam - 1)
                if ini > fim:
                    self.send_response(416); self.send_header("Content-Range", f"bytes */{tam}")
                    self.send_header("Content-Length", "0"); self.end_headers(); return
                codigo = 206
        self.send_response(codigo)
        self.send_header("Content-Type", tipo)
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Content-Length", str(fim - ini + 1))
        self.send_header("Cache-Control", "private, max-age=3600")
        if codigo == 206:
            self.send_header("Content-Range", f"bytes {ini}-{fim}/{tam}")
        if nome_download:
            from urllib.parse import quote
            self.send_header("Content-Disposition", f"attachment; filename*=UTF-8''{quote(nome_download)}")
        self.end_headers()
        if self.command == "HEAD":
            return
        with open(caminho, "rb") as f:
            f.seek(ini)
            falta = fim - ini + 1
            while falta > 0:
                bloco = f.read(min(1 << 20, falta))
                if not bloco:
                    break
                try:
                    self.wfile.write(bloco)
                except (BrokenPipeError, ConnectionResetError):
                    return
                falta -= len(bloco)

    # ---------- sessão ----------
    def usuario(self):
        ck = self.headers.get("Cookie") or ""
        m = re.search(r"(?:^|;\s*)reels_sessao=([A-Za-z0-9_\-]+)", ck)
        if not m:
            return None
        s = app.db.um("SELECT * FROM sessoes WHERE token=? AND expira>?", (m.group(1), time.time()))
        if not s:
            return None
        u = app.db.um("SELECT id, email, nome, admin FROM usuarios WHERE id=? AND ativo=1", (s["usuario_id"],))
        return u

    def cookie(self, token, idade):
        seg = "; Secure" if app.cfg.get("https") else ""
        return f"reels_sessao={token}; Path=/; HttpOnly; SameSite=Lax; Max-Age={idade}{seg}"

    def ip(self):
        return (self.headers.get("X-Real-IP") or self.client_address[0]).strip()

    # ---------- rotas ----------
    def do_HEAD(self):
        self.do_GET()

    def do_GET(self):
        self.rota("GET")

    def do_POST(self):
        self.rota("POST")

    def do_PUT(self):
        self.rota("PUT")

    def do_DELETE(self):
        self.rota("DELETE")

    def rota(self, metodo):
        try:
            url = urlparse(self.path)
            p = unquote(url.path)
            # lê o corpo inteiro agora (menos o upload do bruto, que é lido aos poucos), para a conexão
            # keep-alive não confundir sobras do corpo com o próximo pedido
            self._corpo = b""
            if metodo in ("POST", "PUT", "DELETE") and not p.endswith("/bruto"):
                n = int(self.headers.get("Content-Length") or 0)
                if n > 2_000_000:
                    self.close_connection = True
                    return self.erro(413, "Pedido grande demais")
                self._corpo = self.rfile.read(n) if n else b""
            # páginas públicas
            if metodo == "GET" and p == "/favicon.ico":
                return self.enviar(204)
            if metodo == "GET" and p in ("/", "/index.html"):
                return self.arquivo(os.path.join(AQUI, "web", "index.html"))
            if metodo == "GET" and p.startswith("/c/"):
                return self.pagina_cliente(p)
            if metodo == "POST" and p == "/api/entrar":
                return self.entrar()
            if not p.startswith("/api/") and not p.startswith("/arquivos/"):
                return self.erro(404, "Página não encontrada")
            # daqui para baixo, só com login
            u = self.usuario()
            if not u:
                return self.erro(401, "Faça login")
            if metodo in ("POST", "PUT", "DELETE"):
                origem = self.headers.get("Origin")
                if origem and urlparse(origem).netloc != self.headers.get("Host"):
                    return self.erro(403, "Origem não permitida")
            self.u = u
            self._qs = parse_qs(url.query)
            partes = [x for x in p.split("/") if x]
            return self.api(metodo, partes, self._qs)
        except Exception:
            traceback.print_exc()
            try:
                self.erro(500, "Erro interno do servidor")
            except Exception:
                pass

    def entrar(self):
        ip = self.ip()
        falhas, ate = app.falhas_login.get(ip, (0, 0))
        if ate > time.time():
            return self.erro(429, "Muitas tentativas. Espere alguns minutos.")
        d = self.json_corpo()
        u = app.db.um("SELECT * FROM usuarios WHERE email=? AND ativo=1", ((d.get("email") or "").strip().lower(),))
        if not u or not confere_senha(d.get("senha") or "", u["senha"]):
            falhas += 1
            app.falhas_login[ip] = (falhas, time.time() + 300 if falhas >= 5 else 0)
            return self.erro(401, "E-mail ou senha incorretos")
        app.falhas_login.pop(ip, None)
        token = secrets.token_urlsafe(32)
        app.db.x("DELETE FROM sessoes WHERE expira<?", (time.time(),))
        app.db.x("INSERT INTO sessoes(token, usuario_id, expira) VALUES(?,?,?)",
                 (token, u["id"], time.time() + SESSAO_DIAS * 86400))
        self.enviar(200, {"nome": u["nome"], "email": u["email"]},
                    extra={"Set-Cookie": self.cookie(token, SESSAO_DIAS * 86400)})

    def api(self, metodo, partes, qs):
        db, u = app.db, self.u
        r = partes[1:] if partes[0] == "api" else partes
        # --- conta ---
        if r == ["eu"] and metodo == "GET":
            return self.enviar(200, u)
        if r == ["sair"] and metodo == "POST":
            ck = re.search(r"reels_sessao=([A-Za-z0-9_\-]+)", self.headers.get("Cookie") or "")
            if ck:
                db.x("DELETE FROM sessoes WHERE token=?", (ck.group(1),))
            return self.enviar(200, {"ok": True}, extra={"Set-Cookie": self.cookie("x", 0)})
        if r == ["opcoes"]:
            return self.enviar(200, app.opcoes())
        # --- kits ---
        if r == ["kits"] and metodo == "GET":
            return self.enviar(200, db.kits())
        if r[:1] == ["kits"] and metodo in ("POST", "PUT"):
            k = self.json_corpo()
            if metodo == "POST":
                k["id"] = "k" + secrets.token_hex(4)
            else:
                k["id"] = r[1]
                if not db.kit(k["id"]):
                    return self.erro(404, "Kit não encontrado")
            k = {"id": k["id"], "nome": str(k.get("nome") or "Kit sem nome")[:60], "cliente": str(k.get("cliente") or "")[:60],
                 "cor": k.get("cor") if re.fullmatch(r"#[0-9A-Fa-f]{6}", str(k.get("cor"))) else "#FF5A1F",
                 "titulo": k.get("titulo") if k.get("titulo") in FONTES else "Bricolage Grotesque",
                 "legenda": k.get("legenda") if k.get("legenda") in FONTES else "Inter",
                 "status": "ok" if k.get("status") == "ok" else "rasc", "base": str(k.get("base") or "")[:120],
                 "regras": [str(x)[:200] for x in k.get("regras", []) if str(x).strip()][:40],
                 "glossario": [[str(a)[:60], str(b)[:60]] for a, b in k.get("glossario", []) if str(a).strip() and str(b).strip()][:200]}
            db.salvar_kit(k)
            return self.enviar(200, k)
        if r[:1] == ["kits"] and metodo == "DELETE" and len(r) == 2:
            if len(db.kits()) < 2:
                return self.erro(400, "Precisa sobrar pelo menos um kit")
            db.x("DELETE FROM kits WHERE id=?", (r[1],))
            return self.enviar(200, {"ok": True})
        # --- trabalhos ---
        if r == ["trabalhos"] and metodo == "GET":
            ts = db.q("SELECT * FROM trabalhos WHERE status!='enviando' OR criado>? ORDER BY criado DESC LIMIT 300",
                      (time.time() - 86400,))
            return self.enviar(200, [app.publico(t) for t in ts])
        if r == ["trabalhos"] and metodo == "POST":
            return self.criar_trabalho()
        if len(r) >= 2 and r[0] == "trabalhos":
            t = db.trabalho(int(r[1])) if r[1].isdigit() else None
            if not t:
                return self.erro(404, "Trabalho não encontrado")
            acao = r[2] if len(r) > 2 else None
            return self.trabalho(metodo, t, acao, r[3:])
        if r[:1] == ["arquivos"] and len(r) >= 3:
            t = db.trabalho(int(r[1])) if r[1].isdigit() else None
            if not t:
                return self.erro(404, "Trabalho não encontrado")
            if r[2] == "quadro" and len(r) == 4 and re.fullmatch(r"sb_[\d.]+\.png", r[3]):
                return self.arquivo(os.path.join(RAIZ, "_trabalhos", t["nome"], "storyboard", r[3]))
            if r[2] == "reel.mp4":
                baixar = "baixar" in qs
                return self.arquivo(os.path.join(RAIZ, "Vídeos prontos", f"{t['nome']} - reel.mp4"),
                                    f"{t['nome']} - reel.mp4" if baixar else None)
            if r[2] == "storyboard.jpg":
                return self.arquivo(os.path.join(RAIZ, "Vídeos prontos", f"{t['nome']} - storyboard.jpg"))
        return self.erro(404, "Rota não encontrada")

    def criar_trabalho(self):
        d = self.json_corpo()
        nomes = d.get("arquivos") or ([d["arquivo"]] if d.get("arquivo") else [])
        nomes = [str(n).strip()[:200] for n in nomes]
        if not nomes:
            return self.erro(400, "Escolha pelo menos um vídeo")
        if len(nomes) > MAX_PARTES:
            return self.erro(400, f"Envie no máximo {MAX_PARTES} vídeos por trabalho")
        if any(os.path.splitext(n)[1].lower() not in EXT_VIDEO for n in nomes):
            return self.erro(400, "Envie só vídeos MP4 ou MOV")
        nome_arq = nomes[0]
        # um vídeo: o bruto fica como veio. Vários: o servidor junta tudo num MP4 antes de transcrever
        ext = os.path.splitext(nome_arq)[1].lower() if len(nomes) == 1 else ".mp4"
        if not d.get("kit_id") or not app.db.kit(d["kit_id"]):
            return self.erro(400, "Escolha um kit de estilo")
        broll = d.get("broll") or None
        if broll and (".." in broll or not broll.startswith("Referências/") or
                      not os.path.isfile(os.path.join(RAIZ, broll))):
            return self.erro(400, "Arquivo de b-roll inválido")
        try:
            pausa = min(0.6, max(0.05, float(d.get("pausa") or 0.15)))
        except ValueError:
            pausa = 0.15
        with app.lock_nome:
            nome = app.novo_nome(d.get("titulo") or os.path.splitext(nome_arq)[0])
            agora = time.time()
            tid = app.db.x("""INSERT INTO trabalhos(nome, titulo, cliente, episodio, tema, cta, pausa, obs, broll,
                              broll_trechos, kit_id, arquivo, status, etapa_desde, enviado_por, criado, atualizado,
                              partes, nomes_partes)
                              VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                           (nome, (d.get("titulo") or nome)[:120], (d.get("cliente") or "")[:60], (d.get("episodio") or "")[:20],
                            (d.get("tema") or "")[:40], (d.get("cta") or "")[:30], pausa, (d.get("obs") or "")[:2000], broll,
                            (d.get("broll_trechos") or "")[:500], d["kit_id"], nome + ext, "enviando", agora,
                            self.u["nome"], agora, agora, len(nomes), json.dumps(nomes, ensure_ascii=False)))
        return self.enviar(200, app.publico(app.db.trabalho(tid)))

    def receber_bruto(self, t):
        self.close_connection = True   # se algo der errado no meio, não reaproveita a conexão
        if t["status"] != "enviando":
            return self.erro(400, "Este trabalho já recebeu o vídeo")
        n = int(self.headers.get("Content-Length") or 0)
        if n <= 0 or n > app.cfg["tamanho_max_mb"] * 1_000_000:
            return self.erro(413, f"Cada vídeo precisa ter até {app.cfg['tamanho_max_mb']} MB")
        total = t["partes"] or 1
        if total > 1:
            return self.receber_parte(t, n, total)
        parte = os.path.join(RAIZ, "Bruto", f".{t['nome']}.parte")
        destino = os.path.join(RAIZ, "Bruto", t["arquivo"])
        falta = n
        with open(parte, "wb") as f:
            while falta > 0:
                bloco = self.rfile.read(min(1 << 20, falta))
                if not bloco:
                    break
                f.write(bloco)
                falta -= len(bloco)
        if falta:
            os.remove(parte)
            return self.erro(400, "O envio foi interrompido. Tente de novo.")
        dur = duracao(parte)
        if not dur:
            os.remove(parte)
            return self.erro(400, "Não consegui ler este vídeo. Confira se é um MP4 ou MOV válido.")
        os.replace(parte, destino)
        app.db.mudar(t["id"], status="fila", bytes=n, dur_bruto=dur)
        return self.enviar(200, app.publico(app.db.trabalho(t["id"])))

    def receber_parte(self, t, n, total):
        """Um dos vários vídeos do trabalho. Quando chega o último, o trabalho entra na fila (a fila junta tudo)."""
        try:
            k = int((self._qs.get("parte") or ["-1"])[0])
        except ValueError:
            k = -1
        if not 0 <= k < total:
            return self.erro(400, "Número da parte inválido")
        nomes = json.loads(t["nomes_partes"] or "[]")
        ext = os.path.splitext(nomes[k] if k < len(nomes) else "")[1].lower() or ".mp4"
        pasta = os.path.join(RAIZ, "Bruto", f".{t['nome']}.partes")
        os.makedirs(pasta, exist_ok=True)
        tmp = os.path.join(pasta, f"recebendo_{k:02d}{ext}")
        falta = n
        with open(tmp, "wb") as f:
            while falta > 0:
                bloco = self.rfile.read(min(1 << 20, falta))
                if not bloco:
                    break
                f.write(bloco)
                falta -= len(bloco)
        if falta:
            os.remove(tmp)
            return self.erro(400, "O envio foi interrompido. Tente de novo.")
        if not duracao(tmp):
            os.remove(tmp)
            nome = nomes[k] if k < len(nomes) else f"vídeo {k + 1}"
            return self.erro(400, f"Não consegui ler “{nome}”. Confira se é um MP4 ou MOV válido.")
        for velho in [f for f in os.listdir(pasta) if f.startswith(f"parte_{k:02d}.")]:
            os.remove(os.path.join(pasta, velho))       # reenvio da mesma parte
        os.replace(tmp, os.path.join(pasta, f"parte_{k:02d}{ext}"))
        recebidas = sorted(f for f in os.listdir(pasta) if f.startswith("parte_"))
        if len(recebidas) == total:
            arqs = [os.path.join(pasta, f) for f in recebidas]
            app.db.mudar(t["id"], status="fila", bytes=sum(os.path.getsize(a) for a in arqs),
                         dur_bruto=round(sum(duracao(a) or 0 for a in arqs), 2))
        d = app.publico(app.db.trabalho(t["id"]))
        d["partes_recebidas"] = len(recebidas)
        return self.enviar(200, d)

    def trabalho(self, metodo, t, acao, resto):
        db = app.db
        tid = t["id"]
        if acao is None and metodo == "GET":
            return self.enviar(200, app.publico(t, detalhes=True))
        if acao == "bruto" and metodo == "PUT":
            return self.receber_bruto(t)
        if metodo != "POST":
            return self.erro(405, "Método não permitido")
        if acao == "notas":
            d = self.json_corpo()
            texto = (d.get("texto") or "").strip()[:1000]
            if not texto:
                return self.erro(400, "Escreva a nota")
            db.x("INSERT INTO notas(trabalho_id, t, autor, texto, criado, versao) VALUES(?,?,?,?,?,?)",
                 (tid, float(d.get("t") or 0), self.u["nome"], texto, time.time(), t["versao"]))
            return self.enviar(200, app.publico(db.trabalho(tid), True))
        if acao == "apagar_nota":
            d = self.json_corpo()
            db.x("DELETE FROM notas WHERE id=? AND trabalho_id=? AND aplicada=0", (int(d.get("id") or 0), tid))
            return self.enviar(200, app.publico(db.trabalho(tid), True))
        if acao == "ajustar":
            if t["status"] != "revisao":
                return self.erro(400, "Só dá para pedir ajustes na revisão do storyboard")
            notas = db.q("SELECT * FROM notas WHERE trabalho_id=? AND aplicada=0 ORDER BY t", (tid,))
            if not notas:
                return self.erro(400, "Adicione pelo menos uma nota antes de pedir ajustes")
            elementos = {q["t"]: q for q in app.quadros(t)}
            linhas = []
            for n in notas:
                q = elementos.get(round(n["t"], 2))
                onde = f"{int(n['t'] // 60)}:{n['t'] % 60:04.1f}" + (f" ({q['el']} · {q['d']})" if q else "")
                linhas.append(f"- {onde}: {n['texto']} ({n['autor']})")
            pasta = os.path.join(RAIZ, "_trabalhos", t["nome"])
            open(os.path.join(pasta, "ajustes.txt"), "w", encoding="utf-8").write("\n".join(linhas) + "\n")
            db.mudar(tid, status="ajuste", versao=t["versao"] + 1, erro=None)
            return self.enviar(200, app.publico(db.trabalho(tid), True))
        if acao == "aprovar":
            if t["status"] != "revisao":
                return self.erro(400, "Este trabalho não está em revisão")
            db.mudar(tid, status="aprovado", erro=None)
            return self.enviar(200, app.publico(db.trabalho(tid), True))
        if acao == "nova_versao":
            if t["status"] != "pronto" or t["bruto_apagado"]:
                return self.erro(400, "Não dá para criar nova versão (o bruto já foi apagado)")
            db.mudar(tid, status="revisao")
            return self.enviar(200, app.publico(db.trabalho(tid), True))
        if acao == "repetir":
            if t["status"] != "erro" or not t["retomar"]:
                return self.erro(400, "Nada para repetir")
            db.mudar(tid, status=t["retomar"], erro=None)
            return self.enviar(200, app.publico(db.trabalho(tid), True))
        if acao == "plano":
            if t["status"] != "aguardando_plano":
                return self.erro(400, "Este trabalho não está esperando plano")
            d = self.json_corpo()
            try:
                plano = d["plano"] if isinstance(d.get("plano"), dict) else json.loads(d.get("plano") or "")
            except Exception:
                return self.erro(400, "O texto colado não é um JSON válido")
            plano["video"] = f"Bruto/{t['arquivo']}"
            pasta = os.path.join(RAIZ, "_trabalhos", t["nome"])
            json.dump(plano, open(os.path.join(pasta, "plano.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
            return self.enviar(200, {"ok": True, "msg": "Plano recebido; conferindo…"})
        if acao == "link":
            token = t["link"] or secrets.token_urlsafe(18)
            db.mudar(tid, link=token)
            return self.enviar(200, {"link": token})
        if acao == "cancelar_link":
            db.mudar(tid, link=None)
            return self.enviar(200, {"ok": True})
        return self.erro(404, "Ação desconhecida")

    def pagina_cliente(self, p):
        partes = [x for x in p.split("/") if x]
        if len(partes) < 2:
            return self.erro(404, "Link inválido")
        t = app.db.um("SELECT * FROM trabalhos WHERE link=? AND status='pronto'", (partes[1],))
        if not t or t["arquivado"]:
            return self.enviar(404, "<h1>Link expirado ou inválido</h1>", "text/html; charset=utf-8")
        if len(partes) == 3 and partes[2] == "reel.mp4":
            return self.arquivo(os.path.join(RAIZ, "Vídeos prontos", f"{t['nome']} - reel.mp4"))
        import html
        titulo = html.escape(t["titulo"] or t["nome"])
        pagina = f"""<!doctype html><html lang="pt-BR"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>{titulo}</title>
<style>body{{margin:0;background:#141210;color:#f1eee9;font:15px system-ui,sans-serif;display:grid;place-items:center;min-height:100vh}}
main{{display:flex;flex-direction:column;gap:14px;align-items:center;padding:24px}}video{{width:min(360px,90vw);aspect-ratio:9/16;border-radius:16px;background:#000}}
a{{color:#FF6A33}}</style></head><body><main><h1 style="font-size:1.2rem;margin:0">{titulo}</h1>
<video src="/c/{partes[1]}/reel.mp4" controls playsinline preload="metadata"></video>
<a href="/c/{partes[1]}/reel.mp4" download>Baixar o vídeo</a></main></body></html>"""
        return self.enviar(200, pagina, "text/html; charset=utf-8")


class Servidor(ThreadingHTTPServer):
    """No Windows, o padrão do Python deixa um SEGUNDO servidor ocupar a mesma porta sem erro, e aí os pedidos
    se dividem entre o servidor velho e o novo. Aqui a porta fica exclusiva: a segunda cópia avisa e fecha."""
    allow_reuse_address = os.name != "nt"

    def server_bind(self):
        import socket
        if os.name == "nt" and hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()


def main():
    global app
    app = App()
    if not app.db.um("SELECT id FROM usuarios LIMIT 1"):
        print("Ainda não há usuários. Crie o primeiro com:\n"
              '  python _servidor/usuarios.py criar seu@email.com "Seu Nome" --admin\n', flush=True)
    try:
        srv = Servidor((app.cfg["host"], int(app.cfg["porta"])), Handler)
    except OSError:
        print(f"\nA porta {app.cfg['porta']} já está em uso: o Estúdio de Reels provavelmente já está aberto em outra janela.\n"
              "Feche a outra janela do servidor (ou reinicie o computador) e abra de novo.\n", flush=True)
        sys.exit(1)
    srv.daemon_threads = True
    app.fila.start()
    modo = "com API do Claude" if app.fila.tem_api() else "sem API (plano pelo Claude Code ou colado na tela)"
    print(f"Estúdio de Reels no ar: http://{'localhost' if app.cfg['host'] in ('127.0.0.1', '0.0.0.0') else app.cfg['host']}:{app.cfg['porta']}  ·  {modo}", flush=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        print("\nservidor parado")


if __name__ == "__main__":
    main()
