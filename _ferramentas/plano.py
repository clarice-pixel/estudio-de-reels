"""Lê e valida o plano de edição (plano.json) de um trabalho.

Todos os tempos são do VÍDEO FINAL (depois dos cortes), em segundos.

Formato do plano.json:
{
  "video": "Bruto/arquivo.MOV",                       # relativo à raiz do projeto
  "broll": {"arquivo": "Referências/x.mp4",           # opcional: fonte das imagens de apoio
            "recorte": "crop=1012:900:34:1020"},      #   filtro ffmpeg aplicado antes de escalar p/ 1080x960
  "etiqueta": "EP. 01 · TEMA",                         # aparece nos 2 primeiros segundos
  "gancho": {"t0": 0, "t1": 3.0, "apoio": "Vaga de", "linhas": ["AGENTE DE", "VIAGENS"],
             "atras_da_pessoa": false},
  "palavras": [{"t0", "t1", "apoio", "titulo"}],      # palavra-chave gigante
  "pb": [{"t0", "t1"}],                                # preto e branco
  "cartoes": [{"t0", "t1", "titulo", "sub", "ao_vivo": false}],
  "apartes": [{"t0", "t1", "texto"}],                  # tela cheia na cor de destaque
  "telas_divididas": [
     {"t0", "t1", "tipo": "broll", "src": 44.0},       # src = segundo do arquivo de b-roll
     {"t0", "t1", "tipo": "calculo", "linhas": [{"t", "rotulo", "valor"}]}],  # última linha = resultado
  "cta": {"t0", "apoio", "titulo"},
  "sfx_extra": [{"t", "arquivo", "db"}],               # além dos automáticos
  "trilha": "trilha.wav", "trilha_db": -21             # opcionais: música de _assets/audio e volume
}                                                      #   (trilha.wav alegre, curiosa.wav, emocionante.wav)
"""
import json, os
from types import SimpleNamespace

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class PlanoInvalido(ValueError):
    pass


def _faixa(item, nome, dur):
    t0, t1 = item.get("t0"), item.get("t1")
    if t0 is None or t1 is None or not (0 <= t0 < t1 <= dur + 0.5):
        raise PlanoInvalido(f"{nome}: intervalo inválido {t0}–{t1} (vídeo tem {dur:.2f}s)")


def carregar(caminho, dur):
    p = json.load(open(caminho, encoding="utf-8"))
    for k in ("video", "etiqueta", "gancho", "cta"):
        if k not in p:
            raise PlanoInvalido(f"falta o campo '{k}'")
    _faixa(p["gancho"], "gancho", dur)
    for k in ("palavras", "pb", "cartoes", "apartes", "telas_divididas"):
        for i, it in enumerate(p.get(k, [])):
            _faixa(it, f"{k}[{i}]", dur)
    for i, s in enumerate(p.get("telas_divididas", [])):
        if s["tipo"] == "broll" and not p.get("broll"):
            raise PlanoInvalido(f"telas_divididas[{i}] usa b-roll mas o plano não define 'broll'")
        if s["tipo"] == "calculo" and not s.get("linhas"):
            raise PlanoInvalido(f"telas_divididas[{i}]: cálculo sem linhas")
    if not 0 <= p["cta"]["t0"] < dur:
        raise PlanoInvalido("cta.t0 fora do vídeo")

    # mesma estrutura interna usada pelo renderizador
    P = SimpleNamespace()
    P.VIDEO = os.path.join(RAIZ, p["video"])
    P.BROLL = os.path.join(RAIZ, p["broll"]["arquivo"]) if p.get("broll") else None
    P.BROLL_CROP = (p.get("broll") or {}).get("recorte", "null")
    P.EP_TAG = p["etiqueta"]
    g = p["gancho"]
    P.HOOK = {"t0": g["t0"], "t1": g["t1"], "apoio": g.get("apoio", ""), "lines": g["linhas"],
              "behind": bool(g.get("atras_da_pessoa"))}
    P.POPS = [(x["t0"], x["t1"], x.get("apoio", ""), x["titulo"]) for x in p.get("palavras", [])]
    P.BW = [(x["t0"], x["t1"]) for x in p.get("pb", [])]
    P.CARDS = [(x["t0"], x["t1"], x["titulo"], x.get("sub", ""), bool(x.get("ao_vivo"))) for x in p.get("cartoes", [])]
    P.ASIDES = [(x["t0"], x["t1"], x["texto"]) for x in p.get("apartes", [])]
    P.SPLITS = []
    for s in p.get("telas_divididas", []):
        if s["tipo"] == "broll":
            P.SPLITS.append({"t0": s["t0"], "t1": s["t1"], "kind": "broll", "src": s["src"]})
        else:
            P.SPLITS.append({"t0": s["t0"], "t1": s["t1"], "kind": "calc",
                             "lines": [(l["t"], l["rotulo"], l["valor"]) for l in s["linhas"]]})
    P.CTA = {"t0": p["cta"]["t0"], "apoio": p["cta"].get("apoio", ""), "title": p["cta"]["titulo"]}

    # efeitos sonoros automáticos (ESTILO.md §4: discretos, só nos efeitos)
    sfx = [(0.0, "whoosh.wav", -16)]
    sfx += [(s["t0"] - 0.15, "whoosh.wav", -17) for s in P.SPLITS]
    sfx += [(x[0], "pop.wav", -22) for x in P.POPS]
    sfx += [(x[0], "click.wav", -18) for x in P.CARDS]
    sfx += [(x[0], "click.wav", -16) for x in P.ASIDES]
    sfx += [(P.CTA["t0"], "ding.wav", -18)]
    for s in P.SPLITS:
        if s["kind"] == "calc":
            sfx += [(l[0], "click.wav", -22) for l in s["lines"][1:-1]]
    sfx += [(x["t"], x["arquivo"], x["db"]) for x in p.get("sfx_extra", [])]
    P.SFX = sorted(sfx)
    return P


def momentos_storyboard(P):
    """Um quadro por elemento do plano (meio de cada intervalo)."""
    ts = [P.HOOK["t0"] + 0.5]
    for lst in (P.POPS, P.CARDS, P.ASIDES):
        ts += [(a[0] + a[1]) / 2 for a in lst]
    for s in P.SPLITS:
        ts.append(s["t1"] - 0.3 if s["kind"] == "calc" else (s["t0"] + s["t1"]) / 2)
    ts.append(P.CTA["t0"] + 0.8)
    return sorted(set(round(t, 2) for t in ts))
