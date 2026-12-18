<script lang="ts">
	import { getAccessToken } from '$lib/stores/session';
	import type i18nType from '$lib/i18n';
	import { getContext, onDestroy, onMount } from 'svelte';

	import { socket } from '$lib/stores';
	import { getAutomationResult, type AutomationResult } from '$lib/apis/automations';
	import { formatElapsedShort } from '$lib/utils';
	import PreviewMarkdown from '$lib/components/layout/Search/PreviewMarkdown.svelte';
	import HomeTile from './HomeTile.svelte';

	export let id: string;

	const i18n: typeof i18nType = getContext('i18n');
	let result: AutomationResult | null = null;
	let unavailable = false;

	const load = async () => {
		try {
			result = await getAutomationResult(getAccessToken(), id);
			unavailable = false;
		} catch {
			unavailable = true;
		}
	};
	const onResult = (event: { automation_id?: string }) => {
		if (event?.automation_id === id) load();
	};
	onMount(() => {
		$socket?.on('automation:result', onResult);
		load();
	});
	onDestroy(() => $socket?.off('automation:result', onResult));
</script>

<HomeTile
	title={result?.name ?? ''}
	href={result?.chat_id ? `/c/${result.chat_id}` : `/automations/${id}`}
	aside={result?.created_at ? formatElapsedShort(result.created_at) : ''}
>
	{#if unavailable}
		<p class="text-base-400">{$i18n.t('Unavailable')}</p>
	{:else if result?.status === 'error'}
		<p class="text-base-400">{$i18n.t('The last run failed')}</p>
	{:else if result?.content}
		<PreviewMarkdown id="home-automation-{id}" content={result.content} />
	{:else if result}
		<p class="text-base-400">{$i18n.t('Not run yet')}</p>
	{/if}
</HomeTile>
