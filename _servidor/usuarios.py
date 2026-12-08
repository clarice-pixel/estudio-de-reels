"""Gerencia as contas da equipe.

  python _servidor/usuarios.py criar email@empresa.com "Nome" [--admin]   (pede a senha)
  python _servidor/usuarios.py senha email@empresa.com                     (troca a senha)
  python _servidor/usuarios.py desativar email@empresa.com
  python _servidor/usuarios.py ativar email@empresa.com
  python _servidor/usuarios.py listar
"""
import os, sys, time, getpass
AQUI = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, AQUI)
from banco import Banco, hash_senha

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass


def pedir_senha():
    while True:
        s = getpass.getpass("Senha (mínimo 8 caracteres): ")
        if len(s) < 8:
            print("Muito curta."); continue
        if getpass.getpass("Repita a senha: ") != s:
            print("As senhas não batem."); continue
        return s


def main():
    if len(sys.argv) < 2:
        print(__doc__); return
    os.makedirs(os.path.join(AQUI, "dados"), exist_ok=True)
    db = Banco(os.path.join(AQUI, "dados", "reels.db"))
    cmd = sys.argv[1]
    if cmd == "listar":
        for u in db.q("SELECT email, nome, admin, ativo FROM usuarios ORDER BY nome"):
            print(f"{u['nome']:<25} {u['email']:<35} {'admin ' if u['admin'] else ''}{'' if u['ativo'] else '(desativado)'}")
        return
    if len(sys.argv) < 3:
        print(__doc__); return
    email = sys.argv[2].strip().lower()
    u = db.um("SELECT * FROM usuarios WHERE email=?", (email,))
    if cmd == "criar":
        if u:
            print("Já existe uma conta com esse e-mail."); return
        nome = sys.argv[3] if len(sys.argv) > 3 and not sys.argv[3].startswith("--") else email.split("@")[0]
        db.x("INSERT INTO usuarios(email, nome, senha, admin, criado) VALUES(?,?,?,?,?)",
             (email, nome, hash_senha(pedir_senha()), int("--admin" in sys.argv), time.time()))
        print(f"Conta criada: {nome} <{email}>")
    elif not u:
        print("Não achei essa conta.")
    elif cmd == "senha":
        db.x("UPDATE usuarios SET senha=? WHERE id=?", (hash_senha(pedir_senha()), u["id"]))
        db.x("DELETE FROM sessoes WHERE usuario_id=?", (u["id"],))
        print("Senha trocada (a pessoa precisa entrar de novo).")
    elif cmd in ("desativar", "ativar"):
        db.x("UPDATE usuarios SET ativo=? WHERE id=?", (int(cmd == "ativar"), u["id"]))
        if cmd == "desativar":
            db.x("DELETE FROM sessoes WHERE usuario_id=?", (u["id"],))
        print(f"Conta {cmd[:-1]}da.")
    else:
        print(__doc__)


if __name__ == "__main__":
    main()
