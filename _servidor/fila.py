"""Fila de trabalhos: processa um vídeo por vez chamando o motor (_ferramentas/editar.py).

Situações (status) de um trabalho:
  enviando          o vídeo bruto ainda está subindo
  fila              esperando para começar (preparar → plano → storyboard)
  preparando        transcrição + cortes
  planejando        a IA escreve o plano (só com chave da API)
  aguardando_plano  sem chave: alguém escreve o plano pelo Claude Code ou cola na tela
  ajuste            esperando para refazer o plano com as notas da revisão
  gerar_storyboard  esperando para gerar o storyboard
  storyboard        gerando os quadros do storyboard
  revisao           storyboard pronto, aguardando a equipe
  aprovado          esperando a vez do render
  renderizando      render do vídeo + áudio + checklist
  pronto            reel pronto
  erro              algo falhou; "retomar" diz de onde recomeçar
"""
import os, sys, json, time, glob, shutil, subprocess, threading, traceback, re

FILA = ("fila", "ajuste", "gerar_storyboard", "aprovado")
RODANDO = ("preparando", "planejando", "storyboard", "renderizando")


class Fila(threading.Thread):
    def __init__(self, app):
        super().__init__(daemon=True, name="fila")
        self.app, self.db, self.cfg = app, app.db, app.cfg
        self.raiz = app.raiz
        self.editar = os.path.join(self.raiz, "_ferramentas", "editar.py")
        self.ultima_limpeza = 0
        self.atual = None

    # ---------- utilidades ----------
    def pasta(self, t):
        return os.path.join(self.raiz, "_trabalhos", t["nome"])

    def env(self):
        e = dict(os.environ)
        if self.cfg.get("anthropic_api_key"):
            e["ANTHROPIC_API_KEY"] = self.cfg["anthropic_api_key"]
        if self.cfg.get("blocos_render"):
            e["REELS_BLOCOS"] = str(self.cfg["blocos_render"])
        e["PYTHONIOENCODING"] = "utf-8"
        return e

    def tem_api(self):
        return bool(self.cfg.get("anthropic_api_key") or os.environ.get("ANTHROPIC_API_KEY"))

    def rodar(self, t, *args):
        """Roda uma etapa do motor; devolve (ok, saída desta etapa). Tudo vai também para servidor.log."""
        os.makedirs(self.pasta(t), exist_ok=True)
        log = os.path.join(self.pasta(t), "servidor.log")
        cmd = [sys.executable, "-I", self.editar] + list(args)
        with open(log, "a", encoding="utf-8") as f:
            f.write(f"\n=== {time.strftime('%d/%m %H:%M:%S')} · {' '.join(args[:1])}\n")
        inicio = os.path.getsize(log)
        with open(log, "ab") as f:
            r = subprocess.run(cmd, cwd=self.raiz, stdout=f, stderr=subprocess.STDOUT, env=self.env())
        with open(log, "rb") as f:
            f.seek(inicio)
            linhas = []
            for b in f.read().splitlines():      # no Windows algumas mensagens saem em cp1252
                try:
                    linhas.append(b.decode("utf-8"))
                except UnicodeDecodeError:
                    linhas.append(b.decode("cp1252", errors="replace"))
            saida = "\n".join(linhas)
        return r.returncode == 0, saida

    def falhou(self, t, etapa, saida, retomar):
        linhas = [l for l in saida.strip().splitlines() if l.strip()]
        motivo = "\n".join(linhas[-6:]) or "sem mensagem"
        self.db.mudar(t["id"], status="erro", retomar=retomar, erro=f"Falhou em: {etapa}\n{motivo}")

    def aprender(self, chave, segundos, base):
        if base and base > 1:
            antigo = self.db.ajuste(chave)
            novo = segundos / base
            self.db.definir_ajuste(chave, round(novo if antigo is None else antigo * 0.5 + novo * 0.5, 3))

    # ---------- arquivos que o motor lê ----------
    def escrever_entradas(self, t):
        p = self.pasta(t)
        os.makedirs(p, exist_ok=True)
        kit = self.db.kit(t["kit_id"]) or self.db.kits()[0]
        json.dump({k: kit.get(k) for k in ("id", "nome", "cliente", "cor", "titulo", "legenda", "regras", "glossario")},
                  open(os.path.join(p, "kit.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
        etiqueta = " · ".join(x for x in [(t["episodio"] or "").strip(), (t["tema"] or "").strip().upper()] if x)
        linhas = []
        if etiqueta: linhas.append(f"Etiqueta: {etiqueta}")
        if t["cta"]: linhas.append(f"CTA: Comente {t['cta'].strip().upper()}")
        if t["cliente"]: linhas.append(f"Cliente: {t['cliente']}")
        if t["broll"]:
            linhas.append(f"B-roll: arquivo {t['broll']}" + (f"; trechos e recorte: {t['broll_trechos']}" if t["broll_trechos"] else
                                                               "; trechos utilizáveis não informados (use só se tiver certeza)"))
        else:
            linhas.append("B-roll: nenhum.")
        if t["obs"]: linhas.append(f"Observações da equipe: {t['obs'].strip()}")
        linhas.append(f"Enviado por: {t['enviado_por']}")
        open(os.path.join(p, "briefing.txt"), "w", encoding="utf-8").write("\n".join(linhas) + "\n")

    # ---------- juntar vários vídeos num bruto só ----------
    def _tem_audio(self, arq):
        r = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "a", "-show_entries", "stream=index",
                            "-of", "csv=p=0", arq], capture_output=True, text=True)
        return bool(r.stdout.strip())

    def juntar(self, t):
        """Padroniza cada pedaço (vertical 1080x1920, 30 fps, áudio 48 kHz estéreo) e emenda na ordem enviada.
        O resultado vira o bruto normal do trabalho: Bruto/<nome>.mp4."""
        pasta = os.path.join(self.raiz, "Bruto", f".{t['nome']}.partes")
        partes = sorted(f for f in os.listdir(pasta) if f.startswith("parte_"))
        norm = os.path.join(pasta, "normalizadas")
        os.makedirs(norm, exist_ok=True)
        log = os.path.join(self.pasta(t), "servidor.log")
        os.makedirs(self.pasta(t), exist_ok=True)
        vf = ("scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,setsar=1,fps=30,format=yuv420p")
        saidas = []
        with open(log, "a", encoding="utf-8") as lf:
            lf.write(f"\n=== {time.strftime('%d/%m %H:%M:%S')} · juntar {len(partes)} vídeos\n")
            for i, p in enumerate(partes):
                src = os.path.join(pasta, p)
                out = os.path.join(norm, f"{i:02d}.mp4")
                cmd = ["ffmpeg", "-v", "error", "-y", "-i", src]
                if self._tem_audio(src):
                    cmd += ["-map", "0:v:0", "-map", "0:a:0"]
                else:  # pedaço sem som: entra silêncio para não desalinhar a emenda
                    cmd += ["-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo", "-map", "0:v:0", "-map", "1:a", "-shortest"]
                cmd += ["-vf", vf, "-c:v", "libx264", "-preset", "veryfast", "-crf", "17",
                        "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-ac", "2", out]
                lf.write(f"{i + 1}/{len(partes)}: {p}\n"); lf.flush()
                r = subprocess.run(cmd, stdout=lf, stderr=subprocess.STDOUT)
                if r.returncode != 0:
                    return False, f"não consegui padronizar o vídeo {i + 1} ({p})"
                saidas.append(out)
            lista = os.path.join(norm, "lista.txt")
            with open(lista, "w", encoding="utf-8") as f:
                f.writelines(f"file '{os.path.basename(s)}'\n" for s in saidas)
            destino = os.path.join(self.raiz, "Bruto", t["arquivo"])
            r = subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "concat", "-safe", "0", "-i", lista,
                                "-c", "copy", "-movflags", "+faststart", destino + ".tmp.mp4"],
                               stdout=lf, stderr=subprocess.STDOUT)
            if r.returncode != 0:
                return False, "não consegui emendar os vídeos"
            os.replace(destino + ".tmp.mp4", destino)
            lf.write(f"ok: {len(partes)} vídeos juntados em Bruto/{t['arquivo']}\n")
        shutil.rmtree(pasta, ignore_errors=True)
        return True, ""

    # ---------- etapas ----------
    def preparar(self, t):
        self.escrever_entradas(t)
        self.db.mudar(t["id"], status="preparando", erro=None, aviso=None)
        if (t["partes"] or 1) > 1 and not os.path.exists(os.path.join(self.raiz, "Bruto", t["arquivo"])):
            ini = time.time()
            ok, motivo = self.juntar(t)
            if not ok:
                return self.falhou(t, "juntar os vídeos", motivo, "fila")
            self.aprender("fator_juntar", time.time() - ini, t["dur_bruto"])
        ini = time.time()
        ja_transcrito = os.path.exists(os.path.join(self.pasta(t), "transcricao.json"))
        ok, saida = self.rodar(t, "preparar", f"Bruto/{t['arquivo']}", str(t["pausa"] or 0.15))
        if not ok:
            return self.falhou(t, "transcrição e cortes", saida, "fila")
        c = json.load(open(os.path.join(self.pasta(t), "cortes.json"), encoding="utf-8"))
        self.db.mudar(t["id"], dur_bruto=c["dur_in"], dur_final=c["dur_out"], atualizado=time.time())
        if not ja_transcrito:
            self.aprender("fator_preparar", time.time() - ini, c["dur_in"])
        self.planejar(self.db.trabalho(t["id"]))

    def planejar(self, t):
        self.escrever_entradas(t)
        if not self.tem_api():
            self.db.mudar(t["id"], status="aguardando_plano", erro=None)
            return
        self.db.mudar(t["id"], status="planejando", erro=None)
        ini = time.time()
        ok, saida = self.rodar(t, "planejar", f"_trabalhos/{t['nome']}")
        if not ok:
            return self.falhou(t, "plano de edição", saida, "ajuste")
        self.aprender("seg_planejar", time.time() - ini, 1.0001)
        m = re.search(r"custo aproximado: US\$ ([\d.]+)", saida)
        if m:
            self.db.definir_ajuste("gasto_api", round((self.db.ajuste("gasto_api", 0) or 0) + float(m.group(1)), 2))
        self.plano_aceito(t)

    def plano_aceito(self, t):
        """Plano novo e conferido: arquiva o pedido de ajuste e gera o storyboard."""
        p = self.pasta(t)
        aj = os.path.join(p, "ajustes.txt")
        if os.path.exists(aj):
            os.replace(aj, os.path.join(p, f"ajustes_aplicados_v{t['versao']}.txt"))
        self.db.x("UPDATE notas SET aplicada=1 WHERE trabalho_id=? AND aplicada=0", (t["id"],))
        self.storyboard(self.db.trabalho(t["id"]))

    def storyboard(self, t):
        self.db.mudar(t["id"], status="storyboard", erro=None)
        ok, saida = self.rodar(t, "storyboard", f"_trabalhos/{t['nome']}")
        if not ok:
            return self.falhou(t, "storyboard", saida, "gerar_storyboard")
        avisos = sorted(set(re.findall(r"aviso: (.+)", saida)))
        self.db.mudar(t["id"], status="revisao", aviso="\n".join(avisos) or None)

    def render(self, t):
        self.db.mudar(t["id"], status="renderizando", erro=None)
        ini = time.time()
        ok, saida = self.rodar(t, "render", f"_trabalhos/{t['nome']}")
        if not ok:
            return self.falhou(t, "render", saida, "aprovado")
        itens = [{"ok": m.group(1) == "ok", "nome": m.group(2).strip(), "valor": m.group(3).strip()}
                 for m in re.finditer(r"\[(ok|XX)\] (.+?) — (.+)", saida)]
        self.aprender("fator_render", time.time() - ini, t["dur_final"])
        self.db.mudar(t["id"], status="pronto", pronto_em=time.time(), checklist=json.dumps(itens, ensure_ascii=False))

    # ---------- planos escritos fora do servidor (Claude Code ou colados na tela) ----------
    def verificar_planos_externos(self):
        for t in self.db.q("SELECT * FROM trabalhos WHERE status='aguardando_plano'"):
            plano = os.path.join(self.pasta(t), "plano.json")
            if not os.path.exists(plano) or os.path.getmtime(plano) <= (t["etapa_desde"] or 0):
                continue
            self.corrigir_video_do_plano(t)
            ok, saida = self.rodar(t, "conferir", f"_trabalhos/{t['nome']}")
            if ok:
                self.plano_aceito(t)
            else:
                linhas = [l for l in saida.splitlines() if l.strip()]
                self.db.mudar(t["id"], status="aguardando_plano",
                              erro="O plano recebido tem problemas; corrija e envie de novo:\n" + "\n".join(linhas[-8:]))

    def corrigir_video_do_plano(self, t):
        plano = os.path.join(self.pasta(t), "plano.json")
        try:
            p = json.load(open(plano, encoding="utf-8"))
            certo = f"Bruto/{t['arquivo']}"
            if p.get("video") != certo:
                p["video"] = certo
                mt = os.path.getmtime(plano)
                json.dump(p, open(plano, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
                os.utime(plano, (mt, mt))
        except Exception:
            pass

    # ---------- limpeza automática ----------
    def limpeza(self):
        if not self.cfg.get("limpeza_ativa") or time.time() - self.ultima_limpeza < 3600:
            return
        self.ultima_limpeza = time.time()
        agora, dia = time.time(), 86400
        for t in self.db.q("SELECT * FROM trabalhos WHERE status='pronto' AND bruto_apagado=0 AND pronto_em < ?",
                           (agora - self.cfg.get("dias_bruto", 30) * dia,)):
            for f in (os.path.join(self.raiz, "Bruto", t["arquivo"]),):
                if os.path.exists(f): os.remove(f)
            shutil.rmtree(os.path.join(self.pasta(t), "tmp"), ignore_errors=True)
            self.db.mudar(t["id"], bruto_apagado=1)
        for t in self.db.q("SELECT * FROM trabalhos WHERE status='pronto' AND arquivado=0 AND pronto_em < ?",
                           (agora - self.cfg.get("dias_pronto", 90) * dia,)):
            for f in glob.glob(os.path.join(self.raiz, "Vídeos prontos", glob.escape(t["nome"]) + " - *")):
                os.remove(f)
            self.db.mudar(t["id"], arquivado=1)
        for t in self.db.q("SELECT * FROM trabalhos WHERE status='enviando' AND criado < ?", (agora - dia,)):
            parte = os.path.join(self.raiz, "Bruto", f".{t['nome']}.parte")
            if os.path.exists(parte): os.remove(parte)
            shutil.rmtree(os.path.join(self.raiz, "Bruto", f".{t['nome']}.partes"), ignore_errors=True)
            self.db.mudar(t["id"], status="erro", retomar=None, erro="O envio do vídeo não terminou. Envie de novo.")

    # ---------- laço principal ----------
    def proximo(self):
        marcas = ",".join("?" * len(FILA))
        return self.db.um(f"SELECT * FROM trabalhos WHERE status IN ({marcas}) ORDER BY atualizado LIMIT 1", FILA)

    def run(self):
        # se o servidor caiu no meio de uma etapa, recomeça essa etapa
        volta = {"preparando": "fila", "planejando": "ajuste", "storyboard": "gerar_storyboard", "renderizando": "aprovado"}
        for t in self.db.q("SELECT id, status FROM trabalhos WHERE status IN ('preparando','planejando','storyboard','renderizando')"):
            self.db.mudar(t["id"], status=volta[t["status"]])
        while True:
            try:
                t = self.proximo()
                if not t:
                    self.verificar_planos_externos()
                    self.limpeza()
                    time.sleep(2)
                    continue
                self.atual = t["id"]
                acao = {"fila": self.preparar, "ajuste": self.planejar,
                        "gerar_storyboard": self.storyboard, "aprovado": self.render}[t["status"]]
                acao(t)
            except Exception:
                erro = traceback.format_exc()
                print(erro, flush=True)
                if self.atual:
                    try:
                        t = self.db.trabalho(self.atual)
                        if t and t["status"] in RODANDO + FILA:
                            volta_de = {"preparando": "fila", "planejando": "ajuste", "storyboard": "gerar_storyboard",
                                        "renderizando": "aprovado"}
                            self.db.mudar(self.atual, status="erro", retomar=volta_de.get(t["status"], t["status"]),
                                          erro="Erro interno do servidor:\n" + erro.strip().splitlines()[-1])
                    except Exception:
                        pass
                time.sleep(3)
            finally:
                self.atual = None
