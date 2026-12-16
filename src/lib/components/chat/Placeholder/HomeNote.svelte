<script lang="ts">
	import type i18nType from '$lib/i18n';
	import { getContext, onMount } from 'svelte';

	import { getNoteById } from '$lib/apis/notes';
	import PreviewMarkdown from '$lib/components/layout/Search/PreviewMarkdown.svelte';
	import HomeTile from './HomeTile.svelte';

	export let id: string;

	const i18n: typeof i18nType = getContext('i18n');
	let note: any = null;
	let unavailable = false;

	const load = async () => {
		try {
			note = await getNoteById(localStorage.token, id);
			unavailable = false;
		} catch {
			unavailable = true;
		}
	};
	onMount(load);
</script>

<svelte:document on:visibilitychange={() => !document.hidden && load()} />

<HomeTile title={note?.title ?? ''} href="/notes/{id}">
	{#if unavailable}
		<p class="text-base-400">{$i18n.t('Unavailable')}</p>
	{:else if note}
		<PreviewMarkdown id="home-note-{id}" content={note.data?.pages?.[0]?.content?.md ?? ''} />
	{/if}
</HomeTile>
