from .base import *  # noqa: F401,F403

SECRET_KEY = "test-key"
DEBUG = False
ALLOWED_HOSTS = ["testserver"]
GOOGLE_CLIENT_ID = "test-client-id"
SOCIALACCOUNT_PROVIDERS = {
    "google": {
        **SOCIALACCOUNT_PROVIDERS["google"],  # noqa: F405
        "APPS": [{"client_id": "test-client-id", "secret": "test-secret", "key": ""}],
    }
}
PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]
INSTALLED_APPS = [*INSTALLED_APPS, "tests.isolation_app"]  # noqa: F405
