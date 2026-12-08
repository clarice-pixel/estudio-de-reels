"""Gera a trilha instrumental (tropical/pop, 112 BPM) e os efeitos sonoros de _assets/audio. Uso: python -I sintetizar_audio.py <pasta_saida> <duracao_s>"""
import sys, wave, numpy as np
SR = 44100
out, dur = sys.argv[1], float(sys.argv[2])
rng = np.random.default_rng(7)

def save(name, x):
    x = np.clip(x, -1, 1)
    if x.ndim == 1: x = np.stack([x, x], 1)
    with wave.open(f"{out}/{name}", "wb") as w:
        w.setnchannels(2); w.setsampwidth(2); w.setframerate(SR)
        w.writeframes((x * 32767).astype(np.int16).tobytes())

def env(n, a=0.005, d=0.25):
    t = np.arange(n) / SR
    e = np.minimum(t / a, 1) * np.exp(-t / d)
    return e

def note(f, length, kind="pluck", d=0.25):
    n = int(length * SR); t = np.arange(n) / SR
    if kind == "pluck":   # marimba-ish
        s = np.sin(2*np.pi*f*t) + 0.35*np.sin(2*np.pi*f*4*t)*np.exp(-t/0.04)
    elif kind == "bass":
        s = np.sin(2*np.pi*f*t) + 0.2*np.sin(2*np.pi*2*f*t)
    elif kind == "pad":
        s = sum(np.sin(2*np.pi*f*k*t + k)/k for k in (1, 2, 3)) * 0.5
        return s * np.minimum(t/0.3, 1) * np.minimum((length-t)/0.3, 1)
    return s * env(n, d=d)

bpm = 112; beat = 60 / bpm; bar = 4 * beat
N = int((dur + 2) * SR); mix = np.zeros(N)
def add(x, t0, g=1.0):
    i = int(t0 * SR); j = min(N, i + len(x))
    if i < N: mix[i:j] += g * x[:j-i]

# progressão I–V–vi–IV em Dó (alegre, praia)
chords = [(261.63, 329.63, 392.0), (196.0, 246.94, 293.66), (220.0, 261.63, 329.63), (174.61, 220.0, 261.63)]
bass = [65.41, 49.0, 55.0, 43.65]
kick = note(55, 0.3, "bass", 0.08) * np.exp(-np.arange(int(.3*SR))/SR/0.06)
n_h = int(0.05*SR); hat = rng.standard_normal(n_h) * env(n_h, 0.001, 0.015); hat = np.diff(hat, prepend=0)
n_s = int(0.18*SR); shaker = rng.standard_normal(n_s) * env(n_s, 0.03, 0.05); shaker = np.diff(shaker, prepend=0)
pattern = [0, 2, 1, 2, 0, 1, 2, 1]  # índices do acorde (arpejo)
t = 0.0; b = 0
while t < dur + 1:
    c = chords[b % 4]
    add(note(c[0]*0.5, bar, "pad"), t, 0.10)
    for k in range(4):
        add(kick, t + k*beat, 0.55)
        add(hat, t + k*beat + beat/2, 0.18)
        add(shaker, t + k*beat + beat*0.25, 0.06); add(shaker, t + k*beat + beat*0.75, 0.06)
        add(note(bass[b % 4], beat*0.9, "bass", 0.35), t + k*beat, 0.30 if k % 2 == 0 else 0.18)
    for k, idx in enumerate(pattern):
        if (b % 2 == 1) and k in (3, 7): continue
        add(note(c[idx]*2, beat, "pluck", 0.18), t + k*beat/2, 0.16)
    t += bar; b += 1
mix = mix[:int(dur*SR)]
fade = int(1.5*SR); mix[-fade:] *= np.linspace(1, 0, fade)
mix /= np.abs(mix).max() + 1e-9; mix *= 0.8
# leve largura estéreo
st = np.stack([mix, np.roll(mix, 300)], 1)
save("trilha.wav", st)

# efeitos
def whoosh(L=0.45):
    n = int(L*SR); x = rng.standard_normal(n); t = np.arange(n)/SR
    # filtro passa-faixa móvel simples: média móvel com janela variável
    y = np.convolve(x, np.ones(8)/8, "same") - np.convolve(x, np.ones(40)/40, "same")
    e = np.sin(np.pi * t / L) ** 2
    return y * e * 1.2
def pop(L=0.12):
    n = int(L*SR); t = np.arange(n)/SR
    f = 900 * np.exp(-t/0.03) + 300
    return np.sin(2*np.pi*np.cumsum(f)/SR) * env(n, 0.001, 0.03)
def click(L=0.05):
    n = int(L*SR); return rng.standard_normal(n) * env(n, 0.0005, 0.004) * 0.8 + note(2000, L, "pluck", 0.01)*0.5
def ding(L=1.2):
    return (note(1318.5, L, "pluck", 0.4) + 0.6*note(1975.5, L, "pluck", 0.3)) * 0.5
def horn(L=1.1):  # buzina de navio estilizada
    n = int(L*SR); t = np.arange(n)/SR
    s = sum(np.sin(2*np.pi*f*t) for f in (110, 138.6, 165)) / 3
    s = np.tanh(2.5*s) * np.minimum(t/0.08, 1) * np.minimum((L-t)/0.25, 1)
    return s * 0.7
for name, fn in [("whoosh.wav", whoosh), ("pop.wav", pop), ("click.wav", click), ("ding.wav", ding), ("buzina.wav", horn)]:
    x = fn(); x = x / (np.abs(x).max() + 1e-9) * 0.9; save(name, x)
print("ok")
