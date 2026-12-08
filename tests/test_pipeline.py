import sqlite3
from datetime import date

import pytest

from mini_argos import fontes, pipeline

DATA_REF = date(2026, 11, 27)


@pytest.fixture
def caminhos(tmp_path):
    return tmp_path / "argos.db", tmp_path / "historico.db"


def _contar(banco, sql, params=()):
    con = sqlite3.connect(banco)
    try:
        return con.execute(sql, params).fetchone()[0]
    finally:
        con.close()


def _com_erp(classe_erp):
    mundo = fontes.Mundo(DATA_REF)
    return [classe_erp(mundo), fontes.CRM(mundo), fontes.Financeiro(mundo)]


def test_carga_completa(caminhos):
    destino, historico = caminhos
    r = pipeline.executar(fontes.conectar(DATA_REF), destino, historico)
    assert r.sucesso, r.mensagem
    assert set(r.linhas_por_fonte) == {"erp", "crm", "financeiro"}
    assert _contar(destino, "SELECT COUNT(*) FROM gold_faturamento_mensal") == 6 * len(fontes.UNIDADES)
    assert sorted(f.name for f in destino.parent.iterdir()) == ["argos.db", "historico.db"]


def test_silver_remove_duplicatas(caminhos):
    destino, historico = caminhos
    pipeline.executar(fontes.conectar(DATA_REF), destino, historico)
    brutos = _contar(destino, "SELECT SUM(json_array_length(payload, '$.itens')) FROM bronze_chamadas WHERE fonte = 'erp'")
    unicos = _contar(destino, "SELECT COUNT(*) FROM silver_atendimentos")
    assert unicos == len(fontes.Mundo(DATA_REF).atendimentos)
    assert brutos > unicos


def test_valor_brasileiro_vira_numero(caminhos):
    class ComMilhar(fontes.ERP):
        def registros(self):
            itens = super().registros()
            itens[0] = {**itens[0], "valor": "1.234,56"}
            return itens

    destino, historico = caminhos
    pipeline.executar(_com_erp(ComMilhar), destino, historico)
    primeiro = fontes.Mundo(DATA_REF).atendimentos[0].id
    assert _contar(destino, f"SELECT valor FROM silver_atendimentos WHERE id = {primeiro}") == 1234.56


def test_conferencia_aponta_a_divergencia(caminhos):
    destino, historico = caminhos
    pipeline.executar(fontes.conectar(DATA_REF), destino, historico)
    con = sqlite3.connect(destino)
    alertas = con.execute("SELECT competencia, unidade, diferenca_pct FROM gold_conferencia WHERE alerta = 1").fetchall()
    con.close()
    assert alertas == [("2026-10", fontes.DIVERGENCIA["unidade"], pytest.approx(0.12, abs=0.04))]


@pytest.mark.parametrize("fonte", [f.nome for f in fontes.TODAS])
def test_falha_mantem_a_carga_anterior(caminhos, fonte):
    destino, historico = caminhos
    assert pipeline.executar(fontes.conectar(DATA_REF), destino, historico).sucesso
    antes = destino.read_bytes()

    r = pipeline.executar(fontes.conectar(DATA_REF, falhar=[fonte]), destino, historico)

    assert not r.sucesso
    assert "anterior foi mantida" in r.mensagem
    assert destino.read_bytes() == antes
    assert sorted(f.name for f in destino.parent.iterdir()) == ["argos.db", "historico.db"]
    falhas = _contar(historico, "SELECT COUNT(*) FROM cargas WHERE status = 'falha' AND fonte = ?", (fonte,))
    assert falhas == 1


def test_extracao_incompleta_e_recusada(caminhos):
    class Incompleta(fontes.ERP):
        def paginas(self):
            for pagina in super().paginas():
                if pagina["pagina"] == 1:
                    pagina = {**pagina, "itens": pagina["itens"][:-1]}
                yield pagina

    destino, historico = caminhos
    r = pipeline.executar(_com_erp(Incompleta), destino, historico)
    assert not r.sucesso
    assert "registros" in r.mensagem
    assert not destino.exists()
