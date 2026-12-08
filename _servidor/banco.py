"""Banco de dados do Estúdio de Reels: um arquivo SQLite em _servidor/dados/reels.db."""
import sqlite3, threading, json, time, hashlib, secrets, hmac

ESQUEMA = """
PRAGMA journal_mode=WAL;
CREATE TABLE IF NOT EXISTS usuarios(
  id INTEGER PRIMARY KEY, email TEXT UNIQUE NOT NULL, nome TEXT NOT NULL, senha TEXT NOT NULL,
  admin INTEGER DEFAULT 0, ativo INTEGER DEFAULT 1, criado REAL);
CREATE TABLE IF NOT EXISTS sessoes(token TEXT PRIMARY KEY, usuario_id INTEGER, expira REAL);
CREATE TABLE IF NOT EXISTS kits(id TEXT PRIMARY KEY, dados TEXT NOT NULL, atualizado REAL);
CREATE TABLE IF NOT EXISTS trabalhos(
  id INTEGER PRIMARY KEY, nome TEXT UNIQUE, titulo TEXT, cliente TEXT, episodio TEXT, tema TEXT, cta TEXT,
  pausa REAL DEFAULT 0.15, obs TEXT, broll TEXT, broll_trechos TEXT, kit_id TEXT, arquivo TEXT, bytes INTEGER,
  status TEXT, etapa_desde REAL, retomar TEXT, erro TEXT, aviso TEXT, enviado_por TEXT, criado REAL, atualizado REAL,
  dur_bruto REAL, dur_final REAL, versao INTEGER DEFAULT 1, pronto_em REAL, link TEXT, checklist TEXT,
  bruto_apagado INTEGER DEFAULT 0, arquivado INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS notas(
  id INTEGER PRIMARY KEY, trabalho_id INTEGER, t REAL, autor TEXT, texto TEXT, criado REAL,
  versao INTEGER, aplicada INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS ajustes(chave TEXT PRIMARY KEY, valor TEXT);
"""

# Kit inicial: o mesmo da ESTILO.md (o glossário geral continua em _assets/glossario.json)
KIT_PADRAO = {
    "id": "padrao", "nome": "Padrão da equipe", "cliente": "BP Cruzeiros", "cor": "#FF5A1F",
    "titulo": "Bricolage Grotesque", "legenda": "Inter", "status": "ok",
    "base": "ESTILO.md v1.1",
    "regras": ["Troca visual a cada 1,5 a 3 s", "Zoom de 115% a 130% nas palavras-chave",
               "Título do gancho antes de 1,5 s", "Trilha contínua 18 a 22 dB abaixo da voz",
               "CTA “Comente PALAVRA” nos últimos 8 s", "Áudio final em −14 LUFS, pico ≤ −1 dB"],
    "glossario": [],
}


def hash_senha(senha, iteracoes=240_000):
    sal = secrets.token_hex(16)
    h = hashlib.pbkdf2_hmac("sha256", senha.encode("utf-8"), sal.encode(), iteracoes).hex()
    return f"pbkdf2${iteracoes}${sal}${h}"


def confere_senha(senha, guardada):
    try:
        _, it, sal, h = guardada.split("$")
        calc = hashlib.pbkdf2_hmac("sha256", senha.encode("utf-8"), sal.encode(), int(it)).hex()
        return hmac.compare_digest(calc, h)
    except Exception:
        return False


class Banco:
    def __init__(self, caminho):
        self.c = sqlite3.connect(caminho, check_same_thread=False, timeout=30)
        self.c.row_factory = sqlite3.Row
        self.lock = threading.RLock()
        with self.lock:
            self.c.executescript(ESQUEMA)
            # colunas acrescentadas depois da primeira versão (bancos antigos ganham as colunas sem perder nada)
            tem = {r[1] for r in self.c.execute("PRAGMA table_info(trabalhos)")}
            for col, tipo in (("partes", "INTEGER DEFAULT 1"), ("nomes_partes", "TEXT")):
                if col not in tem:
                    self.c.execute(f"ALTER TABLE trabalhos ADD COLUMN {col} {tipo}")
            self.c.commit()
            if not self.um("SELECT id FROM kits LIMIT 1"):
                self.salvar_kit(KIT_PADRAO)

    # --- básico ---
    def q(self, sql, args=()):
        with self.lock:
            return [dict(r) for r in self.c.execute(sql, args).fetchall()]

    def um(self, sql, args=()):
        r = self.q(sql, args)
        return r[0] if r else None

    def x(self, sql, args=()):
        with self.lock:
            cur = self.c.execute(sql, args)
            self.c.commit()
            return cur.lastrowid

    # --- trabalhos ---
    def trabalho(self, tid):
        return self.um("SELECT * FROM trabalhos WHERE id=?", (tid,))

    def mudar(self, tid, **campos):
        campos["atualizado"] = time.time()
        if "status" in campos:
            campos.setdefault("etapa_desde", time.time())
        sets = ", ".join(f"{k}=?" for k in campos)
        self.x(f"UPDATE trabalhos SET {sets} WHERE id=?", list(campos.values()) + [tid])

    # --- kits ---
    def kits(self):
        return [json.loads(r["dados"]) for r in self.q("SELECT dados FROM kits ORDER BY atualizado")]

    def kit(self, kid):
        r = self.um("SELECT dados FROM kits WHERE id=?", (kid,))
        return json.loads(r["dados"]) if r else None

    def salvar_kit(self, k):
        antigo = self.um("SELECT atualizado FROM kits WHERE id=?", (k["id"],))
        quando = antigo["atualizado"] if antigo else time.time()   # mantém a ordem da lista
        self.x("INSERT OR REPLACE INTO kits(id, dados, atualizado) VALUES(?,?,?)",
               (k["id"], json.dumps(k, ensure_ascii=False), quando))

    # --- ajustes (números aprendidos, ex.: segundos de render por segundo de vídeo) ---
    def ajuste(self, chave, padrao=None):
        r = self.um("SELECT valor FROM ajustes WHERE chave=?", (chave,))
        return json.loads(r["valor"]) if r else padrao

    def definir_ajuste(self, chave, valor):
        self.x("INSERT OR REPLACE INTO ajustes(chave, valor) VALUES(?,?)", (chave, json.dumps(valor)))
