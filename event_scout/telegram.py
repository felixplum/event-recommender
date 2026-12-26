import httpx


class TelegramError(Exception):
    pass


class TelegramClient:
    def __init__(
        self,
        bot_token: str,
        timeout_seconds: float,
        client: httpx.Client | None = None,
        base_url: str = "https://api.telegram.org",
    ) -> None:
        self._bot_token = bot_token
        self._timeout = timeout_seconds
        self._client = client or httpx.Client(timeout=timeout_seconds)
        self._base_url = base_url.rstrip("/")

    def send_message(self, chat_id: str, text: str) -> None:
        try:
            response = self._client.post(
                f"{self._base_url}/bot{self._bot_token}/sendMessage",
                json={
                    "chat_id": chat_id,
                    "text": text,
                    "disable_web_page_preview": True,
                },
                timeout=self._timeout,
            )
        except httpx.HTTPError:
            raise TelegramError("Telegram network request failed") from None
        if response.status_code != 200:
            raise TelegramError(f"Telegram API returned HTTP {response.status_code}")
        try:
            accepted = response.json().get("ok") is True
        except (ValueError, AttributeError):
            accepted = False
        if not accepted:
            raise TelegramError("Telegram API rejected the message")
