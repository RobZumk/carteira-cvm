#!/usr/bin/env python3
"""Gera dados/proventos.json com dividendos, JCP e rendimentos anunciados na B3 (dados públicos).

Fonte: páginas de empresas e fundos listados da B3 (sistemaswebb3-listados.b3.com.br), que trazem
para cada emissor os proventos em dinheiro com data-com, data de pagamento e valor por cota/ação.
Cobre todas as ações (códigos do arquivo da CVM) e todos os FIIs, Fiagros e ETFs com final 11
(lista de códigos da brapi). Guarda os últimos 3 anos e tudo o que ainda vai ser pago.

Uso: python scripts/proventos.py [--so LEVE,XPML]   (só biblioteca padrão)
"""
import argparse, base64, datetime, json, os, re, sys, time, urllib.request

B3 = 'https://sistemaswebb3-listados.b3.com.br'
HOJE = datetime.date.today()
CORTE = HOJE.replace(year=HOJE.year - 3)
# trecho do ISIN -> final do código de negociação
CLASSE = {'ACNOR': '3', 'ACNPR': '4', 'ACNPA': '5', 'ACNPB': '6', 'ACNPC': '7', 'ACNPD': '8', 'CDAM0': '11', 'UNT00': '11', 'CTF00': '11'}


def get(url, tentativas=3):
    for i in range(tentativas):
        try:
            req = urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0 (carteira-cvm)', 'Accept': 'application/json'})
            j = json.loads(urllib.request.urlopen(req, timeout=60).read().decode('utf-8') or 'null')
            return json.loads(j) if isinstance(j, str) else j  # a B3 às vezes devolve o JSON dentro de uma string
        except Exception as e:
            if i == tentativas - 1:
                print(f'aviso: {url[:90]}…: {e}', file=sys.stderr)
                return None
            time.sleep(3 * (i + 1))


def b64(d):
    return base64.b64encode(json.dumps(d, separators=(',', ':')).encode()).decode()


def data(s):
    try:
        return datetime.datetime.strptime(s.strip(), '%d/%m/%Y').date()
    except Exception:
        return None


def valor(s):
    try:
        return float(s.replace('.', '').replace(',', '.'))
    except Exception:
        return None


def raizes():
    """Códigos de 4 letras: ações pelo arquivo da CVM; fundos e units pelos códigos com final 11."""
    acoes, fundos = set(), set()
    try:
        cvm = json.load(open('dados/fundamentos.json', encoding='utf-8'))['empresas']
        acoes = {t[:4] for t in cvm}
    except Exception as e:
        print(f'aviso: sem dados/fundamentos.json ({e})', file=sys.stderr)
    lista = get('https://brapi.dev/api/available') or {}
    for t in lista.get('stocks', []):
        if re.fullmatch(r'[A-Z]{4}11', t) and t[:4] not in acoes:
            fundos.add(t[:4])
    return sorted(acoes), sorted(fundos)


EMISSOES = {}  # fundos: emissões de cotas (preço de subscrição), para comparar com o valor patrimonial


def eventos(raiz, fundo):
    if fundo:
        j = get(f'{B3}/fundsProxy/fundsCall/GetListedSupplementFunds/' + b64({'cnpj': '0', 'identifierFund': raiz, 'typeFund': 7}))
        bloco = j if isinstance(j, dict) else {}
    else:
        j = get(f'{B3}/listedCompaniesProxy/CompanyCall/GetListedSupplementCompany/' + b64({'issuingCompany': raiz, 'language': 'pt-br'}))
        bloco = j[0] if isinstance(j, list) and j else {}
    out = {}
    for ev in bloco.get('subscriptions') or [] if fundo else []:
        d, p = data(ev.get('subscriptionDate', '') or ev.get('lastDatePrior', '')), valor(ev.get('priceUnit', ''))
        if d and p and d >= CORTE:
            EMISSOES.setdefault(raiz + '11', []).append({'data': d.isoformat(), 'preco': round(p, 6), 'dataCom': (data(ev.get('lastDatePrior', '')) or d).isoformat()})
    for ev in bloco.get('cashDividends') or []:
        isin = ev.get('isinCode') or ev.get('assetIssued') or ''
        fim = CLASSE.get(isin[6:11])
        if not fim:
            continue  # recibos, direitos e outras classes
        pag, com = data(ev.get('paymentDate', '')), data(ev.get('lastDatePrior', ''))
        v = valor(ev.get('rate', ''))
        if v is None or (pag or com or HOJE) < CORTE:
            continue
        out.setdefault(raiz + fim, []).append({
            'tipo': (ev.get('label') or '').strip().title().replace('Jrs Cap Proprio', 'JCP'),
            'valor': round(v, 10),
            'dataCom': com.isoformat() if com else None,
            'pagamento': pag.isoformat() if pag else None,
            'referente': (ev.get('relatedTo') or '').strip() or None,
        })
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--so', help='lista de raízes para teste, ex.: LEVE,XPML')
    ap.add_argument('--saida', default='dados/proventos.json')
    ap.add_argument('--pausa', type=float, default=0.25)
    a = ap.parse_args()
    if a.so:
        so = a.so.upper().split(',')
        acoes, fundos = [r for r in so if not r.startswith('F:')], [r[2:] for r in so if r.startswith('F:')]
    else:
        acoes, fundos = raizes()
    print(f'{len(acoes)} empresas e {len(fundos)} fundos', file=sys.stderr)
    tudo = {}
    for i, (raiz, fundo) in enumerate([(r, False) for r in acoes] + [(r, True) for r in fundos]):
        for t, evs in eventos(raiz, fundo).items():
            tudo.setdefault(t, []).extend(evs)
        if i % 100 == 99:
            print(f'  {i + 1}…', file=sys.stderr)
        time.sleep(a.pausa)
    for t in tudo:  # sem duplicados, mais recente primeiro
        unicos = {(e['tipo'], e['valor'], e['dataCom'], e['pagamento']): e for e in tudo[t]}
        tudo[t] = sorted(unicos.values(), key=lambda e: e['pagamento'] or e['dataCom'] or '', reverse=True)
    if not tudo:
        sys.exit('nenhum provento lido: a B3 pode ter bloqueado ou mudado o formato; arquivo anterior mantido')
    os.makedirs(os.path.dirname(a.saida) or '.', exist_ok=True)
    with open(a.saida, 'w', encoding='utf-8') as f:
        json.dump({'geradoEm': datetime.datetime.now(datetime.timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ'),
                   'fonte': 'B3 - empresas e fundos listados (proventos em dinheiro)', 'proventos': tudo,
                   'emissoes': {t: sorted(v, key=lambda e: e['data'], reverse=True) for t, v in EMISSOES.items()}},
                  f, ensure_ascii=False, separators=(',', ':'))
    print(f'{len(tudo)} códigos com proventos em {a.saida}', file=sys.stderr)


if __name__ == '__main__':
    main()
