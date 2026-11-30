"""Linha de comando.

    python -m mini_argos carga                      # roda a carga completa
    python -m mini_argos carga --simular-falha erp  # derruba o ERP na página 2
    python -m mini_argos api                        # sobe a API e o painel em http://127.0.0.1:8000
"""

from __future__ import annotations

import argparse
import sys
from datetime import date

from . import pipeline
from .api import BANCO, HISTORICO


def main() -> int:
    parser = argparse.ArgumentParser(prog="mini_argos")
    sub = parser.add_subparsers(dest="comando", required=True)

    carga = sub.add_parser("carga", help="extrai, padroniza e resume os dados fictícios")
    carga.add_argument("--data-ref", type=date.fromisoformat, help="data de referência (AAAA-MM-DD)")
    carga.add_argument("--simular-falha", choices=["erp", "crm", "financeiro"],
                       help="derruba essa fonte na página 2 para testar a carga protegida")

    api = sub.add_parser("api", help="sobe a API e o painel")
    api.add_argument("--porta", type=int, default=8000)

    args = parser.parse_args()

    if args.comando == "carga":
        falhar = {args.simular_falha: 2} if args.simular_falha else None
        r = pipeline.executar(BANCO, HISTORICO, data_ref=args.data_ref, falhar=falhar)
        print(f"[{r.execucao_id}] {r.mensagem}")
        for fonte, linhas in r.linhas_por_fonte.items():
            print(f"  {fonte}: {linhas} registros")
        return 0 if r.sucesso else 1

    import uvicorn

    uvicorn.run("mini_argos.api:app", host="127.0.0.1", port=args.porta)
    return 0


if __name__ == "__main__":
    sys.exit(main())
