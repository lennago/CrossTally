"""What the app's passkey endpoints read and show ('api/views/passkey.py')."""

from rest_framework import serializers

from accounts.models import Passkey

from .account import PasswortOderPasskeySerializer


class PasskeySerializer(serializers.ModelSerializer):
    class Meta:
        model = Passkey
        fields = ("id", "name", "erstellt_am", "zuletzt_benutzt")


class AnlegenSerializer(PasswortOderPasskeySerializer):
    """The password before a new key, or a passkey's confirmation, as before a new address.

    A token does not say who holds the device. Until 10/2026 it sufficed, and
    whoever found the app open on a phone left lying added a key of their
    own, which kept working after the owner changed the password. The checks
    are those of a new address ('PasswortOderPasskeySerializer').
    """
