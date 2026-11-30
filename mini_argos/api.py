"""API de leitura da camada gold e do histórico de cargas, e o painel em `/`."""

from __future__ import annotations

import os
import sqlite3
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse

RAIZ = Path(__file__).resolve().parent.parent
BANCO = Path(os.environ.get("MINI_ARGOS_DB", RAIZ / "dados" / "argos.db"))
HISTORICO = Path(os.environ.get("MINI_ARGOS_HISTORICO", RAIZ / "dados" / "historico.db"))
PAINEL = RAIZ / "painel" / "index.html"

app = FastAPI(title="Mini-Argos", description="Dados fictícios. Arquitetura do Argos em escala pequena.")


def _consultar(banco: Path, sql: str, params: tuple = ()) -> list[dict]:
    if not banco.exists():
        raise HTTPException(503, "Nenhuma carga concluída ainda. Rode: python -m mini_argos carga")
    con = sqlite3.connect(f"{banco.resolve().as_uri()}?mode=ro", uri=True)
    con.row_factory = sqlite3.Row
    try:
        return [dict(linha) for linha in con.execute(sql, params)]
    finally:
        con.close()


@app.get("/", include_in_schema=False)
def painel() -> FileResponse:
    return FileResponse(PAINEL)


@app.get("/api/saude")
def saude() -> dict:
    meta = {m["chave"]: m["valor"] for m in _consultar(BANCO, "SELECT chave, valor FROM metadados")}
    return {"status": "ok", **meta}


@app.get("/api/kpis")
def kpis() -> dict:
    (atual,) = _consultar(BANCO, "SELECT MAX(competencia) AS c FROM gold_faturamento_mensal")
    comp = atual["c"]
    fat = _consultar(
        BANCO,
        "SELECT SUM(atendimentos) AS atendimentos, ROUND(SUM(faturado), 2) AS faturado "
        "FROM gold_faturamento_mensal WHERE competencia = ?",
        (comp,),
    )[0]
    vendas = _consultar(
        BANCO,
        "SELECT COALESCE(SUM(ganhas), 0) AS ganhas, ROUND(COALESCE(SUM(valor_mensal_ganho), 0), 2) AS valor "
        "FROM gold_vendas_mensal WHERE competencia = ?",
        (comp,),
    )[0]
    (alertas,) = _consultar(BANCO, "SELECT COUNT(*) AS n FROM gold_conferencia WHERE alerta = 1")
    return {
        "competencia": comp,
        "atendimentos": fat["atendimentos"],
        "faturado": fat["faturado"],
        "vendas_ganhas": vendas["ganhas"],
        "valor_mensal_vendido": vendas["valor"],
        "alertas_conferencia": alertas["n"],
    }


@app.get("/api/faturamento")
def faturamento() -> list[dict]:
    return _consultar(BANCO, "SELECT * FROM gold_faturamento_mensal ORDER BY competencia, unidade")


@app.get("/api/vendas")
def vendas() -> list[dict]:
    return _consultar(BANCO, "SELECT * FROM gold_vendas_mensal ORDER BY competencia, unidade")


@app.get("/api/conferencia")
def conferencia(somente_alertas: bool = False) -> list[dict]:
    filtro = "WHERE alerta = 1" if somente_alertas else ""
    return _consultar(BANCO, f"SELECT * FROM gold_conferencia {filtro} ORDER BY competencia DESC, unidade")


@app.get("/api/cargas")
def cargas(limite: int = 20) -> list[dict]:
    return _consultar(
        HISTORICO,
        "SELECT * FROM cargas ORDER BY inicio DESC, rowid DESC LIMIT ?",
        (max(1, min(limite, 200)),),
    )
