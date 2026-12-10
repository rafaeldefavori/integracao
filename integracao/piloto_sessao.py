"""Sessões do piloto AME, mantidas apenas no volume temporário do serviço."""
from contextlib import closing
import secrets
import sqlite3
import time

from fastapi import HTTPException
from .requisicao import digest

ARQUIVO = "/run/iap-integracao/acesso.sqlite3"
COOKIE = "__Secure-integracao-ame"
CAMINHO = "/integracao/"
DURACAO = 8 * 3600


def inicializar():
    with closing(sqlite3.connect(ARQUIVO)) as db:
        db.executescript("""
            CREATE TABLE IF NOT EXISTS sessao(token BLOB PRIMARY KEY, usuario TEXT NOT NULL, expira INTEGER NOT NULL);
            CREATE TABLE IF NOT EXISTS tentativa(conta BLOB NOT NULL, ip TEXT NOT NULL, em INTEGER NOT NULL);
            CREATE INDEX IF NOT EXISTS ix_tentativa_conta ON tentativa(conta);
            CREATE INDEX IF NOT EXISTS ix_tentativa_ip ON tentativa(ip);
        """)


def registrar_tentativa(usuario, ip):
    agora = int(time.time())
    conta = digest(usuario.casefold())
    with closing(sqlite3.connect(ARQUIVO)) as db, db:
        db.execute("DELETE FROM tentativa WHERE em <= ?", (agora - 600,))
        total = db.execute("SELECT COUNT(*) FROM tentativa WHERE conta=? OR ip=?", (conta, ip)).fetchone()[0]
        if total >= 30:
            raise HTTPException(429, "Aguarde antes de tentar novamente.")
        db.execute("INSERT INTO tentativa VALUES(?,?,?)", (conta, ip, agora))


def iniciar(usuario, anterior, ip):
    agora = int(time.time())
    token = secrets.token_hex(32)
    with closing(sqlite3.connect(ARQUIVO)) as db, db:
        db.execute("DELETE FROM sessao WHERE expira<=? OR token=?", (agora, digest(anterior)))
        db.execute("INSERT INTO sessao VALUES(?,?,?)", (digest(token), usuario, agora + DURACAO))
        db.execute("DELETE FROM tentativa WHERE conta=? AND ip=?", (digest(usuario.casefold()), ip))
    return token


def identificar(token):
    if len(token) != 64 or not token.isascii():
        return None
    with closing(sqlite3.connect(ARQUIVO)) as db:
        row = db.execute("SELECT usuario FROM sessao WHERE token=? AND expira>?", (digest(token), int(time.time()))).fetchone()
        return row[0] if row else None


def encerrar(token):
    with closing(sqlite3.connect(ARQUIVO)) as db, db:
        db.execute("DELETE FROM sessao WHERE token=?", (digest(token),))
