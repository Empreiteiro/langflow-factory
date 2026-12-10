"""Recall.ai meeting bot component for Langflow.

Sends a bot into Google Meet, Microsoft Teams, Zoom or Webex meetings through
the Recall.ai API and controls it: record, transcribe, read the transcript,
post in the meeting chat, speak (text-to-speech), show a web page as the bot's
camera and leave the call.

It also parses the real-time webhook events Recall.ai sends while the meeting
is running, so a flow started by a Webhook component can react to what is said
(e.g. answer when someone calls the bot by name).
"""

from __future__ import annotations

import base64
import json
from typing import Any

import requests
from lfx.custom.custom_component.component import Component
from lfx.io import (
    BoolInput,
    DropdownInput,
    HandleInput,
    IntInput,
    MessageTextInput,
    MultilineInput,
    MultiselectInput,
    Output,
    SecretStrInput,
)
from lfx.schema.data import Data
from lfx.schema.message import Message

REGIONS = {
    "us-east-1": "https://us-east-1.recall.ai",
    "us-west-2 (pay-as-you-go)": "https://us-west-2.recall.ai",
    "eu-central-1": "https://eu-central-1.recall.ai",
    "ap-northeast-1": "https://ap-northeast-1.recall.ai",
}

ACTION_CREATE = "Create Bot"
ACTION_GET = "Get Bot"
ACTION_LIST = "List Bots"
ACTION_TRANSCRIPT = "Get Transcript"
ACTION_CHAT = "Send Chat Message"
ACTION_SPEAK = "Speak (Text-to-Speech)"
ACTION_AUDIO = "Output Audio (MP3)"
ACTION_STOP_AUDIO = "Stop Audio"
ACTION_WEBPAGE = "Show Webpage as Camera"
ACTION_STOP_WEBPAGE = "Stop Webpage"
ACTION_LEAVE = "Leave Call"
ACTION_DELETE_MEDIA = "Delete Bot Media"
ACTION_DELETE_SCHEDULED = "Delete Scheduled Bot"
ACTION_PARSE = "Parse Webhook Event"

ACTIONS = [
    ACTION_CREATE,
    ACTION_GET,
    ACTION_LIST,
    ACTION_TRANSCRIPT,
    ACTION_CHAT,
    ACTION_SPEAK,
    ACTION_AUDIO,
    ACTION_STOP_AUDIO,
    ACTION_WEBPAGE,
    ACTION_STOP_WEBPAGE,
    ACTION_LEAVE,
    ACTION_DELETE_MEDIA,
    ACTION_DELETE_SCHEDULED,
    ACTION_PARSE,
]

CREATE_FIELDS = [
    "meeting_url",
    "bot_name",
    "join_at",
    "transcript_provider",
    "transcript_language",
    "transcription_mode",
    "webhook_url",
    "webhook_events",
    "join_message",
    "enable_audio_output",
    "camera_webpage_url",
    "waiting_room_timeout",
    "noone_joined_timeout",
    "everyone_left_timeout",
    "bot_metadata",
    "extra_config",
]

# Fields shown for each action (besides api_key, region and action).
VISIBILITY = {
    ACTION_CREATE: CREATE_FIELDS,
    ACTION_GET: ["bot_id"],
    ACTION_LIST: ["list_status", "list_platform", "meeting_url"],
    ACTION_TRANSCRIPT: ["bot_id"],
    ACTION_CHAT: ["bot_id", "chat_message", "chat_to", "chat_pin"],
    ACTION_SPEAK: ["bot_id", "tts_text", "openai_api_key", "tts_model", "tts_voice", "tts_instructions"],
    ACTION_AUDIO: ["bot_id", "audio_b64"],
    ACTION_STOP_AUDIO: ["bot_id"],
    ACTION_WEBPAGE: ["bot_id", "camera_webpage_url"],
    ACTION_STOP_WEBPAGE: ["bot_id"],
    ACTION_LEAVE: ["bot_id"],
    ACTION_DELETE_MEDIA: ["bot_id"],
    ACTION_DELETE_SCHEDULED: ["bot_id"],
    ACTION_PARSE: ["webhook_payload", "trigger_words"],
}
TOGGLED_FIELDS = sorted({field for fields in VISIBILITY.values() for field in fields})
NO_API_KEY_ACTIONS = {ACTION_PARSE}

LANGUAGES = [
    "auto", "pt", "en", "en_us", "en_uk", "en_au", "es", "fr", "de", "it", "nl", "ja", "ko", "zh",
    "ru", "pl", "tr", "uk", "sv", "no", "da", "fi", "cs", "sk", "hu", "ro", "bg", "el", "hr", "lt",
    "lv", "et", "ca", "hi", "id", "ms", "th", "vi",
]

REALTIME_EVENTS = [
    "transcript.data",
    "transcript.partial_data",
    "participant_events.join",
    "participant_events.leave",
    "participant_events.chat_message",
    "participant_events.speech_on",
    "participant_events.speech_off",
    "participant_events.webcam_on",
    "participant_events.webcam_off",
    "participant_events.screenshare_on",
    "participant_events.screenshare_off",
    "participant_events.update",
]

BOT_STATUSES = [
    "",
    "ready",
    "joining_call",
    "in_waiting_room",
    "in_call_not_recording",
    "in_call_recording",
    "call_ended",
    "done",
    "fatal",
    "analysis_done",
    "media_expired",
]


def _silent_mp3(frames: int = 40) -> str:
    """Return a base64 MP3 of silence (~1 s).

    Recall.ai only lets a bot play audio during the call if it was created with
    ``automatic_audio_output``. Sending a silent clip turns that capability on
    without the bot making any sound when it joins.
    """
    # MPEG-1 Layer III, 128 kbps, 44.1 kHz, no CRC, no padding, mono.
    header = bytes([0xFF, 0xFB, 0x90, 0xC4])
    frame_length = 417  # 144 * 128000 / 44100
    frame = header + bytes(frame_length - len(header))
    return base64.b64encode(frame * frames).decode("ascii")


class RecallAIMeetingBotComponent(Component):
    display_name = "Recall.ai Meeting Bot"
    description = (
        "Send a bot to Google Meet, Teams, Zoom or Webex meetings with Recall.ai: record, transcribe, "
        "chat, speak, show a web page and leave. Also parses Recall.ai real-time webhook events."
    )
    documentation = "https://docs.recall.ai/"
    icon = "bot"
    name = "RecallAIMeetingBot"

    inputs = [
        SecretStrInput(
            name="api_key",
            display_name="Recall.ai API Key",
            info="API key from the Recall.ai dashboard. Not needed for 'Parse Webhook Event'.",
            required=False,
        ),
        DropdownInput(
            name="region",
            display_name="Region",
            options=list(REGIONS),
            value="us-east-1",
            info="Region of your Recall.ai workspace. The API key only works in its own region.",
            advanced=True,
        ),
        DropdownInput(
            name="action",
            display_name="Action",
            options=ACTIONS,
            value=ACTION_CREATE,
            real_time_refresh=True,
            info="What to do with the meeting bot.",
        ),
        # --- Create Bot -------------------------------------------------------------
        MessageTextInput(
            name="meeting_url",
            display_name="Meeting URL",
            info="Google Meet, Microsoft Teams, Zoom or Webex link. In 'List Bots' it filters by this link.",
            tool_mode=True,
        ),
        MessageTextInput(
            name="bot_name",
            display_name="Bot Name",
            value="Meeting Assistant",
            info="Name shown to the other participants.",
        ),
        MessageTextInput(
            name="join_at",
            display_name="Join At (ISO 8601)",
            info="Optional. Schedule the bot, e.g. 2026-12-01T14:00:00Z. Empty joins now.",
            advanced=True,
        ),
        DropdownInput(
            name="transcript_provider",
            display_name="Transcription",
            options=["recallai_streaming", "meeting_captions", "none"],
            value="recallai_streaming",
            info=(
                "recallai_streaming: Recall.ai's own speech-to-text. meeting_captions: the platform's built-in "
                "captions (cheaper; captions must be available in the meeting). none: record without transcript."
            ),
        ),
        DropdownInput(
            name="transcript_language",
            display_name="Language",
            options=LANGUAGES,
            value="pt",
            info="Spoken language (recallai_streaming only). 'auto' detects it.",
        ),
        DropdownInput(
            name="transcription_mode",
            display_name="Transcription Mode",
            options=["prioritize_accuracy", "prioritize_low_latency"],
            value="prioritize_accuracy",
            info=(
                "Use prioritize_low_latency to receive words within seconds on the webhook (needed to answer "
                "in the meeting). Recall.ai requires language 'en' in low-latency mode."
            ),
            advanced=True,
        ),
        MessageTextInput(
            name="webhook_url",
            display_name="Real-time Webhook URL",
            info=(
                "Optional. URL that receives events during the meeting, e.g. the Webhook endpoint of a Langflow "
                "flow: https://<host>/api/v1/webhook/<flow_id>. Must be publicly reachable."
            ),
        ),
        MultiselectInput(
            name="webhook_events",
            display_name="Webhook Events",
            options=REALTIME_EVENTS,
            value=["transcript.data"],
            info="Events sent to the webhook URL. transcript.data = each finished sentence.",
            advanced=True,
        ),
        MessageTextInput(
            name="join_message",
            display_name="Chat Message on Join",
            info="Optional. Posted in the meeting chat when the bot joins (e.g. a recording notice).",
        ),
        BoolInput(
            name="enable_audio_output",
            display_name="Allow Bot to Speak",
            value=True,
            info="Needed for 'Speak' and 'Output Audio' later. The bot plays one second of silence when it joins.",
            advanced=True,
        ),
        MessageTextInput(
            name="camera_webpage_url",
            display_name="Camera Webpage URL",
            info=(
                "Web page the bot shows as its camera (its sound is also played in the call). "
                "Optional in 'Create Bot', required in 'Show Webpage as Camera'."
            ),
            advanced=True,
        ),
        IntInput(
            name="waiting_room_timeout",
            display_name="Waiting Room Timeout (s)",
            info="Leave if not admitted after this many seconds. 0 uses the Recall.ai default.",
            value=0,
            advanced=True,
        ),
        IntInput(
            name="noone_joined_timeout",
            display_name="No One Joined Timeout (s)",
            info="Leave if nobody joins after this many seconds. 0 uses the Recall.ai default.",
            value=0,
            advanced=True,
        ),
        IntInput(
            name="everyone_left_timeout",
            display_name="Everyone Left Timeout (s)",
            info="Leave this many seconds after the last participant leaves. 0 uses the Recall.ai default.",
            value=0,
            advanced=True,
        ),
        MultilineInput(
            name="bot_metadata",
            display_name="Metadata (JSON)",
            info='Optional key/value strings saved on the bot, e.g. {"customer": "acme"}.',
            advanced=True,
        ),
        MultilineInput(
            name="extra_config",
            display_name="Extra Bot Config (JSON)",
            info=(
                "Optional. Any other Create Bot field from the Recall.ai API, deep-merged over the request "
                'built from the fields above, e.g. {"recording_config": {"video_mixed_layout": "gallery_view"}}.'
            ),
            advanced=True,
        ),
        # --- Existing bot -----------------------------------------------------------
        MessageTextInput(
            name="bot_id",
            display_name="Bot ID",
            info="ID returned by 'Create Bot' (also present in webhook events).",
            tool_mode=True,
        ),
        DropdownInput(
            name="list_status",
            display_name="Status Filter",
            options=BOT_STATUSES,
            value="",
            info="Only list bots in this status.",
        ),
        DropdownInput(
            name="list_platform",
            display_name="Platform Filter",
            options=["", "google_meet", "microsoft_teams", "zoom", "webex", "goto_meeting"],
            value="",
            info="Only list bots on this platform.",
        ),
        MultilineInput(
            name="chat_message",
            display_name="Chat Message",
            info="Text posted in the meeting chat (max 4096 characters).",
            tool_mode=True,
        ),
        MessageTextInput(
            name="chat_to",
            display_name="Send To",
            value="everyone",
            info="'everyone' (default). Other recipients are only supported on Zoom.",
            advanced=True,
        ),
        BoolInput(
            name="chat_pin",
            display_name="Pin Message",
            value=False,
            info="Pin the message (Google Meet and Teams only).",
            advanced=True,
        ),
        MultilineInput(
            name="tts_text",
            display_name="Text to Speak",
            info="The bot says this text in the meeting. The bot must have been created with 'Allow Bot to Speak'.",
            tool_mode=True,
        ),
        SecretStrInput(
            name="openai_api_key",
            display_name="OpenAI API Key",
            info="Used to turn the text into speech (OpenAI text-to-speech).",
            required=False,
        ),
        DropdownInput(
            name="tts_model",
            display_name="TTS Model",
            options=["gpt-4o-mini-tts", "tts-1", "tts-1-hd"],
            value="gpt-4o-mini-tts",
            combobox=True,
            advanced=True,
        ),
        DropdownInput(
            name="tts_voice",
            display_name="Voice",
            options=["alloy", "ash", "ballad", "coral", "echo", "fable", "nova", "onyx", "sage", "shimmer", "verse"],
            value="alloy",
            combobox=True,
        ),
        MessageTextInput(
            name="tts_instructions",
            display_name="Voice Instructions",
            info="Optional speaking style for gpt-4o-mini-tts, e.g. 'Fale em português do Brasil, tom cordial'.",
            advanced=True,
        ),
        MultilineInput(
            name="audio_b64",
            display_name="MP3 (Base64)",
            info="Base64-encoded MP3 the bot plays in the meeting.",
        ),
        # --- Webhook parsing --------------------------------------------------------
        HandleInput(
            name="webhook_payload",
            display_name="Webhook Payload",
            info="Body received from Recall.ai: connect the Webhook component's JSON output here.",
            input_types=["Data", "Message"],
        ),
        MessageTextInput(
            name="trigger_words",
            display_name="Trigger Words",
            info=(
                "Optional comma-separated words, e.g. 'assistente, bot'. The result tells whether the sentence "
                "mentions one of them, so the flow can answer only when the bot is called."
            ),
        ),
    ]

    # Start with the fields of the default action visible.
    for _input in inputs:
        if _input.name in TOGGLED_FIELDS:
            _input.show = _input.name in VISIBILITY[ACTION_CREATE]
    del _input

    outputs = [
        Output(name="data", display_name="Data", method="build_data"),
        Output(name="text", display_name="Message", method="build_message"),
    ]

    # ------------------------------------------------------------------ UI
    def update_build_config(self, build_config, field_value, field_name=None):
        if field_name not in (None, "action"):
            return build_config
        action = field_value if field_name == "action" else build_config.get("action", {}).get("value")
        visible = set(VISIBILITY.get(action, []))
        for field in TOGGLED_FIELDS:
            if field in build_config:
                build_config[field]["show"] = field in visible
        if "api_key" in build_config:
            build_config["api_key"]["show"] = action not in NO_API_KEY_ACTIONS
        return build_config

    # ------------------------------------------------------------- outputs
    def build_data(self) -> Data:
        result = self._run()
        self.status = result
        return Data(data=result)

    def build_message(self) -> Message:
        result = self._run()
        return Message(text=result.get("text") or json.dumps(result, ensure_ascii=False, indent=2))

    def _run(self) -> dict[str, Any]:
        # Both outputs share one run so the API is only called once per build.
        if getattr(self, "_cached_result", None) is None:
            try:
                self._cached_result = self._dispatch()
            except RecallAPIError as exc:
                self.log(str(exc))
                self._cached_result = {"error": str(exc), "status_code": exc.status_code, "details": exc.details}
            except (ValueError, requests.RequestException) as exc:
                self.log(str(exc))
                self._cached_result = {"error": str(exc)}
        return self._cached_result

    def _dispatch(self) -> dict[str, Any]:
        action = self.action
        handlers = {
            ACTION_CREATE: self._create_bot,
            ACTION_GET: lambda: self._bot_summary(self._request("GET", f"/api/v1/bot/{self._bot_id()}/")),
            ACTION_LIST: self._list_bots,
            ACTION_TRANSCRIPT: self._get_transcript,
            ACTION_CHAT: self._send_chat,
            ACTION_SPEAK: self._speak,
            ACTION_AUDIO: lambda: self._output_audio(self._required(self.audio_b64, "MP3 (Base64)").strip()),
            ACTION_STOP_AUDIO: lambda: self._simple("DELETE", "output_audio", "Audio stopped."),
            ACTION_WEBPAGE: self._show_webpage,
            ACTION_STOP_WEBPAGE: lambda: self._simple(
                "DELETE", "output_media", "Webpage stopped.", body={"camera": True}
            ),
            ACTION_LEAVE: lambda: self._simple("POST", "leave_call", "Bot is leaving the call."),
            ACTION_DELETE_MEDIA: lambda: self._simple("POST", "delete_media", "Bot media deleted."),
            ACTION_DELETE_SCHEDULED: lambda: self._simple("DELETE", "", "Scheduled bot deleted."),
            ACTION_PARSE: self._parse_webhook,
        }
        if action not in handlers:
            msg = f"Unsupported action: {action}"
            raise ValueError(msg)
        return handlers[action]()

    # ------------------------------------------------------------- helpers
    @staticmethod
    def _secret(value: Any) -> str:
        if hasattr(value, "get_secret_value"):
            value = value.get_secret_value()
        return (value or "").strip()

    @staticmethod
    def _text(value: Any) -> str:
        if isinstance(value, Message):
            value = value.text
        return (value or "").strip() if isinstance(value, str) else ("" if value is None else str(value).strip())

    def _required(self, value: Any, label: str) -> str:
        text = self._text(value)
        if not text:
            msg = f"'{label}' is required for '{self.action}'."
            raise ValueError(msg)
        return text

    def _bot_id(self) -> str:
        return self._required(self.bot_id, "Bot ID")

    def _base_url(self) -> str:
        return REGIONS.get(self.region, REGIONS["us-east-1"])

    def _request(self, method: str, path: str, body: dict | None = None, params: dict | None = None) -> Any:
        api_key = self._secret(self.api_key)
        if not api_key:
            msg = "Recall.ai API Key is required."
            raise ValueError(msg)
        if not api_key.lower().startswith("token "):
            api_key = f"Token {api_key}"
        response = requests.request(
            method,
            f"{self._base_url()}{path}",
            headers={"Authorization": api_key, "Accept": "application/json", "Content-Type": "application/json"},
            json=body,
            params=params,
            timeout=60,
        )
        if response.status_code >= 400:  # noqa: PLR2004
            try:
                details = response.json()
            except ValueError:
                details = response.text[:2000]
            raise RecallAPIError(response.status_code, details, method, path)
        if not response.content:
            return {}
        try:
            return response.json()
        except ValueError:
            return {"raw": response.text}

    def _simple(self, method: str, endpoint: str, text: str, body: dict | None = None) -> dict[str, Any]:
        bot_id = self._bot_id()
        path = f"/api/v1/bot/{bot_id}/" + (f"{endpoint}/" if endpoint else "")
        response = self._request(method, path, body=body)
        return {"bot_id": bot_id, "success": True, "text": text, "response": response}

    @staticmethod
    def _parse_json(value: Any, label: str) -> dict:
        text = value.strip() if isinstance(value, str) else ""
        if not text:
            return {}
        try:
            parsed = json.loads(text)
        except json.JSONDecodeError as exc:
            msg = f"'{label}' is not valid JSON: {exc}"
            raise ValueError(msg) from exc
        if not isinstance(parsed, dict):
            msg = f"'{label}' must be a JSON object."
            raise ValueError(msg)
        return parsed

    @staticmethod
    def _deep_merge(base: dict, extra: dict) -> dict:
        for key, value in extra.items():
            if isinstance(value, dict) and isinstance(base.get(key), dict):
                RecallAIMeetingBotComponent._deep_merge(base[key], value)
            else:
                base[key] = value
        return base

    # ------------------------------------------------------------- actions
    def _create_bot(self) -> dict[str, Any]:
        body: dict[str, Any] = {
            "meeting_url": self._required(self.meeting_url, "Meeting URL"),
            "bot_name": self._text(self.bot_name) or "Meeting Assistant",
        }
        join_at = self._text(self.join_at)
        if join_at:
            body["join_at"] = join_at

        recording_config: dict[str, Any] = {}
        if self.transcript_provider == "recallai_streaming":
            recording_config["transcript"] = {
                "provider": {
                    "recallai_streaming": {
                        "language_code": self.transcript_language or "auto",
                        "mode": self.transcription_mode or "prioritize_accuracy",
                    }
                }
            }
        elif self.transcript_provider == "meeting_captions":
            recording_config["transcript"] = {"provider": {"meeting_captions": {}}}

        webhook_url = self._text(self.webhook_url)
        if webhook_url:
            events = list(self.webhook_events or ["transcript.data"])
            if any(e.startswith("transcript.") for e in events) and "transcript" not in recording_config:
                msg = "Transcript webhook events need a transcription provider (not 'none')."
                raise ValueError(msg)
            recording_config["realtime_endpoints"] = [{"type": "webhook", "url": webhook_url, "events": events}]
        if recording_config:
            body["recording_config"] = recording_config

        join_message = self._text(self.join_message)
        if join_message:
            body["chat"] = {"on_bot_join": {"send_to": "everyone", "message": join_message}}

        if self.enable_audio_output:
            body["automatic_audio_output"] = {"in_call_recording": {"data": {"kind": "mp3", "b64_data": _silent_mp3()}}}

        camera_url = self._text(self.camera_webpage_url)
        if camera_url:
            body["output_media"] = {"camera": {"kind": "webpage", "config": {"url": camera_url}}}

        automatic_leave: dict[str, Any] = {}
        if self.waiting_room_timeout:
            automatic_leave["waiting_room_timeout"] = int(self.waiting_room_timeout)
        if self.noone_joined_timeout:
            automatic_leave["noone_joined_timeout"] = int(self.noone_joined_timeout)
        if self.everyone_left_timeout:
            automatic_leave["everyone_left_timeout"] = {"timeout": int(self.everyone_left_timeout)}
        if automatic_leave:
            body["automatic_leave"] = automatic_leave

        metadata = self._parse_json(self.bot_metadata, "Metadata")
        if metadata:
            body["metadata"] = {k: (v if v is None else str(v)) for k, v in metadata.items()}

        self._deep_merge(body, self._parse_json(self.extra_config, "Extra Bot Config"))

        bot = self._request("POST", "/api/v1/bot/", body=body)
        summary = self._bot_summary(bot)
        when = f"at {join_at}" if join_at else "now"
        summary["text"] = f"Bot '{body['bot_name']}' created (id {summary['bot_id']}); it joins {when}."
        return summary

    def _bot_summary(self, bot: dict) -> dict[str, Any]:
        changes = bot.get("status_changes") or []
        status = changes[-1] if changes else {}
        recordings = bot.get("recordings") or []
        recording = recordings[-1] if recordings else {}
        shortcuts = recording.get("media_shortcuts") or {}

        def url(kind: str) -> str | None:
            return ((shortcuts.get(kind) or {}).get("data") or {}).get("download_url")

        meeting_url = bot.get("meeting_url")
        platform = meeting_url.get("platform") if isinstance(meeting_url, dict) else None
        code = status.get("code")
        return {
            "bot_id": bot.get("id"),
            "bot_name": bot.get("bot_name"),
            "platform": platform,
            "status": code,
            "status_sub_code": status.get("sub_code"),
            "status_message": status.get("message"),
            "join_at": bot.get("join_at"),
            "recording_id": recording.get("id"),
            "recording_status": (recording.get("status") or {}).get("code"),
            "video_url": url("video_mixed"),
            "audio_url": url("audio_mixed"),
            "transcript_url": url("transcript"),
            "participant_events_url": url("participant_events"),
            "metadata": bot.get("metadata"),
            "text": f"Bot {bot.get('id')}: {code or 'created'}"
            + (f" ({status.get('sub_code')})" if status.get("sub_code") else ""),
            "raw": bot,
        }

    def _list_bots(self) -> dict[str, Any]:
        params = {}
        if self.list_status:
            params["status"] = self.list_status
        if self.list_platform:
            params["platform"] = self.list_platform
        meeting_url = self._text(self.meeting_url)
        if meeting_url:
            params["meeting_url"] = meeting_url
        page = self._request("GET", "/api/v1/bot/", params=params or None)
        results = page.get("results", []) if isinstance(page, dict) else page
        bots = []
        for bot in results:
            summary = self._bot_summary(bot)
            summary.pop("raw", None)
            bots.append(summary)
        lines = [f"- {b['bot_id']} | {b['bot_name']} | {b['platform']} | {b['status']}" for b in bots]
        return {
            "count": page.get("count", len(bots)) if isinstance(page, dict) else len(bots),
            "next": page.get("next") if isinstance(page, dict) else None,
            "bots": bots,
            "text": "\n".join(lines) or "No bots found.",
        }

    def _get_transcript(self) -> dict[str, Any]:
        summary = self._bot_summary(self._request("GET", f"/api/v1/bot/{self._bot_id()}/"))
        download_url = summary["transcript_url"]
        if not download_url:
            msg = (
                f"No transcript available yet (bot status: {summary['status']}, recording: "
                f"{summary['recording_status']}). The transcript is ready after the call ends and the "
                "recording is 'done', and only if the bot was created with a transcription provider."
            )
            raise ValueError(msg)
        # Pre-signed download link: no Recall.ai auth header.
        response = requests.get(download_url, timeout=120)
        response.raise_for_status()
        segments = self._normalize_transcript(response.json())
        text = "\n".join(f"[{s['start']}] {s['speaker']}: {s['text']}" for s in segments)
        return {
            "bot_id": summary["bot_id"],
            "segments": segments,
            "participants": sorted({s["speaker"] for s in segments}),
            "text": text or "(empty transcript)",
        }

    @staticmethod
    def _format_seconds(value: Any) -> str:
        try:
            seconds = int(float(value))
        except (TypeError, ValueError):
            return "--:--"
        return f"{seconds // 3600:02d}:{seconds % 3600 // 60:02d}:{seconds % 60:02d}"

    @classmethod
    def _normalize_transcript(cls, raw: Any) -> list[dict[str, Any]]:
        entries = raw if isinstance(raw, list) else (raw or {}).get("results") or []
        segments = []
        for entry in entries:
            participant = entry.get("participant") or {}
            words = entry.get("words") or []
            text = " ".join(w.get("text", "").strip() for w in words).strip()
            if not text:
                continue
            start = (words[0].get("start_timestamp") or {}) if words else {}
            end = (words[-1].get("end_timestamp") or {}) if words else {}
            segments.append(
                {
                    "speaker": participant.get("name") or f"Participant {participant.get('id', '?')}",
                    "participant_id": participant.get("id"),
                    "text": text,
                    "start": cls._format_seconds(start.get("relative")),
                    "start_seconds": start.get("relative"),
                    "end_seconds": end.get("relative"),
                }
            )
        return segments

    def _send_chat(self) -> dict[str, Any]:
        message = self._required(self.chat_message, "Chat Message")
        body: dict[str, Any] = {"message": message[:4096]}
        to = self._text(self.chat_to)
        if to and to != "everyone":
            body["to"] = to
        if self.chat_pin:
            body["pin"] = True
        result = self._simple("POST", "send_chat_message", "Chat message sent.", body=body)
        result["message"] = body["message"]
        return result

    def _speak(self) -> dict[str, Any]:
        text = self._required(self.tts_text, "Text to Speak")
        openai_key = self._secret(self.openai_api_key)
        if not openai_key:
            msg = "OpenAI API Key is required for text-to-speech."
            raise ValueError(msg)
        payload: dict[str, Any] = {
            "model": self.tts_model or "gpt-4o-mini-tts",
            "voice": self.tts_voice or "alloy",
            "input": text[:4096],
            "response_format": "mp3",
        }
        instructions = self._text(self.tts_instructions)
        if instructions and payload["model"].startswith("gpt-"):
            payload["instructions"] = instructions
        response = requests.post(
            "https://api.openai.com/v1/audio/speech",
            headers={"Authorization": f"Bearer {openai_key}"},
            json=payload,
            timeout=120,
        )
        if response.status_code >= 400:  # noqa: PLR2004
            msg = f"OpenAI text-to-speech failed ({response.status_code}): {response.text[:500]}"
            raise ValueError(msg)
        result = self._output_audio(base64.b64encode(response.content).decode("ascii"))
        result["spoken_text"] = text
        result["text"] = f"Bot said: {text}"
        return result

    def _output_audio(self, b64_mp3: str) -> dict[str, Any]:
        return self._simple(
            "POST", "output_audio", "Audio sent to the meeting.", body={"kind": "mp3", "b64_data": b64_mp3}
        )

    def _show_webpage(self) -> dict[str, Any]:
        url = self._required(self.camera_webpage_url, "Camera Webpage URL")
        body = {"camera": {"kind": "webpage", "config": {"url": url}}}
        return self._simple("POST", "output_media", f"Bot camera now shows {url}.", body=body)

    def _parse_webhook(self) -> dict[str, Any]:
        raw = self.webhook_payload
        if isinstance(raw, Data):
            payload: Any = raw.data
        elif isinstance(raw, Message):
            payload = raw.text
        else:
            payload = raw
        if isinstance(payload, str):
            if not payload.strip():
                msg = "'Webhook Payload' is required for 'Parse Webhook Event'."
                raise ValueError(msg)
            try:
                payload = json.loads(payload)
            except json.JSONDecodeError as exc:
                msg = f"Webhook payload is not valid JSON: {exc}"
                raise ValueError(msg) from exc
        if not isinstance(payload, dict):
            msg = "Webhook payload must be a JSON object."
            raise ValueError(msg)
        # The Langflow Webhook component wraps the body in {"payload": ...} in some versions.
        if "event" not in payload and isinstance(payload.get("payload"), dict):
            payload = payload["payload"]

        event = payload.get("event", "")
        outer = payload.get("data") or {}
        inner = outer.get("data") or {}
        participant = inner.get("participant") or {}
        words = inner.get("words") or []
        text = " ".join(w.get("text", "").strip() for w in words).strip()
        if not text and event == "participant_events.chat_message":
            chat = inner.get("data") or {}
            text = (chat.get("text") or "").strip()

        triggers = [t.strip().lower() for t in (self._text(self.trigger_words) or "").split(",") if t.strip()]
        lowered = text.lower()
        matched = [t for t in triggers if t in lowered]
        bot = outer.get("bot") or {}
        start = (words[0].get("start_timestamp") or {}) if words else {}

        return {
            "event": event,
            "bot_id": bot.get("id"),
            "bot_metadata": bot.get("metadata"),
            "recording_id": (outer.get("recording") or {}).get("id"),
            "speaker": participant.get("name"),
            "participant_id": participant.get("id"),
            "is_host": participant.get("is_host"),
            "text": text,
            "start_seconds": start.get("relative"),
            "is_final": event == "transcript.data",
            "triggered": bool(matched) if triggers else None,
            "matched_trigger_words": matched,
            "raw": payload,
        }


class RecallAPIError(Exception):
    def __init__(self, status_code: int, details: Any, method: str, path: str):
        self.status_code = status_code
        self.details = details
        super().__init__(f"Recall.ai API error {status_code} on {method} {path}: {details}")
