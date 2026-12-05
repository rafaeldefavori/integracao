"""Identificação durante a primeira importação. A transação pertence ao importador."""
import re
from datetime import date

from . import pacientes
from .db import conflict


def policy(c, origin):
    row = c.execute("SELECT conferir,cadastrar FROM dbo.IntegradorPacienteConfig WHERE origem=?",origin).fetchone()
    return tuple(row) if row else (False,False)


def digits(value):
    return re.sub(r"\D","",str(value or ""))


def sex(value):
    return {"F":1,"FEMININO":1,"1":1,"M":2,"MASCULINO":2,"2":2}.get(str(value).strip().upper())


def formatted_name(value):
    return " ".join((value or "").split()).title()


def insert_if_absent(c,name,birth,gender,cpf,phone,user):
    # Mesmo bloqueio de chave e verificação final do cadastro manual do IAP Web.
    resource = "SALUTEM_CAD_" + birth.strftime("%Y%m%d") + "_" + name
    if c.execute("""DECLARE @r int; EXEC @r=sys.sp_getapplock @Resource=?,@LockMode='Exclusive',
            @LockOwner='Transaction',@LockTimeout=15000; SELECT @r""",resource).fetchval()<0:
        conflict("Há outro cadastro em andamento. Tente novamente.")
    if c.execute("""SELECT TOP (1) 1 FROM dbo.T_Pacientes WITH(UPDLOCK,HOLDLOCK)
        WHERE (Nome_Paciente COLLATE Latin1_General_CI_AI=? AND Data_Nascimento>=?
            AND Data_Nascimento<DATEADD(day,1,CAST(? AS date)))
            OR (?<>'' AND REPLACE(REPLACE(REPLACE(CPF,'.',''),'-',''),' ','')=?)""",
        name,birth,birth,cpf,cpf).fetchone():
        return None
    return c.execute("""INSERT dbo.T_Pacientes(Nome_Paciente,Data_Nascimento,Representa_Idade,Raca,
        Sexo,CPF,CELULAR,CADASTRADO_POR,DATA_CADASTRO) VALUES(?,?,0,0,?,?,?,?,GETDATE());
        SELECT CONVERT(int,SCOPE_IDENTITY())""",name,birth,gender,cpf or None,phone or None,user).fetchval()


def identify(c, data, create, user):
    name=formatted_name(data.get("nm_paciente"))
    birth=data.get("dt_nascimento")
    cpf=digits(data.get("cpf"))
    gender=sex(data.get("sexo"))
    phone=str(data.get("celular") or "").strip()
    if (len(pacientes.name_parts(pacientes.normalize(name)))<2 or len(name.encode("utf-16-le"))>160
            or not birth or not date(1900,1,1)<=birth<=date.today()):
        return None,False,"Confira o nome completo e a data de nascimento."
    if str(data.get("cpf") or "").strip() and (len(cpf)!=11 or len(set(cpf))==1):
        return None,False,"Confira o CPF informado na origem."
    formatted=f"{cpf[:3]}.{cpf[3:6]}.{cpf[6:9]}-{cpf[9:]}" if cpf else None
    rows=c.execute("""SELECT No_Paciente,Nome_Paciente,CAST(Data_Nascimento AS date),CPF,Sexo
        FROM dbo.T_Pacientes WHERE No_Paciente>0 AND
            ((Data_Nascimento>=? AND Data_Nascimento<DATEADD(day,1,CAST(? AS date)))
             OR Nome_Paciente COLLATE Latin1_General_CI_AI=? OR CPF IN (?,?))""",
        birth,birth,name,cpf or None,formatted).fetchall()
    normalized=pacientes.normalize(name)
    terms=pacientes.name_parts(normalized)
    exact=[]
    possible=False
    conflicting=False
    for number,other_name,dob,other_cpf,other_gender in rows:
        candidate=pacientes.normalize(other_name)
        other_cpf=digits(other_cpf)
        if candidate==normalized and dob==birth:
            exact.append(number)
            if (cpf and other_cpf and cpf!=other_cpf) or (gender and sex(other_gender) and gender!=sex(other_gender)):
                conflicting=True
        elif cpf and cpf==other_cpf:
            conflicting=True
        elif candidate==normalized or (dob==birth and pacientes.similarity(terms,candidate)>=.58):
            possible=True
    if conflicting or len(exact)>1:
        return None,False,"Há cadastros duplicados ou dados divergentes. Confira a identificação."
    if exact:
        return exact[0],False,"Paciente identificado pelo nome completo e nascimento."
    if possible:
        return None,False,"Há cadastro semelhante. Confira a identificação."
    if not create:
        return None,False,"Paciente não encontrado."
    if not gender or len(phone.encode("utf-16-le"))>40:
        return None,False,"Confira os dados para o cadastro do paciente."
    number=insert_if_absent(c,name,birth,gender,cpf,phone,user)
    if number is None:
        # Outra importação pode ter criado a pessoa enquanto aguardávamos a trava.
        patient,_,reason=identify(c,data,False,user)
        if patient:
            return patient,False,reason
        return None,False,"Já existe um cadastro com esses dados. Confira a identificação."
    return number,True,"Novo paciente cadastrado na importação."


def record(c,origin,order,patient,new,checked,reason,user):
    c.execute("""INSERT dbo.IntegradorPacienteImportacao(origem,pedido,paciente,novo,conferido,detalhe,usuario)
        VALUES(?,?,?,?,?,?,?)""",origin,order,patient,new,checked,reason,user)


def salutem(c,origin,item,data,settings,user):
    check,create=settings
    if not (check or create):
        return
    patient,new,reason=identify(c,data,create,user)
    checked=bool(check and patient)
    if new or checked:
        c.execute("""INSERT dbo.Web_Salutem_PacienteVinculo(IntegracaoId,IdItemPedido,NoPaciente,Usuario,Origem)
                     VALUES(?,?,?,?,?)""",origin,item,patient,user,"CADASTRO" if new else "SELECAO")
        if checked:
            c.execute("""UPDATE dbo.t_pedidos_ame2 SET iap_conferido=1,iap_data_conf=SYSDATETIME(),
                iap_resp_conferencia=? WHERE id_origem_int=? AND id_item_pedido=?""",user,origin,item)
    record(c,origin,item,patient,new,checked,reason,user)

