"""Comando único de edição de reels (segue ESTILO.md).

Etapas:
  1) python -I _ferramentas/editar.py preparar "Bruto/Meu video.MOV" [pausa_max]
       -> cria _trabalhos/<nome>/ com transcricao.json, cortes.json e texto_com_tempos.txt
  2) o Claude Code escreve _trabalhos/<nome>/plano.json (skill /editar-reel) e confere com:
       python -I _ferramentas/editar.py conferir "_trabalhos/<nome>"
     (opcional, com chave de API: python -I _ferramentas/editar.py planejar "_trabalhos/<nome>")
  3) python -I _ferramentas/editar.py storyboard "_trabalhos/<nome>"
       -> "Vídeos prontos/<nome> - storyboard.jpg"
  4) python -I _ferramentas/editar.py render "_trabalhos/<nome>"
       -> "Vídeos prontos/<nome> - reel.mp4" + checklist da ESTILO.md §6
"""
import sys
sys.stdout.reconfigure(encoding="utf-8", errors="replace")
import sys, os, json, subprocess, time, re, threading
AQUI = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, AQUI)
import plano as plano_mod

RAIZ = plano_mod.RAIZ
PRONTOS = os.path.join(RAIZ, "Vídeos prontos")
PY = [sys.executable, "-I"]


def nome_trabalho(trabalho):
    return os.path.basename(os.path.normpath(trabalho))


def preparar(video, pausa_max=0.15):
    nome = os.path.splitext(os.path.basename(video))[0]
    trab = os.path.join(RAIZ, "_trabalhos", nome); os.makedirs(trab, exist_ok=True)
    tj = os.path.join(trab, "transcricao.json")
    if not os.path.exists(tj):
        subprocess.run(PY + [os.path.join(AQUI, "transcrever.py"), video, tj], check=True)
    import cortes
    c = cortes.calcular(video, tj, pausa_max)
    json.dump(c, open(os.path.join(trab, "cortes.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    # texto com tempos do vídeo FINAL, para escrever o plano
    open(os.path.join(trab, "texto_com_tempos.txt"), "w", encoding="utf-8").write(cortes.texto_com_tempos(c))
    print(f"trabalho: {trab}\ncortes: {c['dur_in']:.1f}s -> {c['dur_out']:.1f}s em {len(c['keep'])} trechos")
    return trab


def storyboard(trabalho):
    import render
    from PIL import Image, ImageDraw
    render.setup(trabalho)
    fs = render.stills(trabalho)
    ts = [float(re.search(r"sb_([\d.]+)\.png", f).group(1)) for f in fs]
    col = 7; w, h = 360, 640; linhas = -(-len(fs) // col)
    B = Image.new("RGB", (col * (w + 10) + 10, linhas * (h + 60) + 10), "white"); d = ImageDraw.Draw(B)
    fnt = render.F(render.BOLD, 26)
    for i, (f, t) in enumerate(zip(fs, ts)):
        x, y = 10 + (i % col) * (w + 10), 10 + (i // col) * (h + 60)
        B.paste(Image.open(f).resize((w, h)), (x, y))
        d.text((x + w / 2, y + h + 26), f"{int(t // 60)}:{t % 60:04.1f}", font=fnt, fill="black", anchor="mm")
    out = os.path.join(PRONTOS, f"{nome_trabalho(trabalho)} - storyboard.jpg")
    B.save(out, quality=88); print(out)
    return out


def _probe(arq):
    r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "stream=codec_type,width,height,r_frame_rate:format=duration",
                        "-of", "json", arq], capture_output=True, text=True)
    return json.loads(r.stdout)


def checklist(trabalho, reel):
    import render
    render.setup(trabalho)
    P, W_, DUR = render.P, render.WORDS, render.DUR
    pr = _probe(reel)
    v = [s for s in pr["streams"] if s["codec_type"] == "video"][0]
    r = subprocess.run(["ffmpeg", "-hide_banner", "-nostats", "-i", reel, "-af", "ebur128=peak=true", "-f", "null", "-"],
                       capture_output=True, text=True, encoding="utf-8", errors="replace").stderr
    lufs = float(re.findall(r"I:\s+(-?[\d.]+) LUFS", r)[-1]); pico = float(re.findall(r"Peak:\s+(-?[\d.]+) dBFS", r)[-1])
    c = json.load(open(os.path.join(trabalho, "cortes.json"), encoding="utf-8"))
    gaps = [W_[i + 1]["s"] - W_[i]["e"] for i in range(len(W_) - 1)]
    # trocas visuais: zoom + início/fim de cada elemento
    ev = [t for t, _ in render.ZOOM]
    for lst in (P.POPS, P.CARDS, P.ASIDES, P.BW): ev += [x[0] for x in lst] + [x[1] for x in lst]
    ev += [s["t0"] for s in P.SPLITS] + [s["t1"] for s in P.SPLITS] + [P.HOOK["t1"], P.CTA["t0"], DUR]
    ev += [l[0] for s in P.SPLITS if s["kind"] == "calc" for l in s["lines"]]   # linha nova do cálculo
    ev = sorted(set(round(e, 2) for e in ev if 0 <= e <= DUR))
    maior_sem_troca = max(b - a for a, b in zip([0] + ev, ev))
    itens = [
        ("Primeira palavra até 0,3 s", W_[0]["s"] <= 0.3, f"{W_[0]['s']:.2f}s"),
        ("Título visível antes de 1,5 s", P.HOOK["t0"] <= 1.5, f"{P.HOOK['t0']:.2f}s"),
        ("Nenhum trecho > 3 s sem troca visual", maior_sem_troca <= 3.0, f"maior: {maior_sem_troca:.1f}s"),
        (f"Nenhuma pausa > {c.get('pausa_max', 0.15)} s",
         max(gaps) <= c.get("pausa_max", 0.15) + 0.12, f"maior entre palavras: {max(gaps):.2f}s"),
        ("1080×1920 a 30 fps", (v["width"], v["height"], v["r_frame_rate"]) == (1080, 1920, "30/1"),
         f"{v['width']}×{v['height']} {v['r_frame_rate']}"),
        ("−14 LUFS integrado", abs(lufs + 14) <= 0.5, f"{lufs:.1f} LUFS"),
        ("Pico ≤ −1 dB", pico <= -1.0, f"{pico:.1f} dB"),
        ("CTA nos últimos 8 s", DUR - P.CTA["t0"] <= 8, f"começa em {P.CTA['t0']:.1f}s de {DUR:.1f}s"),
    ]
    print("\nChecklist (ESTILO.md §6):")
    for nome, ok, info in itens:
        print(f"  [{'ok' if ok else 'XX'}] {nome} — {info}")
    print("  [manual] Legenda: nomes e marcas conferidos | Só 1 cor de destaque | Nada importante nas faixas da interface")
    return all(ok for _, ok, _ in itens)


def render_tudo(trabalho, blocos=None):
    import render, audio
    t0 = time.time()
    render.setup(trabalho)
    res = {}
    th = threading.Thread(target=lambda: res.setdefault("audio", audio.mixar(trabalho)))
    th.start()
    vid = render.video(trabalho, blocos)
    th.join()
    reel = os.path.join(PRONTOS, f"{nome_trabalho(trabalho)} - reel.mp4")
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", vid, "-i", res["audio"], "-map", "0:v", "-map", "1:a",
                    "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", "-shortest", reel], check=True)
    print(f"\npronto em {time.time() - t0:.0f}s: {reel}")
    checklist(trabalho, reel)
    return reel


if __name__ == "__main__":
    cmd = sys.argv[1]
    if cmd == "preparar":
        preparar(sys.argv[2], float(sys.argv[3]) if len(sys.argv) > 3 else 0.15)
    elif cmd == "planejar":
        import planejar
        planejar.planejar(sys.argv[2], "--simular" in sys.argv)
    elif cmd == "conferir":
        import planejar
        sys.exit(0 if planejar.conferir_plano(sys.argv[2]) else 1)
    elif cmd == "storyboard":
        storyboard(sys.argv[2])
    elif cmd == "render":
        render_tudo(sys.argv[2], int(sys.argv[3]) if len(sys.argv) > 3 else None)
    elif cmd == "checklist":
        checklist(sys.argv[2], sys.argv[3])
    else:
        print(__doc__)
