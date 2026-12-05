import os

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")

from django.core.asgi import get_asgi_application  # noqa: E402

django_asgi_app = get_asgi_application()

from channels.routing import ProtocolTypeRouter, URLRouter  # noqa: E402

from word_battle.realtime.middleware import (  # noqa: E402
    OriginOrNativeValidator,
    WordBattleAuthMiddlewareStack,
)
from word_battle.realtime.routing import websocket_urlpatterns  # noqa: E402

router = ProtocolTypeRouter({
    "http": django_asgi_app,
    "websocket": OriginOrNativeValidator(WordBattleAuthMiddlewareStack(URLRouter(websocket_urlpatterns))),
})

if os.environ.get("RUN_SCHEDULER_IN_WEB") == "1":
    from .scheduler import start_once

    async def application(scope, receive, send):
        start_once()  # the first request (Render's health check) starts the game's background loop
        await router(scope, receive, send)
else:
    application = router
