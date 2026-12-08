# Mini-Argos

A arquitetura de um data lake em produção, em escala pequena e **com dados fictícios**.

O Argos é o painel de dados que construí na empresa onde trabalho. Ele é da empresa e trata dados de saúde, então o código não pode ser público. O Mini-Argos recria as mesmas decisões de arquitetura num projeto pequeno, que qualquer pessoa pode abrir, rodar e testar.

> Eu desenho a arquitetura. A IA acelera a construção.

Série completa sobre o Argos: [Construindo o Argos](https://lucasvpinheiro.github.io/blog/construindo-o-argos-1-o-que-e/).

## O que ele faz

```mermaid
flowchart LR
  subgraph Fontes fictícias
    ERP[ERP<br/>atendimentos]
    CRM[CRM<br/>oportunidades]
    FIN[Financeiro<br/>cobranças]
  end
  ERP & CRM & FIN -->|páginas, como uma API| B[(bronze<br/>cada chamada<br/>como veio)]
  B --> S[(silver<br/>vocabulário comum,<br/>sem duplicatas)]
  S --> G[(gold<br/>resumos e<br/>conferência)]
  G --> API[API FastAPI] --> P[Painel]
```

| Camada | O que guarda | Por quê |
|---|---|---|
| **Bronze** | Cada página de cada fonte, exatamente como chegou | Quando dois números não batem, dá para refazer a conta a partir do bruto |
| **Silver** | Um formato só: datas ISO, valores numéricos, competência `AAAA-MM`, sem duplicatas | Cada sistema fala uma língua; o silver é o vocabulário comum |
| **Gold** | Faturamento e vendas por mês e unidade, e a conferência ERP × Financeiro | Os números saem calculados daqui; a tela só agrega, compara meses e formata |

## As decisões do Argos que aparecem aqui

1. **Cada sistema tem o seu formato.** O ERP manda valores como `"1.234,56"` e datas `dd/mm/aaaa`; o Financeiro usa competência `MM/AAAA`; o CRM usa ISO. A padronização acontece num lugar só (`padronizar` em [`pipeline.py`](mini_argos/pipeline.py)).
2. **APIs repetem registros entre páginas.** O ERP fictício devolve 3 linhas duplicadas, e o silver remove pela chave.
3. **Extração incompleta não entra.** Cada fonte anuncia o total de páginas e de registros; se chegou menos, a carga é recusada.
4. **Carga protegida.** Tudo é montado num arquivo temporário e só substitui o anterior com uma troca atômica, depois das validações. Se uma fonte cai no meio, o painel continua com a última carga boa.
5. **Um vigia precisa ser vigiado.** Toda carga registra fonte, status, linhas e duração num histórico separado, que aparece no painel, inclusive as que falharam.
6. **Divergência vira investigação.** A conferência cruza o faturado no ERP com o cobrado no Financeiro por mês e unidade. A partir de 5% de diferença, vira alerta. Os dados fictícios têm uma divergência proposital (Unidade Leste, no mês anterior à data de referência) para mostrar o alerta funcionando.

## Como rodar

Requer Python 3.12.

```bash
python -m venv .venv
.venv/Scripts/activate          # no Linux/macOS: source .venv/bin/activate
pip install -r requirements.txt

python -m mini_argos carga                       # extrai, padroniza e resume
python -m mini_argos carga --simular-falha erp   # derruba o ERP na última página: a carga anterior fica
python -m mini_argos api                         # painel em http://127.0.0.1:8000
pytest -q                                        # testes
```

Endpoints: `/api/saude`, `/api/kpis`, `/api/kpis/mensal`, `/api/faturamento`, `/api/vendas`, `/api/conferencia?somente_alertas=true`, `/api/cargas`. A documentação interativa fica em `/docs`.

## Atualização agendada

O workflow [`carga.yml`](.github/workflows/carga.yml) roda todo dia às 7h (Brasília) e a cada push: testes, carga completa, uma carga com falha simulada (que precisa manter a anterior) e o banco gerado como artefato.

## Estrutura

```
mini_argos/
  fontes.py     fontes fictícias (ERP, CRM, Financeiro), paginadas como APIs
  pipeline.py   bronze → silver → gold, carga protegida e histórico
  api.py        API de leitura e o painel
painel/
  index.html    painel no visual do Argos (Poppins, barra lateral, velocímetros), sem bibliotecas JS
tests/          carga, duplicatas, conferência, falha e API
```

## Onde a IA entrou

A arquitetura (camadas, carga protegida, conferência, o que cada tabela guarda) foi definida antes de qualquer código. A IA escreveu a maior parte do código a partir dessa definição, e os testes conferem cada decisão: se eu não sei explicar por que o código está certo, ele não entra.

## Licença

MIT. Todos os dados são gerados por código; nenhum vem de empresa real.
