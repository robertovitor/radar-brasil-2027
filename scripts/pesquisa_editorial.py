#!/usr/bin/env python3
import html, json, os, pathlib, re, time, urllib.error, urllib.parse, urllib.request, xml.etree.ElementTree as ET
from datetime import datetime, timezone, timedelta
from email.utils import parsedate_to_datetime

ROOT = pathlib.Path(__file__).resolve().parents[1]
INBOX = ROOT / 'editorial' / 'inbox.json'
STATUS = ROOT / 'editorial' / 'pesquisa-status.json'
BASE = 'appB3SvKrUP82i5V7'
TABLE_EVENTS = 'tblf6qaCTZmKo48m2'
TABLE_NEWS = 'tbl0iuH4F5Hog8gDD'
BRT = timezone(timedelta(hours=-3))
TOKEN = '' if os.environ.get('RADAR_PUBLIC_ONLY') == '1' else os.environ.get('AIRTABLE_TOKEN','').strip()
UA = 'RadarBrasil2027/1.2 (+https://www.radarcopafeminina2027.com.br/)'

TRUSTED_DOMAINS = (
    'fifa.com','inside.fifa.com','cbf.com.br','gov.br','planalto.gov.br','camara.leg.br','senado.leg.br',
    'agenciabrasil.ebc.com.br','ge.globo.com','globoesporte.globo.com','espn.com.br','cnnbrasil.com.br','uol.com.br',
    'folha.uol.com.br','estadao.com.br','oglobo.globo.com','valor.globo.com','exame.com','lance.com.br','terra.com.br',
    'prefeitura.poa.br','saopaulo.sp.gov.br','prefeitura.sp.gov.br','rio.rj.gov.br','salvador.ba.gov.br','fortaleza.ce.gov.br',
    'recife.pe.gov.br','belohorizonte.mg.gov.br','brasilia.df.gov.br','goias.gov.br','bahia.ba.gov.br','ceara.gov.br',
    'pernambuco.gov.br','mg.gov.br','rs.gov.br','rj.gov.br','es.gov.br','sc.gov.br','pr.gov.br','sp.gov.br',
    'jornaldaparaiba.com.br','esbrasil.com.br','trivela.com.br','poder360.com.br',
    'forbes.com.br','brasildefato.com.br','tmc.com.br','diariodoturismo.com.br',
    'folhadoestado.com.br','opiniaoce.com.br','bpmoney.com.br','sportbuzz.com.br',
)

PUBLIC_QUERIES = [
  '"Copa do Mundo Feminina 2027" Brasil',
  '"Copa Feminina 2027" Brasil',
  '"Mundial Feminino 2027" Brasil',
  '"Seleção Brasileira feminina" convocação OR lesão OR transferência OR prêmio OR entrevista',
  '"convocação" "Seleção Brasileira Feminina"',
  '"Arthur Elias" convocação "Seleção Feminina"',
  '"lista de convocadas" "Seleção Feminina"',
  '"convocadas" "amistosos" "Seleção Brasileira feminina"',
  '"Seleção Brasileira feminina" Mundial 2027',
  '"Copa Feminina 2027" estádio OR arena OR infraestrutura',
  '"Copa Feminina 2027" mobilidade OR transporte OR aeroporto',
  '"Copa Feminina 2027" turismo OR hotelaria OR hospitalidade',
  '"Copa Feminina 2027" voluntariado OR voluntários',
  '"Copa Feminina 2027" ingressos OR bilhetes',
  '"Copa Feminina 2027" patrocinador OR marca OR ativação',
  '"Copa Feminina 2027" fan zone OR fan festival OR torcida',
  '"Copa Feminina 2027" cidade-sede OR cidades-sede',
  '"Copa Feminina 2027" workshop OR seminário OR congresso OR palestra OR feira OR encontro',
  '"futebol feminino" evento Brasil 2026 cidades-sede',
  '"futebol feminino" 2027 Brasil FIFA'
]

EXCLUDE_BASE = ('sub-15','sub 15','sub-17','sub 17','sub-20','sub 20','sub-23','sub 23','seleção de base','selecao de base','categoria de base')
RELEVANT_TERMS = (
    'copa feminina','copa do mundo feminina','copa do mundo fifa feminina','mundial feminino','futebol feminino','selecao brasileira feminina',
    'seleção brasileira feminina','fifa 2027','2027'
)


def now(): return datetime.now(BRT)
def iso(dt=None): return (dt or now()).isoformat(timespec='seconds')
def load(path, default):
    try: return json.loads(path.read_text(encoding='utf-8'))
    except Exception: return default

def dump(path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2)+'\n', encoding='utf-8')

def norm(v):
    return re.sub(r'\s+',' ', re.sub(r'[^a-z0-9à-ÿ]+',' ', str(v or '').casefold())).strip()

def urlnorm(v):
    s=str(v or '').strip().casefold().replace('https://','').replace('http://','')
    return s.removeprefix('www.').rstrip('/')

def request_bytes(url, headers=None, timeout=25):
    h={'User-Agent':UA}
    if headers: h.update(headers)
    req=urllib.request.Request(url,headers=h)
    host=(urllib.parse.urlparse(url).hostname or '').casefold()
    # O GDELT já possui retry próprio em gdelt_candidates(); evita retries
    # aninhados. Para as demais fontes públicas, respeita Retry-After e aplica
    # até duas novas tentativas somente em HTTP 429.
    max_attempts=1 if host.endswith('gdeltproject.org') else 3
    for attempt in range(max_attempts):
        try:
            with urllib.request.urlopen(req,timeout=timeout) as r:
                return r.read(), r.geturl(), dict(r.headers)
        except urllib.error.HTTPError as exc:
            if exc.code != 429 or attempt >= max_attempts-1:
                raise
            retry_after=str(exc.headers.get('Retry-After','')).strip()
            wait=None
            if retry_after:
                try:
                    wait=max(1.0,float(retry_after))
                except ValueError:
                    try:
                        wait=max(1.0,(parsedate_to_datetime(retry_after)-datetime.now(timezone.utc)).total_seconds())
                    except Exception:
                        wait=None
            if wait is None:
                wait=5*(2**attempt)
            wait=min(wait,30)
            print(f'http_429_retry=1|host={host}|attempt={attempt+1}|wait_seconds={int(wait)}')
            time.sleep(wait)
    raise RuntimeError('HTTP 429 retries exhausted')

def request_json(url, method='GET', payload=None):
    host = (urllib.parse.urlparse(url).hostname or '').casefold()
    if host == 'airtable.com' or host.endswith('.airtable.com'):
        _require_airtable_allowed()
    headers={'User-Agent':UA}
    if TOKEN: headers['Authorization']=f'Bearer {TOKEN}'
    data=None
    if payload is not None:
        headers['Content-Type']='application/json'
        data=json.dumps(payload).encode('utf-8')
    req=urllib.request.Request(url,data=data,headers=headers,method=method)
    with urllib.request.urlopen(req,timeout=30) as r:
        return json.loads(r.read().decode('utf-8'))

def _require_airtable_allowed():
    if os.environ.get("RADAR_PUBLIC_ONLY", "") == "1":
        raise RuntimeError("Airtable bloqueado no modo de pesquisa publica")
    if os.environ.get("RADAR_AIRTABLE_ALLOW", "") != "1":
        raise RuntimeError("Airtable suspenso por emergencia de consumo (2026-10-09)")

def airtable_read(table_id):
    _require_airtable_allowed()
    # Exatamente uma leitura por tabela. Nenhuma auditoria faz leitura adicional.
    url=f'https://api.airtable.com/v0/{BASE}/{table_id}?pageSize=100'
    obj=request_json(url)
    if obj.get('offset'):
        raise RuntimeError('Tabela Airtable excede 100 registros; abortado para preservar limite de exatamente 2 leituras.')
    return obj.get('records',[])

def airtable_patch(table_id, record_id, fields):
    _require_airtable_allowed()
    if not fields: return
    url=f'https://api.airtable.com/v0/{BASE}/{table_id}/{record_id}'
    request_json(url,'PATCH',{'fields':fields})

def first(fields,*names):
    for n in names:
        if fields.get(n) not in (None,''): return fields.get(n)
    return ''

def processable(fields):
    st=norm(first(fields,'Status','status'))
    return st in ('','pendente','em verificacao','em verificação','aprovado')

def pending_enrichment_reason(fields, kind):
    """Retorna motivo apenas para entrada humana estruturalmente incompleta.

    Não transforma falha editorial real em pendência: se título/link/data mínimos já
    estão presentes e a validação rejeitou fonte, relevância, duplicidade ou frescor,
    o chamador mantém a rejeição normal.
    """
    title=str(first(fields,'Título','Titulo','Título da notícia','Titulo da noticia','Título ou assunto','Nome','Evento','Evento sugerido')).strip()
    desc=str(first(fields,'Descrição','Descricao','Resumo','Observações','Observacoes')).strip()
    link=str(first(fields,'Link','URL','Link da notícia','Link da noticia','Fonte ou link')).strip()
    source=str(first(fields,'Fonte','Veículo','Veiculo','Origem')).strip()

    if kind=='eventos':
        # Entrada tolerante: texto descritivo + alguma referência de fonte.
        if not ((title or desc) and (link or source)):
            return ''
        raw_date=str(first(fields,'Data informada','Data','Data do evento','Data do Evento')).strip()
        missing=[]
        if not title: missing.append('título estruturado')
        if not link: missing.append('link verificável')
        if not raw_date: missing.append('data do evento')
        if missing:
            return 'PENDENTE_ENRIQUECIMENTO: falta ' + ', '.join(missing) + '.'
        return ''

    if kind=='noticias':
        # Entrada tolerante: link sozinho OU texto/título + fonte.
        if not (link or ((title or desc) and source)):
            return ''
        missing=[]
        if not title: missing.append('título estruturado')
        if not link: missing.append('link verificável')
        if missing:
            return 'PENDENTE_ENRIQUECIMENTO: falta ' + ', '.join(missing) + '.'
    return ''

def existing_keys():
    keys=set()
    for path in (ROOT/'dados.json', ROOT/'noticias.json', INBOX):
        obj=load(path, [] if path.name!='inbox.json' else {'eventos':[],'noticias':[]})
        items=obj if isinstance(obj,list) else obj.get('eventos',[])+obj.get('noticias',[])
        for x in items:
            if isinstance(x,dict):
                if x.get('Link'): keys.add('u:'+urlnorm(x.get('Link')))
                if x.get('Titulo'): keys.add('t:'+norm(x.get('Titulo')))
                if x.get('ID'): keys.add('i:'+str(x.get('ID')).strip().casefold())
    return keys

def normalize_event_time(value):
    raw=str(value or '').strip().casefold()
    if not raw:
        return ''
    m=re.fullmatch(r'([01]?\d|2[0-3])(?:\s*[:h]\s*([0-5]\d))?\s*(?:h|horas?)?', raw)
    if not m:
        return ''
    hour=int(m.group(1)); minute=int(m.group(2) or 0)
    return f'{hour:02d}:{minute:02d}'

def candidate_from_record(record, kind):
    f=record.get('fields',{})
    title=str(first(f,'Título','Titulo','Título da notícia','Titulo da noticia','Título ou assunto','Nome','Evento','Evento sugerido')).strip()
    link=str(first(f,'Link','URL','Fonte','Link da notícia','Link da noticia','Fonte ou link')).strip()
    if not title or not link: return None
    if kind=='noticias':
        date=str(first(f,'Data','Data da notícia','Data da noticia')).strip()[:10] or str(record.get('createdTime',''))[:10] or now().date().isoformat()
        return {'Data':date,'DataBR':datetime.strptime(date,'%Y-%m-%d').strftime('%d/%m/%Y') if re.fullmatch(r'\d{4}-\d{2}-\d{2}',date) else '',
                'Titulo':title,'Tema':str(first(f,'Tema','Categoria')).strip() or 'Copa Feminina 2027',
                'CidadeUF':str(first(f,'Cidade/UF','CidadeUF','Cidade','Local')).strip() or 'Brasil',
                'Veiculo':str(first(f,'Veículo','Veiculo','Fonte')).strip() or urllib.parse.urlparse(link).netloc,
                'Link':link,'Sentimento':'Neutro','Impacto':str(first(f,'Impacto')).strip() or 'Médio',
                'Resumo':str(first(f,'Resumo','Descrição','Descricao','Observações','Observacoes')).strip()[:1200]}
    raw_date=str(first(f,'Data informada','Data','Data do evento')).strip()
    date=''
    for fmt in ('%d/%m/%Y','%Y-%m-%d'):
        try:
            date=datetime.strptime(raw_date[:10],fmt).strftime('%Y-%m-%d')
            break
        except ValueError:
            pass
    if not date: return None
    city=str(first(f,'Cidade','Cidade informada')).strip(); uf=str(first(f,'UF')).strip()
    item={'ID':str(first(f,'ID')).strip() or f"SUG-{record.get('id','')}", 'Titulo':title,'Status':'Planejado','Data':date,
          'DataBR':datetime.strptime(date,'%Y-%m-%d').strftime('%d/%m/%Y'),'UF':uf,'Cidade':city,
          'Categoria':str(first(f,'Categoria')).strip() or 'Evento','Organizador':str(first(f,'Organizador')).strip(),
          'Publico':0,'Patrocinador':str(first(f,'Patrocinador')).strip(),'Local':str(first(f,'Local')).strip(),
          'Latitude':None,'Longitude':None,'Link':link,'Observacoes':str(first(f,'Observações','Observacoes','Resumo','Descrição','Descricao')).strip()[:1200],
          'Mes':'','Ano':int(date[:4]),'Regiao':''}
    hora=normalize_event_time(first(f,'Hora','Horário','Horario','Hora do evento'))
    hora_fim=normalize_event_time(first(f,'Hora fim','HoraFim','Horário final','Horario final'))
    if hora:
        item['Hora']=hora
        if hora_fim:
            item['HoraFim']=hora_fim
        item['FusoHorario']=str(first(f,'Fuso horário','FusoHorario','Timezone')).strip() or 'America/Sao_Paulo'
    return item

def trusted_url(url):
    host=urllib.parse.urlparse(url).netloc.casefold().removeprefix('www.')
    return any(host==d or host.endswith('.'+d) for d in TRUSTED_DOMAINS)

# A expressão "Copa do Mundo feminina" também aparece em outras modalidades.
# Rejeitar apenas quando o TÍTULO identificar explicitamente outra modalidade,
# sem indicar contexto de futebol; evita falsos positivos em matérias comparativas.
OTHER_SPORT_TITLE = re.compile(
    r'\\b(?:v[oô]lei|voleibol|volleyball|basquete|basketball|'
    r'handebol|handball|futsal|v[oô]lei de praia|beach volleyball|'
    r'gin[aá]stica|nata[cç][aã]o)\\b', re.I)
FOOTBALL_TITLE_CONTEXT = re.compile(r'\\b(?:futebol|football|soccer|fifa|cbf)\\b', re.I)

def article_is_relevant(title, text=''):
    if OTHER_SPORT_TITLE.search(str(title or '')) and not FOOTBALL_TITLE_CONTEXT.search(str(title or '')):
        return False
    blob=norm(f'{title} {text}')
    if any(norm(x) in blob for x in EXCLUDE_BASE): return False
    return any(norm(x) in blob for x in RELEVANT_TERMS)

def clean_html_text(raw):
    raw=re.sub(r'<script\b[^>]*>.*?</script>',' ',raw,flags=re.I|re.S)
    raw=re.sub(r'<style\b[^>]*>.*?</style>',' ',raw,flags=re.I|re.S)
    raw=re.sub(r'<[^>]+>',' ',raw)
    return re.sub(r'\s+',' ',html.unescape(raw)).strip()

def fetch_article_excerpt(url):
    try:
        data,final_url,headers=request_bytes(url,timeout=20)
        ctype=str(headers.get('Content-Type','')).casefold()
        if 'text/html' not in ctype and 'application/xhtml' not in ctype: return '',final_url
        raw=data[:700000].decode('utf-8','ignore')
        return clean_html_text(raw)[:7000], final_url
    except Exception:
        return '',url

def rss_candidates():
    out=[]; seen=set()
    for q in PUBLIC_QUERIES:
        url='https://news.google.com/rss/search?'+urllib.parse.urlencode({'q':q,'hl':'pt-BR','gl':'BR','ceid':'BR:pt-419'})
        try:
            data,_,_=request_bytes(url,timeout=20)
            root=ET.fromstring(data)
            for item in root.findall('.//item')[:15]:
                title=(item.findtext('title') or '').strip(); link=(item.findtext('link') or '').strip(); pub=(item.findtext('pubDate') or '').strip()
                source_el=item.find('source'); source=(source_el.text or '').strip() if source_el is not None else ''
                if not title or not link or not article_is_relevant(title): continue
                k=norm(title)
                if k in seen: continue
                seen.add(k); out.append({'title':title,'url':link,'pub':pub,'source':source,'origin':'google-news'})
        except Exception as e:
            print(f'rss_warning={type(e).__name__}:{e}')
    return out

def gdelt_candidates():
    """Uma consulta temática combinada por ciclo, com retry progressivo e métricas.

    O endpoint DOC do GDELT limita rajadas. A implementação anterior fazia cinco
    chamadas por execução; como o workflow roda de hora em hora, isso multiplicava
    a chance de HTTP 429. Agora consolidamos os eixos em uma única consulta.
    """
    out=[]; seen=set()
    queries=[
        '"Copa Feminina 2027" OR "Copa do Mundo Feminina 2027"',
        '"Seleção Brasileira feminina"',
        '"futebol feminino" Brasil 2027',
        '"convocação" "Seleção Brasileira Feminina"',
        '"Arthur Elias" convocação "Seleção Feminina"',
    ]
    q=' OR '.join(f'({term})' for term in queries)
    params={'query':q,'mode':'ArtList','maxrecords':'250','format':'json','sort':'HybridRel'}
    url='https://api.gdeltproject.org/api/v2/doc/doc?'+urllib.parse.urlencode(params)
    data=None
    for attempt in range(3):
        try:
            data,_,_=request_bytes(url,timeout=35)
            print(f'gdelt_request_success=1|attempt={attempt+1}|requests=1')
            break
        except urllib.error.HTTPError as exc:
            if exc.code != 429:
                print(f'gdelt_request_failed=1|http={exc.code}|attempt={attempt+1}')
                raise
            if attempt >= 2:
                # GDELT é fonte complementar: esgotar o limite não deve descartar
                # candidatos válidos já coletados do Google News/RSS neste ciclo.
                print('gdelt_degraded=1|reason=http_429_retries_exhausted|fallback=continue_without_gdelt')
                break
            retry_after=str(exc.headers.get('Retry-After','')).strip()
            wait=None
            if retry_after:
                try:
                    wait=max(1.0,float(retry_after))
                except ValueError:
                    try:
                        wait=max(1.0,(parsedate_to_datetime(retry_after)-datetime.now(timezone.utc)).total_seconds())
                    except Exception:
                        wait=None
            if wait is None:
                # Aumenta a janela entre tentativas para reduzir nova rajada no GDELT.
                wait=30*(2**attempt)
            wait=min(wait,90)
            print(f'gdelt_rate_limited_retry={attempt+1}|wait_seconds={int(wait)}|retry_after={bool(retry_after)}')
            time.sleep(wait)
        except Exception as exc:
            print(f'gdelt_request_failed=1|error={type(exc).__name__}|attempt={attempt+1}')
            if attempt >= 2:
                raise
            wait=30*(2**attempt)
            print(f'gdelt_retry={attempt+1}|wait_seconds={wait}')
            time.sleep(wait)
    if data is None:
        print('gdelt_results_resolved=0|reason=no_response')
        return out
    try:
        obj=json.loads(data.decode('utf-8','ignore'))
    except (ValueError,TypeError) as exc:
        print(f'gdelt_json_invalid={type(exc).__name__}')
        return out
    articles=obj.get('articles',[]) if isinstance(obj,dict) else []
    resolved=0
    for a in articles[:250]:
        title=str(a.get('title') or '').strip(); link=str(a.get('url') or '').strip()
        if not title or not link or not article_is_relevant(title): continue
        k=urlnorm(link) or norm(title)
        if k in seen: continue
        seen.add(k)
        out.append({'title':title,'url':link,'pub':str(a.get('seendate') or ''),
                    'source':str(a.get('domain') or ''),'origin':'gdelt'})
        resolved+=1
    print(f'gdelt_articles_received={len(articles)}|gdelt_results_resolved={resolved}|gdelt_requests=1')
    return out

def public_research(keys):
    raw=rss_candidates()+gdelt_candidates()
    dedup=[]; seen_titles=set(); seen_urls=set(); audit=[]
    for c in raw:
        tk=norm(c['title']); uk=urlnorm(c['url'])
        if tk in seen_titles or uk in seen_urls:
            audit.append({'origem':c.get('origin','pesquisa-publica'),'titulo':c.get('title',''),'fonte':c.get('source',''),'url':c.get('url',''),'decisao':'duplicado','motivo':'Duplicado dentro da própria coleta pública.'})
            continue
        seen_titles.add(tk); seen_urls.add(uk); dedup.append(c)

    approved=[]; rejected=0; duplicates=0
    for c in dedup:
        title=c['title']; link=c['url']
        base={'origem':c.get('origin','pesquisa-publica'),'titulo':title,'fonte':c.get('source',''),'url':link}
        if ('u:'+urlnorm(link)) in keys or ('t:'+norm(title)) in keys:
            duplicates+=1
            audit.append({**base,'decisao':'duplicado','motivo':'Já existe em dados.json, noticias.json ou editorial/inbox.json.'})
            continue
        # Resolve redirecionamentos antes de validar o domínio editorial.
        # Isso permite validar links do Google News/GDELT que apontam para a
        # matéria original, sem confiar no domínio agregador.
        try:
            _, resolved_url, _ = request_bytes(link, timeout=20)
            resolved_host = (urllib.parse.urlparse(resolved_url).hostname or '').casefold()
            if resolved_host and resolved_host not in ('news.google.com', 'google.com', 'www.google.com'):
                link = resolved_url
                base['url_resolvida'] = link
        except Exception as e:
            base['falha_resolucao_url'] = type(e).__name__
        if not trusted_url(link):
            rejected+=1
            audit.append({**base,'decisao':'rejeitado','motivo':'Não foi possível resolver para uma URL editorial de domínio confiável.'})
            continue
        excerpt,final_url=fetch_article_excerpt(link)
        if final_url and final_url!=link and trusted_url(final_url): link=final_url
        if not excerpt:
            rejected+=1
            audit.append({**base,'url_final':link,'decisao':'rejeitado','motivo':'Não foi possível obter conteúdo textual suficiente da fonte.'})
            continue
        if not article_is_relevant(title,excerpt):
            rejected+=1
            audit.append({**base,'url_final':link,'decisao':'rejeitado','motivo':'Conteúdo sem relevância editorial suficiente ou relacionado a seleção de base.'})
            continue
        # A data do RSS é a data real da matéria (RFC 2822), não a data da coleta.
        # Nunca carimbar notícia antiga como publicada hoje quando o formato muda.
        pub_raw=str(c.get('pub','')).strip()
        published=None
        m=re.search(r'\b(20\d{2})(\d{2})(\d{2})\b', pub_raw)
        if m:
            try: published=datetime.strptime(''.join(m.groups()),'%Y%m%d').date()
            except ValueError: published=None
        if published is None:
            try:
                parsed=parsedate_to_datetime(pub_raw)
                if parsed.tzinfo is None: parsed=parsed.replace(tzinfo=timezone.utc)
                published=parsed.astimezone(BRT).date()
            except Exception:
                try: published=datetime.fromisoformat(pub_raw.replace('Z','+00:00')).astimezone(BRT).date()
                except Exception: published=None
        if published is None:
            rejected+=1
            audit.append({**base,'url_final':link,'decisao':'rejeitado','motivo':'Data de publicação ausente ou não verificável; não usar data da coleta.'})
            continue
        age=(now().date()-published).days
        if age < -1 or age > 30:
            rejected+=1
            audit.append({**base,'url_final':link,'decisao':'rejeitado','motivo':f'Notícia fora da janela de frescor (idade={age} dias).'})
            continue
        date=published.isoformat()
        item={'Data':date,'DataBR':published.strftime('%d/%m/%Y'),'Titulo':title,'Tema':'Copa Feminina 2027','CidadeUF':'Brasil','Veiculo':urllib.parse.urlparse(link).netloc.removeprefix('www.'),'Link':link,'Sentimento':'Neutro','Impacto':'Médio','Resumo':excerpt[:900]}
        approved.append(item)
        audit.append({**base,'url_final':link,'decisao':'aprovado','motivo':'Fonte confiável, conteúdo acessível, relevante e não duplicado.'})
        keys.add('u:'+urlnorm(link)); keys.add('t:'+norm(title))
    return len(dedup), approved, rejected, duplicates, audit

def main():
    started=now(); cycle=started.strftime('%Y%m%d-%H')
    status={'cycle_id':cycle,'started_at':iso(started),'completed_at':None,'stage':'started','executor':'github-actions-native','airtable_reads_total':0,'airtable_reads':[],'sugestoes_lidas':0,'sugestoes_noticias_lidas':0,'candidatos_publicos':0,'aprovados_novos':0,'pendentes_enriquecimento':0,'rejeitados':0,'duplicados':0,'inbox_itens_adicionados':0,'inbox_commit_needed':False,'auditoria':[],'observacoes_operacionais':''}
    public_only = os.environ.get('RADAR_PUBLIC_ONLY') == '1'
    status.update({'modo': 'publico_sem_airtable' if public_only else 'publico_e_sugestoes',
                   'sugestoes_airtable_suspensas': public_only})
    inbox=load(INBOX,{'eventos':[],'noticias':[]}); before=json.loads(json.dumps(inbox)); keys=existing_keys()
    try:
        ev=[]; nw=[]
        if not public_only:
            _require_airtable_allowed()
            if not TOKEN: raise RuntimeError('AIRTABLE_TOKEN ausente nos GitHub Actions Secrets')
            ev=airtable_read(TABLE_EVENTS); status['airtable_reads_total']+=1; status['airtable_reads'].append({'table':'Sugestões','reads':1})
            nw=airtable_read(TABLE_NEWS); status['airtable_reads_total']+=1; status['airtable_reads'].append({'table':'Sugestões de Notícias','reads':1})
        status['sugestoes_lidas']=len(ev); status['sugestoes_noticias_lidas']=len(nw)

        for table,records,kind,table_name in ((TABLE_EVENTS,ev,'eventos','Sugestões'),(TABLE_NEWS,nw,'noticias','Sugestões de Notícias')):
            for rec in records:
                f=rec.get('fields',{})
                if not processable(f): continue
                raw_title=str(first(f,'Título','Titulo','Título da notícia','Titulo da noticia','Nome','Evento','Evento sugerido')).strip()
                raw_link=str(first(f,'Link','URL','Fonte','Link da notícia','Link da noticia','Fonte ou link')).strip()
                audit_base={'origem':'airtable','tabela':table_name,'record_id':rec.get('id',''),'titulo':raw_title,'url':raw_link}
                cand=candidate_from_record(rec,kind)
                if not cand:
                    pending_reason=pending_enrichment_reason(f,kind)
                    if pending_reason:
                        status['pendentes_enriquecimento']+=1
                        status['auditoria'].append({**audit_base,'decisao':'pendente_enriquecimento','motivo':pending_reason})
                        # Evita escrita repetitiva: só atualiza Airtable quando o estado/motivo muda.
                        upd={}
                        current_status=norm(first(f,'Status','status'))
                        current_result=str(first(f,'Resultado da verificação','Resultado da verificacao')).strip()
                        if 'Status' in f and current_status not in ('pendente','em verificacao','em verificação'):
                            upd['Status']='Pendente'
                        if 'Resultado da verificação' in f and current_result!=pending_reason:
                            upd['Resultado da verificação']=pending_reason
                        if 'Última verificação' in f and upd:
                            upd['Última verificação']=iso()
                        if upd: airtable_patch(table,rec['id'],upd)
                        continue
                    status['rejeitados']+=1
                    status['auditoria'].append({**audit_base,'decisao':'rejeitado','motivo':'Registro não pôde ser aprovado após validação estrutural/editorial; não classificado como pendência de enriquecimento.'})
                    continue
                dup=('u:'+urlnorm(cand.get('Link'))) in keys or ('t:'+norm(cand.get('Titulo'))) in keys
                if dup:
                    status['duplicados']+=1
                    status['auditoria'].append({**audit_base,'decisao':'duplicado','motivo':'Já existe em dados.json, noticias.json ou editorial/inbox.json.'})
                    continue
                inbox.setdefault(kind,[]).append(cand); keys.add('u:'+urlnorm(cand.get('Link'))); keys.add('t:'+norm(cand.get('Titulo')))
                status['aprovados_novos']+=1
                status['auditoria'].append({**audit_base,'decisao':'aprovado','motivo':'Sugestão estruturada, válida e não duplicada; enfileirada para o Radar.'})
                upd={}
                if 'Status' in f: upd['Status']='Aprovado'
                if 'Resultado da verificação' in f: upd['Resultado da verificação']='Aprovado pela pesquisa editorial nativa; enfileirado para o Radar.'
                if 'Última verificação' in f: upd['Última verificação']=iso()
                if upd: airtable_patch(table,rec['id'],upd)

        public_count, public_approved, public_rejected, public_dup, public_audit = public_research(keys)
        status['candidatos_publicos']=public_count
        status['rejeitados']+=public_rejected
        status['duplicados']+=public_dup
        status['auditoria'].extend(public_audit)
        for cand in public_approved: inbox.setdefault('noticias',[]).append(cand)
        status['aprovados_novos']+=len(public_approved)

        status['inbox_itens_adicionados']=sum(len(inbox.get(k,[]))-len(before.get(k,[])) for k in ('eventos','noticias'))
        status['inbox_commit_needed']=inbox!=before
        if inbox!=before: dump(INBOX,inbox)
        status['stage']='completed'
        status['observacoes_operacionais']='Execução nativa GitHub. Exatamente duas leituras Airtable; pendências estruturais são reavaliadas com os mesmos registros já lidos, sem leitura Airtable adicional. Pesquisa pública ampliada em múltiplos eixos via Google News RSS + GDELT, com deduplicação, filtro anti-base, confiança de domínio, validação de conteúdo e trilha de auditoria gravada no pesquisa-status.json.'
        if public_only:
            status['observacoes_operacionais']='Pesquisa pública nativa, sem token e sem leituras ou escritas Airtable. Sugestões e enfileiramento de alertas permanecem suspensos. Mantidas validação editorial, extração de eventos, deduplicação e auditoria das fontes públicas.'
        code=0
    except Exception as e:
        status['stage']='failed'; status['observacoes_operacionais']=f'{type(e).__name__}: {e}'
        code=1
    status['completed_at']=iso(); dump(STATUS,status)
    print(json.dumps(status,ensure_ascii=False))
    return code

if __name__=='__main__':
    raise SystemExit(main())
