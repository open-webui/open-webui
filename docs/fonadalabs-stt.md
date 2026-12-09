# FonadaLabs Kapture V3 speech to text

Open WebUI can use FonadaLabs Kapture V3 to transcribe dictated chat prompts and voice notes. Open WebUI branding and the rest of its audio settings remain unchanged.

An administrator can select **FonadaLabs Kapture V3** in **Admin Settings → Audio → Speech to Text**, enter a FonadaLabs API key, and choose the default source language. Keys are available from the [FonadaLabs console](https://fonadalabs.ai/console). The API base URL defaults to `https://api.fonada.ai`.

Supported source languages are English (`en`), Bengali (`bn`), Gujarati (`gu`), Hindi (`hi`), Kannada (`kn`), Malayalam (`ml`), Marathi (`mr`), Odia (`or`), Punjabi (`pa`), Tamil (`ta`), and Telugu (`te`). A user may choose one of these in personal audio settings; leaving the personal language at **Default** uses the administrator's language. Kapture V3 requires a source language and does not auto-detect it.

The provider sends each completed recording as a multipart file request to `/v3/asr/transcribe` with `language_id`. Browser formats that Kapture V3 does not accept are converted to MP3 before upload. With preprocessing enabled, FonadaLabs recordings are split by both duration (at most 60 seconds) and size (at most 20 MB), including the final partial chunk. This avoids sending a long compressed recording as one request simply because it is small in bytes. Chunks run sequentially with a six-second pause between requests; rate-limit responses receive bounded delayed retries. Both chat uploads and the transcription page use this pipeline. Any failed chunk fails the request visibly instead of returning a successful partial transcript. This integration returns final transcripts after each recording; it does not display word-by-word interim text.

For environment-based configuration, set `AUDIO_STT_ENGINE=fonadalabs`, `AUDIO_STT_FONADALABS_API_KEY`, and optionally `AUDIO_STT_FONADALABS_API_BASE_URL` and `AUDIO_STT_FONADALABS_LANGUAGE`.

## Direct audio-file transcription

Open **Transcribe audio** in the sidebar or visit `/transcribe`. Select an audio file and source language, then choose **Transcribe with FonadaLabs**. The raw ASR result appears on the same page and can be copied or downloaded as a text file. This flow does not use an LLM or the document indexing pipeline. It uses the administrator's FonadaLabs credentials and the existing STT permission check.

Service failures are displayed instead of an empty result. Temporary upstream failures are retried at most twice; retries cannot guarantee service availability. Word-by-word streaming and speaker labels are not provided.

## Chat attachments

With FonadaLabs selected, audio/video uploads in the chat composer are transcribed before sending. Video audio is extracted by the server. A transcript preview appears on success; the full text is attached for the chat model. Failed or pending transcription keeps the message in the composer, with retry/remove available. Retry requires the original file to remain in the current browser page; after a reload, remove and reattach a failed upload. Videos without an audio track fail explicitly. Configured MIME/extension restrictions still apply. Machine filesystem uploads retain their existing behavior.

## Manual verification

1. Configure FonadaLabs under admin Audio settings. Use HTTPS or a forwarded localhost URL for microphone access, and allow the browser microphone permission.
2. Dictate a short prompt and check the resulting text before sending it.
3. Open **Transcribe audio**, upload a recording with known speech at its beginning and end, and compare the displayed and downloaded transcripts.
4. Repeat with a recording longer than 60 seconds. Check that the final spoken words are included; backend logs identify each processed chunk.
5. Attach an audio file and a video with an audio track in chat. Wait for transcription, inspect the transcript preview, and ask the chat model to summarize it. Verify the answer refers to the recording.
6. Check that a failed transcription stays visible in the composer, blocks sending, and can be retried or removed. Confirm an ordinary text-only chat still works.

## Contribution scope

This change adds FonadaLabs configuration, recorded speech and uploaded-media transcription, and transcript context for chat. It also fixes Gemini tool-call replay and reports empty model responses explicitly. Open WebUI branding is preserved and no runtime dependencies are added.

Upstream submission requires an explicit maintainer invitation under the repository's contribution policy. A future PR must target `dev`, link the confirmed issue or discussion and invitation, include UI screenshots and verification results, and retain the CLA section for the contributor's own acceptance. Publishing this branch to a personal fork does not submit an upstream PR.
