from .app import app, set_telegram, store
from .settings import HOST, PORT
from .telegram import TelegramBridge, load_telegram_config


def main() -> None:
    store.reload_if_needed(force=True)
    config = load_telegram_config()
    if config and store.catalog_available():
        bridge = TelegramBridge(config, store.group_id)
        set_telegram(bridge)
        print("Conectando ao Telegram em segundo plano.")
    elif config:
        print("Catálogo ausente; servidor iniciado sem conexão com Telegram.")
    else:
        print("Configure TG_API_ID, TG_API_HASH e TG_SESSION ou use config.json para reproduzir mídia.")
    try:
        from waitress import serve
    except ImportError:
        app.run(host=HOST, port=PORT, threaded=True, use_reloader=False)
    else:
        serve(app, host=HOST, port=PORT, threads=8, channel_timeout=120, ident="player")
