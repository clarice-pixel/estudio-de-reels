"""Renderiza o reel de um trabalho conforme ESTILO.md.

Uso:
  python -I render.py stills <trabalho> [t1,t2,...]   -> PNGs em <trabalho>/storyboard (sem tempos: 1 por elemento)
  python -I render.py video  <trabalho> [n_blocos]    -> <trabalho>/tmp/video.mp4 (sem áudio), em paralelo

<trabalho> é a pasta com cortes.json e plano.json (ex.: _trabalhos/Convite BP Cruzeiros).
"""
import sys
sys.stdout.reconfigure(encoding="utf-8", errors="replace")
import sys, os, json, subprocess, time
import numpy as np
from PIL import Image, ImageDraw, ImageFont, ImageFilter

AQUI = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, AQUI)
import plano as plano_mod

RAIZ = plano_mod.RAIZ
FONTS = os.path.join(RAIZ, "_assets", "fonts")
W, H, FPS = 1080, 1920, 30
ORANGE = (255, 90, 31); WHITE = (255, 255, 255)
GRADE = "scale=1080:1920:flags=lanczos,eq=contrast=1.06:saturation=1.12:gamma=0.98," \
        "colorbalance=rs=0.03:bs=-0.04:rm=0.02:bm=-0.03"
SAFE_TOP, SAFE_BOTTOM, SAFE_X = 250, 1250, 65   # zona segura dos Reels: 14% topo, 35% base, 6% lados
SAFE_W = W - 2 * SAFE_X
DIV = 960                            # linha da tela dividida (50/50)
FACE_BOX = (34, 170, 1046, 1070)     # recorte do rosto na proporção 1080:960 (sem distorcer)
TITLE = "BricolageGrotesque-ExtraBold.ttf"; SEMI = "Inter-SemiBold.ttf"; BOLD = "Inter-Bold.ttf"

# ---------- kit de estilo (opcional: <trabalho>/kit.json, gravado pelo servidor) ----------
# Sem kit.json tudo fica como na ESTILO.md (laranja + Bricolage/Inter).
_PADRAO = (ORANGE, TITLE, SEMI, BOLD)
_PESOS_TITULO = ("ExtraBold", "Black", "Bold", "Regular")
_PESOS_APOIO = ("SemiBold", "Medium", "Bold", "Regular")
_PESOS_LEGENDA = ("Bold", "ExtraBold", "SemiBold", "Regular")
_avisos = set()

def arquivo_fonte(familia, pesos=_PESOS_TITULO):
    """Acha em _assets/fonts o arquivo da família (ex.: "Archivo Black" -> ArchivoBlack-Regular.ttf)."""
    base = familia.replace(" ", "").lower()
    arqs = [a for a in (os.listdir(FONTS) if os.path.isdir(FONTS) else []) if a.lower().endswith((".ttf", ".otf"))]
    for peso in pesos:
        for a in arqs:
            n = os.path.splitext(a)[0].lower()
            if n in (f"{base}-{peso.lower()}", f"{base}{peso.lower()}"):
                return a
    for a in arqs:
        if a.lower().startswith(base + "-") or os.path.splitext(a)[0].lower() == base:
            return a
    return None

def _aviso(msg):
    if msg not in _avisos:
        _avisos.add(msg); print("aviso: " + msg, flush=True)

def aplicar_kit(trabalho):
    global ORANGE, TITLE, SEMI, BOLD
    ORANGE, TITLE, SEMI, BOLD = _PADRAO
    kp = os.path.join(trabalho, "kit.json")
    if not os.path.exists(kp): return
    k = json.load(open(kp, encoding="utf-8"))
    cor = str(k.get("cor") or "").lstrip("#")
    if len(cor) == 6:
        ORANGE = tuple(int(cor[i:i + 2], 16) for i in (0, 2, 4))
    if k.get("titulo"):
        a = arquivo_fonte(k["titulo"], _PESOS_TITULO)
        if a: TITLE = a
        else: _aviso(f"fonte '{k['titulo']}' não está em _assets/fonts; usando {TITLE}")
    if k.get("legenda"):
        a, b = arquivo_fonte(k["legenda"], _PESOS_APOIO), arquivo_fonte(k["legenda"], _PESOS_LEGENDA)
        if a and b: SEMI, BOLD = a, b
        else: _aviso(f"fonte '{k['legenda']}' não está em _assets/fonts; usando {SEMI}/{BOLD}")

# preenchidos por setup()
P = KEEP = WORDS = DUR = ZOOM = BROLL_VF = None


def setup(trabalho):
    global P, KEEP, WORDS, DUR, ZOOM, BROLL_VF
    c = json.load(open(os.path.join(trabalho, "cortes.json"), encoding="utf-8"))
    KEEP, WORDS, DUR = c["keep"], c["words"], c["dur_out"]
    P = plano_mod.carregar(os.path.join(trabalho, "plano.json"), DUR)
    aplicar_kit(trabalho)
    BROLL_VF = f"{P.BROLL_CROP},scale=1080:960:flags=lanczos,eq=saturation=1.05"
    ZOOM = build_zoom()


# ---------- texto ----------
_fonts, _cache = {}, {}
def F(name, size):
    k = (name, size)
    if k not in _fonts: _fonts[k] = ImageFont.truetype(os.path.join(FONTS, name), size)
    return _fonts[k]

def text_img(txt, font, size, color, shadow=True):
    key = (txt, font, size, color, shadow)
    if key in _cache: return _cache[key]
    f = F(font, size)
    l, t, r, b = f.getbbox(txt)
    pad = int(size * 0.35)
    w, h = r - l + 2 * pad, b - t + 2 * pad
    im = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    if shadow:
        sh = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        ImageDraw.Draw(sh).text((pad - l, pad - t + size * 0.03), txt, font=f, fill=(0, 0, 0, 210),
                                stroke_width=max(2, size // 22), stroke_fill=(0, 0, 0, 210))
        im = Image.alpha_composite(im, sh.filter(ImageFilter.GaussianBlur(size * 0.05)))
    ImageDraw.Draw(im).text((pad - l, pad - t), txt, font=f, fill=color + (255,))
    _cache[key] = (im, pad)
    return im, pad

def fit_size(txt, font, maxw, maxs):
    s = maxs
    while s > 30:
        l, _, r, _ = F(font, s).getbbox(txt)
        if r - l <= maxw: return s
        s -= 6
    return s

def paste_center(canvas, im, cx, cy):
    canvas.alpha_composite(im, (int(cx - im.width / 2), int(cy - im.height / 2)))

def paste_top(canvas, im, cx, top, pad):
    canvas.alpha_composite(im, (int(cx - im.width / 2), int(top - pad)))


# ---------- zoom (punch-in) ----------
def build_zoom():
    cut_points, acc = [], 0.0
    for a, b in KEEP[:-1]:
        acc += b - a; cut_points.append(acc)
    levels = [1.0, 1.18]
    changes, last, k = [(0.0, 1.0)], 0.0, 0
    grade = [(i / 10, "t") for i in range(int(DUR * 10))]   # garante troca antes de 3 s (ESTILO.md §3)
    events = sorted([(c, "cut") for c in cut_points] + [(w["s"], "w") for w in WORDS] + grade)
    for t, kind in events:
        gap = t - last
        if (kind == "cut" and gap >= 1.4) or (kind == "w" and gap >= 2.6) or (kind == "t" and gap >= 2.8):
            k += 1; z = levels[k % 2]
            for p in P.POPS:  # ênfase: punch-in mais forte nas palavras-chave
                if p[0] <= t + 0.05 < p[1]: z = 1.30
            changes.append((t, z)); last = t
    return changes

def zoom_at(t):
    z = 1.0
    for t0, zz in ZOOM:
        if t0 <= t: z = zz
        else: break
    return z

def apply_zoom(img, z, cy=700):
    if z == 1.0: return img
    cw, ch = W / z, H / z
    x0 = (W - cw) / 2; y0 = min(max(cy - ch * 0.40, 0), H - ch)
    return img.resize((W, H), Image.LANCZOS, box=(x0, y0, x0 + cw, y0 + ch))


# ---------- tempo ----------
def active(lst, t):
    for it in lst:
        if it[0] <= t < it[1]: return it
    return None

def split_at(t):
    for s in P.SPLITS:
        if s["t0"] <= t < s["t1"]: return s
    return None

def word_at(t):
    cur = None
    for i, w in enumerate(WORDS):
        if w["s"] <= t:
            nxt = WORDS[i + 1]["s"] if i + 1 < len(WORDS) else DUR
            if t < nxt and t < w["e"] + 0.35: cur = w["w"]
        else: break
    return cur

def clean(w):
    return w.strip(" ,.;:!").lstrip("-")


# ---------- recorte de silhueta (texto atrás da pessoa) ----------
_seg = None
def person_mask(img):
    global _seg
    from rembg import new_session, remove
    if _seg is None: _seg = new_session("u2net_human_seg")
    m = remove(img.convert("RGB").resize((540, 960)), session=_seg, only_mask=True, post_process_mask=True)
    return m.resize((W, H), Image.BILINEAR).filter(ImageFilter.GaussianBlur(2))


# ---------- composição de um quadro ----------
_g = np.zeros((H, W, 4), np.uint8)
_g[..., 3] = (np.clip(1 - np.arange(H) / 760, 0, 1) ** 1.6 * 95)[:, None].astype(np.uint8)
TOPGRAD = Image.fromarray(_g, "RGBA")

def to_bw(img):
    g = img.convert("L"); return Image.merge("RGBA", (g, g, g, img.getchannel("A")))

def compose(t, base, broll_frame=None):
    img = apply_zoom(base, zoom_at(t)).convert("RGBA")
    bw = active(P.BW, t)
    if bw: img = to_bw(img)
    sp = split_at(t)
    caption_y = SAFE_TOP + 220   # legenda no alto, na zona das palavras-chave (ESTILO v1.1)
    if sp:
        src = base.convert("RGBA")
        if bw: src = to_bw(src)
        canvas = Image.new("RGBA", (W, H), (16, 16, 16, 255))
        canvas.paste(src.resize((W, DIV), Image.LANCZOS, box=FACE_BOX), (0, 0))
        if sp["kind"] == "broll" and broll_frame is not None:
            canvas.paste(broll_frame.convert("RGBA"), (0, DIV))
        ImageDraw.Draw(canvas).rectangle((0, DIV - 3, W, DIV + 3), fill=ORANGE + (255,))
        if sp["kind"] == "calc":
            draw_calc(canvas, sp, t)
        img = canvas; caption_y = DIV - 70
    else:
        img = Image.alpha_composite(img, TOPGRAD)
    ov = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    hide_caption = False

    # gancho
    if P.HOOK["t0"] <= t < P.HOOK["t1"]:
        hide_caption = True
        layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        y = SAFE_TOP + 95
        if P.HOOK["apoio"]:
            ap, pad = text_img(P.HOOK["apoio"], SEMI, 66, WHITE)
            paste_top(layer, ap, W / 2, y, pad); y += 78
        for ln in P.HOOK["lines"]:
            s = fit_size(ln, TITLE, SAFE_W * 0.92, 185)
            im, pad = text_img(ln, TITLE, s, ORANGE)
            paste_top(layer, im, W / 2, y, pad); y += int(s * 0.92)
        if P.HOOK["behind"]:
            person = img.copy(); person.putalpha(person_mask(img))
            img = Image.alpha_composite(Image.alpha_composite(img, layer), person)
        else:
            img = Image.alpha_composite(img, layer)

    # etiqueta de episódio
    if t < 2.0 and P.EP_TAG:
        im, pad = text_img(P.EP_TAG, SEMI, 34, WHITE, shadow=False)
        bw_, bh = im.width - 2 * pad + 56, im.height - 2 * pad + 26
        x0, y0 = (W - bw_) // 2, SAFE_TOP
        ImageDraw.Draw(ov).rounded_rectangle((x0, y0, x0 + bw_, y0 + bh), radius=bh // 2, fill=(0, 0, 0, 120),
                                             outline=ORANGE + (255,), width=3)
        paste_center(ov, im, W / 2, y0 + bh / 2)

    # palavra-chave gigante
    p = active(P.POPS, t)
    if p and not sp:
        hide_caption = True
        y = SAFE_TOP + 40
        if p[2]:
            ap, pad = text_img(p[2], SEMI, 60, WHITE)
            paste_top(ov, ap, W / 2, y, pad); y += 74
        im, pad = text_img(p[3], TITLE, fit_size(p[3], TITLE, SAFE_W * 0.85, 165), ORANGE)
        paste_top(ov, im, W / 2, y, pad)
    elif p and sp:
        hide_caption = True
        im, pad = text_img(p[3], TITLE, fit_size(p[3], TITLE, SAFE_W * 0.8, 140), ORANGE)
        paste_center(ov, im, W / 2, DIV - 130)

    # cartões
    c = active(P.CARDS, t)
    if c:
        cw, chh = SAFE_W, 190; x0, y0 = (W - cw) // 2, SAFE_BOTTOM - 190
        card = Image.new("RGBA", (W, H), (0, 0, 0, 0)); d = ImageDraw.Draw(card)
        d.rounded_rectangle((x0, y0 + 8, x0 + cw, y0 + chh + 8), 28, fill=(0, 0, 0, 70))
        card = card.filter(ImageFilter.GaussianBlur(10)); d = ImageDraw.Draw(card)
        d.rounded_rectangle((x0, y0, x0 + cw, y0 + chh), 28, fill=(255, 255, 255, 240))
        d.rounded_rectangle((x0, y0, x0 + 18, y0 + chh), 9, fill=ORANGE + (255,))
        d.text((x0 + 56, y0 + 30), c[2], font=F(TITLE, fit_size(c[2], TITLE, cw - 110, 76)), fill=(17, 17, 17))
        d.text((x0 + 58, y0 + 122), c[3], font=F(SEMI, 40), fill=(80, 80, 80))
        if c[4]:
            d.ellipse((x0 + cw - 70, y0 + 40, x0 + cw - 40, y0 + 70), fill=ORANGE + (255,))
        ov = Image.alpha_composite(ov, card)

    # CTA
    if t >= P.CTA["t0"]:
        hide_caption = True
        y = SAFE_TOP + 40
        if P.CTA["apoio"]:
            ap, pad = text_img(P.CTA["apoio"], SEMI, 62, WHITE)
            paste_top(ov, ap, W / 2, y, pad); y += 76
        im, pad = text_img(P.CTA["title"], TITLE, fit_size(P.CTA["title"], TITLE, SAFE_W * 0.92, 215), ORANGE)
        paste_top(ov, im, W / 2, y, pad)

    # legenda (1 palavra)
    if not hide_caption:
        w = word_at(t)
        if w:
            im, pad = text_img(clean(w), BOLD, 70, WHITE)
            paste_center(ov, im, W / 2, caption_y)

    out = Image.alpha_composite(img, ov)

    # aparte
    a = active(P.ASIDES, t)
    if a:
        out = Image.new("RGBA", (W, H), ORANGE + (255,))
        im, pad = text_img(a[2], BOLD, 58, WHITE, shadow=False)
        paste_center(out, im, W / 2, H / 2)
    return out.convert("RGB")

def draw_calc(canvas, sp, t):
    d = ImageDraw.Draw(canvas)
    y = DIV + 44
    lines = sp["lines"]
    for i, (t0, label, val) in enumerate(lines):
        if t < t0: break
        if i == len(lines) - 1:   # resultado
            y += 10
            d.text((90, y + 34), label, font=F(SEMI, 44), fill=(200, 200, 200))
            f = F(TITLE, 118); l, _, r, _ = f.getbbox(val)
            d.text((990 - (r - l), y), val, font=f, fill=ORANGE)
            y += 130
        else:
            d.text((90, y + 12), label, font=F(SEMI, 40), fill=(190, 190, 190))
            f = F(TITLE, 62); l, _, r, _ = f.getbbox(val)
            d.text((990 - (r - l), y), val, font=f, fill=WHITE)
            d.line((90, y + 76, 990, y + 76), fill=(60, 60, 60), width=2)
            y += 86


# ---------- leitura de quadros ----------
def out_to_src(t):
    acc = 0.0
    for a, b in KEEP:
        if t < acc + (b - a): return a + (t - acc)
        acc += b - a
    return KEEP[-1][1]

def grab(path, ts, vf, size):
    raw = subprocess.run(["ffmpeg", "-v", "error", "-ss", f"{ts:.3f}", "-i", path, "-frames:v", "1",
                          "-vf", vf, "-f", "rawvideo", "-pix_fmt", "rgb24", "-"], capture_output=True).stdout
    return Image.frombytes("RGB", size, raw)

class Reader:
    def __init__(self, args, size):
        self.p = subprocess.Popen(["ffmpeg", "-v", "quiet"] + args + ["-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
                                  stdout=subprocess.PIPE)
        self.n = size[0] * size[1] * 3; self.size = size; self.last = None
    def read(self):
        b = self.p.stdout.read(self.n)
        if len(b) == self.n: self.last = Image.frombytes("RGB", self.size, b)
        return self.last
    def close(self):
        self.p.kill(); self.p.wait()


def stills(trabalho, times=None):
    pasta = os.path.join(trabalho, "storyboard"); os.makedirs(pasta, exist_ok=True)
    times = times or plano_mod.momentos_storyboard(P)
    saidas = []
    for t in times:
        base = grab(P.VIDEO, out_to_src(t), GRADE, (W, H))
        sp = split_at(t)
        bf = grab(P.BROLL, sp["src"] + (t - sp["t0"]), BROLL_VF, (W, H - DIV)) if sp and sp["kind"] == "broll" else None
        f = os.path.join(pasta, f"sb_{t:07.2f}.png"); compose(t, base, bf).save(f); saidas.append(f)
    return saidas


def _bloco(args):
    """Renderiza os quadros [n0, n1) num arquivo próprio. Roda em processo separado."""
    trabalho, n0, n1, destino = args
    setup(trabalho)
    t0, t1 = n0 / FPS, n1 / FPS
    # trechos do bruto que caem neste bloco (com 0.5 s de folga antes, descartada depois)
    pecas, acc = [], 0.0
    for a, b in KEEP:
        d = b - a
        if acc + d > t0 - 0.5 and acc < t1:
            pecas.append((a, b, acc))
        acc += d
    first_out = pecas[0][2]
    fc = "".join(f"[0:v]trim={a}:{b},setpts=PTS-STARTPTS[v{i}];" for i, (a, b, _) in enumerate(pecas))
    fc += "".join(f"[v{i}]" for i in range(len(pecas))) + \
          f"concat=n={len(pecas)}:v=1:a=0,fps={FPS},{GRADE}[o]"
    src = Reader(["-i", P.VIDEO, "-filter_complex", fc, "-map", "[o]"], (W, H))
    for _ in range(int(round((t0 - first_out) * FPS))):  # pula a folga
        src.read()
    enc = subprocess.Popen(["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}",
                            "-r", str(FPS), "-i", "-", "-c:v", "libx264", "-preset", "medium", "-crf", "18",
                            "-pix_fmt", "yuv420p", "-threads", "2", destino], stdin=subprocess.PIPE)
    br, br_sp = None, None
    for n in range(n0, n1):
        t = n / FPS
        base = src.read()
        sp = split_at(t); bf = None
        if sp and sp["kind"] == "broll":
            if br_sp is not sp:
                if br: br.close()
                ss = sp["src"] + (t - sp["t0"])
                br = Reader(["-ss", f"{ss:.3f}", "-i", P.BROLL, "-vf", f"fps={FPS}," + BROLL_VF], (W, H - DIV))
                br_sp = sp
            bf = br.read()
        enc.stdin.write(compose(t, base, bf).tobytes())
    if br: br.close()
    src.close(); enc.stdin.close(); enc.wait()
    return destino


def video(trabalho, blocos=None):
    from concurrent.futures import ProcessPoolExecutor
    tmp = os.path.join(trabalho, "tmp"); os.makedirs(tmp, exist_ok=True)
    N = int(round(DUR * FPS))
    blocos = blocos or int(os.environ.get("REELS_BLOCOS") or 0) or max(1, min(8, (os.cpu_count() or 4) - 2))
    passo = -(-N // blocos)
    tarefas = [(trabalho, i, min(N, i + passo), os.path.join(tmp, f"bloco_{k:02d}.mp4"))
               for k, i in enumerate(range(0, N, passo))]
    t_ini = time.time()
    with ProcessPoolExecutor(max_workers=len(tarefas)) as ex:
        partes = list(ex.map(_bloco, tarefas))
    lista = os.path.join(tmp, "blocos.txt")
    with open(lista, "w", encoding="utf-8") as f:
        f.writelines(f"file '{os.path.basename(p)}'\n" for p in partes)
    saida = os.path.join(tmp, "video.mp4")
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "concat", "-safe", "0", "-i", lista, "-c", "copy", saida],
                   check=True)
    for p in partes: os.remove(p)
    print(f"vídeo: {N} quadros em {len(tarefas)} blocos, {time.time() - t_ini:.0f}s")
    return saida


if __name__ == "__main__":
    modo, trabalho = sys.argv[1], sys.argv[2]
    setup(trabalho)
    if modo == "stills":
        ts = [float(x) for x in sys.argv[3].split(",")] if len(sys.argv) > 3 else None
        for f in stills(trabalho, ts): print(f)
    else:
        video(trabalho, int(sys.argv[3]) if len(sys.argv) > 3 else None)
