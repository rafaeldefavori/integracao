"""Correspondências no cadastro do IAP usadas na criação de fichas."""
import re


def nome_reservado(nome, *, medico):
    valor = (nome or "").strip().upper()
    if valor == "RESERVADO":
        return "Reservado"
    if medico and valor == "RESERVADO SBO":
        return "RESERVADO SBO"
    return None


def medico(c, crm, nome, padrao=0):
    # O cadastro do IAP guarda somente a parte numérica do CRM.
    match = re.fullmatch(r"(?:CRM[ -]*)?([0-9]{1,18})(?:[ /-]+[A-Z]{2})?", str(crm or '').strip().upper())
    if match and int(match[1]):
        found = c.execute("""SELECT MIN(No_Medico) FROM dbo.T_Medicos
            WHERE CRM=? AND No_Medico>0 HAVING COUNT(*)=1""", int(match[1])).fetchval()
        if found:
            return found
    if nome and nome.strip():
        found = c.execute("""SELECT MIN(No_Medico) FROM dbo.T_Medicos WHERE No_Medico>0
            AND LTRIM(RTRIM(Nome_Medico)) COLLATE Latin1_General_CI_AI=? HAVING COUNT(*)=1""", nome.strip()).fetchval()
        if found:
            return found
    if padrao and c.execute("SELECT 1 FROM dbo.T_Medicos WHERE No_Medico=? AND No_Medico>0", padrao).fetchone():
        return padrao
    return 0


def convenio(c, nome):
    if nome and nome.strip():
        return c.execute("""SELECT MIN(No_Convenio) FROM dbo.T_Convenios WHERE No_Convenio>0
            AND LTRIM(RTRIM(Nome_Convenio)) COLLATE Latin1_General_CI_AI=? HAVING COUNT(*)=1""", nome.strip()).fetchval()
