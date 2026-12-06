"""Instala as estruturas da integração em um catálogo IAP existente."""
import os
from pathlib import Path
from urllib.parse import urlparse
import pyodbc
from .db import connection_string

def main():
    origin=urlparse(os.environ['PUBLIC_ORIGIN'])
    if origin.scheme!='https' or not origin.hostname or origin.path or origin.query or origin.fragment:
        raise SystemExit('PUBLIC_ORIGIN precisa ser uma origem HTTPS sem caminho.')
    with pyodbc.connect(connection_string(),autocommit=True) as cn:
        c=cn.cursor()
        if c.execute('SELECT DB_NAME()').fetchval().upper()!='EXAMES2026':raise SystemExit('Esta versão usa o catálogo EXAMES2026.')
        if not c.execute("SELECT OBJECT_ID('dbo.IntegradorMaterialManual')").fetchval():
            raise SystemExit('Instale e valide a estrutura base de integrações até a migração 023 antes da ativação. Consulte deploy/PRODUCAO.md.')
        c.execute('SELECT TOP(0) Id_Usuario,Nome_Usuario,Senha_Usuario,trocar_senha FROM dbo.T_Usuarios')
        c.execute('SELECT TOP(0) libera_requisicao_online FROM INTERNET.dbo.t_usuarios_internet')
        c.execute((Path(__file__).resolve().parents[1]/'sql/024_acesso_auditoria.sql').read_text())
        while c.nextset():pass
if __name__=='__main__':main()
