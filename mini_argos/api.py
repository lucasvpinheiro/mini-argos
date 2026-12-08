"""API de leitura da camada gold e do histórico de cargas, e o painel em `/`."""

from __future__ import annotations

import sqlite3
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse

PAINEL = Path(__file__).resolve().parent.parent / "painel" / "index.html"

KPIS_MENSAIS = """
SELECT f.competencia, SUM(f.atendimentos) AS atendimentos, ROUND(SUM(f.faturado), 2) AS faturado,
       COALESCE(v.ganhas, 0) AS vendas_ganhas, ROUND(COALESCE(v.valor, 0), 2) AS valor_mensal_vendido
FROM gold_faturamento_mensal f
LEFT JOIN (
    SELECT competencia, SUM(ganhas) AS ganhas, SUM(valor_mensal_ganho) AS valor
    FROM gold_vendas_mensal GROUP BY competencia
) v USING (competencia)
GROUP BY f.competencia
ORDER BY f.competencia
"""


def _consultar(banco: Path, sql: str, params: tuple = ()) -> list[dict]:
    if not banco.exists():
        raise HTTPException(503, "Nenhuma carga concluída ainda. Rode: python -m mini_argos carga")
    con = sqlite3.connect(f"{banco.resolve().as_uri()}?mode=ro", uri=True)
    con.row_factory = sqlite3.Row
    try:
        return [dict(linha) for linha in con.execute(sql, params)]
    finally:
        con.close()


def criar_app(banco: Path, historico: Path) -> FastAPI:
    """A API lê o banco da última carga boa e o histórico de cargas."""
    app = FastAPI(title="Mini-Argos", description="Dados fictícios. Arquitetura do Argos em escala pequena.")

    @app.get("/", include_in_schema=False)
    def painel() -> FileResponse:
        return FileResponse(PAINEL)

    @app.get("/api/saude")
    def saude() -> dict:
        meta = {m["chave"]: m["valor"] for m in _consultar(banco, "SELECT chave, valor FROM metadados")}
        return {"status": "ok", **meta}

    @app.get("/api/kpis/mensal")
    def kpis_mensais() -> list[dict]:
        return _consultar(banco, KPIS_MENSAIS)

    @app.get("/api/kpis")
    def kpis() -> dict:
        atual = kpis_mensais()[-1]
        (alertas,) = _consultar(banco, "SELECT COUNT(*) AS n FROM gold_conferencia WHERE alerta = 1")
        return {**atual, "alertas_conferencia": alertas["n"]}

    @app.get("/api/faturamento")
    def faturamento() -> list[dict]:
        return _consultar(banco, "SELECT * FROM gold_faturamento_mensal ORDER BY competencia, unidade")

    @app.get("/api/vendas")
    def vendas() -> list[dict]:
        return _consultar(banco, "SELECT * FROM gold_vendas_mensal ORDER BY competencia, unidade")

    @app.get("/api/conferencia")
    def conferencia(somente_alertas: bool = False) -> list[dict]:
        filtro = "WHERE alerta = 1" if somente_alertas else ""
        return _consultar(banco, f"SELECT * FROM gold_conferencia {filtro} ORDER BY competencia DESC, unidade")

    @app.get("/api/cargas")
    def cargas(limite: int = 20) -> list[dict]:
        return _consultar(
            historico,
            "SELECT * FROM cargas ORDER BY inicio DESC, rowid DESC LIMIT ?",
            (max(1, min(limite, 200)),),
        )

    return app
