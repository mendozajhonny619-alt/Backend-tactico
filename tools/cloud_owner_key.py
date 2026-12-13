"""Generate the one-owner password and deployment hash locally. No network."""
import secrets
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from nexus_cloud.security import password_hash


def main():
    password = secrets.token_urlsafe(24)
    print('Contraseña de dueño (guárdala en tu gestor; no la compartas):')
    print(password)
    print('Valor para NEXUS_OWNER_PASSWORD_HASH en Render (no en Git):')
    print(password_hash(password))


if __name__ == '__main__':
    main()
