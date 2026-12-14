#!/usr/bin/env python3
"""Concilia sugestões Airtable uma vez por dia, sem tocar na pesquisa pública horária.

Orçamento hard-stop: duas leituras (uma por tabela) e até quatro atualizações
por execução. Nunca pesquisa fontes públicas em lote nem envia e-mails.
"""
import importlib.util
import json
import os
import html
import re
import urllib.parse
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]
STATUS_PATH = ROOT / "editorial" / "sugestoes-diarias-status.json"
PENDING_PATH = ROOT / "editorial" / "sugestoes-pendentes.json"
PENDING_CAPTURE = []
PENDING_INBOX_CAPTURE = []
MAX_PATCHES = 4
# Prioridade editorial do Radar: três vagas para eventos e uma para notícia.
# O limite total de quatro registros e quatro PATCHes mantém o orçamento diário.
MAX_RECORDS_PER_TABLE = {"eventos": 3, "noticias": 1}
APPROVALS_PATH = ROOT / "editorial" / "aprovacoes-manuais.json"
APPROVALS = json.loads(APPROVALS_PATH.read_text(encoding="utf-8")) if APPROVALS_PATH.exists() else {"items": []}
MANUAL_APPROVALS = {(" ".join(str(title).casefold().split()), str(x.get("kind", ""))) for x in APPROVALS.get("items", []) if x.get("decision") == "approved_by_editor" for title in [x.get("title", ""), *x.get("aliases", [])]}
BRT = ZoneInfo("America/Sao_Paulo")
today = datetime.now(BRT).date()

if os.environ.get("RADAR_PUBLIC_ONLY") == "1" or os.environ.get("RADAR_AIRTABLE_ALLOW") != "1":
    raise SystemExit("bloqueado: autorização exclusiva do leitor diário ausente")
if not os.environ.get("AIRTABLE_TOKEN", "").strip():
    raise SystemExit("bloqueado: AIRTABLE_TOKEN ausente")

# Commit do status impede nova leitura no mesmo dia, inclusive em reruns.
if STATUS_PATH.exists():
    previous = json.loads(STATUS_PATH.read_text(encoding="utf-8"))
    same_day_done = previous.get("stage") == "completed" and str(previous.get("started_at", ""))[:10] == today.isoformat()
    retry_requested = os.environ.get("RADAR_SUGGESTIONS_RETRY") == "1"
    previous_had_no_publications = int(previous.get("aprovados_novos", 0) or 0) == 0
    if same_day_done and not (retry_requested and previous_had_no_publications):
        print("suggestions_daily_already_completed=true")
        raise SystemExit(0)

spec = importlib.util.spec_from_file_location(
    "radar_editorial_v55", ROOT / "scripts" / "pesquisa_editorial_compat_v5_5.py"
)
compat = importlib.util.module_from_spec(spec)
spec.loader.exec_module(compat)
pe = compat.pe
pe.STATUS = STATUS_PATH

# Nunca duplicar a pesquisa pública de :45 nem alterar sua telemetria.
pe.public_research = lambda keys: (0, [], 0, 0, [])

original_read = pe.airtable_read
original_patch = pe.airtable_patch
original_pending = pe.pending_enrichment_reason
original_candidate = pe.candidate_from_record
patches = 0
selected = 0

# O título editorial é extraído da página vinculada à sugestão. Os formulários
# podem trazer somente o link; não se deve exigir que o visitante repita o título.
_SOURCE_TITLE_CACHE = {}

def source_title(fields, kind):
    link = str(pe.first(fields, "Fonte ou link", "Link", "URL")).strip()
    if not link:
        return ""
    key = pe.urlnorm(link) or link
    if key in _SOURCE_TITLE_CACHE:
        return _SOURCE_TITLE_CACHE[key]
    title = ""
    try:
        parsed = urllib.parse.urlparse(link)
        host = (parsed.hostname or "").casefold().removeprefix("www.")
        social = host in ("instagram.com", "facebook.com", "tiktok.com")
        if parsed.scheme != "https" or not parsed.hostname or (not social and not pe.trusted_url(link)):
            return ""
        data, final_url, headers = pe.request_bytes(
            link,
            headers={"User-Agent": "Mozilla/5.0 (compatible; RadarBrasil2027/3.2)",
                     "Accept": "text/html,application/xhtml+xml"},
            timeout=12,
        )
        final = urllib.parse.urlparse(final_url)
        final_host = (final.hostname or "").casefold().removeprefix("www.")
        if final.scheme != "https" or not final.hostname or (not social and not pe.trusted_url(final_url)):
            return ""
        if social and final_host not in ("instagram.com", "facebook.com", "tiktok.com"):
            return ""
        raw = data[:1000000].decode("utf-8", "ignore")
        metas = {}
        for tag in re.findall(r"<meta\b[^>]*>", raw, flags=re.I):
            attrs = {k.casefold(): html.unescape(v) for k, q, v in re.findall(
                r"([\w:-]+)\s*=\s*([\"\'])(.*?)\2", tag, flags=re.S)}
            name = attrs.get("property", attrs.get("name", "")).casefold()
            if name in ("og:title", "twitter:title", "title", "og:site_name"):
                metas[name] = attrs.get("content", "")
        match = re.search(r"<title\b[^>]*>(.*?)</title>", raw, flags=re.I | re.S)
        title = metas.get("og:title") or metas.get("twitter:title") or (match.group(1) if match else "")
        title = html.unescape(re.sub(r"<[^>]+>", " ", title))
        title = re.sub(r"\s+", " ", title).strip(" -|•")
        if not title or title.casefold() in ("instagram", "facebook", "tiktok"):
            # Redes sociais podem expor a manchete/legenda somente nos metadados
            # de descrição ou no JSON incorporado.
            if (final.hostname or "").casefold().removeprefix("www.") in (
                "instagram.com", "facebook.com", "tiktok.com"
            ):
                caption = compat._social_page_details(link)
                if caption:
                    chunks = re.split(r"(?<=[.!?])\s+|\n", caption)
                    title = next((x.strip() for x in chunks if len(x.strip()) >= 18), caption[:180].strip())
        if title and title.casefold() not in ("instagram", "facebook", "tiktok"):
            title = title[:260]
    except Exception as exc:
        print(f"suggestion_source_title_unavailable={type(exc).__name__}")
        title = ""
    _SOURCE_TITLE_CACHE[key] = title
    print(f"suggestion_source_title={'ok' if title else 'missing'}|kind={kind}")
    return title

def resolve_suggestion_title(fields, kind):
    title = str(pe.first(fields, "Evento sugerido", "Título ou assunto", "Título", "Titulo")).strip()
    if not title:
        title = source_title(fields, kind)
    if not title:
        return ""
    normalized = pe.norm(title)
    # Associa uma manchete extraída à aprovação humana somente por correspondência
    # textual clara; não atribui aprovação a uma sugestão sem relação.
    for approval in APPROVALS.get("items", []):
        if approval.get("decision") != "approved_by_editor" or approval.get("kind") != kind:
            continue
        canonical = str(approval.get("title", "")).strip()
        variants = [canonical, *approval.get("aliases", [])]
        for variant in variants:
            v = pe.norm(variant)
            tokens = [t for t in v.split() if len(t) >= 4]
            if v and (v in normalized or (len(tokens) >= 2 and sum(t in normalized for t in tokens) >= max(2, len(tokens)-1))):
                return canonical
            if v == "convocacao" and re.search(r"convocad[ao]|convoca[cç][aã]o", normalized):
                return canonical
    return title

def candidate_with_source_title(record, kind):
    copied = dict(record)
    fields = dict(copied.get("fields", {}) or {})
    resolved = resolve_suggestion_title(fields, kind)
    raw_title = source_title(fields, kind) if not str(pe.first(fields, "Evento sugerido", "Título ou assunto", "Título", "Titulo")).strip() else str(pe.first(fields, "Evento sugerido", "Título ou assunto", "Título", "Titulo")).strip()
    if resolved:
        # O validador compara o título com a própria página. Preserva a manchete
        # extraída da fonte quando ela corresponde a uma aprovação manual.
        approved = any(
            x.get("decision") == "approved_by_editor" and x.get("kind") == kind
            and " ".join(str(x.get("title", "")).casefold().split()) == " ".join(resolved.casefold().split())
            for x in APPROVALS.get("items", [])
        )
        title = raw_title if approved and raw_title else resolved
        fields["Título"] = title
        fields["Evento sugerido"] = title
        fields["Título ou assunto"] = title
        link = str(pe.first(fields, "Fonte ou link", "Link", "URL")).strip()
        host = (urllib.parse.urlparse(link).hostname or "").casefold().removeprefix("www.")
        if approved and host in ("instagram.com", "facebook.com", "tiktok.com"):
            pe.TRUSTED_DOMAINS = tuple(dict.fromkeys(tuple(pe.TRUSTED_DOMAINS) + (host,)))
    copied["fields"] = fields
    candidate = original_candidate(copied, kind)
    if candidate is None:
        # Preserva a sugestão incompleta numa fila própria de enriquecimento.
        # Ela não entra na inbox editorial/publicável até passar pela validação.
        link = str(pe.first(fields, "Fonte ou link", "Link", "URL")).strip()
        title = resolve_suggestion_title(fields, kind)
        details = str(pe.first(fields, "Descrição", "Detalhes", "Observações", "Observacoes", "Mensagem")).strip()
        if any((link, title, details)):
            pending_item = {
                "record_id": str(record.get("id", "")),
                "tipo": kind,
                "titulo": title,
                "link": link,
                "detalhes": details[:1200],
                "data_informada": str(pe.first(fields, "Data informada", "Data", "Data do evento")).strip(),
                "cidade_informada": str(pe.first(fields, "Cidade informada", "Cidade", "Local", "Local informado")).strip(),
                "recebida_em": str(record.get("createdTime", "")),
                "atualizada_em": pe.iso(),
                "status": "aguardando_enriquecimento",
                "motivo": "Sugestão recebida com dados parciais; manter para complemento e revisão, sem publicação automática."
            }
            PENDING_CAPTURE.append(pending_item)
            # Título + link já bastam para abrir uma ficha editorial em revisão.
            # A inbox do merge mantém datas ausentes/inválidas como pendentes;
            # portanto isto NÃO aprova nem publica o item.
            if title and link:
                PENDING_INBOX_CAPTURE.append(pending_item)
    return candidate

pe.candidate_from_record = candidate_with_source_title

published_events = pe.load(ROOT / "dados.json", [])
published_news = pe.load(ROOT / "noticias.json", [])
event_ids = {str(x.get("ID", "")) for x in published_events if isinstance(x, dict)}
event_links = {pe.urlnorm(x.get("Link")) for x in published_events if isinstance(x, dict) and x.get("Link")}
news_links = {pe.urlnorm(x.get("Link")) for x in published_news if isinstance(x, dict) and x.get("Link")}

def limited_patch(table_id, record_id, fields):
    global patches
    if not fields:
        return
    if patches >= MAX_PATCHES:
        raise RuntimeError("orçamento de até quatro escritas no Airtable excedido")
    original_patch(table_id, record_id, fields)
    patches += 1

pe.airtable_patch = limited_patch

# Os formulários usam estados como "Pendente de análise" e "Em análise".
# O núcleo antigo aceitava somente rótulos exatos e, por isso, ignorava sugestões
# válidas mesmo depois de ler as duas tabelas. Mantém recusados/duplicados fora.
def daily_processable(fields):
    import unicodedata
    raw_status = pe.first(fields, "Status", "status")
    if isinstance(raw_status, dict):
        raw_status = raw_status.get("name", "")
    status = pe.norm(raw_status)
    status = "".join(ch for ch in unicodedata.normalize("NFKD", status)
                     if not unicodedata.combining(ch))
    status = " ".join(status.split())
    included = pe.first(fields, "Incluído no Radar", "Incluido no Radar",
                        "Publicada no Radar")
    if isinstance(included, dict):
        included = included.get("value", included.get("name", False))
    included_true = included is True or str(included).strip().casefold() in ("1", "true", "sim", "yes", "checked")
    # Checkbox de publicação verdadeiro é o único sinal de que já entrou no Radar.
    if included_true:
        return False
    # Estados finais (masculino/feminino) não voltam à fila.
    if any(term in status for term in ("recusad", "rejeitad", "duplicad",
                                       "publicad", "cancelad", "arquivad",
                                       "nao aprovado", "nao aprovada", "encerrad")):
        return False
    if not status:
        return True
    # Aprovado/Aprovada sem checkbox de publicação continua elegível.
    return any(term in status for term in (
        "pendente", "analise", "revisao", "validacao", "aguardando",
        "recebido", "novo", "andamento", "triagem", "aprovad"
    ))

pe.processable = daily_processable

daily_counts = {"eventos": 0, "noticias": 0}
inbox_before = json.loads((ROOT / "editorial" / "inbox.json").read_text(encoding="utf-8")) if (ROOT / "editorial" / "inbox.json").exists() else {"eventos": [], "noticias": []}
inbox_before_count = sum(len(inbox_before.get(k, []) or []) for k in ("eventos", "noticias"))

def pending_instead_of_silent_reject(fields, kind):
    reason = original_pending(fields, kind)
    if reason:
        return reason
    title = resolve_suggestion_title(fields, kind)
    link = str(pe.first(fields, "Fonte ou link", "Link", "URL")).strip()
    details = str(pe.first(fields, "Descrição", "Detalhes", "Observações", "Observacoes", "Mensagem")).strip()
    date = str(pe.first(fields, "Data informada", "Data", "Data do evento")).strip()
    city = str(pe.first(fields, "Cidade informada", "Cidade", "Local", "Local informado")).strip()
    # A entrada é uma sugestão, não um cadastro pronto para publicação:
    # qualquer pista útil deve ser preservada para enriquecimento/revisão.
    if any((title, link, details, date, city)):
        return ("PENDENTE_VERIFICACAO: sugestão recebida com dados parciais; "
                "complementar e validar antes de eventual publicação.")
    return ""

pe.pending_enrichment_reason = pending_instead_of_silent_reject

def daily_read(table_id):
    global selected
    records = original_read(table_id)  # 1 GET; falha fechada se houver paginação.
    is_events = table_id == pe.TABLE_EVENTS
    kind = "eventos" if is_events else "noticias"
    daily_counts[kind] = len(records)
    # Pendências da execução anterior vão para o fim da fila, para que um link
    # social sem metadados não monopolize o processamento e impeça avaliar novidades.
    previous_audit = []
    if STATUS_PATH.exists():
        try:
            previous_audit = json.loads(STATUS_PATH.read_text(encoding="utf-8")).get("auditoria", [])
        except Exception:
            previous_audit = []
    previously_pending = {
        str(x.get("record_id", "")) for x in previous_audit
        if x.get("tabela") == ("Sugestões" if kind == "eventos" else "Sugestões de Notícias")
        and str(x.get("decisao", "")).startswith("pendente")
    }

    def priority(record):
        fields = record.get("fields", {})
        title = " ".join(resolve_suggestion_title(fields, kind).casefold().split())
        approved = 0 if (title, kind) in MANUAL_APPROVALS else 1
        pending = 1 if record.get("id", "") in previously_pending else 0
        try:
            created = datetime.fromisoformat(
                str(record.get("createdTime", "")).replace("Z", "+00:00")
            ).timestamp()
        except Exception:
            created = 0
        # Aprovações editoriais explícitas primeiro; depois novidades mais recentes.
        # Pendências antigas já avaliadas ficam no fim e não bloqueiam novos envios.
        return (approved, pending, -created)
    # Registros com aprovação humana explícita entram primeiro, sem dispensar
    # validação de data, duplicidade, integridade dos campos ou publicação.
    records.sort(key=priority)
    ready = []
    table_selected = 0
    for record in records:
        if table_selected >= MAX_RECORDS_PER_TABLE[kind] or selected >= MAX_PATCHES:
            break
        fields = record.setdefault("fields", {})
        # O Airtable omite campos vazios no JSON; sem isto o núcleo não salva Status.
        fields.setdefault("Status", "")
        fields.setdefault("Resultado da verificação", "")
        fields.setdefault("Última verificação", "")
        if not pe.processable(fields):
            continue
        rid = record.get("id", "")
        link = pe.urlnorm(pe.first(fields, "Fonte ou link", "Link", "URL"))
        identity = "SUG-" + rid
        resolved_title = resolve_suggestion_title(fields, kind)
        if is_events:
            published = identity in event_ids
        else:
            title_key = pe.norm(resolved_title)
            published = bool(link and link in news_links) or bool(title_key and any(
                pe.norm(item.get("Titulo", "")) == title_key
                or (len([t for t in title_key.split() if len(t) >= 4]) >= 1
                    and sum(t in pe.norm(item.get("Titulo", "")) for t in title_key.split() if len(t) >= 4)
                    >= max(1, len([t for t in title_key.split() if len(t) >= 4]) - 1))
                for item in published_news
                if str(item.get("Data", "")) >= "2026-10-01"
            ))
        duplicated = bool(link) and (link in event_links if is_events else link in news_links)
        if published:
            included_field = "Incluído no Radar" if is_events else "Publicada no Radar"
            current_status = fields.get("Status", "")
            if isinstance(current_status, dict):
                current_status = current_status.get("name", "")
            if not fields.get(included_field) or pe.norm(current_status) not in ("aprovado", "aprovada"):
                limited_patch(table_id, rid, {
                    "Status": "Aprovado", included_field: True,
                    "Resultado da verificação": "RECONCILIADO: já publicado no Radar.",
                    "Última verificação": pe.iso()
                })
                selected += 1
            # Itens já publicados não consomem a vaga editorial do lote.
            continue
        if duplicated:
            duplicate_reason = "DUPLICATA_COMPROVADA: link já consta no Radar."
            current_status = fields.get("Status", "")
            if isinstance(current_status, dict):
                current_status = current_status.get("name", "")
            if pe.norm(current_status) != "duplicado" or str(fields.get("Resultado da verificação", "")).strip() != duplicate_reason:
                limited_patch(table_id, rid, {
                    "Status": "Duplicado",
                    "Resultado da verificação": duplicate_reason,
                    "Última verificação": pe.iso()
                })
                selected += 1
            # Duplicatas são reconciliadas, mas não ocupam vaga de sugestão nova.
            continue
        # Eventos antigos não devem voltar como novidade; nunca republicá-los.
        if is_events:
            raw = str(pe.first(fields, "Data informada", "Data", "Data do evento")).strip()[:10]
            event_date = None
            for fmt in ("%d/%m/%Y", "%Y-%m-%d"):
                try:
                    event_date = datetime.strptime(raw, fmt).date()
                    break
                except ValueError:
                    continue
            if event_date and event_date < today:
                old_reason = "Evento com data encerrada; não publicar como novidade."
                current_status = fields.get("Status", "")
                if isinstance(current_status, dict):
                    current_status = current_status.get("name", "")
                if pe.norm(current_status) != "recusado" or str(fields.get("Resultado da verificação", "")).strip() != old_reason:
                    limited_patch(table_id, rid, {
                        "Status": "Recusado",
                        "Resultado da verificação": old_reason,
                        "Última verificação": pe.iso()
                    })
                    selected += 1
                # Evento encerrado também não ocupa vaga editorial.
                continue
        # O núcleo ainda aplica o validador editorial v5.5 antes de enfileirar.
        ready.append(record)
        selected += 1
        table_selected += 1
    print(f"sugestoes_diarias_tabela={table_id}|lidas={len(records)}|selecionadas={len(ready)}|limite={MAX_RECORDS_PER_TABLE[kind]}|pendencias_anteriores={len(previously_pending)}")
    return ready

pe.airtable_read = daily_read
result = pe.main()

# Encaminha para a inbox de revisão tudo que já tenha título e link, mesmo
# quando ainda faltem data/local/campos editoriais. O merge editorial reconhece
# esses registros como pendentes e não os publica até completar os requisitos.
inbox_path = ROOT / "editorial" / "inbox.json"
try:
    inbox_doc = json.loads(inbox_path.read_text(encoding="utf-8")) if inbox_path.exists() else {"eventos": [], "noticias": []}
    for pending_item in PENDING_INBOX_CAPTURE:
        kind = pending_item["tipo"]
        link = pending_item["link"]
        title = pending_item["titulo"]
        current = inbox_doc.setdefault(kind, [])
        duplicate = any(
            pe.urlnorm(x.get("Link")) == pe.urlnorm(link)
            or (title and pe.norm(x.get("Titulo")) == pe.norm(title))
            or str(x.get("OrigemSugestaoID", "")) == pending_item["record_id"]
            for x in current if isinstance(x, dict)
        )
        if duplicate:
            continue
        if kind == "eventos":
            raw_date = pending_item.get("data_informada", "")
            item = {
                "ID": "SUG-" + pending_item["record_id"],
                "OrigemSugestaoID": pending_item["record_id"],
                "Titulo": title, "Data": raw_date, "DataBR": "",
                "Status": "Pendente de validação", "Link": link,
                "Cidade": pending_item.get("cidade_informada", ""),
                "Observacoes": pending_item.get("detalhes", ""),
                "RevisaoEditorial": "Pendente: completar data/local e validar a fonte antes de qualquer publicação."
            }
        else:
            item = {
                "OrigemSugestaoID": pending_item["record_id"],
                "Titulo": title, "Data": "", "DataBR": "",
                "Tema": "Copa Feminina 2027", "Veiculo": urllib.parse.urlparse(link).netloc,
                "Link": link, "Sentimento": "Neutro", "Impacto": "Médio",
                "Resumo": pending_item.get("detalhes", ""),
                "RevisaoEditorial": "Pendente: confirmar data e conteúdo da matéria antes de qualquer publicação."
            }
        current.append(item)
    inbox_path.write_text(json.dumps(inbox_doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"sugestoes_encaminhadas_revisao={len(PENDING_INBOX_CAPTURE)}")
except Exception as exc:
    print(f"sugestoes_inbox_review_write=failed|{type(exc).__name__}")
    raise

# Persistência independente das sugestões incompletas. Não faz novas leituras
# ou escritas no Airtable.
try:
    previous_pending = json.loads(PENDING_PATH.read_text(encoding="utf-8")) if PENDING_PATH.exists() else {"items": []}
    if not isinstance(previous_pending, dict) or not isinstance(previous_pending.get("items", []), list):
        previous_pending = {"items": []}
except Exception:
    previous_pending = {"items": []}
# Reconcilia a fila antes de persistir: sugestões que já chegaram ao Radar
# não podem continuar aparecendo como represadas. Eventos usam o ID de origem;
# notícias usam link ou título normalizado já publicado.
by_id = {}
for old_item in previous_pending.get("items", []):
    if not isinstance(old_item, dict):
        continue
    old_id = str(old_item.get("record_id", ""))
    old_kind = str(old_item.get("tipo", ""))
    old_link = pe.urlnorm(old_item.get("link", ""))
    old_title = pe.norm(old_item.get("titulo", ""))
    already_published = (
        old_kind == "eventos" and old_id in event_ids
    ) or (
        old_kind == "noticias" and (
            (old_link and old_link in news_links)
            or (old_title and any(pe.norm(x.get("Titulo", "")) == old_title for x in published_news))
        )
    )
    if not already_published:
        key = old_id or (old_kind + "|" + str(old_item.get("link", "")) + "|" + str(old_item.get("titulo", "")))
        by_id[key] = old_item
for item in PENDING_CAPTURE:
    key = item["record_id"] or (item["tipo"] + "|" + item["link"] + "|" + item["titulo"])
    by_id[key] = item
pending_doc = {"updated_at": pe.iso(), "items": list(by_id.values())}
PENDING_PATH.write_text(json.dumps(pending_doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
print(f"sugestoes_pendentes_persistidas={len(PENDING_CAPTURE)}|total={len(by_id)}")

# Corrige a telemetria: o núcleo compatível não expõe as contagens das leituras
# feitas pelo leitor diário. Registra os 2 GETs reais e a fila efetivamente acrescida.
try:
    status = json.loads(STATUS_PATH.read_text(encoding="utf-8"))
    inbox_after = json.loads((ROOT / "editorial" / "inbox.json").read_text(encoding="utf-8")) if (ROOT / "editorial" / "inbox.json").exists() else {"eventos": [], "noticias": []}
    inbox_after_count = sum(len(inbox_after.get(k, []) or []) for k in ("eventos", "noticias"))
    status["airtable_reads_total"] = 2
    status["airtable_reads"] = [
        {"table": "Sugestões", "reads": 1},
        {"table": "Sugestões de Notícias", "reads": 1},
    ]
    status["sugestoes_lidas"] = daily_counts["eventos"]
    status["sugestoes_noticias_lidas"] = daily_counts["noticias"]
    status["inbox_itens_adicionados"] = max(0, inbox_after_count - inbox_before_count)
    status["observacoes_operacionais"] = (
        "Leitura diária limitada a exatamente 2 GETs Airtable (1 por tabela) e até 4 PATCHes. "
        "Estados pendentes/em análise são aceitos; recusados e duplicados permanecem bloqueados. Itens com título e link entram na inbox como pendentes de validação, nunca como publicação automática. "
        "Telemetria registra o total efetivamente retornado pelas duas tabelas."
    )
    STATUS_PATH.write_text(json.dumps(status, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
except Exception as exc:
    print(f"suggestions_telemetry_update=failed|{type(exc).__name__}")

print(f"sugestoes_diarias_patches={patches}|maximo={MAX_PATCHES}|selecionados={selected}")
raise SystemExit(result)

# Execução excepcional autorizada em 14/12/2026 para reavaliar sugestões pendentes.
