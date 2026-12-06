"""Instala as migrações no catálogo de homologação e verifica os pré-requisitos."""
from pathlib import Path
import pyodbc

from .db import ORIGENS, connection_string, transaction
from . import agenda, agenda_importacao


def main():
    with pyodbc.connect(connection_string(), autocommit=True, timeout=8) as cn:
        cur = cn.cursor()
        if cur.execute("SELECT DB_NAME()").fetchone()[0].upper() != "EXAMES2026":
            raise SystemExit("Selecione o banco EXAMES2026 de homologação.")
        for name in ("Web_Integracao_AlocarFaixa","Web_Integracao_ReservarSalutem",
                     "Web_Salutem_PacienteVinculo","Web_Integracao_Salutem_Auditoria","Web_Integracao_Etiquetas"):
            if cur.execute("SELECT OBJECT_ID(?)","dbo."+name).fetchone()[0] is None:
                raise SystemExit("Dependência Salutem ausente ou sem visibilidade: dbo."+name)
        for p in sorted((Path(__file__).resolve().parents[1]/"sql").glob("*.sql")):
            cur.execute(p.read_text(encoding="utf-8-sig"))
            while cur.nextset():
                pass
        print("Estrutura de homologação instalada.")
        counts = dict(cur.execute("SELECT situacao,COUNT(*) FROM (" + ORIGENS +
                                  ") o GROUP BY situacao").fetchall())
        print(f"Origens em EXAMES2026: {counts.get('salutem', 0)} Salutem habilitada(s), "
              f"{counts.get('unimed', 0)} Unimed Piracicaba habilitada(s), "
              f"{counts.get('tasy',0)} Tasy Sepaco habilitada(s), "
              f"{counts.get('sabin',0)} MV Albert Sabin em simulação, "
              f"{counts.get('inativa', 0)+counts.get('unimed_inativa',0)+counts.get('tasy_inativa',0)+counts.get('sabin_inativa',0)} inativa(s), {counts.get('historica', 0)} só no histórico, "
              f"{counts.get('indefinida', 0)} com sistema a identificar, {counts.get('outro', 0)} de outros sistemas.")

    with transaction() as c:
        agenda_importacao.initial_schedules(c,agenda.local_now())


if __name__ == "__main__":
    main()
