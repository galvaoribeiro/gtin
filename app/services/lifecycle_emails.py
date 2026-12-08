"""
E-mails de ciclo de vida (ação 3 do plano de assinaturas).
==========================================================

Tipos:
- welcome        (dia 0)  chave de API e curl pronto
- activation_d2  (dia 2)  só para quem ainda não consultou
- tips_d7        (dia 7)  lote, Bulk e integração, para quem já consultou
- quota_80       aviso aos 80% da cota do mês
- quota_100      aviso aos 100% da cota do mês

Regras de segurança (ver também scripts/send_lifecycle_emails.py):
- Nada é enviado com EMAIL_LIFECYCLE_ENABLED desligado (o padrão).
- Boas-vindas, dia 2 e dia 7 só para contas criadas a partir de EMAIL_LIFECYCLE_START.
- EMAIL_EXCLUDED_ORG_IDS nunca recebe nada.
- Fora de produção, só destinatários em EMAIL_ALLOWED_RECIPIENTS.
- Em produção, o envio real exige EMAIL_EXCLUDED_ORG_IDS definido (ids, ou "none"
  para registrar a decisão de não excluir ninguém).
- Todo e-mail tem link de descadastro (LGPD); quem se descadastra não recebe mais.
- Cada (usuário, tipo, período) é enviado uma única vez (tabela email_log).
"""

from __future__ import annotations

import hashlib
import hmac
import html
import logging
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from email.message import EmailMessage
from email.utils import make_msgid
from typing import Callable, Optional

import pytz
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.usage import get_current_month_start_sao_paulo
from app.db.models import (
    API_KEY_SOURCE_MANUAL,
    ApiKey,
    EmailLog,
    EmailUnsubscribe,
    Organization,
    OrganizationUsageMonthly,
    User,
)
from app.services.api_key_service import ONBOARDING_SAMPLE_GTIN

logger = logging.getLogger(__name__)

SAO_PAULO_TZ = pytz.timezone("America/Sao_Paulo")

KINDS = ("welcome", "activation_d2", "tips_d7", "quota_80", "quota_100")

# Janelas em horas desde o cadastro (permite atraso se o job ficar parado).
WELCOME_WINDOW_HOURS = (0, 48)
ACTIVATION_D2_WINDOW_HOURS = (48, 120)
TIPS_D7_WINDOW_HOURS = (168, 240)
# Dia 2 e dia 7 só em horário comercial de Brasília.
BUSINESS_HOURS_BRT = (9, 19)
MAX_FAILURES_PER_EMAIL = 3
# Intervalo mínimo entre dois e-mails de boas-vindas/dia 2/dia 7 para a mesma pessoa.
MIN_HOURS_BETWEEN_LIFECYCLE_EMAILS = 20
LIFECYCLE_KINDS = ("welcome", "activation_d2", "tips_d7")

PLAN_NAMES = {
    "free": "Free",
    "basic": "Basic",
    "starter": "Starter",
    "pro": "Pro",
    "advanced": "Advanced",
    "enterprise": "Enterprise",
}

# Próximo passo sugerido em cada plano quando a cota aperta.
UPGRADE_SUGGESTIONS = {
    "free": [
        ("basic", "Basic: 1.000 consultas por mês por R$ 49,90"),
        ("starter", "Starter: 5.000 consultas por mês, com consulta em lote, por R$ 199,90"),
    ],
    "basic": [("starter", "Starter: 5.000 consultas por mês, com consulta em lote, por R$ 199,90")],
    "starter": [("pro", "Pro: 20.000 consultas por mês por R$ 399,90")],
    "pro": [("advanced", "Advanced: 100.000 consultas por mês por R$ 899,90")],
    "advanced": [],
}

MONTHS_PT = [
    "janeiro", "fevereiro", "março", "abril", "maio", "junho",
    "julho", "agosto", "setembro", "outubro", "novembro", "dezembro",
]


# =============================================================================
# Configuração
# =============================================================================

def _csv(value: str) -> list[str]:
    return [item.strip() for item in (value or "").split(",") if item.strip()]


NO_EXCLUSIONS = "none"


def exclusion_list_decided() -> bool:
    """True quando a lista foi definida: com ids ou explicitamente "none" (sem exclusões)."""
    return bool(settings.EMAIL_EXCLUDED_ORG_IDS.strip())


def excluded_org_ids() -> set[int]:
    ids: set[int] = set()
    for item in _csv(settings.EMAIL_EXCLUDED_ORG_IDS):
        if item.lower() == NO_EXCLUSIONS:
            continue
        try:
            ids.add(int(item))
        except ValueError:
            logger.warning("EMAIL_EXCLUDED_ORG_IDS: valor ignorado %r", item)
    return ids


def _brt_midnight_utc(value: str) -> Optional[datetime]:
    """'AAAA-MM-DD' -> meia-noite em Brasília, como datetime UTC sem fuso."""
    if not value:
        return None
    day = date.fromisoformat(value)
    local = SAO_PAULO_TZ.localize(datetime(day.year, day.month, day.day))
    return local.astimezone(pytz.utc).replace(tzinfo=None)


def lifecycle_start() -> Optional[datetime]:
    """Data mínima de cadastro para boas-vindas e dias 2/7 (meia-noite BRT, em UTC)."""
    return _brt_midnight_utc(settings.EMAIL_LIFECYCLE_START)


def allowlist_expired(now_utc: Optional[datetime] = None) -> bool:
    """
    Em produção, a allowlist (teste controlado) deixa de valer na data
    EMAIL_ALLOWED_RECIPIENTS_UNTIL (meia-noite BRT). Fora de produção ela vale sempre.
    """
    if settings.ENVIRONMENT != "production":
        return False
    until = _brt_midnight_utc(settings.EMAIL_ALLOWED_RECIPIENTS_UNTIL)
    return until is not None and (now_utc or datetime.utcnow()) >= until


def recipient_allowed(email: str, now_utc: Optional[datetime] = None) -> bool:
    """Fora de produção, só a allowlist recebe. Em produção, todos (ou a allowlist, enquanto valer)."""
    allowed = [item.lower() for item in _csv(settings.EMAIL_ALLOWED_RECIPIENTS)]
    if settings.ENVIRONMENT == "production" and (not allowed or allowlist_expired(now_utc)):
        return True
    email = (email or "").lower()
    for item in allowed:
        if item.startswith("@") and email.endswith(item):
            return True
        if email == item:
            return True
    return False


def real_send_blockers() -> list[str]:
    """Motivos que impedem o envio real (vazio = pode enviar)."""
    reasons = []
    if not settings.EMAIL_LIFECYCLE_ENABLED:
        reasons.append("EMAIL_LIFECYCLE_ENABLED está desligado")
    if not settings.EMAIL_LIFECYCLE_START:
        reasons.append("EMAIL_LIFECYCLE_START não definido")
    if not settings.SMTP_HOST:
        reasons.append("SMTP não configurado")
    if settings.ENVIRONMENT == "production" and not exclusion_list_decided():
        reasons.append('produção exige EMAIL_EXCLUDED_ORG_IDS (ids separados por vírgula, ou "none" para nenhuma exclusão)')
    if settings.ENVIRONMENT != "production" and not _csv(settings.EMAIL_ALLOWED_RECIPIENTS):
        reasons.append("fora de produção é preciso EMAIL_ALLOWED_RECIPIENTS")
    return reasons


# =============================================================================
# Descadastro
# =============================================================================

def _unsubscribe_secret() -> bytes:
    return (settings.EMAIL_UNSUBSCRIBE_SECRET or settings.JWT_SECRET_KEY).encode("utf-8")


def _signature(user_id: int) -> str:
    return hmac.new(_unsubscribe_secret(), f"unsubscribe:{user_id}".encode(), hashlib.sha256).hexdigest()[:32]


def unsubscribe_token(user_id: int) -> str:
    return f"{user_id}.{_signature(user_id)}"


def verify_unsubscribe_token(token: str) -> Optional[int]:
    try:
        raw_id, signature = (token or "").split(".", 1)
        user_id = int(raw_id)
    except ValueError:
        return None
    if user_id <= 0 or not hmac.compare_digest(signature, _signature(user_id)):
        return None
    return user_id


def unsubscribe_url(user_id: int) -> str:
    return f"{settings.API_PUBLIC_BASE_URL}/v1/emails/unsubscribe?t={unsubscribe_token(user_id)}"


def mark_unsubscribed(db: Session, user_id: int, source: str) -> bool:
    """Registra o descadastro. Devolve False se o usuário não existe."""
    if db.get(User, user_id) is None:
        return False
    if db.get(EmailUnsubscribe, user_id) is None:
        db.add(EmailUnsubscribe(user_id=user_id, source=source))
        db.commit()
    return True


# =============================================================================
# Conteúdo
# =============================================================================

@dataclass
class Candidate:
    user_id: int
    organization_id: int
    email: str
    kind: str
    period_key: str = ""
    context: dict = field(default_factory=dict)


def _frontend(path: str) -> str:
    return f"{settings.FRONTEND_BASE_URL.rstrip('/')}{path}"


def _curl(api_key: Optional[str]) -> str:
    key = api_key or "SUA_CHAVE"
    return f'curl -H "X-API-Key: {key}" {settings.API_PUBLIC_BASE_URL}/v1/gtins/{ONBOARDING_SAMPLE_GTIN}'


def _upgrade_blocks(plan: str) -> list[tuple]:
    suggestions = UPGRADE_SUGGESTIONS.get(plan, [])
    if not suggestions:
        return [("p", "Para um volume maior, responda este e-mail e montamos um plano sob medida.")]
    blocks: list[tuple] = [("ul", [label for _, label in suggestions])]
    first_plan = suggestions[0][0]
    # Passa pelo login (ou vai direto, se já logado) e cai na cobrança com o plano escolhido.
    blocks.append(("button", "Ver planos", _frontend(f"/login?plan={first_plan}")))
    return blocks


def render(candidate: Candidate) -> tuple[str, list[tuple]]:
    """Assunto e blocos de conteúdo do e-mail. Blocos: p, code, ul, button."""
    ctx = candidate.context
    kind = candidate.kind

    if kind == "welcome":
        # Sem a chave completa e sem curl: o Outlook/Hotmail tratava a mensagem
        # como possível phishing de credencial. A chave fica visível no painel.
        blocks: list[tuple] = [
            ("p", "Olá,"),
            ("p", "Sua conta no Pesquisa GTIN está criada e a sua chave de API já está ativa no painel."),
            ("p", f"Para ver como funciona, faça uma consulta de teste com o GTIN {ONBOARDING_SAMPLE_GTIN} "
                  "(Coca-Cola 2 L): a resposta traz descrição, marca, NCM e CEST do produto."),
            ("button", "Fazer minha primeira consulta", _frontend("/dashboard")),
            ("p", f"Para integrar ao seu sistema, a documentação da API está em {_frontend('/docs')}. "
                  "O plano Free inclui 100 consultas por mês."),
            ("p", "Ficou com dúvida? É só responder este e-mail."),
        ]
        return "Sua conta no Pesquisa GTIN está pronta", blocks

    if kind == "activation_d2":
        blocks = [
            ("p", "Olá,"),
            ("p", f"Sua conta está pronta. Para testar agora, abra o painel e consulte o GTIN {ONBOARDING_SAMPLE_GTIN}."),
            ("button", "Fazer a primeira consulta", _frontend("/dashboard")),
            ("p", "Pela API:"),
            ("code", _curl(None)),
            ("p", "Sua chave está no painel, em Chave de Acesso."),
            ("p", "Se você precisa enriquecer um catálogo inteiro de uma vez, o serviço Bulk entrega um CSV em 24 a 48 horas, cobrando só os GTINs encontrados."),
            ("button", "Conhecer o Bulk", _frontend("/bulk")),
        ]
        return "Sua primeira consulta no Pesquisa GTIN leva 1 minuto", blocks

    if kind == "tips_d7":
        blocks = [
            ("p", "Olá,"),
            ("p", "Você já está consultando produtos no Pesquisa GTIN. Três formas de ganhar tempo:"),
            ("ul", [
                "Consulta em lote: POST /v1/gtins/batch com vários GTINs por chamada (5 no Starter, 10 no Pro, 20 no Advanced).",
                "Catálogo inteiro de uma vez: no Bulk você envia a lista e recebe um CSV com descrição, marca, NCM e CEST em 24 a 48 horas, pagando só os GTINs encontrados.",
                "Cadastro automático no ERP: chame GET /v1/gtins/{gtin} quando o operador bipar o código, e NCM e CEST já entram preenchidos.",
            ]),
            ("button", "Ver a documentação", _frontend("/docs")),
        ]
        if ctx.get("plan") == "free":
            blocks += [
                ("p", "Quando as 100 consultas do Free ficarem pouco:"),
                *_upgrade_blocks("free"),
            ]
        blocks.append(("p", "Ficou com dúvida? É só responder este e-mail."))
        return "3 formas de tirar mais do Pesquisa GTIN", blocks

    if kind in ("quota_80", "quota_100"):
        plan = ctx.get("plan", "free")
        plan_name = PLAN_NAMES.get(plan, plan)
        used = f"{ctx.get('used', 0):,}".replace(",", ".")
        limit = f"{ctx.get('limit', 0):,}".replace(",", ".")
        month = ctx.get("month_name", "")
        org = ctx.get("org_name") or "sua conta"
        if kind == "quota_80":
            subject = "Você já usou 80% das consultas do mês"
            intro = (
                f"A conta {org} usou {used} das {limit} consultas de {month} no plano {plan_name}. "
                "Quando chegar a 100%, novas consultas ficam bloqueadas até o dia 1º."
            )
        else:
            subject = "Suas consultas do mês acabaram"
            intro = (
                f"A conta {org} usou as {limit} consultas de {month} do plano {plan_name}. "
                f"As consultas voltam em {ctx.get('reset_label', 'dia 1º')}, ou na hora se você mudar de plano."
            )
        blocks = [("p", "Olá,"), ("p", intro), *_upgrade_blocks(plan)]
        blocks.append((
            "p",
            "Se a ideia é enriquecer um catálogo grande de uma vez, sem integrar a API, o Bulk entrega "
            f"um CSV pronto e cobra só os GTINs encontrados: {_frontend('/bulk')}",
        ))
        return subject, blocks

    raise ValueError(f"Tipo de e-mail desconhecido: {kind}")


def _plain(blocks: list[tuple], unsubscribe: str) -> str:
    parts = []
    for block in blocks:
        if block[0] in ("p", "code"):
            parts.append(block[1])
        elif block[0] == "ul":
            parts.append("\n".join(f"- {item}" for item in block[1]))
        elif block[0] == "button":
            parts.append(f"{block[1]}: {block[2]}")
    parts.append("Equipe Pesquisa GTIN")
    parts.append(f"Para não receber mais estes e-mails: {unsubscribe}")
    return "\n\n".join(parts)


def _html(blocks: list[tuple], unsubscribe: str) -> str:
    esc = html.escape
    body = []
    for block in blocks:
        if block[0] == "p":
            body.append(f'<p style="margin:0 0 16px;color:#27272a;font-size:15px;line-height:1.6;">{esc(block[1])}</p>')
        elif block[0] == "code":
            body.append(
                '<pre style="margin:0 0 16px;padding:12px;background:#18181b;color:#f4f4f5;border-radius:8px;'
                f'font-size:12px;line-height:1.5;white-space:pre-wrap;word-break:break-all;">{esc(block[1])}</pre>'
            )
        elif block[0] == "ul":
            items = "".join(f'<li style="margin:0 0 8px;">{esc(item)}</li>' for item in block[1])
            body.append(f'<ul style="margin:0 0 16px;padding-left:20px;color:#27272a;font-size:15px;line-height:1.6;">{items}</ul>')
        elif block[0] == "button":
            body.append(
                f'<p style="margin:0 0 20px;"><a href="{esc(block[2])}" style="display:inline-block;padding:10px 24px;'
                'background:#0f766e;color:#ffffff;text-decoration:none;border-radius:8px;font-weight:600;font-size:14px;">'
                f"{esc(block[1])}</a></p>"
            )
    return f"""\
<html>
<body style="font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,sans-serif;background:#f4f4f5;padding:32px 0;margin:0;">
  <table width="100%" cellpadding="0" cellspacing="0" style="max-width:560px;margin:0 auto;background:#ffffff;border-radius:12px;">
    <tr><td style="padding:24px 32px 8px;"><strong style="font-size:18px;color:#0f766e;">Pesquisa GTIN</strong></td></tr>
    <tr><td style="padding:16px 32px 8px;">
      {''.join(body)}
      <p style="margin:0 0 16px;color:#27272a;font-size:15px;">Equipe Pesquisa GTIN</p>
    </td></tr>
    <tr><td style="padding:16px 32px 24px;border-top:1px solid #e4e4e7;">
      <p style="margin:0;color:#71717a;font-size:12px;line-height:1.5;">
        Você recebe este e-mail porque tem uma conta no Pesquisa GTIN.
        <a href="{esc(unsubscribe)}" style="color:#71717a;">Não quero mais receber estes e-mails</a>.
      </p>
    </td></tr>
  </table>
</body>
</html>"""


def build_message(candidate: Candidate) -> EmailMessage:
    subject, blocks = render(candidate)
    unsubscribe = unsubscribe_url(candidate.user_id)

    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = settings.SMTP_FROM
    msg["To"] = candidate.email
    if settings.EMAIL_REPLY_TO:
        msg["Reply-To"] = settings.EMAIL_REPLY_TO
    msg["Message-ID"] = make_msgid(domain="pesquisagtin.com.br")
    # Descadastro em um clique (RFC 8058), aceito por Gmail e Outlook.
    msg["List-Unsubscribe"] = f"<{unsubscribe}>"
    msg["List-Unsubscribe-Post"] = "List-Unsubscribe=One-Click"
    msg.set_content(_plain(blocks, unsubscribe))
    msg.add_alternative(_html(blocks, unsubscribe), subtype="html")
    return msg


# =============================================================================
# Seleção
# =============================================================================

def _first_active_key(db: Session, org_id: int) -> Optional[str]:
    key = (
        db.query(ApiKey)
        .filter(
            ApiKey.organization_id == org_id,
            ApiKey.is_active.is_(True),
            ApiKey.source == API_KEY_SOURCE_MANUAL,
        )
        .order_by(ApiKey.id.asc())
        .first()
    )
    return key.key if key else None


def _orgs_with_success(db: Session) -> set[int]:
    rows = (
        db.query(OrganizationUsageMonthly.organization_id)
        .filter(OrganizationUsageMonthly.success_count > 0)
        .distinct()
        .all()
    )
    return {row[0] for row in rows}


def _sent_keys(db: Session) -> set[tuple[int, str, str]]:
    rows = db.query(EmailLog.user_id, EmailLog.kind, EmailLog.period_key).filter(EmailLog.status == "sent").all()
    return {(r[0], r[1], r[2]) for r in rows}


def _last_lifecycle_sent(db: Session) -> dict[int, datetime]:
    rows = (
        db.query(EmailLog.user_id, func.max(EmailLog.created_at))
        .filter(EmailLog.status == "sent", EmailLog.kind.in_(LIFECYCLE_KINDS))
        .group_by(EmailLog.user_id)
        .all()
    )
    return {r[0]: r[1] for r in rows}


def _failure_counts(db: Session) -> dict[tuple[int, str, str], int]:
    rows = (
        db.query(EmailLog.user_id, EmailLog.kind, EmailLog.period_key, func.count(EmailLog.id))
        .filter(EmailLog.status == "failed")
        .group_by(EmailLog.user_id, EmailLog.kind, EmailLog.period_key)
        .all()
    )
    return {(r[0], r[1], r[2]): r[3] for r in rows}


def _base_users(db: Session):
    unsubscribed = db.query(EmailUnsubscribe.user_id)
    query = (
        db.query(User, Organization)
        .join(Organization, Organization.id == User.organization_id)
        .filter(User.is_active.is_(True))
        .filter(User.role != "admin")
        .filter(~User.id.in_(unsubscribed))
    )
    excluded = excluded_org_ids()
    if excluded:
        query = query.filter(~Organization.id.in_(excluded))
    return query


def _hours_since(created_at: datetime, now_utc: datetime) -> float:
    return (now_utc - created_at).total_seconds() / 3600


def find_candidates(db: Session, now_utc: Optional[datetime] = None) -> list[Candidate]:
    """Lista quem deve receber o quê agora. Não envia nem grava nada."""
    now_utc = now_utc or datetime.utcnow()
    now_brt = pytz.utc.localize(now_utc).astimezone(SAO_PAULO_TZ)
    business_hours = BUSINESS_HOURS_BRT[0] <= now_brt.hour < BUSINESS_HOURS_BRT[1]

    sent = _sent_keys(db)
    failures = _failure_counts(db)
    with_success = _orgs_with_success(db)
    last_lifecycle = _last_lifecycle_sent(db)
    start = lifecycle_start()

    def eligible(user_id: int, kind: str, period_key: str = "") -> bool:
        key = (user_id, kind, period_key)
        return key not in sent and failures.get(key, 0) < MAX_FAILURES_PER_EMAIL

    candidates: list[Candidate] = []
    users = _base_users(db).all()

    # Boas-vindas, dia 2 e dia 7: só contas novas (a partir de EMAIL_LIFECYCLE_START).
    if start is not None:
        for user, org in users:
            if user.created_at is None or user.created_at < start:
                continue
            last = last_lifecycle.get(user.id)
            if last is not None and _hours_since(last, now_utc) < MIN_HOURS_BETWEEN_LIFECYCLE_EMAILS:
                continue
            hours = _hours_since(user.created_at, now_utc)
            plan = org.effective_plan
            has_success = org.id in with_success

            if WELCOME_WINDOW_HOURS[0] <= hours < WELCOME_WINDOW_HOURS[1] and eligible(user.id, "welcome"):
                candidates.append(Candidate(user.id, org.id, user.email, "welcome", "", {
                    "api_key": _first_active_key(db, org.id), "plan": plan,
                }))
            elif (
                business_hours
                and ACTIVATION_D2_WINDOW_HOURS[0] <= hours < ACTIVATION_D2_WINDOW_HOURS[1]
                and not has_success
                and eligible(user.id, "activation_d2")
            ):
                candidates.append(Candidate(user.id, org.id, user.email, "activation_d2", "", {
                    "api_key": _first_active_key(db, org.id), "plan": plan,
                }))
            elif (
                business_hours
                and TIPS_D7_WINDOW_HOURS[0] <= hours < TIPS_D7_WINDOW_HOURS[1]
                and has_success
                and eligible(user.id, "tips_d7")
            ):
                candidates.append(Candidate(user.id, org.id, user.email, "tips_d7", "", {"plan": plan}))

    # Avisos de cota: qualquer conta (exceto excluídas), uma vez por mês.
    month_start = get_current_month_start_sao_paulo()
    period_key = month_start.strftime("%Y-%m")
    usage = {
        row.organization_id: row.success_count
        for row in db.query(OrganizationUsageMonthly).filter(OrganizationUsageMonthly.usage_month == month_start)
    }
    next_month = (month_start.replace(day=28) + timedelta(days=4)).replace(day=1)
    for user, org in users:
        plan = org.effective_plan
        limit = org.monthly_limit or 0
        used = int(usage.get(org.id, 0) or 0)
        if plan == "enterprise" or limit <= 0 or used < 0.8 * limit:
            continue
        kind = "quota_100" if used >= limit else "quota_80"
        if kind == "quota_80" and not eligible(user.id, "quota_80", period_key):
            continue
        if kind == "quota_100" and not eligible(user.id, "quota_100", period_key):
            continue
        candidates.append(Candidate(user.id, org.id, user.email, kind, period_key, {
            "plan": plan,
            "used": used,
            "limit": limit,
            "org_name": org.name,
            "month_name": MONTHS_PT[month_start.month - 1],
            "reset_label": f"1º de {MONTHS_PT[next_month.month - 1]}",
        }))

    return candidates


# =============================================================================
# Execução
# =============================================================================

@dataclass
class RunReport:
    dry_run: bool
    blockers: list[str] = field(default_factory=list)
    planned: list[Candidate] = field(default_factory=list)
    skipped_not_allowed: list[Candidate] = field(default_factory=list)
    sent: list[Candidate] = field(default_factory=list)
    failed: list[tuple[Candidate, str]] = field(default_factory=list)


def mask_email(email: str) -> str:
    local, _, domain = (email or "").partition("@")
    return f"{local[:2]}***@{domain}" if domain else "***"


def run(
    db: Session,
    dry_run: bool = True,
    now_utc: Optional[datetime] = None,
    sender: Optional[Callable[[EmailMessage], None]] = None,
) -> RunReport:
    """Seleciona e (fora do dry-run) envia os e-mails, registrando em email_log."""
    from app.services.email_service import send_message

    sender = sender or send_message
    report = RunReport(dry_run=dry_run)

    # No dry-run os bloqueios só são informados; no envio real, impedem tudo.
    report.blockers = real_send_blockers()
    if not dry_run and report.blockers:
        return report

    for candidate in find_candidates(db, now_utc):
        if not recipient_allowed(candidate.email, now_utc):
            report.skipped_not_allowed.append(candidate)
            continue
        report.planned.append(candidate)

    if dry_run:
        return report

    for candidate in report.planned[: max(settings.EMAIL_MAX_PER_RUN, 0)]:
        try:
            sender(build_message(candidate))
        except Exception as exc:  # SMTP, rede, configuração
            logger.exception("Falha ao enviar %s para usuário %s", candidate.kind, candidate.user_id)
            db.add(EmailLog(
                user_id=candidate.user_id,
                organization_id=candidate.organization_id,
                kind=candidate.kind,
                period_key=candidate.period_key,
                status="failed",
                error=str(exc)[:500],
            ))
            db.commit()
            report.failed.append((candidate, str(exc)))
            continue

        db.add(EmailLog(
            user_id=candidate.user_id,
            organization_id=candidate.organization_id,
            kind=candidate.kind,
            period_key=candidate.period_key,
            status="sent",
        ))
        db.commit()
        report.sent.append(candidate)

    return report
