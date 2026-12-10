# carteira-cvm

Gera `dados/fundamentos.json` com os números dos balanços das empresas listadas na B3, a partir dos **dados abertos da CVM** (DFP anual, ITR trimestral e FCA para os códigos de negociação).

Para cada código de negociação o arquivo traz: lucro, receita, EBIT, depreciação e dividendos pagos nos últimos 12 meses; patrimônio líquido, dívida bruta e caixa do último balanço; número de ações; e o lucro anual dos últimos anos.

O app da carteira junta isso com o preço do dia (brapi, grátis) e calcula P/L, P/VP, DY, ROE, margem líquida, dívida líquida/EBITDA, EV/EBITDA e o crescimento do lucro em 5 anos.

## Proventos (B3)

`scripts/proventos.py` gera `dados/proventos.json` com dividendos, JCP e rendimentos em dinheiro de todas as ações, FIIs, Fiagros e ETFs listados: tipo, valor por ação/cota, data-com, data de pagamento e período de referência. A fonte são as páginas públicas de empresas e fundos listados da B3; a lista de códigos de fundos vem da brapi (`/api/available`, grátis). Guarda os últimos 3 anos e tudo o que ainda vai ser pago.

## Como roda

- `.github/workflows/atualizar.yml` roda toda segunda às 6h (Brasília) e também pelo botão *Run workflow*. Só faz commit se o arquivo mudar.
- Local: `python scripts/gerar.py --cache .cache` (só biblioteca padrão do Python; baixa ~200 MB de zips da CVM na primeira vez).

## Limites conhecidos

- Bancos e seguradoras não têm EBITDA nem dívida/EBITDA no mesmo formato: esses campos ficam vazios para eles.
- Dividendos = dividendos e JCP pagos aos acionistas da controladora no fluxo de caixa (12 meses).
- Algumas empresas informam a quantidade de ações em milhares; o script corrige comparando com o lucro por ação e o valor patrimonial por ação.
