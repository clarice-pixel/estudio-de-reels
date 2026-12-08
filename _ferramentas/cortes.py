"""Calcula os trechos a manter (remove pausas) e a linha do tempo das palavras no vídeo final.

Usa as palavras da transcrição + a energia do áudio para achar o silêncio real.
Também aplica o glossário (_assets/glossario.json) e junta "%" ao número anterior.

Uso: python -I cortes.py <video> <transcricao.json> <cortes.json> [pausa_max=0.15]
"""
import sys
sys.stdout.reconfigure(encoding="utf-8", errors="replace")
import sys, os, json, subprocess
import numpy as np

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SR = 16000
PAD = 0.05  # respiro mantido de cada lado da fala


def energia_db(video):
    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", video, "-ac", "1", "-ar", str(SR), "-f", "s16le", "-"],
                         capture_output=True, check=True).stdout
    a = np.frombuffer(raw, np.int16).astype(np.float32) / 32768
    hop = 160  # 10 ms
    rms = np.sqrt(np.convolve(a ** 2, np.ones(hop) / hop, "same")[::hop] + 1e-12)
    return 20 * np.log10(rms), len(a) / SR


def glossario_do_kit(pasta):
    """Correções do kit de estilo do trabalho (<trabalho>/kit.json, campo "glossario": [[errado, certo], ...])."""
    kp = os.path.join(pasta, "kit.json")
    if not os.path.exists(kp): return {}
    return {a: b for a, b in json.load(open(kp, encoding="utf-8")).get("glossario", []) if a and b}


def corrigir(palavras, extra=None):
    gpath = os.path.join(RAIZ, "_assets", "glossario.json")
    glos = {k: v for k, v in json.load(open(gpath, encoding="utf-8")).items() if not k.startswith("_")} \
        if os.path.exists(gpath) else {}
    glos.update(extra or {})
    out = []
    for w in palavras:
        txt = w["w"]
        for errado, certo in glos.items():
            txt = txt.replace(errado, certo)
        w = dict(w, w=txt)
        if out and txt.strip(" ,.").startswith("%"):          # "25" + "%" -> "25%"
            out[-1]["w"] = out[-1]["w"].rstrip(" ,.") + txt.strip()
            out[-1]["e"] = w["e"]
        else:
            out.append(w)
    return out


def calcular(video, transcricao, pausa_max=0.15):
    db, dur = energia_db(video)
    thr = max(np.percentile(db, 30) + 6, -45)
    d = json.load(open(transcricao, encoding="utf-8"))
    words = [w for s in d["segments"] for w in s["words"]]

    keep, start = [], max(0, words[0]["start"] - PAD)
    for i in range(len(words) - 1):
        e, s = words[i]["end"], words[i + 1]["start"]
        if s - e <= pausa_max:
            continue
        i0, i1 = int((e - 0.05) * 100), int((s + 0.05) * 100)
        idx = np.where(db[i0:i1] < thr)[0]
        if len(idx) == 0:
            continue
        se, ss = e - 0.05 + idx[0] / 100, e - 0.05 + (idx[-1] + 1) / 100
        if ss - se <= pausa_max:
            continue
        a, b = se + PAD, ss - PAD
        if b - a < 0.05:
            continue
        keep.append([round(start, 3), round(a, 3)])
        start = b
    keep.append([round(start, 3), round(min(dur, words[-1]["end"] + 0.25), 3)])

    def map_t(t):
        acc = 0.0
        for a0, a1 in keep:
            if t < a0: return acc
            if t <= a1: return acc + t - a0
            acc += a1 - a0
        return acc

    ow = [{"w": w["word"].strip(), "s": round(map_t(w["start"]), 3), "e": round(map_t(w["end"]), 3),
           "src": round(w["start"], 3)} for w in words]
    return {"keep": keep, "words": corrigir(ow, glossario_do_kit(os.path.dirname(os.path.abspath(transcricao)))), "dur_in": dur,
            "dur_out": sum(b - a for a, b in keep), "thr_db": float(thr), "pausa_max": pausa_max}


def texto_com_tempos(c):
    """Texto do vídeo FINAL, uma frase por linha, cada palavra como palavra@inicio."""
    linhas, atual = [], []
    for w in c["words"]:
        atual.append(f"{w['w']}@{w['s']:.2f}")
        if w["w"].endswith((".", "?", "!")):
            linhas.append(" ".join(atual)); atual = []
    if atual: linhas.append(" ".join(atual))
    return f"# duração final: {c['dur_out']:.2f}s ({len(c['keep'])} trechos; bruto {c['dur_in']:.1f}s)\n" + "\n".join(linhas)


if __name__ == "__main__":
    video, tj, out = sys.argv[1:4]
    pm = float(sys.argv[4]) if len(sys.argv) > 4 else 0.15
    c = calcular(video, tj, pm)
    json.dump(c, open(out, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print(f"cortes: {len(c['keep'])} trechos, {c['dur_in']:.1f}s -> {c['dur_out']:.1f}s")
