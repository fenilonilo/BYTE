"""One-time Gmail login, read-only, for the store order e-mails of the parcels list.

Usage: python scripts/gmail_login.py [client_secret.json] [--colar]
The same flow and the same OAuth client as `google_login.py`, in a second login of its own, so
losing it never breaks Calendar and Tasks. It writes nothing: the token is shown once, for you to
put in the server's settings.

Google Cloud Console, once: enable the Gmail API, add the `gmail.readonly` scope to the consent
screen and publish the app (in "Testing", Google ends the login after 7 days).
"""

from __future__ import annotations

from google_login import login

SCOPE = "https://www.googleapis.com/auth/gmail.readonly"


def main() -> None:
    _, _, token = login(SCOPE)
    print("\nPonha esta linha na configuração do servidor e reinicie o Byte.")
    print("Ela é uma senha para ler o seu e-mail: não a mande a ninguém.\n")
    print(f"BYTE_GMAIL_REFRESH_TOKEN={token}")


if __name__ == "__main__":
    main()
