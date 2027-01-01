"""Turn a password into the hash that goes into OFFICE_PASSWORD_HASH or CHAT_PASSWORD_HASH.

Usage: python tools/hash_password.py     (it asks for the password; nothing is shown or saved)
"""
import getpass
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))

from pa.auth import hash_password  # noqa: E402

MIN_LENGTH = 8


def main():
    password = getpass.getpass('Password: ').strip()
    if len(password) < MIN_LENGTH:
        raise SystemExit('Please use at least %d characters.' % MIN_LENGTH)
    if len(password) > 64:
        raise SystemExit('Please use at most 64 characters.')
    if getpass.getpass('The same password again: ').strip() != password:
        raise SystemExit('The two passwords are different.')
    print(hash_password(password))


if __name__ == '__main__':
    main()
