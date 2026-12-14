# carteira-cvm

Gera `dados/fundamentos.json` com os números dos balanços das empresas listadas na B3, a partir dos **dados abertos da CVM** (DFP anual, ITR trimestral e FCA para os códigos de negociação).

Para cada código de negociação o arquivo traz: lucro, receita, EBIT, depreciação e dividendos pagos nos últimos 12 meses; patrimônio líquido, dívida bruta e caixa do último balanço; número de ações; e o lucro anual dos últimos anos.

O app da carteira junta isso com o preço do dia (brapi, grátis) e calcula P/L, P/VP, DY, ROE, margem líquida, dívida líquida/EBITDA, EV/EBITDA e o crescimento do lucro em 5 anos.

## Proventos (B3)

`scripts/proventos.py` gera `dados/proventos.json` com dividendos, JCP e rendimentos em dinheiro de todas as ações, FIIs, Fiagros e ETFs listados: tipo, valor por ação/cota, data-com, data de pagamento e período de referência. A fonte são as páginas públicas de empresas e fundos listados da B3; a lista de códigos de fundos vem da brapi (`/api/available`, grátis). Guarda os últimos 3 anos e tudo o que ainda vai ser pago.

## FIIs, Fiagros e âncora macro

`scripts/fiis.py` gera dois arquivos:

- `dados/fiis.json`: para cada FII e Fiagro listado, os dados do **informe mensal** (valor patrimonial por cota, PL, cotistas, taxa de administração, DY e amortização mensais, emissões de cotas, composição do ativo) e do **informe trimestral** (vacância e inadimplência por trimestre, concentração por imóvel e por locatário, prazo dos contratos, indexadores, rendimento distribuído sobre o resultado, CRIs e carteira dos fundos de fundos). Classifica cada fundo como papel, tijolo, fundo de fundos ou híbrido pela composição do ativo, porque o "segmento" informado à CVM costuma vir como "Multicategoria". Junta o preço das emissões de cotas da B3 (de `proventos.json`).
- `dados/macro.json`: Selic, IPCA e IGP-M de 12 meses (Banco Central, SGS), mediana do Focus para o IPCA de 12 meses e as taxas e preços de todos os títulos do Tesouro Direto (Tesouro Transparente). Se uma fonte falhar, mantém o valor da semana anterior e marca isso na fonte.

O app calcula P/VP, DY, spread sobre a NTN-B, score, alertas e preço justo com o preço do dia.

## Como roda

- `.github/workflows/atualizar.yml` roda `gerar.py`, `proventos.py` e `fiis.py` toda segunda às 6h (Brasília) e também pelo botão *Run workflow*. Só faz commit se o arquivo mudar.
- Local: `python scripts/gerar.py --cache .cache` (só biblioteca padrão do Python; baixa ~200 MB de zips da CVM na primeira vez).

## Limites conhecidos

- Bancos e seguradoras não têm EBITDA nem dívida/EBITDA no mesmo formato: esses campos ficam vazios para eles.
- Dividendos = dividendos e JCP pagos aos acionistas da controladora no fluxo de caixa (12 meses).
- Algumas empresas informam a quantidade de ações em milhares; o script corrige comparando com o lucro por ação e o valor patrimonial por ação.
- Vacância: alguns administradores informam em fração (0,05) e outros em percentual (5). O script decide por trimestre e por fundo; quando todos os valores são inteiros, lê como percentual. No app dá para corrigir à mão.
- LTV dos CRIs, qualidade dos imóveis e consenso das casas não existem em base pública estruturada: o app pede esses campos à mão.
- Alguns fundos ainda não aparecem nos informes da CVM depois da adaptação à Resolução 175 (ex.: PCIP11).
