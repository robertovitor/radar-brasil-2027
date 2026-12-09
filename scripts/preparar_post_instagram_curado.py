#!/usr/bin/env python3
"""Prepara um post do Radar Brasil 2027 com gates obrigatórios de semântica visual e legibilidade."""
from __future__ import annotations
import datetime as dt, difflib, hashlib, html, io, json, pathlib, re, urllib.parse, urllib.request, unicodedata
from zoneinfo import ZoneInfo
from PIL import Image, ImageDraw, ImageFont
from publicar_instagram import same_topic as publisher_same_topic, is_english_opportunity_headline

try:
    from instagram_visual_policy import (
        load_policy as load_visual_policy,
        render_owned_art,
        visual_mode as policy_visual_mode,
    )
except Exception:
    render_owned_art = None
    def load_visual_policy():
        return {
            "enabled": False,
            "fallback_to_legacy": True,
            "opportunity_instagram_enabled": False,
            "types": {},
        }
    def policy_visual_mode(kind, policy=None):
        return "legacy"

ROOT='https://raw.githubusercontent.com/robertovitor/radar-brasil-2027/main/'
COMMONS_API='https://commons.wikimedia.org/w/api.php'
SAFE_LEFT=150
SAFE_RIGHT=930
SAFE_WIDTH=SAFE_RIGHT-SAFE_LEFT
MIN_TITLE_FONT=58
MAX_TITLE_LINES=4
# O executor pode registrar limites próprios para a arte textual de área ampliada.
TEXT_FALLBACK_MIN_TITLE_FONT=MIN_TITLE_FONT
TEXT_FALLBACK_MAX_TITLE_LINES=MAX_TITLE_LINES

def title_readability_ok(readable,font_size,line_count,*,text_fallback=False):
    min_font=TEXT_FALLBACK_MIN_TITLE_FONT if text_fallback else MIN_TITLE_FONT
    max_lines=TEXT_FALLBACK_MAX_TITLE_LINES if text_fallback else MAX_TITLE_LINES
    return bool(readable and font_size>=min_font and 0<line_count<=max_lines)

ALLOWED_LICENSE_MARKERS=(
    'cc by ', 'cc-by-', 'cc by-sa', 'cc-by-sa', 'cc0',
    'public domain', 'pd-', 'domínio público', 'dominio publico'
)
STOPWORDS={
    'a','o','as','os','de','da','do','das','dos','e','em','na','no','nas','nos','para','por','com','sem','um','uma',
    'copa','mundo','mundial','feminina','feminino','fifa','2027','brasil','brasileira','brasileiro','radar','noticia','evento'
}
DEDUP_STOPWORDS=STOPWORDS|{
    'sobre','ate','até','apos','após','seu','sua','seus','suas','que','como','mais','menos',
    'novo','nova','novos','novas','confirma','confirmam','prepara','preparam','destaca',
    'adequacao','adequacoes','adequação','adequações','evento','notícia','noticia'
}
MALE_BLOCKERS=(
    'cristiano ronaldo','neymar','lionel messi','copa da russia','russia 2018','world cup 2018',
    'selecao masculina','seleção masculina','men national team',"men's national team",
    "men's football",'men football',"men's soccer",'men soccer'
)
FEMALE_MARKERS=(
    'futebol feminino','women football','women soccer',"women's football", "women's soccer",
    'female football','female soccer','selecao feminina','seleção feminina','jogadora','jogadoras',
    'atleta feminina','atletas femininas','women national team',"women's national team"
)
POLITICAL_IMAGE_BLOCKERS=(
    'politico','político','politica partidaria','política partidária','partido politico','partido político',
    'presidente da republica','presidente da república','vice-presidente','senador','senadora',
    'deputado','deputada','ministro','ministra','governador','governadora','prefeito','prefeita',
    'parlamentar','congresso nacional','senado federal','camara dos deputados','câmara dos deputados',
    'assembleia legislativa','plenário','plenario','palacio do planalto','palácio do planalto',
    'palacio','palácio','prefeitura','city hall','governo federal','governo estadual','governo municipal',
    'ministerio','ministério','secretaria de governo','centro administrativo municipal',
    'paco municipal','paço municipal','inauguracao','inauguração','cerimonia de assinatura',
    'cerimônia de assinatura','reuniao ministerial','reunião ministerial','sessao solene',
    'sessão solene','comicio','comício','campanha eleitoral'
)
WOMEN_CUP_MARKERS=(
    'copa do mundo feminina','mundial feminino','women world cup',"women's world cup",
    'fifa women','fifa female','copa feminina','feminina 2027','women 2027'
)
STADIUM_MARKERS=(
    'estadio','estádio','stadium','arena','maracana','maracanã','mineirao','mineirão',
    'mane garrincha','mané garrincha','fonte nova','castelao','castelão','beira-rio'
)
FIFA_CBF_MARKERS=(
    'fifa','confederacao brasileira de futebol','confederação brasileira de futebol',
    'selecao brasileira feminina','seleção brasileira feminina','cbf'
)
BRAZIL_PLACE_MARKERS=(
    'cidade','cityscape','skyline','ponto turistico','ponto turístico','tourist attraction',
    'monumento','monument','praca','praça','square','praia','beach','parque','park',
    'ponte','bridge','museu','museum','teatro','theatre','theater','centro cultural',
    'avenida','avenue','orla','waterfront','centro historico','centro histórico','historic center'
)
BRAZIL_MARKERS=(
    'brasil','brazil','brasilia','brasília','rio de janeiro','sao paulo','são paulo','salvador',
    'fortaleza','recife','belo horizonte','porto alegre','curitiba','belem','belém','manaus',
    'natal','goiania','goiânia','cuiaba','cuiabá'
)
VISUAL_QUERY_BLOCKERS=POLITICAL_IMAGE_BLOCKERS+(
    'governo','ministerio','ministério','senado','camara','câmara','lei','legislacao','legislação',
    'tributario','tributário','tributaria','tributária','imposto','decreto','bancada','prefeitura',
    'secretaria','politica publica','política pública'
)
# Compatibilidade com as camadas antigas: somente domínios visuais permitidos.
# Política e órgãos governamentais ficam explicitamente fora desta lista.
INSTITUTIONAL_MARKERS=STADIUM_MARKERS+FIFA_CBF_MARKERS+BRAZIL_PLACE_MARKERS

def load(p, default):
    p=pathlib.Path(p)
    return json.loads(p.read_text(encoding='utf-8')) if p.exists() else default

def clean(v): return re.sub(r'\s+',' ',str(v or '')).strip()
def norm(v):
    s=unicodedata.normalize('NFKD',clean(v).casefold())
    return ''.join(c for c in s if not unicodedata.combining(c))
def date(v):
    try:return dt.date.fromisoformat(clean(v)[:10])
    except:return None

def clean_public_text(value):
    """Remove metadados técnicos de descoberta antes de exibir conteúdo ao público."""
    text = clean(value)
    patterns = (
        r"(?i)(?:[.;,]\s*)?descoberta via google news\s*;?\s*url editorial direta não resolvida(?: automaticamente| diretamente)?\.?",
        r"(?i)(?:[.;,]\s*)?url editorial direta não resolvida(?: automaticamente| diretamente)?\.?",
    )
    for pattern in patterns:
        text = re.sub(pattern, "", text).strip()
    return re.sub(r"\s+([.,;:])", r"\1", text).strip(" ;.,")


def remove_embedded_source_lines(value):
    """Remove fontes já embutidas no resumo; a legenda adiciona uma fonte única no rodapé."""
    text = str(value or "")
    kept = []
    for line in text.splitlines():
        if re.match(r"^\s*(?:[-*•]\s*)?fonte\s*:", line, flags=re.I):
            continue
        kept.append(line)
    text = "\n".join(kept)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return clean_public_text(text)


PT_MONTHS={
    'janeiro':1,'fevereiro':2,'marco':3,'março':3,'abril':4,'maio':5,'junho':6,
    'julho':7,'agosto':8,'setembro':9,'outubro':10,'novembro':11,'dezembro':12,
}
DEADLINE_MARKERS=(
    'prazo','inscricao','inscrição','inscricoes','inscrições','candidatura','candidaturas',
    'termina','terminam','encerra','encerram','encerramento','ultimo dia','último dia',
    'ate dia','até dia','ate ','até ','deadline','applications close','registration closes',
)
EVENT_DATE_MARKERS=(
    'acontece','acontecera','acontecerá','sera realizado','será realizado','evento em',
    'marcado para','previsto para','agendado para',
)

def _safe_calendar_date(year,month,day):
    try:return dt.date(int(year),int(month),int(day))
    except (TypeError,ValueError):return None

def _deadline_dates_from_text(value,reference_date=None):
    """Extrai apenas datas ligadas a prazo/encerramento; evita datas históricas soltas."""
    text=clean(value)
    if not text:
        return []
    n=norm(text)
    if not any(norm(marker) in n for marker in DEADLINE_MARKERS):
        return []

    ref=reference_date or dt.datetime.now(ZoneInfo('America/Sao_Paulo')).date()
    out=[]

    # 07/10/2026 ou 07/10. Sem ano, usa o ano editorial de referência.
    for m in re.finditer(r'\b(0?[1-9]|[12]\d|3[01])[/.-](0?[1-9]|1[0-2])(?:[/.-](20\d{2}))?\b',text):
        day=int(m.group(1)); month=int(m.group(2)); year=int(m.group(3) or ref.year)
        parsed=_safe_calendar_date(year,month,day)
        if parsed: out.append(parsed)

    # 7 de outubro [de 2026].
    month_names='|'.join(sorted((re.escape(k) for k in PT_MONTHS),key=len,reverse=True))
    for m in re.finditer(r'\b(0?[1-9]|[12]\d|3[01])\s+de\s+('+month_names+r')(?:\s+de\s+(20\d{2}))?\b',text,flags=re.I):
        day=int(m.group(1)); month=PT_MONTHS[norm(m.group(2))]; year=int(m.group(3) or ref.year)
        parsed=_safe_calendar_date(year,month,day)
        if parsed: out.append(parsed)

    # "nesta quarta (7)", "até dia 7", "termina dia 7": usa mês/ano da notícia.
    if re.search(r'\b(?:nesta|neste)\s+(?:segunda|terca|terça|quarta|quinta|sexta|sabado|sábado|domingo)\s*\(\s*(0?[1-9]|[12]\d|3[01])\s*\)',text,flags=re.I):
        for m in re.finditer(r'\(\s*(0?[1-9]|[12]\d|3[01])\s*\)',text):
            parsed=_safe_calendar_date(ref.year,ref.month,int(m.group(1)))
            if parsed: out.append(parsed)
    for m in re.finditer(r'\b(?:ate|até|termina|terminam|encerra|encerram)(?:\s+no)?\s+dia\s+(0?[1-9]|[12]\d|3[01])\b',text,flags=re.I):
        parsed=_safe_calendar_date(ref.year,ref.month,int(m.group(1)))
        if parsed: out.append(parsed)

    return sorted(set(out))

def _event_dates_from_text(value,reference_date=None):
    """Extrai datas explícitas quando o texto anuncia uma ação/evento futuro."""
    text=clean(value)
    if not text:
        return []
    n=norm(text)
    if not any(norm(marker) in n for marker in EVENT_DATE_MARKERS):
        return []
    ref=reference_date or dt.datetime.now(ZoneInfo('America/Sao_Paulo')).date()
    out=[]
    for m in re.finditer(r'\b(0?[1-9]|[12]\d|3[01])[/.-](0?[1-9]|1[0-2])(?:[/.-](20\d{2}))?\b',text):
        parsed=_safe_calendar_date(int(m.group(3) or ref.year),int(m.group(2)),int(m.group(1)))
        if parsed: out.append(parsed)
    month_names='|'.join(sorted((re.escape(k) for k in PT_MONTHS),key=len,reverse=True))
    for m in re.finditer(r'\b(0?[1-9]|[12]\d|3[01])\s+de\s+('+month_names+r')(?:\s+de\s+(20\d{2}))?\b',text,flags=re.I):
        parsed=_safe_calendar_date(int(m.group(3) or ref.year),PT_MONTHS[norm(m.group(2))],int(m.group(1)))
        if parsed: out.append(parsed)
    return sorted(set(out))

def stale_operational_date(kind,item,today,reference_date=None):
    """Bloqueia somente conteúdo operacional vencido, não notícia retrospectiva comum."""
    reference_date=reference_date or date(item.get('Data')) or date(item.get('DataDescoberta')) or today
    text=' '.join(filter(None,[
        clean(item.get('Titulo')),clean(item.get('Resumo')),clean(item.get('Tema')),
        clean(item.get('Observacoes')),clean(item.get('Status')),
    ]))

    # Campos estruturados têm precedência.
    if kind=='evento':
        event_date=date(item.get('Data'))
        if event_date:
            if event_date < today:
                return event_date,'event_date_passed'
            # Data do evento é a fonte primária. Datas históricas de cadastro,
            # sugestão ou verificação em Observacoes não são prazos de inscrição.
            # Somente um prazo estruturado e efetivamente vencido pode bloquear.
            deadline=date(item.get('PrazoInscricao'))
            if deadline and deadline < today:
                return deadline,'application_deadline_passed'
            return None,''

    if kind=='oportunidade':
        for field,reason in (
            ('PrazoInscricao','application_deadline_passed'),
            ('DataFim','opportunity_end_date_passed'),
        ):
            parsed=date(item.get(field))
            if parsed and parsed < today:
                return parsed,reason

    deadlines=_deadline_dates_from_text(text,reference_date)
    expired=[d for d in deadlines if d < today]
    if expired:
        return max(expired),'deadline_in_text_passed'

    event_dates=_event_dates_from_text(text,reference_date)
    expired_events=[d for d in event_dates if d < today]
    if expired_events:
        return max(expired_events),'announced_event_date_passed'

    return None,''

def base(item):
    t=norm(' '.join(clean(v) for v in item.values()))
    notes=norm(clean(item.get('Observacoes')))
    category=norm(clean(item.get('Categoria')))
    # Respeita exclusões editoriais explícitas registradas junto ao evento.
    if 'nao tratar como pauta de instagram' in notes or 'nao publicar no instagram' in notes:
        return True
    if re.search(r'\bcategorias? de base\b',category):
        return True
    return bool(re.search(r'\bsub[ -]?(15|16|17|18|19|20|23)\b',t)) and ('selecao' in t or 'mundial feminino' in t)
def slug(key): return re.sub(r'[^a-z0-9]+','-',norm(key)).strip('-')[-70:]+'-'+hashlib.sha256(key.encode()).hexdigest()[:10]
def font(n,b=False): return ImageFont.truetype('/usr/share/fonts/truetype/dejavu/DejaVuSans%s.ttf'%('-Bold' if b else ''),n)
def strip_html(v): return clean(html.unescape(re.sub(r'<[^>]+>',' ',str(v or ''))))
def wrap(draw,text,f,w):
    out=[]; cur=''
    for word in text.split():
        test=(cur+' '+word).strip()
        if draw.textbbox((0,0),test,font=f)[2]<=w: cur=test
        else:
            if cur: out.append(cur)
            cur=word
    if cur: out.append(cur)
    return out

def title_from_post(post):
    caption=str(post.get('caption') or '').strip()
    if not caption: return ''
    return re.sub(r'^[^\wÀ-ÿ]+','',caption.splitlines()[0]).strip()

def dedup_tokens(value):
    ignored={norm(x) for x in DEDUP_STOPWORDS}
    tokens=[]
    for raw in re.findall(r'[a-z0-9áàâãéêíóôõúç]+',clean(value).casefold()):
        token=norm(raw)
        if len(token)<3 or token in ignored: continue
        tokens.append(token[:7])
    return set(tokens)

def duplicate_title(a,b):
    # Usa exatamente a mesma regra da trava final de publicação.
    # Assim, uma pauta que seria recusada por duplicidade semântica na etapa
    # de publicar já é retirada do ranking, e a mesma rodada segue para o
    # próximo candidato sem criar bloqueio permanente.
    return publisher_same_topic(a,b)

def published_titles(ledger):
    titles=[]
    for row in ledger.get('published',[]):
        p=pathlib.Path(clean(row.get('post_file')))
        if not p.exists(): continue
        try: title=title_from_post(json.loads(p.read_text(encoding='utf-8')))
        except Exception: continue
        if title: titles.append(title)
    return titles

def fit_title(draw,title,width,start_size=86,min_size=MIN_TITLE_FONT,max_lines=MAX_TITLE_LINES):
    size=start_size
    while size>=min_size:
        f=font(size,True); lines=wrap(draw,title,f,width)
        if len(lines)<=max_lines:
            return f,lines,True
        size-=2
    f=font(min_size,True)
    words=title.split()
    while words:
        candidate=' '.join(words)
        lines=wrap(draw,candidate,f,width)
        if len(lines)<=max_lines:
            if candidate != title:
                last=lines[-1]
                while draw.textbbox((0,0),last+'…',font=f)[2]>width and len(last)>4:
                    last=last[:-1].rstrip()
                lines[-1]=last+'…'
            return f,lines,True
        words=words[:-1]
    return f,['Radar Brasil 2027'],False

OTHER_SPORT_CONTENT_BLOCKERS=('volei','volley','liga das nacoes de volei','basquete','basketball','automobilismo','formula 1','formula1','futsal','handebol','handball')
RADAR_FOOTBALL_CONTENT_MARKERS=('futebol feminino','selecao feminina','selecao brasileira feminina','copa do mundo feminina','copa feminina','mundial feminino','fifa women','women world cup','women s world cup')
def radar_content_ok(item):
    text=norm(' '.join(clean(v) for v in item.values()))
    if any(norm(x) in text for x in OTHER_SPORT_CONTENT_BLOCKERS):
        return any(norm(x) in text for x in RADAR_FOOTBALL_CONTENT_MARKERS)
    return True

ENGLISH_TITLE_MARKERS=(
    ' the ',' and ',' for ',' with ',' from ',' manager',' coordinator',' specialist',
    ' customer ',' care ',' ticketing',' general public',' operations',' programme',' program',
    ' world cup',' women ',' women\'s ',' stadium',' host city',' jobs',' job ',' careers',
)
ENGLISH_ROLE_MARKERS=(
    ' manager',' coordinator',' specialist',' director',' analyst',' officer',' lead',
    ' product ',' digital ',' workforce ',' planning ',' operations ',' hospitality ',
    ' broadcast ',' venue ',' infrastructure ',' travel ',' ticketing ',' customer ',
    ' partnerships ',' marketing ',' commercial ',' communications ',' technology ',
    ' services ',' senior ',' junior ',
    ' talent pool',' people with disabilities',' host cities',' training ',' readiness ',
    ' warehouse ',' distribution ',' uniforms ',' volunteer operations ',
)
PORTUGUESE_TEXT_MARKERS=(
    ' para ',' com ',' da ',' do ',' das ',' dos ',' no ',' na ',' em ',' uma ',' um ',
    ' oportunidade ',' trabalho ',' atendimento ',' público ',' ingressos ',' copa ',' futebol ',
)

def looks_english_title(value):
    t=' '+clean(value).casefold()+' '
    hits=sum(1 for marker in ENGLISH_TITLE_MARKERS if marker in t)
    role_hits=sum(1 for marker in ENGLISH_ROLE_MARKERS if marker in t)
    pt=sum(1 for marker in PORTUGUESE_TEXT_MARKERS if marker in t)
    # Títulos curtos de vagas ("Digital Product Manager", por exemplo) podem
    # ter só um marcador gramatical. Termos inequívocos de cargo liberam a
    # tradução quando não há nenhum sinal de português.
    return (hits>=2 and hits>pt) or (role_hits>=1 and pt==0)

def looks_portuguese_text(value):
    t=' '+clean(value).casefold()+' '
    return sum(1 for marker in PORTUGUESE_TEXT_MARKERS if marker in t)>=2

def concise_portuguese_headline(value,max_chars=112):
    s=clean(value)
    if not s:
        return ''
    # Primeira frase; depois remove caudas explicativas completas para caber na arte.
    s=re.split(r'(?<=[.!?])\s+',s,maxsplit=1)[0].rstrip(' .')
    if len(s)<=max_chars:
        return s
    for sep in (';',' — ',' – ', ', com ', ', que ', ' com ', ' durante ', ' para '):
        pos=s.casefold().find(sep.casefold())
        if 38<=pos<=max_chars:
            return clean(s[:pos].rstrip(' ,;:-'))
    words=s.split()
    out=[]
    for word in words:
        candidate=' '.join(out+[word])
        if len(candidate)>max_chars:
            break
        out.append(word)
    return clean(' '.join(out).rstrip(' ,;:-'))

def art_title_pt(kind,title,summary='',organization='',category=''):
    original=clean(title)
    if not original or not looks_english_title(original):
        return original

    # O banco de talentos inclusivo não é um cargo tradicional com
    # "Manager/Coordinator": preservar o público e a abrangência na tradução.
    if kind == 'oportunidade' and re.search(r'\btalent\s+pool\b', norm(original)) and re.search(r'\bpeople\s+with\s+disabilities\b', norm(original)):
        host_cities = re.search(r'\b(\d+)\s+host\s+cities\b', norm(original))
        if host_cities:
            count = {'6': 'seis', '7': 'sete', '8': 'oito'}.get(host_cities.group(1), host_cities.group(1))
            return f'Banco de talentos para pessoas com deficiência nas {count} cidades-sede'
        return 'Banco de talentos para pessoas com deficiência'

    direct={
        'ticketing general public customer care manager':
            'Gerente de atendimento ao público na operação de ingressos',
        'venue power and containment manager – 7 host cities (brazil)':
            'FIFA abre vaga de gestão de energia para sete cidades-sede',
        'venue power and containment manager - 7 host cities (brazil)':
            'FIFA abre vaga de gestão de energia para sete cidades-sede',
    }
    mapped=direct.get(original.casefold())
    if mapped:
        return mapped

    summary=clean(summary)
    organization=clean(organization)
    category=clean(category)

    # Para vagas/oportunidades, o resumo editorial já está em português e é
    # fonte mais segura do que uma tradução literal incompleta do cargo.
    if kind=='oportunidade' and summary and looks_portuguese_text(summary):
        match=re.search(r'com atuação em\s+([^.;]+)',summary,flags=re.I)
        if match and organization:
            role=concise_portuguese_headline(match.group(1),82)
            if role:
                return clean(f'{organization} abre vaga para {role}')
        if category.casefold()=='trabalho' and organization:
            if 'copa' in norm(summary):
                return clean(f'{organization} abre oportunidade de trabalho para a Copa Feminina 2027')
            return clean(f'Oportunidade de trabalho na {organization}')
        candidate=concise_portuguese_headline(summary)
        if candidate:
            return candidate

    # Notícias com título estrangeiro usam o resumo editorial em português.
    if kind=='noticia' and summary and looks_portuguese_text(summary):
        candidate=concise_portuguese_headline(summary)
        if candidate:
            return candidate

    # Fail closed editorial: nunca coloca inglês na arte.
    if kind=='oportunidade':
        return clean(f'Oportunidade {("na "+organization) if organization else "para a Copa Feminina 2027"}')
    if kind=='noticia':
        return 'Notícia sobre a Copa Feminina 2027'
    return 'Radar Brasil 2027'

# Notícias arquivadas continuam no site, mas não são novidade para o Instagram.
NEWS_MAX_AGE_DAYS = 7

def candidates(events,news,opportunities,published,pending,prior_titles=()):
    out=[]
    today_brt=dt.datetime.now(ZoneInfo('America/Sao_Paulo')).date()
    for x in events:
        title=clean(x.get('Titulo')); d=date(x.get('Data')); key='instagram:evento:'+clean(x.get('ID') or title).casefold()
        stale_date,stale_reason=stale_operational_date('evento',x,today_brt,d)
        if stale_date:
            print('instagram_stale_blocked=evento:'+key+':'+stale_date.isoformat()+':'+stale_reason)
            continue
        if title and d and key not in published and not base(x) and not any(duplicate_title(title,old) for old in prior_titles):
            place=', '.join(filter(None,[clean(x.get('Local')),clean(x.get('Cidade')),clean(x.get('UF'))]))
            subtitle=(clean(x.get('DataBR')) or d.strftime('%d/%m/%Y'))+' • '+(place or 'Local a definir')
            search_context=' '.join(filter(None,[title,clean(x.get('Cidade')),clean(x.get('UF')),clean(x.get('Local')),clean(x.get('Organizador'))]))
            event_date=clean(x.get('DataBR')) or d.strftime('%d/%m/%Y')
            out.append(dict(key=key,title=title,art_title=title,date=d,type='evento',subtitle=subtitle,search_context=search_context,visual_places=place,display_date=event_date,display_place=place or 'Local a definir',caption=f"📅 {title}\n\nQuando: {event_date}\nOnde: {place or 'Local a definir'}\n\n{clean_public_text(x.get('Observacoes'))}\n\nFonte: {clean(x.get('Organizador')) or 'Radar Brasil 2027'}\n\n#RadarBrasil2027 #MundialFeminino2027 #FutebolFeminino\n\nSaiba mais pelo link da Bio"))
    for x in news:
        title=clean(x.get('Titulo')); d=date(x.get('Data')); key='instagram:noticia:'+clean(x.get('Link') or title).casefold()
        stale_date,stale_reason=stale_operational_date('noticia',x,today_brt,d)
        if stale_date:
            print('instagram_stale_blocked=noticia:'+key+':'+stale_date.isoformat()+':'+stale_reason)
            continue
        if d and (today_brt-d).days > NEWS_MAX_AGE_DAYS:
            print('instagram_stale_blocked=noticia:'+key+':'+d.isoformat()+':news_older_than_'+str(NEWS_MAX_AGE_DAYS)+'d')
            continue
        if title and d and d<=today_brt and key not in published and not base(x) and radar_content_ok(x) and not any(duplicate_title(title,old) for old in prior_titles):
            subtitle=(clean(x.get('Veiculo')) or 'Radar Brasil 2027')+' • '+d.strftime('%d/%m/%Y')
            summary=remove_embedded_source_lines(x.get('Resumo'))
            art_title=art_title_pt('noticia',title,summary=summary)
            instagram_title=art_title if art_title != title else title
            # A trava final analisa o título da legenda, que pode ter sido traduzido.
            # Evita selecionar repetidamente uma tradução já publicada.
            if any(duplicate_title(instagram_title,old) for old in prior_titles):
                print('instagram_semantic_candidate_skipped=noticia:'+key)
                continue
            search_context=' '.join(filter(None,[title,clean(x.get('Tema')),clean(x.get('CidadeUF')),clean(x.get('Veiculo'))]))
            out.append(dict(key=key,title=title,art_title=art_title,date=d,type='noticia',subtitle=subtitle,search_context=search_context,visual_places=clean(x.get('CidadeUF')),display_date=d.strftime('%d/%m/%Y'),display_place=clean(x.get('CidadeUF')),caption=f"📰 {instagram_title}\n\n{summary}\n\nFonte: {clean(x.get('Veiculo'))}\n\n#RadarBrasil2027 #MundialFeminino2027 #FutebolFeminino\n\nSaiba mais pelo link da Bio"))
    for x in opportunities:
        title=clean(x.get('Titulo'))
        status=norm(x.get('Status'))
        link=clean(x.get('Link'))
        if not title or not link or 'abert' not in status:
            continue
        deadline=date(x.get('PrazoInscricao'))
        stale_date,stale_reason=stale_operational_date('oportunidade',x,today_brt,date(x.get('DataDescoberta')) or date(x.get('UltimaVerificacao')) or today_brt)
        if stale_date:
            print('instagram_stale_blocked=oportunidade:'+clean(x.get('ID') or link or title).casefold()+':'+stale_date.isoformat()+':'+stale_reason)
            continue
        discovered=date(x.get('DataDescoberta')) or date(x.get('UltimaVerificacao')) or today_brt
        key='instagram:oportunidade:'+clean(x.get('ID') or link or title).casefold()
        if key in published or any(duplicate_title(title,old) for old in prior_titles):
            continue
        category=clean(x.get('Categoria')) or 'Oportunidade'
        organization=clean(x.get('Organizacao')) or clean(x.get('Fonte')) or 'Radar Brasil 2027'
        modality=clean(x.get('Modalidade'))
        reach=clean(x.get('CidadeUF')) or clean(x.get('Abrangencia')) or 'Brasil'
        where=' • '.join(v for v in (modality,reach) if v)
        deadline_text='Prazo: '+deadline.strftime('%d/%m/%Y') if deadline else 'Inscrições abertas'
        subtitle=' • '.join(v for v in (category,organization) if v)
        summary=clean_public_text(x.get('Resumo'))
        art_title=art_title_pt('oportunidade',title,summary=summary,organization=organization,category=category)
        instagram_title=art_title if art_title != title else title
        # Falha fechada antes de reservar a publicação: não deixar títulos
        # estrangeiros escapar para nenhuma modalidade de arte.
        if is_english_opportunity_headline(instagram_title):
            print('instagram_language_candidate_blocked=oportunidade:'+key)
            continue
        # O original em inglês pode ser distinto, mas sua tradução genérica não.
        # Aplica o mesmo critério semântico do publicador antes de gerar a arte.
        if any(duplicate_title(instagram_title,old) for old in prior_titles):
            print('instagram_semantic_candidate_skipped=oportunidade:'+key)
            continue
        search_context=' '.join(filter(None,[title,category,organization,modality,reach]))
        out.append(dict(
            key=key,title=title,art_title=art_title,date=discovered,type='oportunidade',subtitle=subtitle,
            search_context=search_context,visual_places=reach,display_date=deadline_text,
            display_place=where,category=category,organization=organization,
            caption=f"🎯 {instagram_title}\n\nTipo: {category}\nOrganização: {organization}\n{('Modalidade: '+modality) if modality else ''}\n{deadline_text}\n\n{summary}\n\nFonte: {clean(x.get('Fonte')) or organization}\n\n#RadarBrasil2027 #Oportunidades #CopaFeminina2027 #FutebolFeminino\n\nSaiba mais pelo link da Bio"
        ))
    pending_order={clean(key):idx for idx,key in enumerate(pending)}
    # Promove somente eventos incluídos recentemente, sem trazer o acervo
    # histórico à frente das notícias ou das oportunidades atuais.
    recent_new_event_keys=set(pending[-40:])
    def rank(i):
        # Evento que acontece hoje tem prioridade editorial sobre a fila normal.
        # Depois dele, preserva exatamente a ordenação histórica da fila.
        # A reconciliação estrita de tentativa incerta na Meta continua sendo
        # aplicada depois e permanece acima de pauta nova por segurança.
        today_event_tie=0 if i['type']=='evento' and i['date']==today_brt else 1
        pending_idx=pending_order.get(i['key'])
        pending_tie=0 if pending_idx is not None else 1
        recent_pending=-(pending_idx if pending_idx is not None else -1)
        type_tie={'evento':0,'noticia':1,'oportunidade':2}.get(i['type'],3)
        new_event_tie=0 if i['type']=='evento' and i['key'] in recent_new_event_keys else 1
        # Um evento novo elegível passa à frente de notícias mais recentes,
        # mas a obrigação normal da fila e a deduplicação ficam preservadas.
        return (today_event_tie,new_event_tie,pending_tie,recent_pending,-i['date'].toordinal(),type_tie,i['key'])
    return sorted(out,key=rank)

def http_json(url,timeout=20):
    req=urllib.request.Request(url,headers={'User-Agent':'RadarBrasil2027/1.0 (Instagram image licensing search)'})
    with urllib.request.urlopen(req,timeout=timeout) as r:
        return json.loads(r.read().decode('utf-8'))

def distinct_terms(text):
    words=[w for w in re.findall(r'[a-z0-9áàâãéêíóôõúç-]+',clean(text).casefold()) if len(w)>2 and norm(w) not in STOPWORDS]
    uniq=[]; seen=set()
    for w in words:
        n=norm(w)
        if n not in seen:
            uniq.append(w); seen.add(n)
    return uniq

def commons_queries(text,places=''):
    """Consulta apenas domínios visuais permitidos, nunca política ou governo."""
    blocked={norm(x) for x in VISUAL_QUERY_BLOCKERS}
    uniq=[w for w in distinct_terms(text) if norm(w) not in blocked]
    place=clean(places)
    queries=[]
    def add(q):
        q=clean(q)
        if q and norm(q) not in {norm(x) for x in queries}: queries.append(q)
    if uniq:
        add(' '.join(uniq[:5])+' futebol feminino Brasil')
        add(' '.join(uniq[:3])+' Copa do Mundo Feminina')
    if place:
        add(place+' estádio futebol feminino')
        add(place+' cidade ponto turístico Brasil')
    add('Copa do Mundo Feminina FIFA 2027 Brasil')
    add('CBF futebol feminino Brasil')
    add('Seleção Brasileira feminina futebol')
    return queries[:8]

def license_allowed(meta):
    lic=' '.join([
        strip_html(meta.get('LicenseShortName',{}).get('value')),
        strip_html(meta.get('License',{}).get('value')),
        strip_html(meta.get('UsageTerms',{}).get('value')),
    ]).casefold()
    return any(m in lic for m in ALLOWED_LICENSE_MARKERS)

def commons_credit(meta):
    artist=strip_html(meta.get('Artist',{}).get('value'))
    credit=strip_html(meta.get('Credit',{}).get('value'))
    return artist or credit or 'Wikimedia Commons'

def commons_license(meta):
    short=strip_html(meta.get('LicenseShortName',{}).get('value'))
    usage=strip_html(meta.get('UsageTerms',{}).get('value'))
    return short or usage or 'Licença livre verificada no Wikimedia Commons'

def commons_descriptor(page,meta):
    # A consulta não entra no descritor: somente os metadados reais da imagem
    # podem aprovar o gate semântico.
    fields=[clean(page.get('title')),strip_html(meta.get('ObjectName',{}).get('value')),strip_html(meta.get('ImageDescription',{}).get('value')),strip_html(meta.get('Categories',{}).get('value'))]
    return ' '.join(x for x in fields if x)

def restricted_visual_domain(text,item_text=''):
    desc=norm(text); context=norm(item_text)
    def has_marker(markers):
        # Limites de palavra evitam que "men football" bloqueie "women football".
        return any(re.search(r'(?<![a-z0-9])'+re.escape(norm(x))+r'(?![a-z0-9])',desc) for x in markers)
    if has_marker(POLITICAL_IMAGE_BLOCKERS):
        return False,'politics_or_government_visual_blocked'
    if has_marker(MALE_BLOCKERS):
        return False,'male_or_mens_football_blocker'
    female=has_marker(FEMALE_MARKERS)
    women_cup=has_marker(WOMEN_CUP_MARKERS)
    fifa_cbf=has_marker(FIFA_CBF_MARKERS)
    stadium=has_marker(STADIUM_MARKERS)
    brazil_place=has_marker(BRAZIL_PLACE_MARKERS)
    brazil=has_marker(BRAZIL_MARKERS)
    context_terms={norm(x) for x in distinct_terms(context)}
    desc_terms={norm(x) for x in distinct_terms(desc)}
    related=bool(context_terms & desc_terms)
    stadium_ok=stadium and (brazil or related)
    place_ok=brazil_place and (brazil or related)
    if female or women_cup:
        return True,'women_football_or_womens_cup'
    if fifa_cbf:
        return True,'fifa_or_cbf'
    if stadium_ok:
        return True,'relevant_stadium'
    if place_ok:
        return True,'relevant_brazilian_city_or_landmark'
    return False,'outside_restricted_visual_domain'

def curated_image_policy_ok(item,image):
    descriptor=' '.join(filter(None,[
        clean(image.get('source_page_url')),clean(image.get('image_source_url')),
        clean(image.get('justificativa')),clean(image.get('visual_description'))
    ]))
    return restricted_visual_domain(descriptor,(item.get('search_context') or '')+' '+item.get('visual_places',''))

def semantic_image_ok(item,page,meta,query):
    # query é mantida apenas para auditoria; não pode influenciar a aprovação.
    descriptor=commons_descriptor(page,meta)
    return restricted_visual_domain(descriptor,(item.get('search_context') or '')+' '+item.get('visual_places',''))

def find_commons_image(item):
    search_context=item.get('search_context') or item['title']
    for query in commons_queries(search_context,item.get('visual_places','')):
        params={'action':'query','generator':'search','gsrsearch':query+' filetype:bitmap','gsrnamespace':'6','gsrlimit':'20','prop':'imageinfo','iiprop':'url|mime|size|extmetadata','iiurlwidth':'1600','format':'json','formatversion':'2'}
        try: data=http_json(COMMONS_API+'?'+urllib.parse.urlencode(params))
        except Exception as exc:
            print('commons_search_failed='+type(exc).__name__); continue
        pages=(data.get('query') or {}).get('pages') or []
        for p in pages:
            info=(p.get('imageinfo') or [{}])[0]
            mime=clean(info.get('mime')).casefold(); width=int(info.get('width') or 0); height=int(info.get('height') or 0); meta=info.get('extmetadata') or {}
            if mime not in ('image/jpeg','image/png','image/webp') or width<700 or height<450 or not license_allowed(meta): continue
            ok,reason=semantic_image_ok(item,p,meta,query)
            if not ok:
                print('image_rejected='+reason+':'+clean(p.get('title'))); continue
            url=clean(info.get('thumburl') or info.get('url'))
            if not url: continue
            page='https://commons.wikimedia.org/wiki/'+urllib.parse.quote(clean(p.get('title')).replace(' ','_'),safe=':/()_-')
            return {'image_source_url':url,'source_page_url':page,'credito':commons_credit(meta),'licenca':commons_license(meta),'reutilizacao_permitida':True,'auto_found':True,'query':query,'semantic_reason':reason}
    return None

def make_photo_art(url,out,title,kind,credit):
    req=urllib.request.Request(url,headers={'User-Agent':'RadarBrasil2027/1.0'})
    with urllib.request.urlopen(req,timeout=25) as r: raw=r.read(15_000_000)
    im=Image.open(io.BytesIO(raw)).convert('RGB'); w,h=im.size; side=min(w,h); left=(w-side)//2; top=(h-side)//2
    im=im.crop((left,top,left+side,top+side)).resize((1080,1080),Image.Resampling.LANCZOS)
    draw=ImageDraw.Draw(im,'RGBA'); draw.rectangle((0,0,1080,125),fill=(0,0,0,135)); draw.text((SAFE_LEFT,32),'RADAR BRASIL 2027',font=font(36,True),fill='white'); draw.rectangle((0,610,1080,1080),fill=(0,0,0,182))
    f,lines,readable=fit_title(draw,title,SAFE_WIDTH,start_size=88); y=650; step=f.size+10
    for line in lines[:MAX_TITLE_LINES]: draw.text((SAFE_LEFT,y),line,font=f,fill='white'); y+=step
    label='EVENTO' if kind=='evento' else 'OPORTUNIDADE' if kind=='oportunidade' else 'NOTÍCIA'; draw.text((SAFE_LEFT,1012),label,font=font(22,True),fill=(255,223,0))
    if credit:
        cf=font(16); credit_lines=wrap(draw,'Imagem: '+credit,cf,SAFE_WIDTH-145); draw.text((SAFE_LEFT+145,1017),credit_lines[0] if credit_lines else '',font=cf,fill=(240,240,240))
    pathlib.Path(out).parent.mkdir(parents=True,exist_ok=True); im.save(out,'JPEG',quality=92,optimize=True)
    return readable and f.size>=MIN_TITLE_FONT and len(lines)<=MAX_TITLE_LINES, f.size, len(lines)


HOST_CITY_ALIASES={
    'belo horizonte':('belo horizonte','bh'),
    'brasilia':('brasilia','brasília'),
    'fortaleza':('fortaleza',),
    'porto alegre':('porto alegre',),
    'recife':('recife','sao lourenco da mata','são lourenço da mata'),
    'rio de janeiro':('rio de janeiro','rio'),
    'salvador':('salvador',),
    'sao paulo':('sao paulo','são paulo'),
}
HOST_STADIUM_ALIASES={
    'mineirao':('mineirao','mineirão'),
    'mane garrincha':('mane garrincha','mané garrincha','estadio nacional de brasilia','estádio nacional de brasília'),
    'castelao':('castelao','castelão','arena castelao','arena castelão'),
    'beira-rio':('beira-rio','beira rio'),
    'arena pernambuco':('arena pernambuco',),
    'maracana':('maracana','maracanã'),
    'fonte nova':('fonte nova','arena fonte nova'),
    'neo quimica arena':('neo quimica arena','neo química arena','arena corinthians'),
}
BRAZIL_WOMEN_BANK_MARKERS=(
    "brazil women's national football team","brazil women soccer team",
    "brazil women football","team brazil","teambrazil",
    "selecao brasileira feminina","seleção brasileira feminina",
    "atletas da selecao brasileira de futebol feminino",
    "atletas da seleção brasileira de futebol feminino",
)
BRAZIL_WOMEN_PLAYER_MARKERS=(
    'marta','formiga','debinha','cristiane','kerolin','adriana','gabi nunes','tamires',
    'bia zaneratto','andressa alves','ary borges','rafaelle','ludmila','geyse','angelina',
    'yasmim','tarciane','amanda gutierres','lorena','luciana','barbara','bárbara'
)
BANK_FOREIGN_ONLY_BLOCKERS=(
    'german football team','germany women','zimbabwe','sweden women','usa women','canada women',
    'france women','england women','spain women','japan women'
)

def _contains_phrase(text,values):
    n=norm(text)
    return any(norm(v) in n for v in values)

def _specific_host_city(text):
    n=norm(text)
    for canonical,aliases in HOST_CITY_ALIASES.items():
        if any(norm(alias) in n for alias in aliases):
            return canonical
    return ''

def _specific_host_stadium(text):
    n=norm(text)
    for canonical,aliases in HOST_STADIUM_ALIASES.items():
        if any(norm(alias) in n for alias in aliases):
            return canonical
    return ''

def classify_real_news_topic(item):
    text=' '.join([
        clean(item.get('title')),clean(item.get('search_context')),
        clean(item.get('visual_places')),clean(item.get('caption'))
    ])
    n=norm(text)
    stadium=_specific_host_stadium(text)
    if stadium:
        return 'estadio_sede',stadium
    city=_specific_host_city(text)
    # Seleção só ganha da cidade quando há sinal explícito da equipe feminina.
    selection_explicit=(
        'selecao brasileira feminina' in n or
        'selecao feminina' in n or
        ('convocacao' in n and 'brasil' in n) or
        ('amistoso' in n and 'brasil' in n)
    )
    if selection_explicit:
        return 'selecao_brasileira_feminina',''
    if city:
        return 'cidade_sede',city
    return 'outro',''

def recent_real_news_photo(ledger):
    for row in reversed(ledger.get('published',[])):
        if not isinstance(row,dict): continue
        p=pathlib.Path(clean(row.get('post_file')))
        if not p.exists(): continue
        try: post=load(p,{})
        except Exception: continue
        if clean(post.get('source_type'))!='noticia':
            continue
        return clean(post.get('visual_mode'))=='news_real_bank_v1'
    return False

def used_real_image_refs(ledger):
    """Refs de catálogo já publicadas ou comprometidas em fila/reserva."""
    used=set()

    def ingest_post_file(post_file):
        p=pathlib.Path(clean(post_file))
        if not p.exists() or p.name=='lote-atual.json':
            return
        try: post=load(p,{})
        except Exception: return
        for field in ('bank_image_id','image_source_url','image_page_url'):
            value=clean(post.get(field))
            if value: used.add(value)

    for row in ledger.get('published',[]):
        if isinstance(row,dict):
            ingest_post_file(row.get('post_file'))

    reservations=load('instagram/reservas-publicacao.json',{'reservations':[]})
    for row in reservations.get('reservations',[]):
        if not isinstance(row,dict): continue
        for field in ('bank_image_id','image_source_url','image_page_url'):
            value=clean(row.get(field))
            if value: used.add(value)
        ingest_post_file(row.get('post_file'))

    queue_dir=pathlib.Path('instagram/fila/automatica')
    if queue_dir.exists():
        for p in queue_dir.glob('*.json'):
            ingest_post_file(p)
    return used

def _bank_descriptor(row):
    return ' '.join([
        clean(row.get('titulo')),clean(row.get('pessoa_local')),clean(row.get('observacoes')),
        clean(row.get('fonte')),clean(row.get('atribuicao'))
    ])

def _bank_row_base_ok(row,used):
    if clean(row.get('instagram_ok')).upper()!='SIM':
        return False
    if clean(row.get('status_licenca')).upper() not in ('APROVADA','APROVADA_AUTO'):
        return False
    url=clean(row.get('url_thumbnail') or row.get('url_direta'))
    page=clean(row.get('pagina_origem'))
    image_id=clean(row.get('id'))
    if not url or not page or not image_id:
        return False
    if image_id in used or url in used or page in used:
        return False
    desc=_bank_descriptor(row)
    if _contains_phrase(desc,POLITICAL_IMAGE_BLOCKERS):
        return False
    if _contains_phrase(desc,MALE_BLOCKERS):
        return False
    return True

def _bank_selection_ok(row):
    desc=_bank_descriptor(row)
    n=norm(desc)
    strong=_contains_phrase(desc,BRAZIL_WOMEN_BANK_MARKERS) or any(norm(x) in n for x in BRAZIL_WOMEN_PLAYER_MARKERS)
    if not strong:
        return False
    # Títulos claramente de outra seleção são rejeitados, mesmo quando a descrição cita Brasil.
    title=clean(row.get('titulo'))
    if _contains_phrase(title,BANK_FOREIGN_ONLY_BLOCKERS) and not _contains_phrase(title,BRAZIL_WOMEN_BANK_MARKERS):
        return False
    return True

def _bank_place_ok(row,topic,specific):
    if not specific:
        return False
    desc=_bank_descriptor(row)
    category=clean(row.get('categoria'))
    if topic=='cidade_sede':
        if category!='cidades_sedes_2027':
            return False
        aliases=HOST_CITY_ALIASES.get(specific,(specific,))
        return _contains_phrase(desc,aliases)
    if topic=='estadio_sede':
        if category!='estadios_sedes_2027':
            return False
        aliases=HOST_STADIUM_ALIASES.get(specific,(specific,))
        return _contains_phrase(desc,aliases)
    return False

def _news_bank_context(item):
    return ' '.join([
        clean(item.get('title')),
        clean(item.get('search_context')),
        clean(item.get('visual_places')),
    ])

def _news_bank_score(item,row,topic,specific):
    """Pontua aderência do catálogo. Retorna negativo quando a imagem é insegura."""
    desc=_bank_descriptor(row)
    context=_news_bank_context(item)
    category=clean(row.get('categoria'))

    allowed,reason=restricted_visual_domain(desc,context)
    if not allowed:
        return -1,reason

    context_tokens={norm(x) for x in distinct_terms(context)}
    desc_tokens={norm(x) for x in distinct_terms(desc)}
    overlap=len(context_tokens & desc_tokens)

    female_desc=_contains_phrase(desc,FEMALE_MARKERS)
    women_cup_desc=_contains_phrase(desc,WOMEN_CUP_MARKERS)
    context_female=_contains_phrase(context,FEMALE_MARKERS)
    context_cup=_contains_phrase(context,WOMEN_CUP_MARKERS) or 'copa feminina' in norm(context) or 'mundial feminino' in norm(context)
    context_fans=any(x in norm(context) for x in ('torcida','torcedor','torcedora','torcedores','fas','fãs','publico','público','engajamento'))
    desc_fans=any(x in norm(desc) for x in ('torcida','torcedor','torcedora','torcedores','fans','supporters','spectators'))

    if topic=='cidade_sede':
        if not _bank_place_ok(row,topic,specific):
            return -1,'city_exact_match_required'
        return 100,'host_city_exact_match'

    if topic=='estadio_sede':
        if not _bank_place_ok(row,topic,specific):
            return -1,'stadium_exact_match_required'
        return 100,'host_stadium_exact_match'

    if category=='selecao_brasileira':
        if not _bank_selection_ok(row):
            return -1,'brazil_women_selection_gate'
        score=8*overlap
        if topic=='selecao_brasileira_feminina':
            score+=28
        if overlap>=1:
            score+=10
        return score,'brazil_women_selection_catalog'

    if category in ('futebol_feminino','futebol_feminino_brasil','futebol_feminino_internacional'):
        if not female_desc and not women_cup_desc:
            return -1,'female_metadata_required'
        score=8*overlap
        if context_female:
            score+=8
        if context_cup and women_cup_desc:
            score+=5
        return score,'women_football_catalog'

    if category.startswith(('copa_feminina_','copas_femininas')):
        if not women_cup_desc and not female_desc:
            return -1,'womens_world_cup_metadata_required'
        score=8*overlap
        if context_cup:
            score+=8
        if _contains_phrase(desc,BANK_FOREIGN_ONLY_BLOCKERS) and overlap<2:
            return -1,'foreign_team_without_context_match'
        return score,'womens_world_cup_catalog'

    if category in ('torcida','torcida_futebol_feminino'):
        if not context_fans or not desc_fans:
            return -1,'fan_context_required'
        if not female_desc and not women_cup_desc:
            return -1,'women_fan_metadata_required'
        return 20+8*overlap,'women_fans_catalog'

    return -1,'unsupported_catalog_category'

def choose_news_bank_image(item,bank_catalog,ledger):
    if clean(item.get('type'))!='noticia':
        return None

    topic,specific=classify_real_news_topic(item)
    used=used_real_image_refs(ledger)
    candidates=[]

    for row in bank_catalog if isinstance(bank_catalog,list) else []:
        if not isinstance(row,dict) or not _bank_row_base_ok(row,used):
            continue
        score,reason=_news_bank_score(item,row,topic,specific)
        if score < 16:
            continue
        seed=hashlib.sha256((clean(item.get('key'))+'|'+clean(row.get('id'))).encode('utf-8')).hexdigest()
        candidates.append((-score,seed,row,reason))

    if not candidates:
        print('news_catalog_no_safe_match='+topic+(':'+specific if specific else ''))
        return None

    candidates.sort(key=lambda x:(x[0],x[1]))
    neg_score,_,row,reason=candidates[0]
    score=-neg_score
    print('news_catalog_priority_match='+clean(row.get('id'))+':score='+str(score)+':'+reason)
    return {
        'image_source_url':clean(row.get('url_thumbnail') or row.get('url_direta')),
        'source_page_url':clean(row.get('pagina_origem')),
        'credito':clean(row.get('atribuicao') or row.get('autor') or row.get('fonte')),
        'licenca':clean(row.get('licenca')),
        'bank_image_id':clean(row.get('id')),
        'bank_topic':topic if topic!='outro' else clean(row.get('categoria')),
        'bank_specific':specific,
        'bank_score':score,
        'bank_reason':reason,
    }

OPPORTUNITY_BANK_NEUTRAL_MARKERS=(
    'official match ball','match ball','spielball','mascot','tazuni',
    'fanzone','fan zone','football museum','museu do futebol',
    'general image of','general view of','world cup countdown',
    'women world cup countdown',"women's world cup countdown",
)
OPPORTUNITY_BANK_STADIUM_MARKERS=('stadium','estadio','estádio','arena')
OPPORTUNITY_BANK_FAN_MARKERS=('fanzone','fan zone','fans','supporters','torcida')
OPPORTUNITY_BANK_SPECIFIC_SUBJECT_MARKERS=(
    ' player ',' players ',' jogadora ',' jogadoras ',' athlete ',' athletes ',
    ' team ',' equipe ',' coach ',' treinador ',' treinadora ',
)

def _opportunity_bank_context(item):
    return ' '.join([
        clean(item.get('title')),clean(item.get('art_title')),
        clean(item.get('search_context')),clean(item.get('caption')),
        clean(item.get('category')),clean(item.get('organization')),
        clean(item.get('visual_places')),
    ])

def _opportunity_bank_score(item,row):
    """Catálogo para oportunidades: só visuais genéricos e claramente seguros."""
    context=_opportunity_bank_context(item)
    desc=_bank_descriptor(row)
    category=clean(row.get('categoria'))
    ncontext=' '+norm(context)+' '
    ndesc=' '+norm(desc)+' '

    allowed,reason=restricted_visual_domain(desc,context)
    if not allowed:
        return -1,reason

    context_cup=(
        'fifa' in ncontext or 'copa feminina' in ncontext or
        'copa do mundo feminina' in ncontext or 'mundial feminino' in ncontext
    )
    if not context_cup:
        return -1,'opportunity_without_cup_context'

    neutral=any(norm(x) in ndesc for x in OPPORTUNITY_BANK_NEUTRAL_MARKERS)
    stadium=any(norm(x) in ndesc for x in OPPORTUNITY_BANK_STADIUM_MARKERS)
    fan=any(norm(x) in ndesc for x in OPPORTUNITY_BANK_FAN_MARKERS)
    specific_subject=any(norm(x) in ndesc for x in OPPORTUNITY_BANK_SPECIFIC_SUBJECT_MARKERS)
    brazil=_contains_phrase(desc,BRAZIL_MARKERS) or _contains_phrase(desc,BRAZIL_WOMEN_BANK_MARKERS)

    volunteer=any(x in ncontext for x in ('voluntar','volunteer','torcida','fan zone','fanzone'))
    infrastructure=any(x in ncontext for x in ('infraestrutura','infrastructure','venue','estadio','estádio','stadium','hospitalidade','hospitality'))
    digital=any(x in ncontext for x in ('digital','produto','product','tecnologia','technology'))
    ticketing=any(x in ncontext for x in ('ingresso','ticketing','customer care','atendimento'))
    travel=any(x in ncontext for x in ('viagem','travel','transporte','transport'))

    score=-1
    why='unsupported_opportunity_catalog_image'

    if category.startswith(('copa_feminina_','copas_femininas')):
        # Nunca usa atleta/equipe estrangeira como ilustração genérica de vaga.
        # Objetos, fan zones, museu, mascote e vistas gerais de estádio são seguros.
        if neutral:
            score=46
            why='generic_womens_world_cup_visual'
        elif stadium and ('general image' in ndesc or 'general view' in ndesc):
            score=42
            why='generic_womens_world_cup_stadium'
        else:
            return -1,'specific_world_cup_subject_not_suitable_for_opportunity'

        if specific_subject and not any(norm(x) in ndesc for x in ('match ball','spielball','mascot','tazuni','fanzone','fan zone','football museum','general image','general view')):
            return -1,'specific_person_or_team_blocked_for_opportunity'

        if volunteer and fan:
            score+=20; why='volunteer_fanzone_match'
        if infrastructure and stadium:
            score+=18; why='infrastructure_stadium_match'
        if digital and any(norm(x) in ndesc for x in ('football museum','mascot','tazuni')):
            score+=10; why='digital_generic_fifa_match'
        if ticketing and fan:
            score+=10; why='ticketing_fanzone_match'
        if travel and (fan or stadium):
            score+=8; why='travel_venue_match'

    elif category in ('futebol_feminino','futebol_feminino_brasil'):
        # Só permite imagens brasileiras e não individualizadas para vaga genérica.
        if brazil and not specific_subject and stadium:
            score=34
            why='brazil_womens_football_venue'
        else:
            return -1,'women_football_image_too_specific_for_opportunity'

    elif category=='estadios_sedes_2027':
        specific_stadium=_specific_host_stadium(context)
        if infrastructure and specific_stadium and _contains_phrase(desc,HOST_STADIUM_ALIASES.get(specific_stadium,(specific_stadium,))):
            score=44
            why='host_stadium_infrastructure_opportunity'
        else:
            return -1,'host_stadium_not_specific_to_opportunity'

    elif category=='cidades_sedes_2027':
        specific_city=_specific_host_city(context)
        if travel and specific_city and _contains_phrase(desc,HOST_CITY_ALIASES.get(specific_city,(specific_city,))):
            score=40
            why='host_city_travel_opportunity'
        else:
            return -1,'host_city_not_specific_to_opportunity'

    elif category=='selecao_brasileira':
        # Seleção só ilustra oportunidade explicitamente ligada à Seleção.
        if 'selecao' in ncontext and _bank_selection_ok(row):
            score=40
            why='brazil_selection_opportunity_match'
        else:
            return -1,'selection_not_relevant_to_opportunity'

    elif category in ('torcida','torcida_futebol_feminino'):
        if volunteer and fan and not specific_subject:
            score=38
            why='volunteer_fan_match'
        else:
            return -1,'fan_image_not_relevant_to_opportunity'

    return score,why

def choose_opportunity_bank_image(item,bank_catalog,ledger):
    if clean(item.get('type'))!='oportunidade':
        return None
    used=used_real_image_refs(ledger)
    candidates=[]
    for row in bank_catalog if isinstance(bank_catalog,list) else []:
        if not isinstance(row,dict) or not _bank_row_base_ok(row,used):
            continue
        score,reason=_opportunity_bank_score(item,row)
        if score < 34:
            continue
        seed=hashlib.sha256((clean(item.get('key'))+'|'+clean(row.get('id'))).encode('utf-8')).hexdigest()
        candidates.append((-score,seed,row,reason))
    if not candidates:
        print('opportunity_catalog_no_safe_match=true')
        return None
    candidates.sort(key=lambda x:(x[0],x[1]))
    neg_score,_,row,reason=candidates[0]
    score=-neg_score
    print('opportunity_catalog_priority_match='+clean(row.get('id'))+':score='+str(score)+':'+reason)
    return {
        'image_source_url':clean(row.get('url_thumbnail') or row.get('url_direta')),
        'source_page_url':clean(row.get('pagina_origem')),
        'credito':clean(row.get('atribuicao') or row.get('autor') or row.get('fonte')),
        'licenca':clean(row.get('licenca')),
        'bank_image_id':clean(row.get('id')),
        'bank_topic':'opportunity_catalog',
        'bank_specific':'',
        'bank_score':score,
        'bank_reason':reason,
    }

def make_original_art(out,title,kind,subtitle,key):
    import math
    seed=int(hashlib.sha256(key.encode()).hexdigest()[:8],16); im=Image.new('RGB',(1080,1080),(8,74,52) if kind=='evento' else (18,56,92)); draw=ImageDraw.Draw(im,'RGBA')
    draw.rectangle((0,560,1080,1080),fill=(12,105,65,255))
    for x in range(0,1081,180): draw.line((x,560,540,1080),fill=(255,255,255,28),width=4)
    draw.ellipse((310,650,770,1110),outline=(255,255,255,70),width=6); draw.line((540,560,540,1080),fill=(255,255,255,65),width=5)
    bx=790+(seed%70); by=270+((seed>>8)%90); br=125; draw.ellipse((bx-br,by-br,bx+br,by+br),fill=(245,245,235,235),outline=(20,40,35,170),width=8); draw.regular_polygon((bx,by,45),5,rotation=18,fill=(25,55,48,220))
    for ang in (18,90,162,234,306):
        x1=bx+42*math.cos(math.radians(ang)); y1=by+42*math.sin(math.radians(ang)); x2=bx+105*math.cos(math.radians(ang)); y2=by+105*math.sin(math.radians(ang)); draw.line((x1,y1,x2,y2),fill=(25,55,48,180),width=7)
    draw.rectangle((0,0,1080,125),fill=(0,0,0,90)); draw.text((SAFE_LEFT,32),'RADAR BRASIL 2027',font=font(36,True),fill='white'); label='EVENTO' if kind=='evento' else 'OPORTUNIDADE' if kind=='oportunidade' else 'NOTÍCIA'; draw.rounded_rectangle((SAFE_LEFT,180,SAFE_LEFT+202,244),radius=16,fill=(255,223,0,235)); draw.text((SAFE_LEFT+25,194),label,font=font(25,True),fill=(15,45,35))
    f,lines,readable=fit_title(draw,title,620,start_size=84); y=285
    for line in lines[:MAX_TITLE_LINES]: draw.text((SAFE_LEFT,y),line,font=f,fill='white'); y+=f.size+10
    if subtitle:
        sf=font(24); sublines=wrap(draw,subtitle,sf,SAFE_WIDTH); sy=900
        for line in sublines[:2]: draw.text((SAFE_LEFT,sy),line,font=sf,fill=(245,245,245)); sy+=34
    draw.rectangle((SAFE_LEFT,982,SAFE_RIGHT,986),fill=(255,223,0,220)); draw.text((SAFE_LEFT,1007),'Mundial Feminino 2027 • Brasil',font=font(21,True),fill='white'); pathlib.Path(out).parent.mkdir(parents=True,exist_ok=True); im.save(out,'JPEG',quality=94,optimize=True)
    return readable and f.size>=MIN_TITLE_FONT and len(lines)<=MAX_TITLE_LINES, f.size, len(lines)

def main():
    events=load('dados.json',[]); news=load('noticias.json',[]); opportunities=load('oportunidades.json',[]); visual_policy=load_visual_policy(); ledger=load('instagram/publicados.json',{'published':[]}); state=load('instagram/conteudo-conhecido.json',{'pending_new':[]}); catalog=load('instagram/imagens-curadas.json',{'items':[]}); bank_catalog=load('banco_imagens/catalogo.json',[]); blocked=load('instagram/bloqueados-publicacao.json',{'blocked_keys':[]}); reservations=load('instagram/reservas-publicacao.json',{'reservations':[]})
    now=dt.datetime.now(dt.timezone.utc)
    ledger_keys={clean(x.get('key')) for x in ledger.get('published',[]) if isinstance(x,dict)}
    active_reservations=set()
    strict_pending=set()
    reservation_ttl=dt.timedelta(hours=2)
    for row in reservations.get('reservations',[]):
        if not isinstance(row,dict):
            continue
        key=clean(row.get('key'))
        if not key or key in ledger_keys:
            continue
        strict=bool(row.get('requires_strict_reconciliation'))
        uncertain=bool(row.get('uncertain_after_meta'))
        if strict:
            strict_pending.add(key)
        reconciliation_ready=False
        if strict and uncertain:
            raw_until=clean(row.get('blocked_until'))
            try:
                until=dt.datetime.fromisoformat(raw_until.replace('Z','+00:00'))
                if until.tzinfo is None: until=until.replace(tzinfo=dt.timezone.utc)
                reconciliation_ready=now>=until.astimezone(dt.timezone.utc)
            except (ValueError,TypeError):
                reconciliation_ready=not raw_until
        raw=clean(row.get('last_attempt_at') or row.get('reserved_at'))
        try:
            stamp=dt.datetime.fromisoformat(raw.replace('Z','+00:00'))
            if stamp.tzinfo is None: stamp=stamp.replace(tzinfo=dt.timezone.utc)
            if now-stamp.astimezone(dt.timezone.utc) < reservation_ttl and not reconciliation_ready:
                active_reservations.add(key)
        except (ValueError,TypeError):
            # Reserva sem timestamp válido permanece bloqueada: falhar fechado evita duplicação.
            if not reconciliation_ready:
                active_reservations.add(key)
    published=ledger_keys|{clean(x) for x in blocked.get('blocked_keys',[])}|active_reservations
    pending=[clean(key) for key in state.get('pending_new',[])]; stamps=[]
    for x in ledger.get('published',[]):
        if not isinstance(x,dict): continue
        raw=clean(x.get('published_at') or x.get('reconciled_at'))
        try:
            stamp=dt.datetime.fromisoformat(raw.replace('Z','+00:00'))
            if stamp.tzinfo is None: stamp=stamp.replace(tzinfo=dt.timezone.utc)
            stamps.append(stamp.astimezone(dt.timezone.utc))
        except (ValueError,TypeError): pass
    if stamps and (now-max(stamps)).total_seconds()<3600: print('found=false'); print('reason=minimum_interval'); return 0
    # Fila manual opcional para publicacoes excepcionais. Quando vazia ou ausente,
    # o comportamento historico da selecao automatica permanece inalterado.
    manual_queue=load('instagram/fila/manual-pendente.json',{'posts':[]})
    manual_candidates=[]
    for manual_path in manual_queue.get('posts',[]) if isinstance(manual_queue,dict) else []:
        p=pathlib.Path(clean(manual_path))
        if not p.exists():
            continue
        try:
            manual_post=load(p,{})
        except Exception:
            continue
        manual_key=clean(manual_post.get('idempotency_key') or manual_post.get('id'))
        if not manual_key or manual_key in published:
            continue
        if manual_post.get('approved') is not True:
            continue
        if not clean(manual_post.get('image_url')) or not clean(manual_post.get('caption')):
            continue
        manual_candidates.append((manual_key,p))
    curated={clean(x.get('idempotency_key')):x for x in catalog.get('items',[]) if x.get('reutilizacao_permitida') is True and all(clean(x.get(field)) for field in ('image_source_url','source_page_url','credito','licenca'))}
    ranked=candidates(events,news,opportunities if visual_policy.get('opportunity_instagram_enabled') else [],published,pending,published_titles(ledger))
    # Tentativas ambíguas liberadas pelo cooldown vêm sempre antes de pauta nova.
    ranked.sort(key=lambda item: 0 if item['key'] in strict_pending else 1)
    # Reconciliações realmente elegíveis continuam acima de post manual novo.
    # Reservas históricas que já não estão no ranking não bloqueiam a fila manual.
    strict_manual=[row for row in manual_candidates if row[0] in strict_pending]
    strict_ranked=[item for item in ranked if item['key'] in strict_pending]
    chosen_manual=(strict_manual[0] if strict_manual else (manual_candidates[0] if manual_candidates and not strict_ranked else None))
    if chosen_manual:
        manual_key,p=chosen_manual
        batch=pathlib.Path('instagram/fila/automatica/lote-atual.json')
        batch.parent.mkdir(parents=True,exist_ok=True)
        batch.write_text(json.dumps({'posts':[str(p)]},ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
        print('priority_manual_post='+manual_key)
        print('found=true')
        print('batch_file='+str(batch))
        return 0
    if ranked and ranked[0]['key'] in strict_pending:
        print('priority_strict_reconciliation='+ranked[0]['key'])
    if not ranked: print('found=false'); print('reason=no_eligible_item'); return 0
    fallback_item=ranked[0]
    kind=clean(fallback_item.get('type'))
    catalog_attempted=kind in ('noticia','oportunidade')
    catalog_selected=False
    catalog_reason='not_applicable'
    bank_image=None

    # Notícias e Oportunidades tentam primeiro o catálogo editorial.
    # A arte própria só entra quando não existe match seguro, licenciado e único.
    if kind=='noticia':
        bank_image=choose_news_bank_image(fallback_item,bank_catalog,ledger)
        catalog_reason='no_safe_match' if not bank_image else 'safe_match'
    elif kind=='oportunidade':
        bank_image=choose_opportunity_bank_image(fallback_item,bank_catalog,ledger)
        catalog_reason='no_safe_match' if not bank_image else 'safe_match'

    if bank_image:
        item=fallback_item
        s=slug(item['key']); art=f'instagram/artes/{s}.jpg'; post=f'instagram/fila/automatica/{s}.json'; batch='instagram/fila/automatica/lote-atual.json'
        try:
            readable,font_size,line_count=make_photo_art(
                clean(bank_image.get('image_source_url')),art,clean(item.get('art_title') or item['title']),item['type'],clean(bank_image.get('credito'))
            )
            title_ok=bool(readable and font_size>=MIN_TITLE_FONT and line_count<=MAX_TITLE_LINES)
            if title_ok:
                visual_mode='news_real_bank_v1' if kind=='noticia' else 'opportunity_real_bank_v1'
                catalog_selected=True
                common={
                    'id':s,'idempotency_key':item['key'],'approved':True,'source_type':kind,
                    'image_url':ROOT+art,'caption':item['caption'],'visual_mode':visual_mode,
                    'SEMANTIC_IMAGE_OK':True,'TITLE_READABILITY_OK':True,
                    'semantic_reason':'catalog_priority:'+clean(bank_image.get('bank_reason') or bank_image.get('bank_topic')),
                    'title_font_px':font_size,'title_lines':line_count,
                    'image_source_url':clean(bank_image.get('image_source_url')),
                    'image_page_url':clean(bank_image.get('source_page_url')),
                    'image_credit':clean(bank_image.get('credito')),
                    'license_note':clean(bank_image.get('licenca')),
                    'bank_image_id':clean(bank_image.get('bank_image_id')),
                    'bank_topic':clean(bank_image.get('bank_topic')),
                    'bank_specific':clean(bank_image.get('bank_specific')),
                    'bank_score':bank_image.get('bank_score'),
                    'catalog_attempted':True,
                    'catalog_selected':True,
                    'catalog_reason':clean(bank_image.get('bank_reason') or 'safe_match'),
                    'original_title':item['title'],
                    'art_title':clean(item.get('art_title') or item['title']),
                    'title_translated_to_pt':clean(item.get('art_title') or item['title']) != clean(item['title']),
                }
                pathlib.Path(post).parent.mkdir(parents=True,exist_ok=True)
                pathlib.Path(post).write_text(json.dumps(common,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
                pathlib.Path(batch).write_text(json.dumps({'posts':[post]},ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
                print('visual_mode='+visual_mode)
                print(kind+'_catalog_image_id='+clean(bank_image.get('bank_image_id')))
                print(kind+'_catalog_reason='+clean(bank_image.get('bank_reason')))
                print('catalog_attempted=true')
                print('catalog_selected=true')
                print('SEMANTIC_IMAGE_OK=true')
                print('TITLE_READABILITY_OK=true')
                print('found=true')
                print('batch_file='+batch)
                return 0
            catalog_reason='title_readability'
            print(kind+'_catalog_rejected=title_readability')
        except Exception as exc:
            catalog_reason='render_failed:'+type(exc).__name__
            print(kind+'_catalog_failed='+type(exc).__name__)
        print(kind+'_catalog_fallback=illustrated_art')

    # Prioriza conteúdo que possua fotografia real válida. Só usa a arte textual
    # quando nenhum dos itens elegíveis tiver imagem segura e não repetida.
    fallback_item=ranked[0]; item=None; c=None
    # Evento que acontece hoje tem prioridade editorial absoluta. A disponibilidade
    # de foto pode definir a forma do post, nunca fazer uma pauta menos urgente furar
    # a fila. Mantém intactas deduplicação, reserva, cooldown e reconciliação Meta.
    today_brt=dt.datetime.now(ZoneInfo('America/Sao_Paulo')).date()
    today_event=(fallback_item.get('type')=='evento' and fallback_item.get('date')==today_brt)
    new_event_priority=(fallback_item.get('type')=='evento' and fallback_item['key'] in set(pending[-40:]))
    image_candidates=[fallback_item] if today_event or new_event_priority else ranked
    if today_event:
        print('priority_event_today='+fallback_item['key'])
    elif new_event_priority:
        print('priority_new_event='+fallback_item['key'])
    for candidate in image_candidates:
        candidate_image=curated.get(candidate['key'])
        if candidate_image:
            policy_ok,policy_reason=curated_image_policy_ok(candidate,candidate_image)
            if not policy_ok:
                print('curated_image_rejected='+policy_reason+':'+candidate['key']); candidate_image=None
            else:
                candidate_image=dict(candidate_image)
                candidate_image['semantic_reason']=policy_reason
        if not candidate_image:
            candidate_image=find_commons_image(candidate)
            if candidate_image: print('auto_image_found='+clean(candidate_image.get('query')))
        if candidate_image:
            item=candidate; c=candidate_image
            print('real_photo_candidate_selected='+item['key'])
            break
        print('real_photo_unavailable='+candidate['key'])
    if item is None:
        item=fallback_item
        print('fallback_visual_selected_after_exhausting_candidates='+item['key'])
    # Arte própria é o último recurso: somente após esgotar banco, catálogo curado e Commons.
    if c is None:
        owned_mode=policy_visual_mode(fallback_item.get('type'),visual_policy)
        if render_owned_art is not None and owned_mode != 'legacy':
            item=fallback_item
            s=slug(item['key']); art=f'instagram/artes/{s}.jpg'; post=f'instagram/fila/automatica/{s}.json'; batch='instagram/fila/automatica/lote-atual.json'
            try:
                readable,font_size,line_count,owned_meta=render_owned_art(
                    art,item,font=font,wrap=wrap,fit_title=fit_title,policy=visual_policy
                )
                title_ok=bool(readable and font_size>=MIN_TITLE_FONT and line_count<=MAX_TITLE_LINES)
                if not title_ok:
                    raise RuntimeError('owned_art_title_readability_failed')
                common={
                    'id':s,'idempotency_key':item['key'],'approved':True,'source_type':item['type'],
                    'image_url':ROOT+art,'caption':item['caption'],'SEMANTIC_IMAGE_OK':True,
                    'TITLE_READABILITY_OK':True,'title_font_px':font_size,'title_lines':line_count,
                    'image_source_url':'','image_page_url':'',
                    'original_title':item['title'],
                    'art_title':clean(item.get('art_title') or item['title']),
                    'title_translated_to_pt':clean(item.get('art_title') or item['title']) != clean(item['title']),
                    'catalog_attempted':catalog_attempted,
                    'catalog_selected':False,
                    'catalog_reason':catalog_reason
                }
                common.update(owned_meta)
                pathlib.Path(post).parent.mkdir(parents=True,exist_ok=True)
                pathlib.Path(post).write_text(json.dumps(common,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
                pathlib.Path(batch).write_text(json.dumps({'posts':[post]},ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
                print('visual_policy_mode='+owned_mode)
                print('visual_mode='+clean(common.get('visual_mode')))
                print('SEMANTIC_IMAGE_OK=true')
                print('TITLE_READABILITY_OK=true')
                print('title_font_px='+str(font_size))
                print('title_lines='+str(line_count))
                print('found=true')
                print('batch_file='+batch)
                return 0
            except Exception as exc:
                print('owned_art_failed='+item['key']+':'+type(exc).__name__)
                if not visual_policy.get('fallback_to_legacy',True):
                    print('found=false'); print('reason=owned_art_failed'); return 1
                print('owned_art_fallback_to_legacy=true')
    s=slug(item['key']); art=f'instagram/artes/{s}.jpg'; post=f'instagram/fila/automatica/{s}.json'; batch='instagram/fila/automatica/lote-atual.json'; source_mode='fallback_visual'; semantic_ok=True; semantic_reason='text_art_no_external_photo'
    if c:
        try:
            readable,font_size,line_count=make_photo_art(clean(c['image_source_url']),art,clean(item.get('art_title') or item['title']),item['type'],clean(c.get('credito'))); source_mode='auto_commons_photo' if c.get('auto_found') else 'curated_photo'; semantic_reason=clean(c.get('semantic_reason')) or 'curated_semantic_gate'
        except Exception as exc:
            print('photo_failed='+item['key']+':'+type(exc).__name__); readable,font_size,line_count=make_original_art(art,clean(item.get('art_title') or item['title']),item['type'],item['subtitle'],item['key']); source_mode='fallback_visual'; semantic_reason='photo_failed_fallback_text_art'
    else: readable,font_size,line_count=make_original_art(art,clean(item.get('art_title') or item['title']),item['type'],item['subtitle'],item['key'])
    text_fallback=source_mode=='fallback_visual'
    title_ok=title_readability_ok(readable,font_size,line_count,text_fallback=text_fallback)
    print('title_font_px='+str(font_size)); print('title_lines='+str(line_count))
    print('title_layout_policy='+('text_fallback' if text_fallback else 'photo'))
    if not semantic_ok or not title_ok:
        print('found=false'); print('reason=quality_gate_failed'); print('SEMANTIC_IMAGE_OK='+str(bool(semantic_ok)).lower()); print('TITLE_READABILITY_OK='+str(bool(title_ok)).lower()); return 1
    common={'id':s,'idempotency_key':item['key'],'approved':True,'source_type':item['type'],'image_url':ROOT+art,'caption':item['caption'],'visual_mode':source_mode,'SEMANTIC_IMAGE_OK':True,'TITLE_READABILITY_OK':True,'semantic_reason':semantic_reason,'title_font_px':font_size,'title_lines':line_count,'original_title':item['title'],'art_title':clean(item.get('art_title') or item['title']),'title_translated_to_pt':clean(item.get('art_title') or item['title']) != clean(item['title'])}
    if source_mode in ('curated_photo','auto_commons_photo'):
        common.update({'image_source_url':clean(c['image_source_url']),'image_page_url':clean(c['source_page_url']),'image_credit':clean(c['credito']),'license_note':clean(c['licenca'])})
    else:
        common.update({'image_source_url':'','image_page_url':'','image_credit':'Arte própria do Radar Brasil 2027','license_note':'fallback_visual_original'})
    pathlib.Path(post).parent.mkdir(parents=True,exist_ok=True); pathlib.Path(post).write_text(json.dumps(common,ensure_ascii=False,indent=2)+'\n',encoding='utf-8'); pathlib.Path(batch).write_text(json.dumps({'posts':[post]},ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    print('visual_mode='+source_mode); print('SEMANTIC_IMAGE_OK=true'); print('TITLE_READABILITY_OK=true'); print('title_font_px='+str(font_size)); print('title_lines='+str(line_count)); print('found=true'); print('batch_file='+batch); return 0

if __name__=='__main__': raise SystemExit(main())
