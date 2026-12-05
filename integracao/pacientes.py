"""Pesquisa de candidatos à identificação de um pedido Salutem."""
import re
import unicodedata
from difflib import SequenceMatcher

from fastapi import HTTPException

from .db import records


def normalize(value):
    text = unicodedata.normalize("NFKD", (value or "").casefold())
    text = "".join(ch for ch in text if not unicodedata.combining(ch))
    return " ".join(re.findall(r"[^\W_]+", text))


def name_parts(name):
    words = name.split()
    return [w for w in words if w not in {"de", "da", "do", "das", "dos", "e"}] or words


def similarity(terms, name):
    """Cobertura das palavras pesquisadas, permitindo abreviação, troca de ordem e grafia próxima."""
    words = name_parts(name)
    if not words:
        return 0
    pairs = []
    for i, term in enumerate(terms):
        for j, word in enumerate(words):
            if term == word:
                weight = 1
            elif len(term) >= 3 and word.startswith(term):
                weight = .92
            elif min(len(term), len(word)) >= 3:
                weight = SequenceMatcher(None, term, word).ratio()
                if weight < .75:
                    continue
            elif term[0] == word[0] and min(len(term), len(word)) == 1:
                weight = .55
            else:
                continue
            pairs.append((weight, i, j))
    used_terms, used_words = set(), set()
    matched = 0
    for weight, i, j in sorted(pairs, reverse=True):
        if i not in used_terms and j not in used_words:
            matched += weight
            used_terms.add(i)
            used_words.add(j)
    ordered = SequenceMatcher(None, " ".join(terms), " ".join(words)).ratio()
    return .8 * matched / len(terms) + .2 * ordered


def search(cursor, origin, item, query):
    order = cursor.execute("""SELECT p.nm_paciente,p.dt_nascimento,p.cpf,v.NoPaciente
        FROM dbo.t_pedidos_ame2 p LEFT JOIN dbo.Web_Salutem_PacienteVinculo v
        ON v.IntegracaoId=p.id_origem_int AND v.IdItemPedido=p.id_item_pedido
        WHERE p.id_origem_int=? AND p.id_item_pedido=?""", origin, item).fetchone()
    if not order:
        raise HTTPException(404, "Pedido não encontrado nesta origem.")
    return candidates(cursor, *order, query)


def candidates(cursor, original, birth, raw_cpf, linked, query):
    name = normalize(query.strip() or original)
    if len(name) < 3:
        raise HTTPException(400, "Informe ao menos três caracteres do nome.")
    terms = name_parts(name)
    digits = re.sub(r"\D", "", raw_cpf or "")
    cpf = digits if len(digits) == 11 and len(set(digits)) > 1 else None
    formatted_cpf = f"{cpf[:3]}.{cpf[3:6]}.{cpf[6:9]}-{cpf[9:]}" if cpf else None

    # Todos os pacientes do dia entram na comparação. O limite desta CTE vale
    # apenas para sugestões adicionais pelo nome, que podem ter outra data.
    rows = records(cursor.execute("""WITH por_nome AS (
        SELECT TOP (120) p.No_Paciente FROM dbo.T_Pacientes p
        CROSS APPLY (SELECT p.Nome_Paciente COLLATE Latin1_General_CI_AI AS nome) n
        WHERE p.No_Paciente>0 AND n.nome LIKE ?
        ORDER BY CASE WHEN n.nome=? THEN 0 WHEN n.nome LIKE ? THEN 1
                      WHEN n.nome LIKE ? THEN 2 ELSE 3 END, n.nome,p.No_Paciente
    ), ids AS (
        SELECT No_Paciente FROM por_nome
        UNION SELECT No_Paciente FROM dbo.T_Pacientes
            WHERE Data_Nascimento>=? AND Data_Nascimento<DATEADD(day,1,CAST(? AS date))
        UNION SELECT No_Paciente FROM dbo.T_Pacientes WHERE CPF IN (?,?)
        UNION SELECT No_Paciente FROM dbo.T_Pacientes WHERE No_Paciente=?
    )
    SELECT p.No_Paciente AS noPaciente,p.Nome_Paciente AS nome,CONVERT(date,p.Data_Nascimento) AS nascimento,
        p.Sexo AS sexo,p.CPF AS cpf,p.CELULAR AS celular,
        CASE WHEN LTRIM(RTRIM(p.Nome_Paciente)) COLLATE Latin1_General_CI_AI=LTRIM(RTRIM(?))
             THEN 1 ELSE 0 END AS nomePrescricao
    FROM ids JOIN dbo.T_Pacientes p ON p.No_Paciente=ids.No_Paciente
    WHERE p.No_Paciente>0 OPTION (RECOMPILE)""",
        terms[0]+"%", name, name+"%", "%".join(terms)+"%",
        birth, birth, cpf, formatted_cpf, linked, original))

    ranked = []
    for row in rows:
        candidate = normalize(row["nome"])
        score = similarity(terms, candidate)
        same_day = birth is not None and row["nascimento"] == birth
        same_cpf = bool(cpf and re.sub(r"\D", "", row["cpf"] or "") == cpf)
        is_linked = row["noPaciente"] == linked
        matches_order = bool(row.pop("nomePrescricao")) and same_day
        if same_day and candidate == name:
            group, reason = 0, "nomeData"
        elif same_day and score >= .58:
            group, reason = 1, "semelhanteData"
        elif is_linked:
            group, reason = 2, "vinculo"
        elif same_cpf:
            group, reason = 2, "cpf"
        elif matches_order:
            group, reason = 2, "prescricao"
        elif candidate == name or score >= .58:
            group, reason = 3, "nome"
        elif same_day:
            group, reason = 4, "data"
        else:
            continue
        row.update(vinculado=is_linked, criterio=reason, classificacao="OK" if matches_order else "POSSIVEIS")
        ranked.append(((group, -score, not same_cpf, not is_linked, candidate, row["noPaciente"]), row))

    ranked.sort(key=lambda pair: pair[0])
    candidates = [row for _, row in ranked[:80]]
    # Mesmo após refinar a busca, mantenha visível o vínculo já gravado.
    if linked and len(ranked) > 80 and not any(row["vinculado"] for row in candidates):
        current = next((row for _, row in ranked[80:] if row["vinculado"]), None)
        if current:
            candidates[-1] = current
    return {"candidatos": candidates}
