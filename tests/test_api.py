from datetime import date

import pytest
from fastapi.testclient import TestClient

from mini_argos import api, pipeline


@pytest.fixture
def cliente(tmp_path, monkeypatch):
    banco, historico = tmp_path / "argos.db", tmp_path / "historico.db"
    monkeypatch.setattr(api, "BANCO", banco)
    monkeypatch.setattr(api, "HISTORICO", historico)
    pipeline.executar(banco, historico, data_ref=date(2026, 11, 27))
    return TestClient(api.app)


def test_kpis(cliente):
    k = cliente.get("/api/kpis").json()
    assert k["competencia"] == "2026-11"
    assert k["atendimentos"] > 0 and k["faturado"] > 0
    assert k["alertas_conferencia"] == 1


def test_conferencia_filtra_alertas(cliente):
    alertas = cliente.get("/api/conferencia", params={"somente_alertas": True}).json()
    assert len(alertas) == 1 and alertas[0]["alerta"] == 1


def test_cargas_e_painel(cliente):
    assert {c["fonte"] for c in cliente.get("/api/cargas").json()} == {"erp", "crm", "financeiro"}
    assert "Mini-Argos" in cliente.get("/").text


def test_sem_carga_responde_503(tmp_path, monkeypatch):
    monkeypatch.setattr(api, "BANCO", tmp_path / "nada.db")
    assert TestClient(api.app).get("/api/kpis").status_code == 503
