"""Conexão de leitura com o MySQL da FastAPI Unimed."""
import errno
import ipaddress
import logging
import re
import socket
import ssl
from contextlib import contextmanager

from fastapi import HTTPException

logger = logging.getLogger(__name__)


def loopback(host):
    if host.lower().rstrip('.') == 'localhost':
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def mysql_error(exc, stage, host):
    code = exc.args[0] if exc.args and type(exc.args[0]) is int else None
    cause = getattr(exc, 'original_exception', None) or exc.__cause__ or exc.__context__
    messages = {
        1040: 'O MySQL atingiu o limite de conexões.',
        1044: 'O login foi reconhecido, mas o usuário não tem acesso a BANCO_DATABASE.',
        1045: 'Login recusado. Confira BANCO_USER, BANCO_SENHA e a origem autorizada para essa conta no MySQL.',
        1049: 'O banco configurado não existe neste servidor. Confira BANCO_DATABASE.',
        1054: 'Uma coluna esperada está ausente. Confira o esquema de receipts da FastAPI.',
        1129: 'O MySQL bloqueou conexões vindas deste host após falhas repetidas.',
        1130: 'O MySQL não autoriza conexões vindas deste host. Confira a origem permitida para a conta.',
        1142: 'O usuário precisa de permissão SELECT em receipts no banco configurado.',
        1143: 'O usuário precisa de permissão SELECT nas colunas consultadas de receipts.',
        1146: 'A tabela receipts não existe no banco selecionado. Confira BANCO_DATABASE e o esquema da FastAPI.',
        2005: 'O nome do servidor não foi resolvido. Confira BANCO_IP e o DNS do contêiner.',
        2013: 'A conexão foi interrompida. Confira a disponibilidade do MySQL e o tempo da consulta.',
        2026: 'A negociação TLS falhou. Confira a configuração TLS do cliente e do servidor MySQL.',
        3159: 'O servidor exige transporte seguro. Confira a configuração TLS da conexão MySQL.',
    }
    message = messages.get(code, 'Falha na operação MySQL. Confira a etapa e o código retornados.')
    if isinstance(cause, ssl.SSLError):
        message = messages[2026]
    elif code in (2002,2003):
        number = getattr(cause,'errno',None)
        if isinstance(cause,socket.gaierror):
            message = messages[2005]
        elif isinstance(cause,TimeoutError) or number == errno.ETIMEDOUT:
            message = 'Tempo esgotado na conexão. Confira a rota e a liberação da porta entre o contêiner e o MySQL.'
        elif number == errno.ECONNREFUSED:
            message = 'A conexão TCP foi recusada. Confira BANCO_IP, BANCO_PORTA e onde o MySQL está escutando.'
        elif number in (errno.EHOSTUNREACH, errno.ENETUNREACH):
            message = 'O contêiner não tem rota até o endereço do MySQL. Confira a rede de homologação.'
        else:
            message = 'Falha ao abrir a conexão. Confira o endereço e a porta do MySQL a partir do contêiner.'
        if loopback(host):
            message += ' BANCO_IP aponta para o próprio contêiner na instalação Docker padrão.'
    if code in (1045,1130):
        pattern = r"@'([^']+)'" if code == 1045 else r"Host '([^']+)'"
        match = re.search(pattern,str(exc.args[1]),re.I) if len(exc.args)>1 else None
        if match:
            try:
                client = ipaddress.ip_address(match[1].split('%',1)[0])
                message += f' IP de origem visto pelo MySQL: {client}.'
            except ValueError:
                pass
    ref = f'MySQL {code}' if code is not None else 'MySQL'
    return f'{message} ({stage}, {ref})'


@contextmanager
def mysql_reader(cfg):
    import pymysql
    host = (cfg.BANCO_IP or '').strip()
    database = (cfg.BANCO_DATABASE or '').strip()
    user = (cfg.BANCO_USER or '').strip()
    port = 3306 if cfg.BANCO_PORTA is None else cfg.BANCO_PORTA
    if not all((host, database, user, cfg.BANCO_SENHA)):
        raise HTTPException(409,'Preencha BANCO_IP, BANCO_DATABASE, BANCO_USER e BANCO_SENHA em t_config_integracoes.')
    if not 1 <= port <= 65535:
        raise HTTPException(409,'Confira BANCO_PORTA em t_config_integracoes. Use uma porta de 1 a 65535.')
    stage = 'conexão'
    try:
        with pymysql.connect(host=host, port=port, database=database, user=user,
                             password=cfg.BANCO_SENHA, charset='utf8mb4', connect_timeout=6,
                             read_timeout=15, write_timeout=6) as cn, cn.cursor() as cur:
            stage = 'transação de leitura'
            cur.execute('START TRANSACTION READ ONLY')
            stage = 'consulta a receipts'
            yield cur
    except pymysql.MySQLError as exc:
        detail = mysql_error(exc,stage,host)
        logger.warning('Unimed Piracicaba. %s',detail)
        raise HTTPException(503,detail) from None


def probe():
    """Executável também via stdin na imagem anterior à inclusão deste diagnóstico."""
    from integracao.db import ORIGENS_CADASTRADAS, transaction
    from integracao.unimed import config
    try:
        with transaction() as cur:
            origins = [r.id for r in cur.execute("SELECT id FROM (" + ORIGENS_CADASTRADAS +
                                                 ") o WHERE o.situacao='unimed' ORDER BY id").fetchall()]
            configs = [(origin,config(cur,origin)) for origin in origins]
    except Exception:
        print('Falha ao ler t_config_integracoes em EXAMES2026 a partir do contêiner.')
        return 1
    if not configs:
        print('EXAMES2026 não retornou uma origem Unimed Piracicaba ativa.')
        return 1
    ok = True
    for origin,cfg in configs:
        try:
            with mysql_reader(cfg) as cur:
                cur.execute("""SELECT id,paciente,atendimento,received_at,JSON_LENGTH(payload,'$.itens')
                               FROM receipts ORDER BY id DESC LIMIT 0""")
            print(f'Origem {origin}: conexão e SELECT em receipts OK.')
        except HTTPException as exc:
            print(f'Origem {origin}: {exc.detail}')
            ok = False
    return 0 if ok else 1


if __name__ == '__main__':
    logger.addHandler(logging.NullHandler())
    raise SystemExit(probe())
