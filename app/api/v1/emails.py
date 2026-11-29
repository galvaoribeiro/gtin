"""
Descadastro dos e-mails de ciclo de vida (LGPD).
================================================

GET  /v1/emails/unsubscribe?t=<token>  mostra a página com o botão de confirmação.
POST /v1/emails/unsubscribe?t=<token>  registra o descadastro (botão da página ou
                                        "um clique" do Gmail/Outlook, RFC 8058).

O GET não descadastra sozinho: filtros de spam e antivírus abrem os links dos
e-mails automaticamente e descadastrariam pessoas sem querer.
"""

import html

from fastapi import APIRouter, Depends, Query
from fastapi.responses import HTMLResponse
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.services.lifecycle_emails import mark_unsubscribed, verify_unsubscribe_token

router = APIRouter(prefix="/v1/emails", tags=["E-mails"])


def _page(title: str, body: str, status_code: int = 200) -> HTMLResponse:
    content = f"""<!doctype html>
<html lang="pt-BR">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <meta name="robots" content="noindex" />
  <title>{html.escape(title)} | Pesquisa GTIN</title>
</head>
<body style="font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,sans-serif;background:#f4f4f5;margin:0;padding:48px 16px;">
  <main style="max-width:480px;margin:0 auto;background:#fff;border-radius:12px;padding:32px;">
    <p style="margin:0 0 16px;font-weight:600;color:#0f766e;">Pesquisa GTIN</p>
    <h1 style="margin:0 0 12px;font-size:20px;color:#18181b;">{html.escape(title)}</h1>
    {body}
  </main>
</body>
</html>"""
    return HTMLResponse(content=content, status_code=status_code)


def _invalid_link() -> HTMLResponse:
    return _page(
        "Link inválido",
        '<p style="color:#3f3f46;line-height:1.6;">Este link de descadastro não é válido. '
        "Responda qualquer e-mail nosso pedindo o descadastro que fazemos por você.</p>",
        status_code=400,
    )


@router.get("/unsubscribe", response_class=HTMLResponse, include_in_schema=False)
def unsubscribe_page(t: str = Query("", max_length=200)):
    if verify_unsubscribe_token(t) is None:
        return _invalid_link()
    token = html.escape(t)
    return _page(
        "Parar de receber nossos e-mails?",
        '<p style="color:#3f3f46;line-height:1.6;">Você deixa de receber as dicas e os avisos de uso '
        "do Pesquisa GTIN. E-mails de segurança, como a redefinição de senha, continuam chegando.</p>"
        f'<form method="post" action="/v1/emails/unsubscribe?t={token}">'
        '<button type="submit" style="margin-top:8px;padding:10px 20px;border:0;border-radius:8px;'
        'background:#18181b;color:#fff;font-size:15px;cursor:pointer;">Confirmar descadastro</button>'
        "</form>",
    )


@router.post("/unsubscribe", response_class=HTMLResponse, include_in_schema=False)
def unsubscribe_confirm(t: str = Query("", max_length=200), db: Session = Depends(get_db)):
    user_id = verify_unsubscribe_token(t)
    if user_id is None or not mark_unsubscribed(db, user_id, source="link"):
        return _invalid_link()
    return _page(
        "Pronto, descadastro feito",
        '<p style="color:#3f3f46;line-height:1.6;">Você não vai mais receber as dicas e os avisos de uso '
        "do Pesquisa GTIN. Se mudar de ideia, responda qualquer e-mail nosso.</p>",
    )
