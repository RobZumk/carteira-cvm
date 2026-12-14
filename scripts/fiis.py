#!/usr/bin/env python3
"""Gera dados/fiis.json (indicadores de FIIs e Fiagros) e dados/macro.json (Selic, IPCA, IGP-M, Focus, NTN-B).

Fontes, todas públicas e oficiais:
- CVM: informe mensal e trimestral de FII; informe mensal de Fiagro (dados.cvm.gov.br)
- B3: preço das emissões de cotas (lido de dados/proventos.json, gerado antes por proventos.py)
- Banco Central: Selic (SGS 432), IPCA (433), IGP-M (189) e Focus IPCA 12 meses (Olinda)
- Tesouro Transparente: taxas e preços do Tesouro Direto (último dia útil)

O app junta isso ao preço do dia (brapi) e calcula P/VP, DY, spread sobre a NTN-B, score e alertas.
Uso: python scripts/fiis.py [--so KNCR,XPML]   (só biblioteca padrão)
"""
import argparse, csv, datetime, io, json, math, os, re, sys, time, urllib.request, zipfile
from collections import defaultdict

CVM = 'https://dados.cvm.gov.br/dados'
HOJE = datetime.date.today()
UA = {'User-Agent': 'Mozilla/5.0 (carteira-cvm)'}


def baixar(url, tentativas=3, timeout=180):
    for i in range(tentativas):
        try:
            return urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=timeout).read()
        except Exception as e:
            if i == tentativas - 1:
                print(f'aviso: {url[:100]}: {e}', file=sys.stderr)
                return None
            time.sleep(5 * (i + 1))


def csvs_do_zip(url, tentativas=3):
    b = baixar(url, tentativas)
    if not b:
        return {}
    z = zipfile.ZipFile(io.BytesIO(b))
    return {n: list(csv.DictReader(io.StringIO(z.read(n).decode('latin1')), delimiter=';')) for n in z.namelist() if n.endswith('.csv')}


def f(v):
    try:
        x = float(str(v).replace(',', '.'))
        return x if math.isfinite(x) else None
    except Exception:
        return None


def tabela(arqs, trecho):
    return next((v for k, v in arqs.items() if trecho in k), [])


# ---------------------------------------------------------------- FII (CVM)

def ler_fii(anos):
    mensal = defaultdict(list)  # nome do arquivo -> linhas
    for a in anos:
        for k, v in csvs_do_zip(f'{CVM}/FII/DOC/INF_MENSAL/DADOS/inf_mensal_fii_{a}.zip').items():
            mensal[re.sub(r'_\d{4}\.csv$', '', k)].extend(v)
    trim = defaultdict(list)
    for a in anos:
        for k, v in csvs_do_zip(f'{CVM}/FII/DOC/INF_TRIMESTRAL/DADOS/inf_trimestral_fii_{a}.zip').items():
            trim[re.sub(r'_\d{4}\.csv$', '', k)].extend(v)
    return mensal, trim


def ultima_versao(linhas, chave='CNPJ_Fundo_Classe'):
    """Fica com a última versão entregue de cada (fundo, mês)."""
    m = {}
    for r in linhas:
        k = (r[chave], r['Data_Referencia'])
        if k not in m or (f(r.get('Versao')) or 0) >= (f(m[k].get('Versao')) or 0):
            m[k] = r
    por = defaultdict(list)
    for (c, d), r in m.items():
        por[c].append(r)
    for c in por:
        por[c].sort(key=lambda r: r['Data_Referencia'])
    return por


def unidade_pct(valores):
    """A CVM recebe vacância ora em fração (0,05), ora em percentual (5). Decide pelo conjunto do fundo."""
    nz = [v for v in valores if v]
    if not nz:
        return 1
    if any(v > 1 for v in nz) or all(float(v).is_integer() for v in nz):
        return 100
    return 1


def indicadores_fii(mensal, trim):
    geral = ultima_versao(mensal['inf_mensal_fii_geral'])
    compl = ultima_versao(mensal['inf_mensal_fii_complemento'])
    ap = ultima_versao(mensal['inf_mensal_fii_ativo_passivo'])
    imov = defaultdict(list)
    for r in trim['inf_trimestral_fii_imovel']:
        imov[r['CNPJ_Fundo_Classe']].append(r)
    inq = defaultdict(list)
    for r in trim['inf_trimestral_fii_imovel_renda_acabado_inquilino']:
        inq[r['CNPJ_Fundo_Classe']].append(r)
    tcompl = ultima_versao(trim['inf_trimestral_fii_complemento'])
    res = ultima_versao(trim['inf_trimestral_fii_resultado_contabil_financeiro'])
    ativos = defaultdict(list)
    for r in trim['inf_trimestral_fii_ativo']:
        ativos[r['CNPJ_Fundo_Classe']].append(r)

    so_dig = lambda c: re.sub(r'\D', '', c or '')
    cnpj_ticker = {so_dig(c): gs[-1]['Codigo_ISIN'][2:6] + '11' for c, gs in geral.items() if re.fullmatch(r'BR[A-Z]{4}CTF\d{3}', gs[-1].get('Codigo_ISIN') or '')}
    out = {}
    for cnpj, gs in geral.items():
        g = gs[-1]
        isin = g.get('Codigo_ISIN') or ''
        if not re.fullmatch(r'BR[A-Z]{4}CTF\d{3}', isin) or g.get('Mercado_Negociacao_Bolsa') == 'N':
            continue
        ticker = isin[2:6] + '11'
        cs = compl.get(cnpj, [])
        if not cs:
            continue
        c = cs[-1]
        ult12 = cs[-12:]
        vp, pl, cotas = f(c['Valor_Patrimonial_Cotas']), f(c['Patrimonio_Liquido']), f(c['Cotas_Emitidas'])
        if not vp or not pl or pl <= 0:
            continue
        cotas_12 = f(cs[-13]['Cotas_Emitidas']) if len(cs) >= 13 else f(cs[0]['Cotas_Emitidas'])
        a = ap.get(cnpj, [{}])[-1]
        imoveis = sum(f(a.get(k)) or 0 for k in ('Direitos_Bens_Imoveis', 'Acoes_Sociedades_Atividades_FII', 'Cotas_Sociedades_Atividades_FII'))
        credito = sum(f(a.get(k)) or 0 for k in ('CRI', 'CRI_CRA', 'LCI', 'LCI_LCA', 'Letras_Hipotecarias', 'LIG', 'Debentures'))
        fii = f(a.get('FII')) or 0
        liquidez = f(a.get('Total_Necessidades_Liquidez')) or 0
        total = imoveis + credito + fii + liquidez + sum(f(a.get(k)) or 0 for k in ('Outras_Cotas_FI', 'Acoes', 'FIDC', 'Outros_Valores_Mobliarios', 'CEPAC'))
        comp = {k: round(v / total, 4) if total else None for k, v in (('imoveis', imoveis), ('credito', credito), ('fii', fii), ('caixa', liquidez))}
        tipo = 'hibrido'
        if total:
            if comp['credito'] >= 0.5:
                tipo = 'papel'
            elif comp['fii'] >= 0.5:
                tipo = 'fof'
            elif comp['imoveis'] >= 0.5:
                tipo = 'tijolo'

        d = {
            'nome': g.get('Nome_Fundo_Classe', '').strip(), 'cnpj': cnpj, 'tipoCvm': 'FII',
            'segmentoCvm': g.get('Segmento_Atuacao') or None, 'gestao': g.get('Tipo_Gestao') or None,
            'administrador': (g.get('Nome_Administrador') or '').strip() or None,
            'dataRef': c['Data_Referencia'], 'vpCota': vp, 'pl': pl, 'cotas': cotas,
            'cotistas': f(c.get('Total_Numero_Cotistas')),
            'taxaAdm12m': round(sum(f(r.get('Percentual_Despesas_Taxa_Administracao')) or 0 for r in ult12) * (100 if all((f(r.get('Percentual_Despesas_Taxa_Administracao')) or 0) < 0.05 for r in ult12) else 1), 3),
            'dyMes': [round((f(r.get('Percentual_Dividend_Yield_Mes')) or 0) * 100, 3) for r in ult12],
            'amortizacao12m': round(sum(f(r.get('Percentual_Amortizacao_Cotas_Mes')) or 0 for r in ult12) * 100, 3),
            'rentPatrimonial12m': round((math.prod(1 + (f(r.get('Percentual_Rentabilidade_Patrimonial_Mes')) or 0) for r in ult12) - 1) * 100, 2),
            'vpHist': [[r['Data_Referencia'][:7], f(r['Valor_Patrimonial_Cotas'])] for r in cs[-25:]],
            'emissao12m': round((cotas / cotas_12 - 1) * 100, 2) if cotas and cotas_12 else None,
            'tipo': tipo, 'composicao': comp,
        }

        # imóveis: vacância e inadimplência por trimestre (média ponderada pela participação no investido)
        rs = [r for r in imov.get(cnpj, []) if r.get('Classe', '').startswith('Imóveis para renda acabados') or r.get('Classe', '').startswith('Imoveis para renda acabados')]
        if rs:
            serie = []
            for tri in sorted({r['Data_Referencia'] for r in rs})[-4:]:
                linhas = [r for r in rs if r['Data_Referencia'] == tri]
                un_v = unidade_pct([f(r['Percentual_Vacancia']) for r in linhas])
                un_i = unidade_pct([f(r['Percentual_Inadimplencia']) for r in linhas])
                pesos = [f(r.get('Percentual_Imovel_Total_Investido')) or f(r.get('Percentual_Receitas_FII')) or 0 for r in linhas]
                if sum(pesos) <= 0:
                    pesos = [1] * len(linhas)
                vac = sum(p * min(100, (f(r['Percentual_Vacancia']) or 0) * 100 / un_v) for p, r in zip(pesos, linhas)) / sum(pesos)
                ina = sum(p * min(100, (f(r['Percentual_Inadimplencia']) or 0) * 100 / un_i) for p, r in zip(pesos, linhas)) / sum(pesos)
                rec = sorted((f(r.get('Percentual_Receitas_FII')) or 0 for r in linhas), reverse=True)
                un_r = 100 if rec and rec[0] > 1 else 1
                serie.append({'tri': tri, 'vacancia': round(vac, 2), 'inadimplencia': round(ina, 2), 'imoveis': len(linhas), 'maiorImovel': round(rec[0] * 100 / un_r, 1) if rec else None})
            d['imoveis'] = serie
        qs = [r for r in inq.get(cnpj, [])]
        if qs:
            tri = max(r['Data_Referencia'] for r in qs)
            v = sorted((f(r.get('Percentual_Receitas_FII')) or 0 for r in qs if r['Data_Referencia'] == tri), reverse=True)
            un = 100 if v and v[0] > 1 else 1
            d['top3Inquilinos'] = round(sum(v[:3]) * 100 / un, 1)
        tc = tcompl.get(cnpj)
        if tc:
            t = tc[-1]
            faixas = [('Ate_3Meses', 1.5), ('3a6Meses', 4.5), ('6a9Meses', 7.5), ('9a12Meses', 10.5), ('12a15Meses', 13.5), ('15a18Meses', 16.5), ('18a21Meses', 19.5),
                      ('21a24Meses', 22.5), ('24a27Meses', 25.5), ('27a30Meses', 28.5), ('30a33Meses', 31.5), ('33a36Meses', 34.5), ('Acima_36Meses', 60)]
            ps = [(f(t.get(f'Percentual_Vencimento_Receita_FII_Faixa_{k}')) or 0, m) for k, m in faixas]
            tot = sum(p for p, _ in ps)
            if tot > 0:
                d['wault'] = round(sum(p * m for p, m in ps) / tot / 12, 1)  # anos; "acima de 36 meses" conta como 5 anos
                d['contratosLongos'] = round(ps[-1][0] / tot * 100, 1)
            ip, ig = f(t.get('Percentual_Indexador_Receita_FII_IPCA')) or 0, f(t.get('Percentual_Indexador_Receita_FII_IGPM')) or 0
            if ip or ig:
                un = 100 if max(ip, ig) > 1 else 1
                d['indexadores'] = {'ipca': round(ip * 100 / un, 1), 'igpm': round(ig * 100 / un, 1)}
        rr = res.get(cnpj, [])[-2:]
        if rr:
            # Rendimentos_Declarados e Resultado_Financeiro_Liquido_Acumulado acumulam no semestre: usa o último semestre fechado
            r = next((x for x in reversed(rr) if x['Data_Referencia'][5:7] in ('06', '12')), rr[-1])
            fin, dist = f(r.get('Resultado_Financeiro_Liquido_Acumulado')) or 0, f(r.get('Rendimentos_Declarados')) or 0
            if fin > 0 and dist > 0:
                d['payout'] = round(dist / fin * 100, 1)
                d['payoutRef'] = r['Data_Referencia']
        at = ativos.get(cnpj, [])
        if at:
            tri = max(r['Data_Referencia'] for r in at)
            ult = [r for r in at if r['Data_Referencia'] == tri]
            cri = [r for r in ult if r.get('Tipo') == 'CRI/CRA' and (f(r.get('Valor')) or 0) > 0]
            if cri:
                por = defaultdict(float)
                for r in cri:
                    por[(r.get('Emissor') or r.get('CNPJ_Emissor') or '?').strip()[:40]] += f(r['Valor'])
                tot = sum(por.values())
                d['cri'] = {'n': len(cri), 'maiorPosicao': round(max(f(r['Valor']) for r in cri) / tot * 100, 1)}
            fiis = [r for r in ult if r.get('Tipo') == 'FII' and (f(r.get('Valor')) or 0) > 0]
            if fiis and tipo == 'fof':
                tot = sum(f(r['Valor']) for r in fiis)
                top = sorted(fiis, key=lambda r: -f(r['Valor']))[:8]
                d['carteiraFii'] = [{'ticker': cnpj_ticker.get(so_dig(r.get('CNPJ_Emissor'))) or (re.search(r'\b([A-Z]{4}11)\b', (r.get('Codigo_Acao') or '') + ' ' + (r.get('Emissor') or '') + ' ' + (r.get('Nome_Ativo') or '')) or [None, None])[1],
                                     'nome': (r.get('Emissor') or r.get('Nome_Ativo') or '').strip()[:40], 'pct': round(f(r['Valor']) / tot * 100, 1)} for r in top]
        # vários CNPJs para o mesmo código (adaptação à Resolução 175): fica o de maior PL com dado mais recente
        old = out.get(ticker)
        if not old or (d['dataRef'], d['pl']) > (old['dataRef'], old['pl']):
            out[ticker] = d
    return out


# ---------------------------------------------------------------- Fiagro (CVM)

def indicadores_fiagro(meses=13):
    linhas = []
    ref = HOJE.replace(day=1)
    for i in range(meses + 3):
        m = (ref.year * 12 + ref.month - 1) - i
        a, mm = divmod(m, 12)
        arqs = csvs_do_zip(f'{CVM}/FIAGRO/DOC/INF_MENSAL/DADOS/inf_mensal_fiagro_{a}{mm + 1:02d}.zip', 1 if i < 2 else 3)
        linhas += next((v for k, v in arqs.items() if 'subclasse' not in k), [])
        if len({r['Data_Referencia'] for r in linhas}) >= meses:
            break
    por = ultima_versao(linhas, 'CNPJ_Classe')
    out = {}
    for cnpj, cs in por.items():
        c = cs[-1]
        isin = c.get('Codigo_ISIN') or ''
        if not re.fullmatch(r'BR[A-Z]{4}CTF\d{3}', isin):
            continue
        vp, pl = f(c.get('Valor_Patrimonial_Cotas')), f(c.get('Patrimonio_Liquido'))
        if not vp or not pl or pl <= 0:
            continue
        ult12 = cs[-12:]
        cotas, cotas_12 = f(c.get('Cotas_Emitidas')), f(cs[0].get('Cotas_Emitidas'))
        credito = sum(f(c.get(k)) or 0 for k in ('CRA', 'CRI', 'Valor_Titulos_Credito', 'Titulos_Divida_Corporativa', 'LCA', 'Direitos_Creditorios_Agronegocio'))
        imoveis = f(c.get('Imoveis_Rurais')) or 0
        fundos = f(c.get('Cotas_Fundos_Investimento')) or 0
        total = f(c.get('Valor_Ativo')) or (credito + imoveis + fundos)
        vencer, vencidos = f(c.get('A_Vencer')) or 0, f(c.get('Vencidos')) or 0
        faixas = [('Ate30Dias', 0.5), ('31a60Dias', 1.5), ('61a90Dias', 2.5), ('91a120Dias', 3.5), ('121a180Dias', 5), ('181a360Dias', 9), ('361a720Dias', 18), ('721a1080Dias', 30), ('Acima1080_Dias', 54)]
        ps = [(f(c.get(f'A_Vencer_{k}')) or 0, m) for k, m in faixas]
        tot = sum(p for p, _ in ps)
        tx = [f(r.get('Percentual_Despesas_Taxa_Administracao')) or 0 for r in ult12]
        d = {
            'nome': (c.get('Nome_Classe') or '').strip(), 'cnpj': cnpj, 'tipoCvm': 'Fiagro',
            'gestao': None, 'administrador': (c.get('Nome_Administrador') or '').strip() or None, 'gestor': (c.get('Nome_Gestor') or '').strip() or None,
            'dataRef': c['Data_Referencia'], 'vpCota': vp, 'pl': pl, 'cotas': cotas, 'cotistas': f(c.get('Numero_Cotistas')),
            'taxaAdm12m': round(sum(tx) * (100 if all(x < 0.05 for x in tx) else 1), 3),
            'dyMes': [round((f(r.get('Dividend_Yield_Mes')) or 0) * 100, 3) for r in ult12],
            'amortizacao12m': round(sum(f(r.get('Percentual_Amortizacao_Cotas_Mes')) or 0 for r in ult12) * 100, 3),
            'rentPatrimonial12m': round((math.prod(1 + (f(r.get('Rentabilidade_Patrimonial_Mes')) or 0) for r in ult12) - 1) * 100, 2),
            'vpHist': [[r['Data_Referencia'][:7], f(r.get('Valor_Patrimonial_Cotas'))] for r in cs[-25:]],
            'emissao12m': round((cotas / cotas_12 - 1) * 100, 2) if cotas and cotas_12 else None,
            'tipo': 'papel' if total and credito / total >= 0.5 else 'tijolo' if total and imoveis / total >= 0.5 else 'hibrido',
            'composicao': {'credito': round(credito / total, 4) if total else None, 'imoveis': round(imoveis / total, 4) if total else None, 'fii': round(fundos / total, 4) if total else None},
        }
        if tot > 0:
            d['duration'] = round(sum(p * m for p, m in ps) / tot / 12, 1)  # prazo médio dos créditos, em anos
        if vencer + vencidos > 0:
            d['inadimplenciaCredito'] = round(vencidos / (vencer + vencidos) * 100, 2)
        t = isin[2:6] + '11'
        if t not in out or d['pl'] > out[t]['pl']:
            out[t] = d
    return out


# ---------------------------------------------------------------- liquidez (B3, COTAHIST)

def liquidez_b3(meses=3):
    """Volume financeiro médio por pregão nos últimos meses fechados, pelo arquivo oficial de cotações históricas da B3."""
    vol, dias, usados = defaultdict(float), set(), []
    ref = HOJE.replace(day=1)
    for i in range(1, meses + 1):
        m = (ref.year * 12 + ref.month - 1) - i
        a, mm = divmod(m, 12)
        b = baixar(f'https://bvmf.bmfbovespa.com.br/InstDados/SerHist/COTAHIST_M{mm + 1:02d}{a}.ZIP', tentativas=2, timeout=300)
        if not b:
            continue
        usados.append(f'{mm + 1:02d}/{a}')
        z = zipfile.ZipFile(io.BytesIO(b))
        for linha in z.read(z.namelist()[0]).decode('latin1').splitlines():
            if not linha.startswith('01') or linha[24:27] != '010':  # só mercado à vista
                continue
            cod = linha[12:24].strip()
            if not re.fullmatch(r'[A-Z]{4}11', cod):
                continue
            dias.add(linha[2:10])
            vol[cod] += int(linha[170:188]) / 100
    if not dias:
        return {}, None
    n = len(dias)
    return {t: round(v / n) for t, v in vol.items()}, f"B3, cotações históricas ({', '.join(sorted(usados))}), {n} pregões"


# ---------------------------------------------------------------- macro

def bcb(serie, n):
    """SGS do Banco Central. A rota /ultimos/ costuma dar 503; a consulta por período é o plano B."""
    urls = [f'https://api.bcb.gov.br/dados/serie/bcdata.sgs.{serie}/dados/ultimos/{n}?formato=json',
            f"https://api.bcb.gov.br/dados/serie/bcdata.sgs.{serie}/dados?formato=json&dataInicial={(HOJE - datetime.timedelta(days=430)).strftime('%d/%m/%Y')}&dataFinal={HOJE.strftime('%d/%m/%Y')}"]
    for u in urls:
        b = baixar(u, tentativas=4, timeout=60)
        try:
            v = json.loads(b) if b else []
            if isinstance(v, list) and v:
                return v[-n:]
        except Exception:
            pass
    print(f'aviso: BCB série {serie} indisponível', file=sys.stderr)
    return []


def acumulado(vs):
    return round((math.prod(1 + f(v['valor']) / 100 for v in vs) - 1) * 100, 2) if vs else None


def macro():
    m = {'geradoEm': datetime.datetime.now(datetime.timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ'), 'fontes': {}}
    for serie, nome in ((432, 'meta Selic'), (1178, 'Selic diária anualizada'), (4189, 'Selic acumulada no mês, anualizada')):
        s = bcb(serie, 1)
        if s:
            m['selic'] = f(s[-1]['valor'])
            m['fontes']['selic'] = f"BCB SGS {serie} ({nome}) em {s[-1]['data']}"
            break
    for nome, serie in (('ipca12m', 433), ('igpm12m', 189)):
        v = bcb(serie, 12)
        if len(v) == 12:
            m[nome] = acumulado(v)
            m['fontes'][nome] = f"BCB SGS {serie}, {v[0]['data'][3:]} a {v[-1]['data'][3:]}"
    b = baixar("https://olinda.bcb.gov.br/olinda/servico/Expectativas/versao/v1/odata/ExpectativasMercadoInflacao12Meses?$top=1&$filter=Indicador%20eq%20'IPCA'%20and%20Suavizada%20eq%20'S'%20and%20baseCalculo%20eq%200&$orderby=Data%20desc&$format=json", timeout=60)
    try:
        v = (json.loads(b).get('value') or []) if b else []
    except Exception:
        v = []
    if v:
        m['focusIpca12m'] = v[0]['Mediana']
        m['fontes']['focusIpca12m'] = f"Focus (BCB), mediana de {v[0]['Data']}"
    b = baixar('https://www.tesourotransparente.gov.br/ckan/dataset/df56aa42-484a-4a59-8184-7676580c81e3/resource/796d2059-14e9-44e3-80c9-2d9e30b405c1/download/PrecoTaxaTesouroDireto.csv', timeout=300)
    if b:
        linhas = list(csv.DictReader(io.StringIO(b.decode('latin1')), delimiter=';'))
        dt = lambda s: datetime.datetime.strptime(s, '%d/%m/%Y').date()
        base = max(dt(r['Data Base']) for r in linhas)
        hoje = [r for r in linhas if dt(r['Data Base']) == base]
        m['tesouro'] = sorted(({'tipo': r['Tipo Titulo'], 'vencimento': dt(r['Data Vencimento']).isoformat(), 'taxaVenda': f(r['Taxa Venda Manha']),
                                'taxaCompra': f(r['Taxa Compra Manha']), 'puVenda': f(r['PU Venda Manha'])} for r in hoje), key=lambda x: (x['tipo'], x['vencimento']))
        m['fontes']['tesouro'] = f"Tesouro Transparente, {base.isoformat()}"
        for ano, nome in ((2029, 'ntnb2029'), (2035, 'ntnb2035')):
            t = next((x for x in m['tesouro'] if x['tipo'] == 'Tesouro IPCA+' and x['vencimento'].startswith(str(ano))), None)
            if t:
                m[nome] = t['taxaVenda']
    return m


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--so', help='lista de raízes para teste, ex.: KNCR,XPML')
    ap.add_argument('--saida', default='dados')
    a = ap.parse_args()
    ano = HOJE.year
    anos = [ano - 1, ano]
    mensal, trim = ler_fii(anos)
    fiis = indicadores_fii(mensal, trim)
    print(f'{len(fiis)} FIIs', file=sys.stderr)
    try:
        fiag = indicadores_fiagro()
        print(f'{len(fiag)} Fiagros', file=sys.stderr)
        for t, d in fiag.items():  # fundo que virou Fiagro: fica o informe mais recente
            if t not in fiis or d['dataRef'] > fiis[t]['dataRef']:
                fiis[t] = d
    except Exception as e:
        print(f'aviso: Fiagro: {e}', file=sys.stderr)
    try:  # preço das emissões (B3), vindo do proventos.py
        em = json.load(open(os.path.join(a.saida, 'proventos.json'), encoding='utf-8')).get('emissoes', {})
        for t, evs in em.items():
            if t in fiis:
                fiis[t]['emissoes'] = evs[:6]
    except Exception as e:
        print(f'aviso: sem emissões da B3 ({e})', file=sys.stderr)
    try:
        liq, fonte_liq = liquidez_b3()
        for t, v in liq.items():
            if t in fiis:
                fiis[t]['liquidez'] = v
        print(f'liquidez de {len(liq)} códigos ({fonte_liq})', file=sys.stderr)
    except Exception as e:
        fonte_liq = None
        print(f'aviso: liquidez B3: {e}', file=sys.stderr)
    if a.so:
        so = {r + '11' for r in a.so.upper().split(',')}
        fiis = {t: v for t, v in fiis.items() if t in so}
    if len(fiis) < (1 if a.so else 200):
        sys.exit('poucos FIIs lidos da CVM; arquivo anterior mantido')
    os.makedirs(a.saida, exist_ok=True)
    with open(os.path.join(a.saida, 'fiis.json'), 'w', encoding='utf-8') as fp:
        json.dump({'geradoEm': datetime.datetime.now(datetime.timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ'),
                   'fonte': 'CVM (informes mensal e trimestral de FII e mensal de Fiagro) e B3 (emissões e liquidez)', 'fonteLiquidez': fonte_liq, 'fiis': fiis},
                  fp, ensure_ascii=False, separators=(',', ':'))
    m = macro()
    try:  # o que falhar hoje fica com o valor da semana anterior (com a fonte antiga)
        ant = json.load(open(os.path.join(a.saida, 'macro.json'), encoding='utf-8'))
        for k, v in ant.items():
            if k not in m:
                m[k] = v
                if k in ant.get('fontes', {}):
                    m['fontes'][k] = ant['fontes'][k] + ' (semana anterior)'
    except Exception:
        pass
    if m.get('ntnb2035') or m.get('selic'):
        with open(os.path.join(a.saida, 'macro.json'), 'w', encoding='utf-8') as fp:
            json.dump(m, fp, ensure_ascii=False, separators=(',', ':'))
    else:
        print('aviso: macro não atualizado', file=sys.stderr)
    print(f'{len(fiis)} fundos em fiis.json; macro: {", ".join(k for k in m if k not in ("fontes", "tesouro", "geradoEm"))}', file=sys.stderr)


if __name__ == '__main__':
    main()
