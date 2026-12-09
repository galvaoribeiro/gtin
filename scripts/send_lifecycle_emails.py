"""
Job dos e-mails de ciclo de vida (ação 3).
==========================================

Uso:
    python scripts/send_lifecycle_emails.py              # envia, se estiver ligado
    python scripts/send_lifecycle_emails.py --dry-run    # só lista quem receberia o quê
    python scripts/send_lifecycle_emails.py --preview DIR  # gera os 5 e-mails em HTML/TXT, sem banco

Roda de hora em hora como cron no Railway. Sem EMAIL_LIFECYCLE_ENABLED=true
ele só imprime o dry-run e não envia nada. Ver app/services/lifecycle_emails.py.
"""

from __future__ import annotations

import argparse
import sys
from collections import Counter
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))


SAMPLE_KEY = "sk_live_exemplo_da_sua_chave"


def _samples():
    from app.services.lifecycle_emails import Candidate

    return [
        Candidate(1, 1, "cliente@example.com", "welcome", "", {"api_key": SAMPLE_KEY, "plan": "free"}),
        Candidate(1, 1, "cliente@example.com", "activation_d2", "", {"api_key": SAMPLE_KEY, "plan": "free"}),
        Candidate(1, 1, "cliente@example.com", "tips_d7", "", {"plan": "free"}),
        Candidate(1, 1, "cliente@example.com", "quota_80", "2026-11", {
            "plan": "free", "used": 82, "limit": 100, "org_name": "Loja Exemplo",
            "month_name": "novembro", "reset_label": "1º de dezembro",
        }),
        Candidate(1, 1, "cliente@example.com", "quota_100", "2026-11", {
            "plan": "free", "used": 100, "limit": 100, "org_name": "Loja Exemplo",
            "month_name": "novembro", "reset_label": "1º de dezembro",
        }),
    ]


def preview(out_dir: Path) -> None:
    from app.services.lifecycle_emails import build_message

    out_dir.mkdir(parents=True, exist_ok=True)
    for candidate in _samples():
        msg = build_message(candidate)
        plain = msg.get_body(preferencelist=("plain",)).get_content()
        html_part = msg.get_body(preferencelist=("html",)).get_content()
        (out_dir / f"{candidate.kind}.html").write_text(html_part, encoding="utf-8")
        (out_dir / f"{candidate.kind}.txt").write_text(
            f"Assunto: {msg['Subject']}\nResponder para: {msg['Reply-To']}\n\n{plain}", encoding="utf-8"
        )
        print(f"[PREVIEW] {candidate.kind}: {msg['Subject']}")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dry-run", action="store_true", help="não envia nem grava nada")
    parser.add_argument("--preview", metavar="DIR", help="gera os e-mails de exemplo em DIR")
    parser.add_argument("--show-emails", action="store_true", help="mostra e-mails completos no dry-run")
    args = parser.parse_args()

    if args.preview:
        preview(Path(args.preview))
        return 0

    from app.core.config import settings
    from app.db.session import SessionLocal
    from app.services.lifecycle_emails import mask_email, run

    dry_run = args.dry_run or not settings.EMAIL_LIFECYCLE_ENABLED
    if not args.dry_run:
        # O job lê api_keys.source; garante a coluna mesmo se rodar antes do
        # primeiro boot da API com o conector MCP (idempotente).
        from app.db.models import ensure_oauth_schema
        from app.db.session import engine

        try:
            ensure_oauth_schema(engine)
        except Exception as exc:
            print(f"[MIGRATION] Garantia do esquema OAuth falhou: {exc}")
    db = SessionLocal()
    try:
        report = run(db, dry_run=dry_run)
    finally:
        db.close()

    show = (lambda e: e) if args.show_emails else mask_email
    mode = "DRY-RUN (nada enviado)" if report.dry_run else "ENVIO"
    print(f"[EMAILS] Modo: {mode}. Ambiente: {settings.ENVIRONMENT}.")
    if not settings.EMAIL_LIFECYCLE_ENABLED:
        print("[EMAILS] EMAIL_LIFECYCLE_ENABLED desligado: o job só simula.")
    if settings.EMAIL_ALLOWED_RECIPIENTS and settings.ENVIRONMENT == "production":
        from app.services.lifecycle_emails import allowlist_expired

        if allowlist_expired():
            print(f"[EMAILS] Allowlist expirou em {settings.EMAIL_ALLOWED_RECIPIENTS_UNTIL}: envio liberado para todos.")
        else:
            until = settings.EMAIL_ALLOWED_RECIPIENTS_UNTIL or "sem data"
            print(f"[EMAILS] Teste controlado: só a allowlist recebe (até {until}).")
    for reason in report.blockers:
        print(f"[EMAILS] Envio real bloqueado: {reason}")

    counts = Counter(c.kind for c in report.planned)
    print(f"[EMAILS] Planejados: {dict(counts) or 0}")
    for c in report.planned:
        print(f"[EMAILS]   {c.kind:<14} org={c.organization_id:<6} {show(c.email)} {c.period_key}")
    if report.skipped_not_allowed:
        print(f"[EMAILS] Fora da allowlist (não enviados): {len(report.skipped_not_allowed)}")
    if not report.dry_run:
        print(f"[EMAILS] Enviados: {len(report.sent)}. Falhas: {len(report.failed)}.")
        for c, error in report.failed:
            print(f"[EMAILS]   falha {c.kind} org={c.organization_id}: {error[:200]}")
    return 1 if report.failed else 0


if __name__ == "__main__":
    sys.exit(main())
