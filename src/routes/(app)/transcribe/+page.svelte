<script lang="ts">
	import { onDestroy } from 'svelte';
	import { config, user } from '$lib/stores';
	import { transcribeAudio } from '$lib/apis/audio';

	const languages = [
		['en', 'English'],
		['bn', 'Bengali'],
		['gu', 'Gujarati'],
		['hi', 'Hindi'],
		['kn', 'Kannada'],
		['ml', 'Malayalam'],
		['mr', 'Marathi'],
		['or', 'Odia'],
		['pa', 'Punjabi'],
		['ta', 'Tamil'],
		['te', 'Telugu']
	];
	let language = '';
	let file: File | null = null;
	let audioUrl = '';
	let transcript = '';
	let error = '';
	let busy = false;
	let completed = false;
	let copied = false;
	$: enabled = $config?.audio?.stt?.engine === 'fonadalabs';
	$: permitted = $user?.role === 'admin' || ($user?.permissions?.chat?.stt ?? true);

	function selectFile(event: Event) {
		const input = event.currentTarget as HTMLInputElement;
		if (audioUrl) URL.revokeObjectURL(audioUrl);
		file = input.files?.[0] ?? null;
		audioUrl = '';
		transcript = '';
		completed = false;
		error = '';
		copied = false;
		if (!file) return;
		if (!/\.(wav|mp3|flac|m4a|ogg|opus|aac|webm)$/i.test(file.name)) {
			error = 'Choose an audio file: WAV, MP3, FLAC, M4A, OGG, OPUS, AAC, or WebM.';
			file = null;
			return;
		}
		if (file.size === 0) {
			error = 'This file is empty. Choose a recording that contains speech.';
			file = null;
			return;
		}
		audioUrl = URL.createObjectURL(file);
	}

	async function transcribe() {
		if (!file || busy || !enabled || !permitted) return;
		busy = true;
		completed = false;
		error = '';
		transcript = '';
		copied = false;
		try {
			const result = await transcribeAudio(localStorage.token, file, language || undefined);
			if (!result || typeof result.text !== 'string')
				throw new Error('No transcript was returned.');
			transcript = result.text;
			completed = true;
		} catch (reason) {
			error =
				typeof reason === 'string'
					? reason
					: reason instanceof Error
						? reason.message
						: JSON.stringify(reason);
		} finally {
			busy = false;
		}
	}

	async function copy() {
		try {
			await navigator.clipboard.writeText(transcript);
			copied = true;
		} catch {
			error =
				'Could not copy automatically. Select the transcript text and copy it, or download it.';
		}
	}

	function download() {
		const url = URL.createObjectURL(new Blob([transcript], { type: 'text/plain;charset=utf-8' }));
		const link = document.createElement('a');
		link.href = url;
		link.download = `${file?.name.replace(/\.[^.]+$/, '') || 'recording'}-transcript.txt`;
		link.click();
		setTimeout(() => URL.revokeObjectURL(url), 1000);
	}

	onDestroy(() => {
		if (audioUrl) URL.revokeObjectURL(audioUrl);
	});
</script>

<svelte:head><title>Transcribe audio · Open WebUI</title></svelte:head>

<main class="h-full w-full overflow-y-auto px-5 py-8">
	<div class="mx-auto max-w-3xl space-y-6">
		<a href="/" class="text-sm underline">Back to chat</a>
		<header>
			<h1 class="text-2xl font-semibold">Transcribe audio</h1>
			<p class="mt-2 text-sm opacity-70">
				FonadaLabs Kapture V3 · Upload a recording and get its exact ASR transcript.
			</p>
			<p class="mt-1 text-sm opacity-70">
				No chat model is needed. Results appear after processing completes.
			</p>
		</header>
		{#if !enabled}
			<div role="status" class="rounded-xl border p-4 text-sm">
				Select FonadaLabs Kapture V3 and configure its API key in admin Audio settings first.
				{#if $user?.role === 'admin'}<a class="underline" href="/settings/admin/audio"
						>Open Audio settings</a
					>{/if}
			</div>
		{/if}
		{#if !permitted}<p role="alert">
				Your account does not have permission to transcribe audio.
			</p>{/if}
		<form
			class="space-y-4 rounded-2xl border border-base-200 p-5 dark:border-base-800"
			on:submit|preventDefault={transcribe}
		>
			<label class="block text-sm font-medium" for="asr-file">Audio file</label>
			<input
				id="asr-file"
				class="block w-full text-sm"
				type="file"
				accept=".wav,.mp3,.flac,.m4a,.ogg,.opus,.aac,.webm"
				on:change={selectFile}
				disabled={busy}
			/>
			<p class="text-xs opacity-70">
				WAV, MP3, FLAC, M4A, OGG, OPUS, AAC, or WebM. Large recordings take longer.
			</p>
			{#if file}<p class="break-all text-sm">
					{file.name} · {(file.size / 1024 / 1024).toFixed(2)} MB
				</p>{/if}
			{#if audioUrl}<audio class="w-full" controls src={audioUrl} aria-label="Selected recording"
				></audio>{/if}
			<label class="block text-sm font-medium" for="asr-language">Spoken language</label>
			<select
				id="asr-language"
				class="w-full rounded-lg border bg-transparent p-2 dark:bg-base-900"
				bind:value={language}
				disabled={busy}
			>
				<option value="">Use administrator's default</option>
				{#each languages as [code, name]}<option value={code}>{name}</option>{/each}
			</select>
			<button
				class="rounded-lg bg-blue-600 px-5 py-2 font-medium text-white disabled:opacity-40"
				disabled={!file || busy || !enabled || !permitted}
				type="submit">{busy ? 'Transcribing…' : 'Transcribe with FonadaLabs'}</button
			>
		</form>
		{#if busy}<p role="status" aria-live="polite" class="text-sm">
				Uploading and transcribing your audio. Keep this page open.
			</p>{/if}
		{#if error}<div role="alert" class="rounded-xl border border-red-500 p-4 text-sm">
				<strong>Transcription could not complete.</strong>
				<p class="mt-2 whitespace-pre-wrap">{error}</p>
				<p class="mt-2">You can retry using the Transcribe button.</p>
			</div>{/if}
		{#if completed}
			<section class="space-y-3" aria-label="Transcription result">
				<div class="flex flex-wrap items-center justify-between gap-3">
					<h2 class="text-lg font-semibold">Transcript</h2>
					{#if transcript}<div class="flex gap-3">
							<button class="rounded-lg border px-3 py-1.5 text-sm" on:click={copy}
								>{copied ? 'Copied' : 'Copy transcript'}</button
							><button class="rounded-lg border px-3 py-1.5 text-sm" on:click={download}
								>Download .txt</button
							>
						</div>{/if}
				</div>
				{#if transcript}<textarea
						aria-label="Raw FonadaLabs transcript"
						class="min-h-80 w-full rounded-xl border bg-transparent p-4"
						readonly
						value={transcript}
					></textarea>{:else}<p role="status">No speech was detected in this recording.</p>{/if}
			</section>
		{/if}
	</div>
</main>
