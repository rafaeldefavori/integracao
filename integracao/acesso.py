"""Sessões exclusivas das integrações, com o mesmo cadastro do IAP."""
import hmac,secrets
from fastapi import APIRouter,Request,Response,HTTPException
from pydantic import BaseModel,Field
from .db import ame_producao,transaction,access
from .requisicao import same_site,digest

router=APIRouter(prefix='/api/acesso')
COOKIE='__Secure-integracao-ame' if ame_producao() else '__Host-integracao'
COOKIE_PATH='/integracao/' if ame_producao() else '/'
class Login(BaseModel):
    user:str=Field(min_length=1,max_length=20)
    password:str=Field(min_length=1,max_length=256)

def verificar_credencial(c, user, password):
    u = c.execute('SELECT Id_Usuario,Senha_Usuario,trocar_senha FROM dbo.T_Usuarios WHERE Id_Usuario=? AND ativo=1', user).fetchone()
    if u and u[1] and hmac.compare_digest(digest(u[1]), digest(password)):
        return u[0], bool(u[2])
    return None

def session(c,req):
    token=req.cookies.get(COOKIE,'')
    if len(token)!=64:return None
    u=c.execute("""SELECT u.Id_Usuario,u.Nome_Usuario FROM dbo.IntegradorSessao s JOIN dbo.T_Usuarios u ON s.usuario=u.Id_Usuario
        WHERE token=? AND expira>SYSUTCDATETIME() AND u.ativo=1 AND u.p_integracao=1
        AND ISNULL(u.trocar_senha,0)=0""",digest(token)).fetchone()
    if u:req.state.usuario=u[0]
    return u

@router.get('/me')
def me(request:Request):
    if not request.cookies.get(COOKIE):return {'authenticated':False}
    with transaction() as c:u=session(c,request)
    return dict(authenticated=True,id=u[0],name=u[1]) if u else {'authenticated':False}

@router.post('/login')
def login(body:Login,request:Request,response:Response):
    same_site(request)
    user=body.user.strip();request.state.usuario=user
    ip=request.headers.get('x-real-ip') or request.client.host
    key=digest('integracao:'+user.casefold())
    with transaction() as c:
        c.execute("DELETE dbo.IntegradorReqLogin WHERE em<DATEADD(minute,-10,SYSUTCDATETIME()); DELETE dbo.IntegradorSessao WHERE expira<SYSUTCDATETIME()")
        if c.execute("SELECT COUNT(*) FROM dbo.IntegradorReqLogin WITH(UPDLOCK,HOLDLOCK) WHERE chave=? OR ip=?",key,ip[:64]).fetchval()>=30:
            raise HTTPException(429,'Aguarde antes de tentar novamente.')
        c.execute('INSERT dbo.IntegradorReqLogin(chave,ip) VALUES(?,?)',key,ip[:64])
        u=verificar_credencial(c,user,body.password)
        ok=u is not None
        expired=bool(ok and u[1]);denied=False
        if ok and not expired:
            try:access(c,u[0])
            except HTTPException:denied=True
        if ok and not expired and not denied:
            reqtoken=secrets.token_hex(32)
            c.execute('DELETE dbo.IntegradorSessao WHERE token=?',digest(request.cookies.get(COOKIE,'')))
            c.execute('INSERT dbo.IntegradorSessao VALUES(?,?,DATEADD(hour,8,SYSUTCDATETIME()))',digest(reqtoken),u[0])
            c.execute('DELETE dbo.IntegradorReqLogin WHERE chave=? AND ip=?',key,ip[:64])
    if expired:raise HTTPException(403,'Solicite a troca da senha ao administrador.')
    if denied:raise HTTPException(403,'Acesso às integrações não autorizado.')
    if not ok:raise HTTPException(401,'Usuário ou senha inválidos.')
    response.set_cookie(COOKIE,reqtoken,secure=True,httponly=True,samesite='strict',max_age=28800,path=COOKIE_PATH)
    return {'authenticated':True}

@router.post('/logout')
def logout(request:Request,response:Response):
    same_site(request)
    with transaction() as c:
        session(c,request)
        c.execute('DELETE dbo.IntegradorSessao WHERE token=?',digest(request.cookies.get(COOKIE,'')))
    response.delete_cookie(COOKIE,path=COOKIE_PATH,secure=True,httponly=True,samesite='strict')
    return {'saiu':True}
