#!/usr/bin/env python3
"""Gera dados/fundamentos.json a partir dos dados abertos da CVM (DFP anual + ITR trimestral).

Para cada empresa listada na B3: lucro, receita, EBIT, D&A, dividendos pagos (12 meses),
patrimônio líquido, dívida, caixa, número de ações e o lucro dos últimos anos.
O app junta isso com o preço (brapi, grátis) e calcula P/L, P/VP, ROE, margem,
dívida líquida/EBITDA, DY e o crescimento do lucro em 5 anos.

Só usa a biblioteca padrão do Python. Uso: python scripts/gerar.py [--cache pasta]
"""
import csv, io, json, re, sys, zipfile, datetime, urllib.request, os, argparse

BASE = 'https://dados.cvm.gov.br/dados/CIA_ABERTA/DOC'
HOJE = datetime.date.today()
ANOS_DFP = list(range(HOJE.year - 7, HOJE.year))  # 7 anos fechados (para 5 anos de crescimento mesmo antes do DFP do ano)


def baixar(url, cache):
    nome = os.path.join(cache, url.rsplit('/', 1)[1]) if cache else None
    if nome and os.path.exists(nome):
        return open(nome, 'rb').read()
    req = urllib.request.Request(url, headers={'User-Agent': 'carteira-fundamentos/1.0'})
    try:
        dados = urllib.request.urlopen(req, timeout=300).read()
    except Exception as e:  # ano ainda não publicado
        print(f'aviso: {url}: {e}', file=sys.stderr)
        return None
    if nome:
        open(nome, 'wb').write(dados)
    return dados


def linhas(z, sufixo):
    """Lê o CSV do zip cujo nome termina em `sufixo` (latin-1, separador ;)."""
    for n in z.namelist():
        if n.endswith(sufixo):
            with z.open(n) as f:
                yield from csv.DictReader(io.TextIOWrapper(f, encoding='latin-1'), delimiter=';')
            return


def num(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


ESCALA = {'MIL': 1000, 'UNIDADE': 1}

# contas de 2º nível (ex.: 3.11) reconhecidas pela descrição, porque bancos e seguradoras usam outra numeração
RE = {
    'receita': re.compile(r'^(Receita de Venda|Receitas da Intermedia|Receitas de Intermedia|Receitas das Opera|Receita L[íi]quida|Receitas de Seguros|Receitas)', re.I),
    'ebit': re.compile(r'Resultado Antes do Resultado Financeiro', re.I),
    'lucro': re.compile(r'(Lucro|Resultado).*(Consolidado|L[íi]quido).*(Per[íi]odo|Exerc[íi]cio)', re.I),
    'lucro_ctrl': re.compile(r'Atribu[íi]d[oa]s? (a|aos) S[óo]cios da (Empresa )?Controladora', re.I),
    'pl': re.compile(r'^Patrim[ôo]nio L[íi]quido( Consolidado)?$', re.I),
    'caixa': re.compile(r'^Caixa e Equivalentes de Caixa$', re.I),
    'aplic': re.compile(r'^Aplica[çc][õo]es Financeiras$', re.I),
    'emprest': re.compile(r'^Empr[ée]stimos e Financiamentos$', re.I),
    'deprec': re.compile(r'Deprecia|Amortiza', re.I),
    'divid': re.compile(r'Dividendos|Juros sobre (o )?Capital Pr[óo]prio', re.I),
    'nao_ctrl': re.compile(r'n[ãa]o[- ]controlador', re.I),
}


def nivel(cd):
    return cd.count('.') + 1


class Empresa:
    def __init__(self):
        self.flux = {}   # (DT_INI, DT_FIM) -> {chave: valor}  (DRE e DFC, acumulados)
        self.saldo = {}  # DT_REFER -> {chave: valor}         (BPA/BPP)
        self.nome = ''

    def soma(self, d, k, v):
        d[k] = d.get(k, 0.0) + v


def ler_doc(dados, tipo, ano, empresas, consolidado):
    z = zipfile.ZipFile(io.BytesIO(dados))
    sfx = 'con' if consolidado else 'ind'
    vistos = set()
    # acumula por arquivo e só depois grava: o mesmo período aparece em vários arquivos
    # (ex.: 9 meses de 2025 no ITR 2025 e, de novo, como comparativo no ITR 2026)
    tmp_f, tmp_s, ordem = {}, {}, {}
    for dem in ('DRE', 'DFC_MI', 'DFC_MD', 'BPA', 'BPP'):
        for r in linhas(z, f'_{dem}_{sfx}_{ano}.csv'):
            if r.get('ORDEM_EXERC') != 'ÚLTIMO' and dem in ('BPA', 'BPP'):
                continue
            cnpj = r['CNPJ_CIA']
            # consolidado tem prioridade: o individual só entra para quem não publicou consolidado
            if not consolidado and cnpj in empresas and empresas[cnpj].get('_con'):
                continue
            e = empresas.setdefault(cnpj, {'obj': Empresa()})['obj']
            if consolidado:
                empresas[cnpj]['_con'] = True
            vistos.add(cnpj)
            e.nome = r['DENOM_CIA']
            v = num(r['VL_CONTA'])
            if v is None:
                continue
            v *= ESCALA.get(r.get('ESCALA_MOEDA', 'MIL'), 1000)
            cd, ds = r['CD_CONTA'], r['DS_CONTA'].strip()
            if dem in ('BPA', 'BPP'):
                d = tmp_s.setdefault((cnpj, r['DT_REFER']), {})
                if nivel(cd) == 2 and RE['pl'].search(ds): d['pl'] = v
                if dem == 'BPA' and nivel(cd) == 3 and cd.startswith('1.01'):
                    if RE['caixa'].search(ds): d['caixa'] = d.get('caixa', 0) + v
                    if RE['aplic'].search(ds): d['caixa'] = d.get('caixa', 0) + v
                if dem == 'BPP' and nivel(cd) == 3 and RE['emprest'].search(ds) and cd[:4] in ('2.01', '2.02'):
                    e.soma(d, 'divida', v)
                continue
            # fluxos: DRE e DFC acumulados no ano (início em 1º de janeiro); ignora os do trimestre isolado
            ini, fim = r['DT_INI_EXERC'], r['DT_FIM_EXERC']
            if not ini or not fim or ini[5:] != '01-01':
                continue
            d = tmp_f.setdefault((cnpj, ini, fim), {})
            ordem[(cnpj, ini, fim)] = r.get('ORDEM_EXERC')
            if dem == 'DRE':
                if nivel(cd) == 2:
                    if cd == '3.01' and 'receita' not in d: d['receita'] = v
                    if RE['ebit'].search(ds): d['ebit'] = v
                    if RE['lucro'].search(ds): d['lucro'] = v
                if cd.startswith('3.99.01') and nivel(cd) == 4 and 'lpa' not in d:
                    d['lpa'] = num(r['VL_CONTA'])  # lucro por ação básico (R$, sem escala)
                if nivel(cd) == 3 and RE['lucro_ctrl'].search(ds) and cd.split('.')[1] == (d.get('_cd_lucro') or cd.split('.')[1]):
                    d['lucro_ctrl'] = v
            else:
                if cd.startswith('6.01.01') and nivel(cd) == 4 and RE['deprec'].search(ds):
                    e.soma(d, 'da', v)
                if cd.startswith('6.03') and nivel(cd) == 3 and RE['divid'].search(ds) and not RE['nao_ctrl'].search(ds):
                    e.soma(d, 'divid', -v)
    for (cnpj, ini, fim), d in tmp_f.items():
        e = empresas[cnpj]['obj']
        # o dado do próprio período (ÚLTIMO) vale mais que o comparativo de outro arquivo (PENÚLTIMO)
        if ordem[(cnpj, ini, fim)] == 'ÚLTIMO' or (ini, fim) not in e.flux:
            e.flux[(ini, fim)] = d
    for (cnpj, ref), d in tmp_s.items():
        empresas[cnpj]['obj'].saldo[ref] = d
    return vistos


def ler_capital(dados, ano, acoes):
    z = zipfile.ZipFile(io.BytesIO(dados))
    for r in linhas(z, f'_composicao_capital_{ano}.csv'):
        tot, tes = num(r.get('QT_ACAO_TOTAL_CAP_INTEGR')), num(r.get('QT_ACAO_TOTAL_TESOURO')) or 0
        if tot:
            atual = acoes.get(r['CNPJ_CIA'])
            if not atual or r['DT_REFER'] >= atual[0]:
                acoes[r['CNPJ_CIA']] = (r['DT_REFER'], tot - tes)


def tickers(cache):
    """CNPJ -> códigos de negociação na B3 (ações e units), do FCA mais recente."""
    out = {}
    for ano in (HOJE.year, HOJE.year - 1):
        dados = baixar(f'{BASE}/FCA/DADOS/fca_cia_aberta_{ano}.zip', cache)
        if not dados:
            continue
        z = zipfile.ZipFile(io.BytesIO(dados))
        for r in linhas(z, f'_valor_mobiliario_{ano}.csv'):
            cod = (r.get('Codigo_Negociacao') or '').strip().upper()
            if r.get('Mercado') == 'Bolsa' and re.fullmatch(r'[A-Z]{4}\d{1,2}', cod) and not r.get('Data_Fim_Negociacao'):
                out.setdefault(r['CNPJ_Companhia'], set()).add(cod)
        if out:
            break
    return out


def ttm(e, chave):
    """Últimos 12 meses: acumulado do ano mais recente + ano anterior completo - mesmo período do ano anterior."""
    anuais = {fim: d for (ini, fim), d in e.flux.items() if fim[5:] == '12-31'}
    ult = max(e.flux, key=lambda k: k[1], default=None)
    if not ult:
        return None, None
    d = e.flux[ult]
    if chave not in d:
        return None, ult[1]
    if ult[1][5:] == '12-31':
        return d[chave], ult[1]
    ano = int(ult[1][:4])
    ant = anuais.get(f'{ano - 1}-12-31', {})
    mesmo = e.flux.get((f'{ano - 1}-01-01', f'{ano - 1}{ult[1][4:]}'), {})
    if chave in ant and chave in mesmo:
        return d[chave] + ant[chave] - mesmo[chave], ult[1]
    return None, ult[1]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--cache', help='pasta para guardar os zips baixados (útil para testes)')
    ap.add_argument('--saida', default='dados/fundamentos.json')
    a = ap.parse_args()
    if a.cache:
        os.makedirs(a.cache, exist_ok=True)

    empresas, acoes = {}, {}
    docs = [('DFP', y) for y in ANOS_DFP] + [('ITR', HOJE.year - 1), ('ITR', HOJE.year)]
    if HOJE.month >= 4:
        docs.append(('DFP', HOJE.year))  # raro, mas inofensivo
    for tipo, ano in docs:
        dados = baixar(f'{BASE}/{tipo}/DADOS/{tipo.lower()}_cia_aberta_{ano}.zip', a.cache)
        if not dados:
            continue
        print(f'{tipo} {ano}', file=sys.stderr)
        ler_doc(dados, tipo, ano, empresas, True)
        ler_doc(dados, tipo, ano, empresas, False)
        ler_capital(dados, ano, acoes)

    mapa = tickers(a.cache)
    saida = {}
    for cnpj, cods in mapa.items():
        if cnpj not in empresas:
            continue
        e = empresas[cnpj]['obj']
        lucro, ref = ttm(e, 'lucro_ctrl')
        if lucro is None:
            lucro, ref = ttm(e, 'lucro')
        receita, _ = ttm(e, 'receita')
        ebit, _ = ttm(e, 'ebit')
        da, _ = ttm(e, 'da')
        divid, _ = ttm(e, 'divid')
        bal = e.saldo.get(max(e.saldo), {}) if e.saldo else {}
        anual = {}
        for (ini, fim), d in sorted(e.flux.items()):
            if fim[5:] == '12-31':
                v = d.get('lucro_ctrl', d.get('lucro'))
                if v is not None:
                    anual[fim[:4]] = round(v)
        n_acoes = acoes.get(cnpj, (None, None))[1]
        # algumas empresas informam a quantidade de ações em milhares: confere com o lucro por ação publicado
        ult = max(e.flux, key=lambda k: k[1], default=None)
        lpa = e.flux[ult].get('lpa') if ult else None
        lucro_per = e.flux[ult].get('lucro_ctrl', e.flux[ult].get('lucro')) if ult else None
        if n_acoes and lpa and lucro_per and abs(lpa) > 1e-6:
            razao = (lucro_per / n_acoes) / lpa
            if 300 < razao < 3000:
                n_acoes *= 1000
        pl_ult = (e.saldo.get(max(e.saldo), {}) if e.saldo else {}).get('pl')
        if n_acoes and pl_ult and pl_ult / n_acoes > 3000 and pl_ult / (n_acoes * 1000) > 0.5:
            n_acoes *= 1000  # valor patrimonial de mais de R$ 3 mil por ação: quase sempre quantidade em milhares
        reg = {
            'cnpj': cnpj, 'nome': e.nome, 'referencia': ref,
            'acoes': n_acoes,
            'lucro12m': lucro, 'receita12m': receita, 'ebit12m': ebit, 'da12m': da, 'dividendos12m': divid,
            'patrimonio': bal.get('pl'), 'divida': bal.get('divida'), 'caixa': bal.get('caixa'),
            'lucroAnual': anual,
        }
        reg = {k: (round(v) if isinstance(v, float) else v) for k, v in reg.items() if v is not None}
        for c in sorted(cods):
            saida[c] = reg
    os.makedirs(os.path.dirname(a.saida) or '.', exist_ok=True)
    with open(a.saida, 'w', encoding='utf-8') as f:
        json.dump({'geradoEm': datetime.datetime.now(datetime.timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ'), 'fonte': 'CVM dados abertos (DFP/ITR/FCA)', 'empresas': saida}, f, ensure_ascii=False, separators=(',', ':'))
    print(f'{len(saida)} tickers em {a.saida}', file=sys.stderr)


if __name__ == '__main__':
    main()
