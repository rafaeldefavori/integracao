"""Diagnóstico de homologação. Não imprime caminhos, credenciais ou dados de pacientes."""
import argparse
import secrets
import tempfile
from .db import transaction
from .requisicao import origin
from .req_docs import STAGE,smb_config,share

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--testar-escrita',action='store_true',help='Cria e remove um arquivo de teste vazio no diretório configurado.')
    args=parser.parse_args()
    with transaction() as c:
        origin(c)
        c.execute("""SELECT TOP(0) no_usuario,login,senha,tipo,ativo,libera_requisicao_online,libera_cito,libera_anato FROM INTERNET.dbo.t_usuarios_internet""")
        c.execute('SELECT TOP(0) id_usuario_internet,id_origens_pagto FROM INTERNET.dbo.t_usuarios_internet_perm')
        c.execute('SELECT TOP(0) id_usuario_internet,id_procedencia FROM INTERNET.dbo.t_usuarios_internet_perm_procedencia')
        c.execute('SELECT TOP(0) id_doc,id_exame,path,data,tipo,ult_resp,Descricao FROM dbo.t_documentos')
        conf=smb_config(c)
    print('Cadastro da origem e leitura das tabelas disponíveis.')
    with tempfile.TemporaryFile(dir=STAGE) as f:f.write(b'IAP')
    print('Gravação no diretório temporário disponível.')
    with share(conf) as (s,kw):
        s.stat(str(conf[0]),**kw)
        print('Acesso ao diretório oficial disponível.')
        if args.testar_escrita:
            test=str(conf[0]/('iap-homologacao-'+secrets.token_hex(12)+'.tmp'))
            with s.open_file(test,'xb',**kw):pass
            s.remove(test,**kw)
            print('Escrita e remoção no compartilhamento verificadas.')

if __name__=='__main__':
    try:main()
    except Exception as exc:
        msg=str(exc) if isinstance(exc,RuntimeError) and str(exc).startswith('Coluna ausente: REQ_COL_') else type(exc).__name__
        raise SystemExit('Diagnóstico incompleto. Confira permissões SQL, nomes de colunas e acesso SMB. '+msg)
