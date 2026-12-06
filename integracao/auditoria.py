"""Uma linha por chamada de usuário. Não guarda corpo, parâmetros de busca, senha ou cookies."""
from datetime import date,timedelta
from .db import transaction,records
from fastapi import HTTPException

def iniciar(canal,metodo,rota,ref):
    with transaction() as c:
        return c.execute('INSERT dbo.IntegradorAuditoria(canal,metodo,operacao,referencia) OUTPUT inserted.id VALUES(?,?,?,?)',canal,metodo,rota,ref).fetchval()

def finalizar(id,user,status):
    with transaction() as c:
        c.execute('UPDATE dbo.IntegradorAuditoria SET usuario=?,http=? WHERE id=?',user,status,id)

def pesquisar(c,busca,canal,resultado,inicio,fim,antes):
    if inicio and fim and inicio>fim:raise HTTPException(400,'Intervalo inválido.')
    where=['id<?'];args=[antes]
    if canal:where.append('canal=?');args.append(canal)
    if resultado:where.append({'Sucesso':'http BETWEEN 200 AND 399','Falha':'http>=400','Iniciada':'http IS NULL'}[resultado])
    if busca.strip():
        like='%'+busca.strip().replace('[','[[]').replace('%','[%]').replace('_','[_]')+'%'
        where.append('(usuario LIKE ? OR operacao LIKE ? OR referencia LIKE ?)');args.extend([like]*3)
    for d,op in ((inicio,'>='),(fim+timedelta(days=1) if fim and fim<date.max else None,'<')):
        if d:where.append("em "+op+" CONVERT(datetime2,(CAST(? AS datetime2) AT TIME ZONE 'E. South America Standard Time') AT TIME ZONE 'UTC')");args.append(d)
    return records(c.execute('SELECT TOP(51) id,em,usuario,canal,metodo,operacao,referencia,http FROM dbo.IntegradorAuditoria WHERE '+' AND '.join(where)+' ORDER BY id DESC',*args))

def referencias(body):
    """Somente identificadores operacionais. Campos clínicos e texto livre não entram no log."""
    import re
    if not isinstance(body,dict):return []
    keys=('origem','integracaoId','idItemPedido','pedido','item','exame','unidade','tipo','lote')
    def fields(obj):
        return [f'{k}={obj[k]}' for k in keys if k in obj and re.fullmatch(r'(?:[0-9]{1,18}|[A-Z][0-9]{7,8}|[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12})',str(obj[k]))]
    refs=fields(body)
    for k in ('itens','pedidos','sequencias'):
        if isinstance(body.get(k),list):
            refs.append(f'{k}({len(body[k])})')
            for v in body[k][:12]:
                if isinstance(v,dict):refs.extend(fields(v))
                elif re.fullmatch(r'[0-9]{1,18}',str(v)):refs.append(str(v))
    return refs
