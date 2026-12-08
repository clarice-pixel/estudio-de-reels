"""Mixa voz cortada + trilha + efeitos sonoros e normaliza para -14 LUFS (pico -1.6 dBTP antes do AAC).

Uso: python -I audio.py <trabalho>   -> <trabalho>/tmp/audio.wav
"""
import sys
sys.stdout.reconfigure(encoding="utf-8", errors="replace")
import sys, os, json, re, subprocess
AQUI = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, AQUI)
import plano as plano_mod

AUD = os.path.join(plano_mod.RAIZ, "_assets", "audio")


def mixar(trabalho, trilha=None, trilha_db=None, out=None):
    c = json.load(open(os.path.join(trabalho, "cortes.json"), encoding="utf-8"))
    keep, dur = c["keep"], c["dur_out"]
    P = plano_mod.carregar(os.path.join(trabalho, "plano.json"), dur)
    bruto = json.load(open(os.path.join(trabalho, "plano.json"), encoding="utf-8"))
    trilha = trilha or bruto.get("trilha", "trilha.wav")          # escolha por vídeo no plano.json
    trilha_db = trilha_db if trilha_db is not None else bruto.get("trilha_db", -21)
    tmp = os.path.join(trabalho, "tmp"); os.makedirs(tmp, exist_ok=True)
    out = out or os.path.join(tmp, "audio.wav")

    inputs = ["-i", P.VIDEO, "-stream_loop", "-1", "-i", os.path.join(AUD, trilha)]
    fc = ""
    for i, (a, b) in enumerate(keep):
        fc += f"[0:a]atrim={a}:{b},asetpts=PTS-STARTPTS,afade=t=in:d=0.008,afade=t=out:st={b-a-0.008:.3f}:d=0.008[a{i}];"
    fc += "".join(f"[a{i}]" for i in range(len(keep))) + \
          f"concat=n={len(keep)}:v=0:a=1,aformat=sample_rates=48000:channel_layouts=stereo," \
          "highpass=f=80,afftdn=nf=-28,acompressor=threshold=-20dB:ratio=3:attack=5:release=80:makeup=3dB[voz];"
    fc += f"[1:a]atrim=0:{dur:.3f},aformat=sample_rates=48000:channel_layouts=stereo,volume={trilha_db}dB," \
          f"afade=t=out:st={max(0, dur-1.2):.3f}:d=1.2[mus];"
    mix = ["[voz]", "[mus]"]
    for k, (t, f, g) in enumerate(P.SFX):
        inputs += ["-i", os.path.join(AUD, f)]
        ms = int(max(0, t) * 1000)
        fc += f"[{k+2}:a]aformat=sample_rates=48000:channel_layouts=stereo,volume={g}dB,adelay={ms}|{ms}[s{k}];"
        mix.append(f"[s{k}]")
    fc += "".join(mix) + f"amix=inputs={len(mix)}:normalize=0:duration=first[m]"

    def run(extra, dest):
        return subprocess.run(["ffmpeg", "-hide_banner", "-y"] + inputs +
                              ["-filter_complex", fc + extra, "-map", "[o]", "-t", f"{dur:.3f}"] + dest,
                              capture_output=True, text=True, encoding="utf-8", errors="replace")
    r = run(";[m]loudnorm=I=-14:TP=-1.6:LRA=11:print_format=json[o]", ["-f", "null", "-"])
    m = json.loads(re.findall(r"\{[^{}]*\"input_i\"[^{}]*\}", r.stderr)[-1])
    lf = (f";[m]loudnorm=I=-14:TP=-1.6:LRA=11:measured_I={m['input_i']}:measured_TP={m['input_tp']}:"
          f"measured_LRA={m['input_lra']}:measured_thresh={m['input_thresh']}:offset={m['target_offset']}:"
          "linear=true,aresample=48000,aformat=sample_rates=48000:channel_layouts=stereo[o]")   # layout explícito: ffmpeg 4.x do Ubuntu exige
    r = run(lf, ["-c:a", "pcm_s16le", out])
    if r.returncode != 0:
        raise RuntimeError(r.stderr[-2000:])
    return out


if __name__ == "__main__":
    print(mixar(sys.argv[1]))
