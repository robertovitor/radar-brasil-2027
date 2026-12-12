#!/usr/bin/env python3
"""Mescla inclusões editoriais, bloqueia duplicações do mesmo fato e enfileira novidades.

Barreira de segurança: notícias que chegam ao inbox também passam por frescor no Merge.
Isso impede que conteúdo antigo represado atravesse a etapa mesmo se tiver sido gerado
antes das proteções atuais da Pesquisa Editorial.
"""
import json, pathlib, re, unicodedata
from datetime import datetime, date
from difflib import SequenceMatcher

ROOT = pathlib.Path(__file__).resolve().parents[1]
INBOX = ROOT / 'editorial' / 'inbox.json'
IG_STATE = ROOT / 'instagram' / 'conteudo-conhecido.json'
NEWS_MAX_AGE_DAYS = 30

DROP_EVENT_IDS = {
    'evt-wifs-20260914',
    'evt-20260824-workshop-sede',
    'evt-7set2026-bsb',
}
DROP_NEWS_LINK_PARTS = {
    'vod.fifa.com/es/news/copa-mundial-femenina-brasil-2027-apertura-plazo-presentacion-solicitudes-programa-voluntariado',
    'futebolbaiano.com.br/2026/09/r-400-milhoes-e-novos-voos-bahia-se-prepara-para-receber-turistas-na-copa.html',
    'gov.br/esporte/pt-br/noticias/sancionada-lei-que-cria-condicoes-para-realizacao-da-copa-do-mundo-feminina-de-2027',
}
DROP_IG_KEYS = {
    'instagram:evento:evt-wifs-20260914',
    'instagram:evento:evt-20260824-workshop-sede',
    'instagram:evento:evt-7set2026-bsb',
    'instagram:noticia:https://vod.fifa.com/es/news/copa-mundial-femenina-brasil-2027-apertura-plazo-presentacion-solicitudes-programa-voluntariado',
    'instagram:noticia:https://futebolbaiano.com.br/2026/09/r-400-milhoes-e-novos-voos-bahia-se-prepara-para-receber-turistas-na-copa.html',
    'instagram:noticia:https://www.gov.br/esporte/pt-br/noticias/sancionada-lei-que-cria-condicoes-para-realizacao-da-copa-do-mundo-feminina-de-2027',
    'instagram:noticia:https://www.prefeitura.poa.br/secopa2027/noticias/pioneiras-da-dupla-gre-nal-se-reunem-com-secopa-para-alinhar-acoes-para-copa-do',
}
STOP = {
    'a','as','ao','aos','da','das','de','do','dos','e','em','na','nas','no','nos','o','os','para','por','com','um','uma',
    'copa','mundo','mundial','feminina','feminino','fifa','brasil','2027','2026','rumo','sobre','durante'
}


def load(path, default):
    return json.loads(path.read_text(encoding='utf-8')) if path.exists() else default


def norm(v):
    s = str(v or '').strip().casefold()
    s = ''.join(c for c in unicodedata.normalize('NFKD', s) if not unicodedata.combining(c))
    s = re.sub(r'[^a-z0-9]+', ' ', s)
    return ' '.join(s.split())


def key_norm(v):
    return ' '.join(str(v or '').strip().casefold().split())


def raw_id(v):
    return str(v or '').strip().casefold()


def url_norm(v):
    s = str(v or '').strip().casefold().replace('https://','').replace('http://','')
    if s.startswith('www.'):
        s = s[4:]
    return s.rstrip('/')


def tokens(v):
    return {t for t in norm(v).split() if len(t) > 2 and t not in STOP}


def jac(a,b):
    a,b=tokens(a),tokens(b)
    return len(a&b)/len(a|b) if a and b else 0.0


def seq(a,b):
    return SequenceMatcher(None,norm(a),norm(b)).ratio()


def parse_date(v):
    """Parser tolerante: aceita ISO e formatos brasileiros comuns sem adivinhar datas."""
    raw = str(v or '').strip()
    if not raw:
        return None
    raw = raw.split('T', 1)[0].strip()
    for fmt in ('%Y-%m-%d', '%d/%m/%Y', '%d-%m-%Y', '%d.%m.%Y'):
        try:
            return datetime.strptime(raw[:10], fmt).date()
        except Exception:
            pass
    m = re.search(r'\b(\d{1,2})[/-](\d{1,2})[/-](\d{4})\b', raw)
    if m:
        try:
            return date(int(m.group(3)), int(m.group(2)), int(m.group(1)))
        except ValueError:
            pass
    return None


def normalize_date_field(item):
    """Normaliza Data para ISO quando o valor puder ser interpretado com segurança."""
    parsed = parse_date(item.get('Data') or item.get('DataBR'))
    if parsed:
        item = dict(item)
        item['Data'] = parsed.isoformat()
        item.setdefault('DataBR', parsed.strftime('%d/%m/%Y'))
    return item


def event_ready(item):
    """Sugestão de evento entra com título e data identificável; local/horário podem ser enriquecidos depois."""
    if not str(item.get('Titulo') or item.get('Título') or '').strip():
        return False, 'titulo_ausente'
    if parse_date(item.get('Data') or item.get('DataBR')) is None:
        return False, 'data_pendente'
    return True, 'apto'


def news_ready(item):
    if str(item.get('RevisaoEditorial') or '').strip():
        return False, 'revisao_editorial_pendente'
    if not str(item.get('Titulo') or item.get('Título') or '').strip():
        return False, 'titulo_ausente'
    if not (str(item.get('Link') or '').strip() or str(item.get('Veiculo') or item.get('Fonte') or '').strip()):
        return False, 'fonte_ou_link_ausente'
    if parse_date(item.get('Data') or item.get('DataBR')) is None:
        return False, 'data_pendente'
    return True, 'apto'


def news_is_fresh(item, today=None):
    """Fail-closed no Merge: data ausente/inválida, futura ou >30 dias não entra."""
    published = parse_date(item.get('Data'))
    if published is None:
        return False, 'data_ausente_ou_invalida'
    today = today or date.today()
    age = (today - published).days
    if age < -1:
        return False, f'data_futura:{published.isoformat()}'
    if age > NEWS_MAX_AGE_DAYS:
        return False, f'noticia_antiga:{age}d'
    return True, f'fresca:{age}d'


def date_gap(a,b):
    da,db=parse_date(a),parse_date(b)
    return abs((da-db).days) if da and db else 9999


def same_place(a,b,kind):
    if kind == 'eventos':
        pa = norm(f"{a.get('Cidade','')} {a.get('UF','')}")
        pb = norm(f"{b.get('Cidade','')} {b.get('UF','')}")
    else:
        pa = norm(a.get('CidadeUF'))
        pb = norm(b.get('CidadeUF'))
    return bool(pa and pb and pa == pb)


def legislative_progression(a,b):
    ta=norm(f"{a.get('Titulo','')} {a.get('Resumo','')}")
    tb=norm(f"{b.get('Titulo','')} {b.get('Resumo','')}")
    stages=('camara','senado','sancao','sancionado','presidencia','promulgacao','homologacao')
    sa={x for x in stages if x in ta}
    sb={x for x in stages if x in tb}
    return bool(sa and sb and sa != sb)


def semantic_fact_signature(item):
    text=norm(f"{item.get('Titulo','')} {str(item.get('Resumo',''))[:900]}")
    volunteer=('voluntar' in text)
    applications=('inscric' in text or 'candidat' in text)
    opening=any(term in text for term in (
        'abre inscric', 'abriu inscric', 'abertura das inscric', 'abertura oficial das inscric',
        'inscricoes abertas', 'candidaturas abertas', 'abre candidaturas', 'abriu candidaturas'
    ))
    if volunteer and applications and opening:
        return 'voluntariado:inscricoes-abertas:2027'
    return ''


def semantic_news_event(item):
    """Assinatura conservadora do acontecimento jornalistico, nao da manchete."""
    text=norm(f"{item.get('Titulo','')} {str(item.get('Resumo',''))[:900]}")
    # Uma mesma decisao da FIFA sobre a abertura da venda de ingressos para
    # a Copa 2027 pode render varias manchetes e veiculos no mesmo dia.
    # Agrupa apenas o anuncio da data de abertura; a abertura efetiva das vendas
    # e mudancas posteriores de fase continuam sendo fatos distintos.
    ticket=('ingresso' in text or 'ingressos' in text)
    sale=any(x in text for x in ('venda','vender','vendidos','comercializacao','custara','preco','precos','r 30'))
    opened=any(x in text for x in (
        'vendas abertas','venda aberta','ja estao a venda','ja estao disponiveis',
        'comecou a venda','comecam as vendas','iniciou a venda','ingressos disponiveis'
    ))
    announced=any(x in text for x in (
        'abre venda','abertura da venda','comeca a venda','comecara a venda',
        'comecarao as vendas','a partir de dezembro','em dezembro',
        'data anunciada','data e preco','preco para comecar','custarao','custara','a partir de r 30'
    ))
    if ticket and sale and opened:
        return 'copa-2027:ingressos:venda-aberta'
    if ticket and sale and announced:
        return 'copa-2027:ingressos:abertura-anunciada'
    # Convocacao da Selecao principal: ao vivo/onde assistir/lista/ausencias de uma
    # mesma convocacao sao o mesmo fato. A data ancora evita colapsar convocacoes
    # de janelas diferentes.
    senior=('selecao brasileira' in text and 'feminin' in text)
    callup=any(x in text for x in ('convocacao','convoca','convocad'))
    if senior and callup:
        d=parse_date(item.get('Data'))
        if d:
            return f"selecao-feminina:convocacao:{d.isoformat()}"
    return ''


def materially_distinct_news(a,b):
    """Excecoes que representam evolucao real do fato e devem sobreviver."""
    ta=norm(f"{a.get('Titulo','')} {a.get('Resumo','')}")
    tb=norm(f"{b.get('Titulo','')} {b.get('Resumo','')}")
    # Corte/substituicao posterior e lesao sao novos fatos, mesmo ligados a convocacao.
    evolution=('cortad','corte','substitu','desconvoc','lesao','lesion')
    ea={x for x in evolution if x in ta}; eb={x for x in evolution if x in tb}
    return bool(ea != eb and (ea or eb))


def duplicate_incoming(a,b,kind):
    if kind == 'eventos':
        # Eventos distintos nunca são colapsados só por ID/link/título.
        # Duplicidade exige simultaneamente a mesma data, o mesmo título
        # normalizado e a mesma cidade/UF. Assim, séries com o mesmo título
        # em datas ou cidades diferentes permanecem como eventos separados.
        same_date = date_gap(a.get('Data'),b.get('Data')) == 0
        same_title = bool(norm(a.get('Titulo')) and norm(a.get('Titulo')) == norm(b.get('Titulo')))
        return same_date and same_title and same_place(a,b,kind)
    if url_norm(a.get('Link')) and url_norm(a.get('Link')) == url_norm(b.get('Link')):
        return True
    if norm(a.get('Titulo')) == norm(b.get('Titulo')):
        return True
    if legislative_progression(a,b):
        return False
    sig_a=semantic_fact_signature(a); sig_b=semantic_fact_signature(b)
    if sig_a and sig_a == sig_b:
        return True
    news_a=semantic_news_event(a); news_b=semantic_news_event(b)
    if news_a and news_a == news_b and not materially_distinct_news(a,b):
        return True
    if date_gap(a.get('Data'),b.get('Data')) <= 2 and same_place(a,b,kind):
        return jac(a.get('Titulo'),b.get('Titulo')) >= 0.70 or seq(a.get('Titulo'),b.get('Titulo')) >= 0.86
    return False


def explicit_cleanup(events, news):
    ev_removed=[]; ev=[]
    for x in events:
        if raw_id(x.get('ID')) in DROP_EVENT_IDS: ev_removed.append(x)
        else: ev.append(x)
    nw_removed=[]; nw=[]; seen_urls=set()
    for x in news:
        u=url_norm(x.get('Link'))
        if any(url_norm(p) in u for p in DROP_NEWS_LINK_PARTS):
            nw_removed.append(x); continue
        if u and u in seen_urls:
            nw_removed.append(x); continue
        if u: seen_urls.add(u)
        nw.append(x)
    return ev,nw,ev_removed,nw_removed


def instagram_key(kind,item):
    if kind == 'eventos':
        ident=key_norm(item.get('ID') or item.get('Titulo'))
        return f'instagram:evento:{ident}' if ident else ''
    ident=key_norm(item.get('Link') or item.get('Titulo'))
    return f'instagram:noticia:{ident}' if ident else ''


def main():
    events=load(ROOT/'dados.json',[])
    news=load(ROOT/'noticias.json',[])
    state=load(IG_STATE,{'known':[],'pending_new':[]})
    original_events=list(events); original_news=list(news); original_state=json.loads(json.dumps(state))
    events,news,removed_events,removed_news=explicit_cleanup(events,news)
    # Saneamento do acervo existente: deduplica fatos iguais mesmo quando
    # foram cadastrados em dias próximos por veículos diferentes.
    news_semantic=[]; semantic_removed=[]
    for item in news:
        if any(duplicate_incoming(item,kept,'noticias') for kept in news_semantic):
            semantic_removed.append(item)
        else:
            news_semantic.append(item)
    news=news_semantic
    inbox=load(INBOX,{'eventos':[],'noticias':[]})

    fresh_events=[]; pending_events=[]; enriched_events=0
    for raw in inbox.get('eventos',[]):
        x=normalize_date_field(raw)
        ready, pending_reason = event_ready(x)
        if not ready:
            pending_events.append(x)
            print(f"evento_pendente_enriquecimento={pending_reason}|{x.get('Data','')}|{x.get('Titulo','')}")
            continue
        # A triagem já garantiu título, data e fonte na entrada da sugestão.
        # Não exigir cidade/horário; publicar como planejado e enriquecer depois.
        x.pop('RevisaoEditorial', None)
        if str(x.get('Status') or '').casefold().startswith('pendente'):
            x['Status'] = 'Planejado'
        merged=False
        for idx,y in enumerate(events):
            if not duplicate_incoming(x,y,'eventos'):
                continue
            updates={}
            for field in ('Hora','HoraFim','FusoHorario'):
                value=str(x.get(field) or '').strip()
                if value and not str(y.get(field) or '').strip():
                    updates[field]=value
            if updates:
                events[idx]={**y,**updates}
                enriched_events+=1
                print(f"evento_enriquecido_horario={events[idx].get('ID','')}|{updates.get('Hora','')}|{updates.get('FusoHorario','')}")
            merged=True
            break
        if merged:
            continue
        for idx,y in enumerate(fresh_events):
            if not duplicate_incoming(x,y,'eventos'):
                continue
            updates={}
            for field in ('Hora','HoraFim','FusoHorario'):
                value=str(x.get(field) or '').strip()
                if value and not str(y.get(field) or '').strip():
                    updates[field]=value
            if updates:
                fresh_events[idx]={**y,**updates}
            merged=True
            break
        if not merged:
            fresh_events.append(x)

    fresh_news=[]; stale_news=[]; pending_news=[]
    for raw in inbox.get('noticias',[]):
        x=normalize_date_field(raw)
        ready, pending_reason = news_ready(x)
        if not ready:
            pending_news.append(x)
            print(f"noticia_pendente_enriquecimento={pending_reason}|{x.get('Data','')}|{x.get('Titulo','')}")
            continue
        fresh, reason = news_is_fresh(x)
        if not fresh:
            stale_news.append((x, reason))
            print(f"noticia_descartada_frescor={reason}|{x.get('Data','')}|{x.get('Titulo','')}")
            continue
        if not any(duplicate_incoming(x,y,'noticias') for y in news+fresh_news):
            fresh_news.append(x)

    events.extend(fresh_events)
    news=fresh_news+news

    drop=set(DROP_IG_KEYS)
    drop |= {instagram_key('eventos',x) for x in removed_events}
    drop |= {instagram_key('noticias',x) for x in removed_news}
    drop.discard('')
    drop_norm={key_norm(d) for d in drop}
    known=[k for k in dict.fromkeys(state.get('known',[])) if key_norm(k) not in drop_norm]
    pending=[k for k in dict.fromkeys(state.get('pending_new',[])) if key_norm(k) not in drop_norm]

    for kind,items in (('eventos',events),('noticias',news)):
        for x in items:
            k=instagram_key(kind,x)
            if k and k not in known: known.append(k)
    for kind,items in (('eventos',fresh_events),('noticias',fresh_news)):
        for x in items:
            k=instagram_key(kind,x)
            if k and k not in pending: pending.append(k)
    state={'known':known,'pending_new':pending}

    if events != original_events:
        (ROOT/'dados.json').write_text(json.dumps(events,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    if news != original_news:
        (ROOT/'noticias.json').write_text(json.dumps(news,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    if state != original_state:
        IG_STATE.write_text(json.dumps(state,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    if inbox.get('eventos') or inbox.get('noticias'):
        # Itens incompletos não somem: ficam represados para enriquecimento na próxima rodada.
        INBOX.write_text(json.dumps({'eventos':pending_events,'noticias':pending_news},ensure_ascii=False,indent=2)+'\n',encoding='utf-8')

    duplicate_discarded=(len(inbox.get('eventos',[]))-len(fresh_events)-len(pending_events)) + (len(inbox.get('noticias',[]))-len(fresh_news)-len(stale_news)-len(pending_news))
    print(f'eventos_duplicados_removidos={len(removed_events)}')
    print(f'noticias_duplicadas_removidas={len(removed_news)+len(semantic_removed)}')
    print(f'noticias_duplicadas_semanticas_removidas={len(semantic_removed)}')
    print(f'eventos_incluidos={len(fresh_events)}')
    print(f'eventos_enriquecidos_com_horario={enriched_events}')
    print(f'noticias_incluidas={len(fresh_news)}')
    print(f'noticias_descartadas_por_frescor={len(stale_news)}')
    print(f'eventos_pendentes_enriquecimento={len(pending_events)}')
    print(f'noticias_pendentes_enriquecimento={len(pending_news)}')
    print(f'itens_descartados_como_duplicados={max(0,duplicate_discarded)}')
    print(f'chaves_instagram_removidas={len(drop)}')
    return 0

if __name__=='__main__':
    raise SystemExit(main())
