"""Fontes fictícias.

Simulam três sistemas que não conversam entre si, cada um com o seu formato:

- ERP: atendimentos realizados, com valor em texto no formato brasileiro ("1.234,56").
- CRM: oportunidades de venda, com datas em ISO e etapas do funil.
- Financeiro: cobranças por competência ("MM/AAAA").

Todos os dados são inventados e gerados de forma determinística a partir de uma
semente, para que testes e demonstrações deem sempre o mesmo resultado.
As fontes devolvem os dados em páginas, como uma API real, com o total de páginas
e de registros no cabeçalho. É isso que permite conferir se a extração veio completa.
"""

from __future__ import annotations

import random
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Iterator

UNIDADES = ["Unidade Norte", "Unidade Sul", "Unidade Leste", "Unidade Oeste"]
EXAMES = {
    "Audiometria": 45.0,
    "Acuidade visual": 30.0,
    "Espirometria": 60.0,
    "Exame clínico": 80.0,
    "Hemograma": 25.0,
    "Raio-X de tórax": 90.0,
}
TAMANHO_PAGINA = 200

# Divergência proposital: nesta competência e unidade, o Financeiro deixa de cobrar
# parte dos atendimentos. A conferência cruzada precisa apontar o problema.
DIVERGENCIA = {"meses_atras": 1, "unidade": "Unidade Leste", "fracao_nao_cobrada": 0.12}


class FalhaNaFonte(RuntimeError):
    """A fonte caiu no meio da extração."""


@dataclass(frozen=True)
class Atendimento:
    id: int
    data: date
    unidade: str
    cliente_id: int
    exame: str
    valor: float
    status: str


def _meses(data_ref: date, quantidade: int) -> list[date]:
    """Primeiro dia de cada um dos últimos `quantidade` meses, do mais antigo ao atual."""
    meses = []
    ano, mes = data_ref.year, data_ref.month
    for _ in range(quantidade):
        meses.append(date(ano, mes, 1))
        mes -= 1
        if mes == 0:
            ano, mes = ano - 1, 12
    return list(reversed(meses))


def _fim_do_mes(inicio: date) -> date:
    proximo = (inicio.replace(day=28) + timedelta(days=4)).replace(day=1)
    return proximo - timedelta(days=1)


def _brl(valor: float) -> str:
    texto = f"{valor:,.2f}"
    return texto.replace(",", "X").replace(".", ",").replace("X", ".")


class Mundo:
    """A 'verdade' do negócio fictício, de onde cada fonte tira a sua visão."""

    def __init__(self, data_ref: date, meses: int = 6, semente: int = 42):
        self.data_ref = data_ref
        self.meses = _meses(data_ref, meses)
        rng = random.Random(semente)

        self.atendimentos: list[Atendimento] = []
        proximo_id = 1
        for inicio in self.meses:
            fim = min(_fim_do_mes(inicio), data_ref)
            dia = inicio
            while dia <= fim:
                if dia.weekday() < 5:  # só dias úteis
                    for unidade in UNIDADES:
                        for _ in range(rng.randint(8, 16)):
                            exame = rng.choice(list(EXAMES))
                            status = "cancelado" if rng.random() < 0.05 else "realizado"
                            self.atendimentos.append(
                                Atendimento(
                                    id=proximo_id,
                                    data=dia,
                                    unidade=unidade,
                                    cliente_id=rng.randint(1, 120),
                                    exame=exame,
                                    valor=round(EXAMES[exame] * rng.uniform(0.9, 1.15), 2),
                                    status=status,
                                )
                            )
                            proximo_id += 1
                dia += timedelta(days=1)

        self.oportunidades: list[dict] = []
        for i in range(1, 181):
            criada = datetime.combine(self.meses[0], datetime.min.time()) + timedelta(
                days=rng.randint(0, (data_ref - self.meses[0]).days), hours=rng.randint(8, 18)
            )
            etapa = rng.choices(["ganha", "perdida", "aberta"], weights=[4, 3, 3])[0]
            fechada = None
            if etapa != "aberta":
                fechada = min(criada + timedelta(days=rng.randint(3, 40)), datetime.combine(data_ref, datetime.min.time()))
            self.oportunidades.append(
                {
                    "id": f"OP-{i:05d}",
                    "criada_em": criada.isoformat(),
                    "fechada_em": fechada.isoformat() if fechada else None,
                    "etapa": etapa,
                    "valor_mensal": round(rng.uniform(300, 4500), 2),
                    "unidade": rng.choice(UNIDADES),
                }
            )

        self._rng_cobranca = random.Random(semente + 1)

    def cobrancas(self) -> list[dict]:
        """Uma cobrança por cliente, unidade e competência, com a divergência proposital."""
        alvo = self.meses[-1 - DIVERGENCIA["meses_atras"]]
        soma: dict[tuple[str, str, int], float] = {}
        for a in self.atendimentos:
            if a.status != "realizado":
                continue
            competencia = a.data.strftime("%m/%Y")
            valor = a.valor
            if (
                a.data.year == alvo.year
                and a.data.month == alvo.month
                and a.unidade == DIVERGENCIA["unidade"]
                and self._rng_cobranca.random() < DIVERGENCIA["fracao_nao_cobrada"]
            ):
                valor = 0.0
            chave = (competencia, a.unidade, a.cliente_id)
            soma[chave] = soma.get(chave, 0.0) + valor
        return [
            {
                "id": f"COB-{i:06d}",
                "competencia": comp,
                "unidade": unidade,
                "cliente_id": cliente,
                "valor_cobrado": round(valor, 2),
            }
            for i, ((comp, unidade, cliente), valor) in enumerate(sorted(soma.items()), start=1)
        ]


def _paginar(itens: list[dict], falhar_na_pagina: int | None) -> Iterator[dict]:
    total_paginas = max(1, -(-len(itens) // TAMANHO_PAGINA))
    for n in range(total_paginas):
        if falhar_na_pagina is not None and n + 1 == falhar_na_pagina:
            raise FalhaNaFonte(f"conexão perdida na página {n + 1} de {total_paginas}")
        yield {
            "pagina": n + 1,
            "total_paginas": total_paginas,
            "total_registros": len(itens),
            "itens": itens[n * TAMANHO_PAGINA : (n + 1) * TAMANHO_PAGINA],
        }


class Fonte:
    nome: str = ""
    endpoint: str = ""

    def __init__(self, mundo: Mundo, falhar_na_pagina: int | None = None):
        self.mundo = mundo
        self.falhar_na_pagina = falhar_na_pagina

    def registros(self) -> list[dict]:
        raise NotImplementedError

    def paginas(self) -> Iterator[dict]:
        return _paginar(self.registros(), self.falhar_na_pagina)


class ERP(Fonte):
    nome = "erp"
    endpoint = "/atendimentos"

    def registros(self) -> list[dict]:
        itens = [
            {
                "codigo": a.id,
                "dt_atendimento": a.data.strftime("%d/%m/%Y"),
                "unidade": a.unidade,
                "cod_cliente": a.cliente_id,
                "procedimento": a.exame,
                "valor": _brl(a.valor),
                "situacao": a.status.upper(),
            }
            for a in self.mundo.atendimentos
        ]
        # Como em muitas APIs reais, alguns registros se repetem entre páginas.
        # A camada silver precisa remover as duplicatas.
        repetidos = itens[TAMANHO_PAGINA - 3 : TAMANHO_PAGINA]
        return itens + repetidos


class CRM(Fonte):
    nome = "crm"
    endpoint = "/oportunidades"

    def registros(self) -> list[dict]:
        return list(self.mundo.oportunidades)


class Financeiro(Fonte):
    nome = "financeiro"
    endpoint = "/cobrancas"

    def registros(self) -> list[dict]:
        return self.mundo.cobrancas()


TODAS = (ERP, CRM, Financeiro)
