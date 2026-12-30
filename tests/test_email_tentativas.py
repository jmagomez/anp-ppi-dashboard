"""Segunda tentativa de envio.

O cron so manda o e-mail na segunda-feira. Um 4.x.x do Gmail e passageiro por
definicao e, sem repeticao, custaria a edicao da semana.
"""

import smtplib

import email_semanal as m
import pytest

E451 = smtplib.SMTPDataError(451, b"4.3.0 Mail server temporarily rejected message")


@pytest.fixture
def rodar(monkeypatch):
    """Roda `enviar` com SMTP falso; cada tentativa consome um item de `erros`."""
    def _rodar(erros, na_conexao=False, porta="587"):
        aceitas, esperas, fila, chamadas = [], [], list(erros), []

        def proximo():
            e = fila.pop(0)
            if e:
                raise e

        class Falso:
            def __init__(self, *a, **k):
                if na_conexao:
                    proximo()

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def starttls(self, **k):
                chamadas.append("starttls")

            def login(self, *a):
                chamadas.append("login")

            def send_message(self, msg):
                if not na_conexao:
                    proximo()
                aceitas.append(msg["Subject"])

        monkeypatch.setattr(m.smtplib, "SMTP", Falso)
        monkeypatch.setattr(m.smtplib, "SMTP_SSL", Falso)
        monkeypatch.setattr(m.time, "sleep", esperas.append)
        for k, v in {"SMTP_HOST": "h", "SMTP_USER": "a@b.c", "SMTP_PASS": "x",
                     "SMTP_PORT": porta, "MAIL_TO": "a@b.c"}.items():
            monkeypatch.setenv(k, v)
        try:
            m.enviar("assunto", "texto", "<p>html</p>", [])
            erro = None
        except OSError as exc:
            erro = exc
        return aceitas, esperas, chamadas, erro
    return _rodar


@pytest.mark.parametrize("erro, na_conexao", [
    (E451, False),
    (smtplib.SMTPRecipientsRefused({"a@b.c": (450, b"4.2.1")}), False),
    (TimeoutError("timed out"), True),
])
def test_recusa_passageira_envia_uma_vez_na_segunda(rodar, erro, na_conexao):
    aceitas, esperas, _, falha = rodar([erro, None], na_conexao)
    assert falha is None
    assert aceitas == ["assunto"]
    assert esperas == [m.ESPERA_ENTRE_TENTATIVAS_S]


@pytest.mark.parametrize("erro", [
    smtplib.SMTPDataError(552, b"5.2.3 too large"),
    # Caiu depois de comecar a enviar: o Gmail pode ter aceitado; repetir duplicaria.
    smtplib.SMTPServerDisconnected("caiu"),
])
def test_recusa_definitiva_ou_ambigua_nao_repete(rodar, erro):
    aceitas, esperas, _, falha = rodar([erro, None])
    assert falha is erro
    assert not aceitas and not esperas


def test_duas_recusas_viram_erro(rodar):
    aceitas, esperas, _, falha = rodar([E451, E451])
    assert falha is E451
    assert not aceitas and len(esperas) == 1


@pytest.mark.parametrize("porta, esperado", [
    ("587", ["starttls", "login"]), ("465", ["login"]),
])
def test_a_senha_so_vai_depois_do_tls(rodar, porta, esperado):
    _, _, chamadas, falha = rodar([None], porta=porta)
    assert falha is None and chamadas == esperado
