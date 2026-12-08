"""Transcrição rápida (faster-whisper, int8 no processador) com tempo por palavra.
Gera o mesmo JSON do openai-whisper: {"text", "segments": [{start, end, text, words: [{word, start, end}]}]}

Uso: python transcrever.py <video> <saida.json> [modelo]   (modelo padrão: medium)

Obs.: o Windows bloqueia a biblioteca PyAV (Controle de Aplicativo), então o áudio
é decodificado pelo ffmpeg e o módulo 'av' é substituído por um vazio.
"""
import sys, types, json, time, subprocess, os
import numpy as np

sys.modules.setdefault("av", types.ModuleType("av"))
from faster_whisper import WhisperModel

video, saida = sys.argv[1], sys.argv[2]
modelo = sys.argv[3] if len(sys.argv) > 3 else "medium"
SR = 16000

t0 = time.time()
raw = subprocess.run(["ffmpeg", "-v", "error", "-i", video, "-ac", "1", "-ar", str(SR), "-f", "s16le", "-"],
                     capture_output=True, check=True).stdout
audio = np.frombuffer(raw, np.int16).astype(np.float32) / 32768

m = WhisperModel(modelo, device="cpu", compute_type="int8", cpu_threads=os.cpu_count() or 4)
segs, info = m.transcribe(audio, language="pt", word_timestamps=True, beam_size=5,
                          vad_filter=False, condition_on_previous_text=True)
out = {"text": "", "segments": [], "language": "pt"}
for s in segs:
    out["segments"].append({
        "start": round(s.start, 3), "end": round(s.end, 3), "text": s.text,
        "words": [{"word": w.word, "start": round(w.start, 3), "end": round(w.end, 3),
                   "probability": round(w.probability, 3)} for w in (s.words or [])]})
    out["text"] += s.text
json.dump(out, open(saida, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
n = sum(len(s["words"]) for s in out["segments"])
print(f"ok: {n} palavras, {len(audio)/SR:.0f}s de áudio em {time.time()-t0:.0f}s ({modelo}, int8)")
