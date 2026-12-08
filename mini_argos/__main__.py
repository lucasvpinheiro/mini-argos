"""Linha de comando.

    python -m mini_argos carga                      # roda a carga completa
    python -m mini_argos carga --simular-falha erp  # derruba o ERP na última página
    python -m mini_argos api                        # sobe a API e o painel em http://127.0.0.1:8000
"""

from __future__ import annotations

import argparse
import sys
from datetime import date
from pathlib import Path

from . import fontes, pipeline

DADOS = Path(__file__).resolve().parent.parent / "dados"
BANCO = DADOS / "argos.db"
HISTORICO = DADOS / "historico.db"


def main() -> int:
    parser = argparse.ArgumentParser(prog="mini_argos")
    sub = parser.add_subparsers(dest="comando", required=True)

    carga = sub.add_parser("carga", help="extrai, padroniza e resume os dados fictícios")
    carga.add_argument("--data-ref", type=date.fromisoformat, default=date.today(),
                       help="data de referência (AAAA-MM-DD)")
    carga.add_argument("--simular-falha", choices=[f.nome for f in fontes.TODAS],
                       help="derruba essa fonte na última página para testar a carga protegida")

    api = sub.add_parser("api", help="sobe a API e o painel")
    api.add_argument("--porta", type=int, default=8000)

    args = parser.parse_args()

    if args.comando == "carga":
        falhar = [args.simular_falha] if args.simular_falha else []
        r = pipeline.executar(fontes.conectar(args.data_ref, falhar), BANCO, HISTORICO)
        print(f"[{r.execucao_id}] {r.mensagem}")
        for fonte, linhas in r.linhas_por_fonte.items():
            print(f"  {fonte}: {linhas} registros")
        return 0 if r.sucesso else 1

    import uvicorn

    from .api import criar_app

    uvicorn.run(criar_app(BANCO, HISTORICO), host="127.0.0.1", port=args.porta)
    return 0


if __name__ == "__main__":
    sys.exit(main())
