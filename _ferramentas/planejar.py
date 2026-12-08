"""Gera o plano.json de um trabalho com a API do Claude (segue ESTILO.md).

Uso: python -I _ferramentas/planejar.py "_trabalhos/<nome>" [--simular]

Lê:   <trabalho>/cortes.json            (de "editar.py preparar")
      <trabalho>/briefing.txt           (opcional: nomes, episódio, CTA, b-roll; ver CLAUDE.md)
      ESTILO.md, formato de _ferramentas/plano.py e o plano aprovado de exemplo
Grava: <trabalho>/plano.json            (o anterior vira plano.anterior.json)
       <trabalho>/observacoes_ia.txt    (dúvidas que a IA quer que alguém confira)

--simular monta o pedido em <trabalho>/tmp/pedido_ia.json sem chamar a API (não gasta nada).
Precisa da variável de ambiente ANTHROPIC_API_KEY.
"""
import sys
sys.stdout.reconfigure(encoding="utf-8", errors="replace")
import os, json, glob, subprocess, types, shutil
AQUI = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, AQUI)
import plano as plano_mod
import cortes as cortes_mod

RAIZ = plano_mod.RAIZ
MODELO = "claude-opus-5-5"
ESFORCO = "high"
TENTATIVAS = 3
EXEMPLO = os.path.join(RAIZ, "_trabalhos", "Convite BP Cruzeiros")
AUD = os.path.join(RAIZ, "_assets", "audio")
PRECO = {"in": 4.0, "out": 20.0, "cache_r": 0.20, "cache_w": 5.0}   # US$ por milhão de tokens (aprox.)


# ---------- esquema da resposta (saída estruturada) ----------
def _obj(props, req=None):
    return {"type": "object", "properties": props, "required": req or list(props), "additionalProperties": False}

N, S, B = {"type": "number"}, {"type": "string"}, {"type": "boolean"}
FAIXA = {"t0": N, "t1": N}
ESQUEMA = _obj({
    "plano": _obj({
        "broll": {"anyOf": [_obj({"arquivo": S, "recorte": S}), {"type": "null"}]},
        "etiqueta": S,
        "gancho": _obj({**FAIXA, "apoio": S, "linhas": {"type": "array", "items": S}, "atras_da_pessoa": B}),
        "palavras": {"type": "array", "items": _obj({**FAIXA, "apoio": S, "titulo": S})},
        "pb": {"type": "array", "items": _obj(FAIXA)},
        "cartoes": {"type": "array", "items": _obj({**FAIXA, "titulo": S, "sub": S, "ao_vivo": B})},
        "apartes": {"type": "array", "items": _obj({**FAIXA, "texto": S})},
        "telas_divididas": {"type": "array", "items": {"anyOf": [
            _obj({**FAIXA, "tipo": {"const": "broll"}, "src": N}),
            _obj({**FAIXA, "tipo": {"const": "calculo"},
                  "linhas": {"type": "array", "items": _obj({"t": N, "rotulo": S, "valor": S})}}),
        ]}},
        "cta": _obj({"t0": N, "apoio": S, "titulo": S}),
        "sfx_extra": {"type": "array", "items": _obj({"t": N, "arquivo": S, "db": N})},
    }),
    "observacoes": {"type": "array", "items": S},
})

INSTRUCOES = """Você é o editor de reels da equipe. Sua tarefa: escrever o plano de edição (plano.json) de um reel \
a partir da transcrição com tempos, seguindo À RISCA a folha de estilo aprovada (ESTILO.md) abaixo.

Como trabalhar:
- Todos os tempos são do VÍDEO FINAL, em segundos, e vêm do texto com tempos (formato palavra@inicio). \
Comece cada elemento no início da palavra que ele ilustra.
- Gancho: começa em 0, título grande com 1 a 3 linhas curtas em caixa alta; "atras_da_pessoa" é false, \
a não ser que o briefing diga que o enquadramento é aberto.
- Palavras-chave: as que carregam a ideia (números, nomes de etapas, benefícios). Entre 0,4 e 2 s cada, \
em caixa alta. Nunca ao mesmo tempo que tela dividida ou aparte.
- Cartões: nomes de pessoas, marcas, dias/horários. Use a grafia EXATA do briefing. Nunca sobrepor \
tela dividida ou aparte.
- Apartes: comentários entre parênteses da fala ("cenário hipotético", "spoiler"), em tela cheia, curtos.
- Telas divididas "calculo": quando a fala faz uma conta; uma linha por número no momento em que é dito; \
a última linha é o resultado. Confira a matemática; se a fala tiver um erro, mantenha o que foi dito e \
avise em "observacoes".
- Telas divididas "broll": só se o briefing indicar um arquivo de b-roll e trechos utilizáveis; \
"src" é o segundo do arquivo de b-roll e o trecho src até src+(t1-t0) precisa estar dentro de um trecho limpo.
- Preto e branco ("pb"): no máximo 1 ou 2 momentos de ênfase forte.
- CTA: começa nos últimos 8 s, quando a fala convida à ação; use a palavra do briefing se houver.
- Ritmo: a folha pede troca visual a cada 1,5 a 3 s; o zoom automático já ajuda, mas distribua os \
elementos ao longo de todo o vídeo, sem buracos longos.
- Efeitos extras ("sfx_extra"): só efeitos literais (buzina de navio quando fala de navio etc.), \
usando apenas arquivos da lista disponível. Os efeitos de transição/pop/clique são automáticos.
- "broll": copie arquivo e recorte do briefing, ou null se não houver b-roll.
- "observacoes": frases curtas para a pessoa que vai revisar: nomes que você não tem certeza, \
contas que não fecham, trechos que parecem erro de transcrição. Lista vazia se não houver nada.
"""


def _carregar_jiter_simples():
    """A política de Controle de Aplicativo do Windows bloqueia a DLL do jiter (usada pelo SDK só para JSON
    parcial em streaming de ferramentas, que não usamos). Troca por json padrão antes de importar o SDK."""
    try:
        import jiter  # noqa: F401
    except ImportError:
        m = types.ModuleType("jiter")
        def from_json(b, **_):
            try:
                return json.loads(b)
            except ValueError:
                return {}
        m.from_json = from_json
        sys.modules["jiter"] = m


def _ler(p):
    return open(p, encoding="utf-8").read() if os.path.exists(p) else ""


def _video_do_trabalho(nome):
    for f in glob.glob(os.path.join(RAIZ, "Bruto", nome + ".*")):
        return os.path.relpath(f, RAIZ).replace("\\", "/")
    raise SystemExit(f"Não achei o vídeo bruto de '{nome}' na pasta Bruto/.")


def _duracao(arq):
    r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", arq],
                       capture_output=True, text=True)
    try:
        return float(r.stdout.strip())
    except ValueError:
        return None


def _extras(trabalho):
    """Regras do kit escolhido e, se houver, o pedido de ajuste da equipe (gravados pelo servidor)."""
    txt = ""
    kp = os.path.join(trabalho, "kit.json")
    if os.path.exists(kp):
        k = json.load(open(kp, encoding="utf-8"))
        regras = [r for r in k.get("regras", []) if r.strip()]
        if regras:
            txt += (f"## Kit de estilo escolhido: {k.get('nome', '')}\n"
                    "A cor e as fontes do kit são aplicadas pelo sistema. Siga estas regras do kit junto com a ESTILO.md; "
                    "se alguma conflitar com a ESTILO.md, vale a do kit:\n- " + "\n- ".join(regras) + "\n\n")
    aj = _ler(os.path.join(trabalho, "ajustes.txt")).strip()
    anterior = _ler(os.path.join(trabalho, "plano.json")).strip()
    if aj and anterior:
        txt += ("## Pedido de ajuste da equipe\n"
                "A equipe revisou o storyboard do plano abaixo e pediu os ajustes a seguir (tempos do vídeo final). "
                "Devolva o plano completo já ajustado, mudando só o necessário.\n" + aj +
                "\n\n## Plano revisado\n" + anterior + "\n\n")
    return txt


def montar_pedido(trabalho):
    nome = os.path.basename(os.path.normpath(trabalho))
    c = json.load(open(os.path.join(trabalho, "cortes.json"), encoding="utf-8"))
    texto = cortes_mod.texto_com_tempos(c)
    open(os.path.join(trabalho, "texto_com_tempos.txt"), "w", encoding="utf-8").write(texto)

    sistema = [{"type": "text", "text": INSTRUCOES},
               {"type": "text", "text": "# ESTILO.md (folha de estilo aprovada)\n\n" + _ler(os.path.join(RAIZ, "ESTILO.md"))},
               {"type": "text", "text": "# Formato do plano.json\n" + plano_mod.__doc__ +
                "\nNa sua resposta, o campo 'video' fica de fora (o sistema preenche)."}]
    if os.path.normcase(os.path.abspath(trabalho)) != os.path.normcase(EXEMPLO):
        ex_c = json.load(open(os.path.join(EXEMPLO, "cortes.json"), encoding="utf-8"))
        ex_p = json.load(open(os.path.join(EXEMPLO, "plano.json"), encoding="utf-8"))
        ex_p.pop("video", None)
        sistema.append({"type": "text", "text":
            "# Exemplo aprovado pela equipe (outro vídeo: Convite BP Cruzeiros)\n\n## Texto com tempos\n" +
            cortes_mod.texto_com_tempos(ex_c) + "\n\n## Plano aprovado\n" + json.dumps(ex_p, ensure_ascii=False, indent=1)})
    sistema[-1]["cache_control"] = {"type": "ephemeral"}

    briefing = _ler(os.path.join(trabalho, "briefing.txt")).strip() or "(sem briefing: não há b-roll; use o bom senso)"
    sfx = sorted(f for f in os.listdir(AUD) if f.endswith(".wav") and f != "trilha.wav")
    usuario = (f"Vídeo: {nome}\nDuração final: {c['dur_out']:.2f} s\n"
               f"Efeitos disponíveis para sfx_extra: {', '.join(sfx)}\n\n"
               f"## Briefing da equipe\n{briefing}\n\n## Texto com tempos\n{texto}\n\n"
               + _extras(trabalho) +
               "Escreva o plano completo deste reel.")
    return {"model": MODELO, "max_tokens": 32000, "system": sistema,
            "messages": [{"role": "user", "content": usuario}],
            "output_config": {"effort": ESFORCO, "format": {"type": "json_schema", "schema": ESQUEMA}}}, c


def conferir(p, dur):
    """Erros que o renderizador não pega sozinho (além de plano.carregar). Lista vazia = ok."""
    erros = []
    if p["gancho"]["t0"] > 1.5:
        erros.append(f"gancho começa em {p['gancho']['t0']} s; precisa começar até 1,5 s")
    if dur - p["cta"]["t0"] > 8:
        erros.append(f"cta começa em {p['cta']['t0']} s; precisa estar nos últimos 8 s (vídeo tem {dur:.2f} s)")
    tela = [("cartoes", x) for x in p.get("cartoes", [])] + [("apartes", x) for x in p.get("apartes", [])] + \
           [("telas_divididas", x) for x in p.get("telas_divididas", [])]
    for i in range(len(tela)):
        for j in range(i + 1, len(tela)):
            (na, a), (nb, b) = tela[i], tela[j]
            if a["t0"] < b["t1"] - 0.05 and b["t0"] < a["t1"] - 0.05:
                erros.append(f"{na} {a['t0']}–{a['t1']} sobrepõe {nb} {b['t0']}–{b['t1']}")
    for w in p.get("palavras", []):
        for nb, b in tela:
            if nb != "cartoes" and w["t0"] < b["t1"] - 0.05 and b["t0"] < w["t1"] - 0.05:
                erros.append(f"palavra '{w['titulo']}' {w['t0']}–{w['t1']} cai dentro de {nb} {b['t0']}–{b['t1']}")
    for s in p.get("telas_divididas", []):
        if s["tipo"] == "calculo":
            ts = [l["t"] for l in s["linhas"]]
            if ts != sorted(ts) or ts[0] < s["t0"] or ts[-1] > s["t1"]:
                erros.append(f"cálculo {s['t0']}–{s['t1']}: tempos das linhas fora de ordem ou fora do intervalo")
    if p.get("broll"):
        arq = os.path.join(RAIZ, p["broll"]["arquivo"])
        dur_b = _duracao(arq) if os.path.exists(arq) else None
        if dur_b is None:
            erros.append(f"arquivo de b-roll não encontrado: {p['broll']['arquivo']}")
        else:
            for s in p.get("telas_divididas", []):
                if s["tipo"] == "broll" and s["src"] + (s["t1"] - s["t0"]) > dur_b:
                    erros.append(f"b-roll src {s['src']} + {s['t1'] - s['t0']:.2f} s passa do fim do arquivo ({dur_b:.1f} s)")
    for x in p.get("sfx_extra", []):
        if not os.path.exists(os.path.join(AUD, x["arquivo"])):
            erros.append(f"efeito inexistente: {x['arquivo']}")
    return erros


def validar(trabalho, p, dur):
    caminho = os.path.join(trabalho, "tmp", "plano_ia_rascunho.json")
    os.makedirs(os.path.dirname(caminho), exist_ok=True)
    json.dump(p, open(caminho, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    try:
        plano_mod.carregar(caminho, dur)
    except plano_mod.PlanoInvalido as e:
        return [str(e)]
    except (KeyError, TypeError) as e:
        return [f"campo faltando ou com tipo errado: {e}"]
    return conferir(p, dur)


def conferir_plano(trabalho):
    """Confere o plano.json de um trabalho (sem API). Usado quando o plano é escrito no Claude Code."""
    c = json.load(open(os.path.join(trabalho, "cortes.json"), encoding="utf-8"))
    caminho = os.path.join(trabalho, "plano.json")
    try:
        p = json.load(open(caminho, encoding="utf-8"))
        plano_mod.carregar(caminho, c["dur_out"])
        erros = conferir(p, c["dur_out"])
    except plano_mod.PlanoInvalido as e:
        erros = [str(e)]
    except (KeyError, TypeError, ValueError) as e:
        erros = [f"plano.json mal formado ou com campo faltando: {e}"]
    if erros:
        print("Plano com problemas:\n  - " + "\n  - ".join(erros))
    else:
        print(f"plano ok: {len(p.get('palavras', []))} palavras-chave · {len(p.get('cartoes', []))} cartões · "
              f"{len(p.get('apartes', []))} apartes · {len(p.get('telas_divididas', []))} telas divididas")
    return not erros


def planejar(trabalho, simular=False):
    trabalho = os.path.abspath(trabalho)
    nome = os.path.basename(os.path.normpath(trabalho))
    pedido, c = montar_pedido(trabalho)
    if simular:
        out = os.path.join(trabalho, "tmp", "pedido_ia.json"); os.makedirs(os.path.dirname(out), exist_ok=True)
        json.dump(pedido, open(out, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
        chars = sum(len(b["text"]) for b in pedido["system"]) + len(pedido["messages"][0]["content"])
        print(f"pedido montado (sem chamar a API): {out}\n~{chars // 3500}k tokens de entrada (estimativa grosseira)")
        return out
    if not os.environ.get("ANTHROPIC_API_KEY"):
        raise SystemExit("Falta a chave da API. Crie em https://platform.claude.com (API keys) e rode no PowerShell:\n"
                         '  setx ANTHROPIC_API_KEY "sua-chave"\ndepois abra um terminal novo.')
    _carregar_jiter_simples()
    import anthropic
    cli = anthropic.Anthropic()
    video = _video_do_trabalho(nome)
    msgs = list(pedido["messages"]); gasto = 0.0; erros = []
    for tentativa in range(1, TENTATIVAS + 1):
        print(f"pedindo o plano ao Claude ({MODELO}, tentativa {tentativa})…", flush=True)
        with cli.messages.stream(**{**pedido, "messages": msgs}) as st:
            msg = st.get_final_message()
        u = msg.usage
        gasto += (u.input_tokens * PRECO["in"] + u.output_tokens * PRECO["out"] +
                  (u.cache_read_input_tokens or 0) * PRECO["cache_r"] +
                  (u.cache_creation_input_tokens or 0) * PRECO["cache_w"]) / 1e6
        if msg.stop_reason == "refusal":
            raise SystemExit("O Claude recusou o pedido; confira o briefing e a transcrição.")
        if msg.stop_reason == "max_tokens":
            raise SystemExit("A resposta foi cortada por tamanho (max_tokens). Aumente max_tokens em planejar.py.")
        resp = json.loads(next(b.text for b in msg.content if b.type == "text"))
        p = {"video": video, **resp["plano"]}
        if not p.get("broll"):
            p.pop("broll", None)
        erros = validar(trabalho, p, c["dur_out"])
        if not erros:
            break
        print("  plano com problemas, pedindo correção:\n   - " + "\n   - ".join(erros))
        msgs += [{"role": "assistant", "content": msg.content},
                 {"role": "user", "content": "O plano tem estes problemas:\n- " + "\n- ".join(erros) +
                  "\nCorrija e devolva o plano completo."}]

    destino = os.path.join(trabalho, "plano.json" if not erros else "plano_ia_com_erros.json")
    if not erros and os.path.exists(destino):
        shutil.copy(destino, os.path.join(trabalho, "plano.anterior.json"))
    json.dump(p, open(destino, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    obs = resp.get("observacoes", [])
    open(os.path.join(trabalho, "observacoes_ia.txt"), "w", encoding="utf-8").write("\n".join(obs))
    print(f"\n{'plano pronto' if not erros else 'NÃO consegui um plano válido'}: {destino}")
    print(f"elementos: {len(p.get('palavras', []))} palavras-chave · {len(p.get('cartoes', []))} cartões · "
          f"{len(p.get('apartes', []))} apartes · {len(p.get('telas_divididas', []))} telas divididas")
    if obs:
        print("\nPara conferir (a IA pediu):\n  - " + "\n  - ".join(obs))
    print(f"\ncusto aproximado: US$ {gasto:.2f}")
    if erros:
        raise SystemExit("Problemas que ficaram:\n  - " + "\n  - ".join(erros))
    return destino


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print(__doc__); sys.exit(1)
    planejar(sys.argv[1], "--simular" in sys.argv)
