# Meeting Bots

## Recall.ai Meeting Bot (`recall_ai.py`)

Sends a bot into **Google Meet, Microsoft Teams, Zoom or Webex** meetings through the
[Recall.ai](https://www.recall.ai/) API and controls it from a Langflow flow.

| Action | What it does | Recall.ai endpoint |
|---|---|---|
| Create Bot | Joins the meeting now or at `Join At`; records, transcribes, optionally streams events to a webhook | `POST /api/v1/bot/` |
| Get Bot | Status plus video, audio and transcript download links | `GET /api/v1/bot/{id}/` |
| List Bots | Filter by status, platform or meeting URL | `GET /api/v1/bot/` |
| Get Transcript | Downloads the final transcript as `[hh:mm:ss] Speaker: text` | recording `media_shortcuts.transcript` |
| Send Chat Message | Posts in the meeting chat | `POST /api/v1/bot/{id}/send_chat_message/` |
| Speak (Text-to-Speech) | OpenAI TTS, then plays the audio in the call | `POST /api/v1/bot/{id}/output_audio/` |
| Output Audio (MP3) / Stop Audio | Plays or stops a base64 MP3 | `POST` / `DELETE /api/v1/bot/{id}/output_audio/` |
| Show Webpage as Camera / Stop Webpage | Shows a web page as the bot's camera (its sound plays too) | `POST` / `DELETE /api/v1/bot/{id}/output_media/` |
| Leave Call | Removes the bot from the meeting | `POST /api/v1/bot/{id}/leave_call/` |
| Delete Bot Media | Deletes the recording and transcript | `POST /api/v1/bot/{id}/delete_media/` |
| Delete Scheduled Bot | Cancels a bot that has not joined yet | `DELETE /api/v1/bot/{id}/` |
| Parse Webhook Event | Reads a Recall.ai real-time event: speaker, text, bot id, trigger-word match. No API call | — |

The component has two outputs. **Data** returns the full result. **Message** returns the
human-readable `text` (for example the transcript or the sentence just spoken), which can
go straight into an Agent.

### Setup

1. Get an API key in the Recall.ai dashboard. In **Region** (advanced), pick the region your workspace is in.
2. For **Speak**, also give an OpenAI API key. The bot must have been created with
   **Allow Bot to Speak** on (the default). Recall.ai only lets bots created with
   `automatic_audio_output` play audio, so the component sends one second of silence when the bot joins.

### Use 1: record, then process after the meeting

```
[Recall.ai: Create Bot] -> save the bot_id
...after the meeting...
[Recall.ai: Get Transcript] -> Message -> [Agent / LLM: minutes, summary, tasks] -> [ClickUp / Notion / e-mail]
```

### Use 2: answer when the bot is called during the meeting

Flow A starts the bot:

```
[Chat Input: meeting link] -> [Recall.ai: Create Bot]
    Real-time Webhook URL = https://<langflow-host>/api/v1/webhook/<flow B id>
    Webhook Events        = transcript.data
```

Flow B runs once per finished sentence:

```
[Webhook] -> [Recall.ai: Parse Webhook Event, Trigger Words = "assistente, bot"]
          -> [If-Else: triggered == true]
          -> [Agent] (prompt: speaker + text; tools: RAG, CRM, ...)
          -> [Recall.ai: Send Chat Message or Speak]  (Bot ID = bot_id from the parsed event)
```

Notes:
- The Langflow host must be reachable from the internet (for local testing, use a tunnel such as ngrok).
  If your Langflow requires an API key on webhooks, configure it so Recall.ai can call the endpoint.
- `transcript.data` arrives some seconds after each sentence. For faster delivery, set
  **Transcription Mode** to `prioritize_low_latency`. Recall.ai requires language `en` in that mode.
- Transcription costs extra on Recall.ai. `meeting_captions` (the platform's own captions) is cheaper, but captions must be available in the meeting.
- Participants see the bot in the call, so tell them they are being recorded, for example with **Chat Message on Join**.
  Meetings with a lobby or waiting room need someone to admit the bot.
- Any other Create Bot option from the Recall.ai API can be passed in **Extra Bot Config (JSON)**.
