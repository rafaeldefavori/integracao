"""Instala as estruturas da integração em um catálogo IAP existente."""
import os
import argparse
from pathlib import Path
from urllib.parse import urlparse
import pyodbc
from .db import connection_string

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--instalar-base',action='store_true')
    opts=parser.parse_args()
    origin=urlparse(os.environ['PUBLIC_ORIGIN'])
    if origin.scheme!='https' or not origin.hostname or origin.path or origin.query or origin.fragment:
        raise SystemExit('PUBLIC_ORIGIN precisa ser uma origem HTTPS sem caminho.')
    with pyodbc.connect(connection_string(),autocommit=True) as cn:
        c=cn.cursor()
        if c.execute('SELECT DB_NAME()').fetchval().upper()!='EXAMES2026':raise SystemExit('Esta versão usa o catálogo EXAMES2026.')
        if not opts.instalar_base and not c.execute("SELECT OBJECT_ID('dbo.IntegradorMaterialManual')").fetchval():
            raise SystemExit('Instale e valide a estrutura base de integrações até a migração 023 antes da ativação. Consulte deploy/PRODUCAO.md.')
        c.execute('SELECT TOP(0) Id_Usuario,Nome_Usuario,Senha_Usuario,trocar_senha FROM dbo.T_Usuarios')
        c.execute('SELECT TOP(0) libera_requisicao_online FROM INTERNET.dbo.t_usuarios_internet')
        sql=Path(__file__).resolve().parents[1]/'sql'
        migrations=sorted(sql.glob('*.sql')) if opts.instalar_base else sorted(p for p in sql.glob('*.sql') if p.name == '014_operacao_unimed.sql' or p.name >= '024_')
        if opts.instalar_base:
            for nome in ('Web_Integracao_AlocarFaixa','Web_Integracao_ReservarSalutem','Web_Salutem_PacienteVinculo','Web_Integracao_Salutem_Auditoria','Web_Integracao_Etiquetas'):
                if c.execute('SELECT OBJECT_ID(?)','dbo.'+nome).fetchval() is None:raise SystemExit('Dependência ausente: '+nome)
        for path in migrations:
            c.execute(path.read_text(encoding='utf-8-sig'))
            while c.nextset():pass
if __name__=='__main__':main()
