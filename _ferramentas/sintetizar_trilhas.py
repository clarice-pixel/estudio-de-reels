"""Gera trilhas alternativas em _assets/audio (sem letra, para ficar por baixo da voz).

  curiosa.wav      — 100 BPM, Lá menor, pizzicato em staccato + tique-taque: clima de "descoberta/segredo"
  emocionante.wav  — 122 BPM, Am–F–C–G, piano em colcheias + bumbo e palmas + subida a cada 8 compassos

Uso: python -I _ferramentas/sintetizar_trilhas.py [duracao_s=300]
"""
import sys, os, wave
import numpy as np

SR = 44100
RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(RAIZ, "_assets", "audio")
DUR = float(sys.argv[1]) if len(sys.argv) > 1 else 300.0
rng = np.random.default_rng(11)


def salvar(nome, x):
    x = np.clip(x, -1, 1)
    with wave.open(os.path.join(OUT, nome), "wb") as w:
        w.setnchannels(2); w.setsampwidth(2); w.setframerate(SR)
        w.writeframes((x * 32767).astype(np.int16).tobytes())


def hz(midi):
    return 440.0 * 2 ** ((midi - 69) / 12)


_ks = {}
def pizz(f, L=0.35, brilho=0.5):
    """Corda beliscada (Karplus-Strong)."""
    k = (round(f, 2), L, brilho)
    if k in _ks: return _ks[k]
    n = int(L * SR); p = max(2, int(SR / f))
    buf = rng.uniform(-1, 1, p); y = np.empty(n)
    for i in range(n):
        y[i] = buf[i % p]
        buf[i % p] = 0.5 * (buf[i % p] + buf[(i + 1) % p]) * (0.985 + 0.01 * brilho)
    y *= np.exp(-np.arange(n) / SR / (L * 0.45))
    _ks[k] = y
    return y


def piano(f, L=0.5):
    t = np.arange(int(L * SR)) / SR
    s = sum(np.sin(2 * np.pi * f * h * np.sqrt(1 + 0.0004 * h * h) * t) * np.exp(-t * (1.8 + h * 1.2)) / h
            for h in range(1, 7))
    return s * np.minimum(t / 0.004, 1) * np.minimum((L - t) / 0.03, 1)


def seno(f, L, dec=0.3):
    t = np.arange(int(L * SR)) / SR
    return np.sin(2 * np.pi * f * t) * np.exp(-t / dec) * np.minimum(t / 0.005, 1)


def ruido(L, a, d, hp=True):
    n = int(L * SR); t = np.arange(n) / SR
    x = rng.standard_normal(n) * np.minimum(t / a, 1) * np.exp(-t / d)
    return np.diff(x, prepend=0) if hp else x


def bumbo():
    t = np.arange(int(0.35 * SR)) / SR
    f = 50 + 90 * np.exp(-t / 0.03)
    return np.sin(2 * np.pi * np.cumsum(f) / SR) * np.exp(-t / 0.12)


class Mix:
    def __init__(self):
        self.N = int((DUR + 3) * SR); self.L = np.zeros(self.N); self.R = np.zeros(self.N)
    def add(self, x, t0, g=1.0, pan=0.0):
        i = int(t0 * SR); j = min(self.N, i + len(x))
        if i >= self.N: return
        self.L[i:j] += g * (1 - max(pan, 0)) * x[:j - i]
        self.R[i:j] += g * (1 + min(pan, 0)) * x[:j - i]
    def fim(self, nome):
        n = int(DUR * SR); st = np.stack([self.L[:n], self.R[:n]], 1)
        f = int(1.5 * SR); st[-f:] *= np.linspace(1, 0, f)[:, None]
        st /= np.abs(st).max() + 1e-9; salvar(nome, st * 0.8)


def curiosa():
    m = Mix(); beat = 60 / 100; bar = 4 * beat
    # Am – Dm – E – Am / F – Dm – E – E  (menor, com a "pergunta" no Mi maior)
    prog = [(57, [57, 60, 64]), (50, [62, 65, 69]), (52, [64, 68, 71]), (57, [57, 60, 64]),
            (53, [57, 60, 65]), (50, [62, 65, 69]), (52, [64, 68, 71]), (52, [64, 68, 71])]
    figura = [0, None, 2, 1, None, 2, 0, None]          # colcheias, com pausas (staccato)
    tique = ruido(0.04, 0.0005, 0.008)
    t, b = 0.0, 0
    while t < DUR + 1:
        baixo, ac = prog[b % len(prog)]
        for k in range(8):                              # pizzicato
            if figura[k] is not None:
                m.add(pizz(hz(ac[figura[k]] + 12), 0.3), t + k * beat / 2, 0.30, pan=0.25 if k % 2 else -0.25)
        for k in range(4):                              # baixo pulsando nos tempos 1 e 3
            if k % 2 == 0: m.add(pizz(hz(baixo - 12), 0.6, 0.2), t + k * beat, 0.45)
        for k in range(16):                             # tique-taque em semicolcheias
            m.add(tique, t + k * beat / 4, 0.10 if k % 4 == 0 else 0.05, pan=0.4)
        if b % 2 == 1:                                  # celesta: notinha "curiosa" no fim do compasso
            m.add(seno(hz(ac[2] + 24), 0.8, 0.25), t + 3.5 * beat, 0.12, pan=-0.3)
        if b % 8 >= 4:                                  # segunda metade: bumbo leve para dar movimento
            for k in range(4): m.add(bumbo(), t + k * beat, 0.25)
        t += bar; b += 1
    m.fim("curiosa.wav")


def emocionante():
    m = Mix(); beat = 60 / 122; bar = 4 * beat
    prog = [(45, [57, 60, 64]), (41, [57, 60, 65]), (48, [55, 60, 64]), (43, [55, 59, 62])]   # Am F C G
    palma = ruido(0.18, 0.001, 0.05); chimbal = ruido(0.05, 0.0005, 0.012)
    t, b = 0.0, 0
    while t < DUR + 1:
        baixo, ac = prog[b % 4]; secao = (b // 8) % 2      # 8 compassos calmos, 8 cheios
        for k in range(8):                              # piano em colcheias (acorde + nota alta)
            g = 0.16 if k % 2 == 0 else 0.10
            for nn in ac: m.add(piano(hz(nn), 0.45), t + k * beat / 2, g / 2)
            m.add(piano(hz(ac[(k // 2) % 3] + 12), 0.35), t + k * beat / 2, g * 0.7, pan=0.2)
        for k in range(4):
            m.add(seno(hz(baixo), beat * 0.9, 0.5), t + k * beat, 0.40)          # baixo
            m.add(bumbo(), t + k * beat, 0.55 if secao else 0.30)
            m.add(chimbal, t + k * beat + beat / 2, 0.12 if secao else 0.07, pan=-0.3)
            if secao and k in (1, 3): m.add(palma, t + k * beat, 0.22)
        if b % 8 == 7:                                  # subida (ruído crescente) antes da parte cheia
            n = int(bar * SR); x = rng.standard_normal(n); x = np.diff(x, prepend=0)
            m.add(x * np.linspace(0, 1, n) ** 2, t, 0.10)
        t += bar; b += 1
    m.fim("emocionante.wav")


if __name__ == "__main__":
    curiosa(); emocionante()
    print("ok:", os.path.join(OUT, "curiosa.wav"), os.path.join(OUT, "emocionante.wav"))
