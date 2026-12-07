"""What an account proves before a step that could take it: its password, or one of its passkeys.

Without views and without forms, so the forms, the passkey pages and the
app's serializers all ask here, and a rule added here reaches every door.
"""

from django.contrib.auth import authenticate
from django.http import HttpRequest

from .models import CustomUser


def passwort_haelt(request: HttpRequest, benutzer: CustomUser, passwort: str) -> bool:
    """Whether the typed password is the account's, counted like a sign-in.

    Through 'authenticate()' and not 'check_password()': that way the bolt of
    'axes' counts a wrong one here as at the sign-in, and five of them lock
    this door with the others. The request has to be Django's, also for the
    API: 'axes' notes the lock on the one it gets ('TokenHolenView'). Every
    door that asks for the password asks here.
    """
    return authenticate(request, username=benutzer.get_username(), password=passwort) is not None
