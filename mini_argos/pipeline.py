"""Carga completa: extração (bronze) → padronização (silver) → resumos (gold).

Carga protegida: tudo é montado num arquivo temporário. Só quando todas as fontes
vieram completas e as validações passaram, o arquivo novo substitui o anterior.
Se algo falhar no meio, o painel continua com a última carga boa, e a falha fica
registrada no histórico.
"""

from __future__ import annotations

import json
import os
import sqlite3
import time
import uuid
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path

from . import fontes

LIMITE_ALERTA = 0.05  # diferença a partir de 5% entre faturado e cobrado vira alerta

ESQUEMA = """
CREATE TABLE bronze_chamadas (
    execucao_id TEXT, fonte TEXT, endpoint TEXT, pagina INTEGER,
    extraido_em TEXT, payload TEXT
);

CREATE TABLE silver_atendimentos (
    id INTEGER PRIMARY KEY, data TEXT, competencia TEXT, unidade TEXT,
    cliente_id INTEGER, exame TEXT, valor REAL, status TEXT
);
CREATE TABLE silver_oportunidades (
    id TEXT PRIMARY KEY, criada_em TEXT, fechada_em TEXT, competencia_fechamento TEXT,
    etapa TEXT, valor_mensal REAL, unidade TEXT
);
CREATE TABLE silver_cobrancas (
    id TEXT PRIMARY KEY, competencia TEXT, unidade TEXT, cliente_id INTEGER, valor REAL
);

CREATE TABLE gold_faturamento_mensal (
    competencia TEXT, unidade TEXT, atendimentos INTEGER, faturado REAL,
    PRIMARY KEY (competencia, unidade)
);
CREATE TABLE gold_vendas_mensal (
    competencia TEXT, unidade TEXT, ganhas INTEGER, valor_mensal_ganho REAL,
    PRIMARY KEY (competencia, unidade)
);
CREATE TABLE gold_conferencia (
    competencia TEXT, unidade TEXT, faturado_erp REAL, cobrado_financeiro REAL,
    diferenca REAL, diferenca_pct REAL, alerta INTEGER,
    PRIMARY KEY (competencia, unidade)
);
CREATE TABLE metadados (chave TEXT PRIMARY KEY, valor TEXT);
"""

HISTORICO = """
CREATE TABLE IF NOT EXISTS cargas (
    execucao_id TEXT, inicio TEXT, fonte TEXT, status TEXT,
    linhas INTEGER, duracao_s REAL, mensagem TEXT
);
"""


class CargaIncompleta(RuntimeError):
    """A extração terminou, mas não trouxe tudo o que a fonte anunciou."""


@dataclass
class Resultado:
    execucao_id: str
    sucesso: bool
    mensagem: str = ""
    linhas_por_fonte: dict[str, int] = field(default_factory=dict)


# ---------------------------------------------------------------- bronze

def extrair(con: sqlite3.Connection, fonte: fontes.Fonte, execucao_id: str) -> int:
    """Guarda cada página exatamente como veio e confere se a extração está completa."""
    paginas = recebidos = 0
    total_paginas = total_registros = None
    for pagina in fonte.paginas():
        con.execute(
            "INSERT INTO bronze_chamadas VALUES (?, ?, ?, ?, ?, ?)",
            (execucao_id, fonte.nome, fonte.endpoint, pagina["pagina"],
             datetime.now().isoformat(timespec="seconds"), json.dumps(pagina, ensure_ascii=False)),
        )
        paginas += 1
        recebidos += len(pagina["itens"])
        total_paginas = pagina["total_paginas"]
        total_registros = pagina["total_registros"]
    if paginas != total_paginas or recebidos != total_registros:
        raise CargaIncompleta(
            f"{fonte.nome}: {paginas}/{total_paginas} páginas e {recebidos}/{total_registros} registros"
        )
    return recebidos


def _itens(con: sqlite3.Connection, fonte: str):
    for (payload,) in con.execute(
        "SELECT payload FROM bronze_chamadas WHERE fonte = ? ORDER BY pagina", (fonte,)
    ):
        yield from json.loads(payload)["itens"]


# ---------------------------------------------------------------- silver

def _numero_brl(texto: str) -> float:
    return float(texto.replace(".", "").replace(",", "."))


def padronizar(con: sqlite3.Connection) -> None:
    """Traduz o formato de cada sistema para um vocabulário comum."""
    # INSERT OR REPLACE pela chave primária remove as duplicatas entre páginas.
    for a in _itens(con, "erp"):
        dia = datetime.strptime(a["dt_atendimento"], "%d/%m/%Y").date()
        con.execute(
            "INSERT OR REPLACE INTO silver_atendimentos VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (a["codigo"], dia.isoformat(), dia.strftime("%Y-%m"), a["unidade"], a["cod_cliente"],
             a["procedimento"], _numero_brl(a["valor"]), a["situacao"].lower()),
        )
    for o in _itens(con, "crm"):
        fechada = o["fechada_em"]
        con.execute(
            "INSERT OR REPLACE INTO silver_oportunidades VALUES (?, ?, ?, ?, ?, ?, ?)",
            (o["id"], o["criada_em"], fechada, fechada[:7] if fechada else None,
             o["etapa"], o["valor_mensal"], o["unidade"]),
        )
    for c in _itens(con, "financeiro"):
        mes, ano = c["competencia"].split("/")
        con.execute(
            "INSERT OR REPLACE INTO silver_cobrancas VALUES (?, ?, ?, ?, ?)",
            (c["id"], f"{ano}-{mes}", c["unidade"], c["cliente_id"], c["valor_cobrado"]),
        )


# ---------------------------------------------------------------- gold

def resumir(con: sqlite3.Connection) -> None:
    """Resumos prontos para o painel: a tela recebe só o que mostra."""
    con.executescript(
        """
        INSERT INTO gold_faturamento_mensal
        SELECT competencia, unidade, COUNT(*), ROUND(SUM(valor), 2)
        FROM silver_atendimentos WHERE status = 'realizado'
        GROUP BY competencia, unidade;

        INSERT INTO gold_vendas_mensal
        SELECT competencia_fechamento, unidade, COUNT(*), ROUND(SUM(valor_mensal), 2)
        FROM silver_oportunidades WHERE etapa = 'ganha'
        GROUP BY competencia_fechamento, unidade;
        """
    )
    con.execute(
        """
        INSERT INTO gold_conferencia
        SELECT f.competencia, f.unidade, f.faturado, ROUND(COALESCE(c.cobrado, 0), 2),
               ROUND(f.faturado - COALESCE(c.cobrado, 0), 2),
               ROUND((f.faturado - COALESCE(c.cobrado, 0)) / f.faturado, 4),
               ABS(f.faturado - COALESCE(c.cobrado, 0)) / f.faturado >= ?
        FROM gold_faturamento_mensal f
        LEFT JOIN (
            SELECT competencia, unidade, SUM(valor) AS cobrado
            FROM silver_cobrancas GROUP BY competencia, unidade
        ) c USING (competencia, unidade)
        """,
        (LIMITE_ALERTA,),
    )


def validar(con: sqlite3.Connection) -> None:
    for tabela in ("silver_atendimentos", "silver_oportunidades", "silver_cobrancas",
                   "gold_faturamento_mensal", "gold_conferencia"):
        (n,) = con.execute(f"SELECT COUNT(*) FROM {tabela}").fetchone()
        if n == 0:
            raise CargaIncompleta(f"{tabela} ficou vazia")


# ---------------------------------------------------------------- orquestração

def _registrar(historico: Path, linhas: list[tuple]) -> None:
    historico.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(historico) as con:
        con.executescript(HISTORICO)
        con.executemany("INSERT INTO cargas VALUES (?, ?, ?, ?, ?, ?, ?)", linhas)
    con.close()


def executar(
    destino: Path,
    historico: Path,
    data_ref: date | None = None,
    falhar: dict[str, int] | None = None,
) -> Resultado:
    """Roda a carga completa. `falhar` simula queda de uma fonte: {"erp": 2} cai na página 2."""
    data_ref = data_ref or date.today()
    falhar = falhar or {}
    execucao_id = uuid.uuid4().hex[:8]
    inicio = datetime.now().isoformat(timespec="seconds")
    temporario = destino.with_name(destino.stem + ".novo.db")
    destino.parent.mkdir(parents=True, exist_ok=True)
    temporario.unlink(missing_ok=True)

    mundo = fontes.Mundo(data_ref)
    log: list[tuple] = []
    resultado = Resultado(execucao_id, sucesso=False)
    con = sqlite3.connect(temporario)
    try:
        con.executescript(ESQUEMA)
        for classe in fontes.TODAS:
            fonte = classe(mundo, falhar_na_pagina=falhar.get(classe.nome))
            t0 = time.perf_counter()
            try:
                linhas = extrair(con, fonte, execucao_id)
            except Exception as erro:
                log.append((execucao_id, inicio, fonte.nome, "falha", 0,
                            round(time.perf_counter() - t0, 3), str(erro)))
                raise
            log.append((execucao_id, inicio, fonte.nome, "ok", linhas,
                        round(time.perf_counter() - t0, 3), ""))
            resultado.linhas_por_fonte[fonte.nome] = linhas

        padronizar(con)
        resumir(con)
        validar(con)
        con.executemany(
            "INSERT INTO metadados VALUES (?, ?)",
            [("execucao_id", execucao_id), ("atualizado_em", datetime.now().isoformat(timespec="seconds")),
             ("data_referencia", data_ref.isoformat())],
        )
        con.commit()
        con.close()
        os.replace(temporario, destino)  # troca atômica: o painel nunca vê uma carga pela metade
        resultado.sucesso = True
        resultado.mensagem = "carga concluída"
    except Exception as erro:
        con.close()
        temporario.unlink(missing_ok=True)
        resultado.mensagem = f"carga descartada, a anterior foi mantida: {erro}"
        if not any(linha[3] == "falha" for linha in log):
            log.append((execucao_id, inicio, "pipeline", "falha", 0, 0.0, str(erro)))
    finally:
        _registrar(historico, log)
    return resultado
