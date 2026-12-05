<script lang="ts">
	import { getContext } from 'svelte';
	import { WEBUI_NAME } from '$lib/stores';
	import PageTitle from '$lib/components/common/PageTitle.svelte';
	import Tasks from './Tasks.svelte';

	const i18n = getContext<typeof import('$lib/i18n').default>('i18n');

	const TAB_KEY = 'my-tasks-tab';
	let tab: 'assigned' | 'created' = 'assigned';
	try {
		if (localStorage.getItem(TAB_KEY) === 'created') tab = 'created';
	} catch {
		// The tab is only remembered when storage is available.
	}
	const select = (next: typeof tab) => {
		tab = next;
		try {
			localStorage.setItem(TAB_KEY, next);
		} catch {
			// As above.
		}
	};
</script>

<!-- LICENSE covers this Open WebUI browser-title identifier.
	Do not alter, remove, obscure, or replace it except as LICENSE permits:
	https://docs.openwebui.com/license. -->
<PageTitle title={`${$i18n.t('My tasks')} / ${$WEBUI_NAME}`} />

<div class="flex h-full min-h-0 flex-col">
	<div
		role="tablist"
		aria-label={$i18n.t('My tasks')}
		class="flex shrink-0 items-center gap-0.5 px-1.5 pt-1 pb-1.5 md:gap-1 md:px-2.5"
	>
		{#each [['assigned', $i18n.t('Assigned')], ['created', $i18n.t('Created')]] as const as [value, label]}
			<button
				type="button"
				role="tab"
				aria-selected={tab === value}
				class="inline-flex min-w-fit items-center px-1 text-sm transition {tab === value
					? 'text-base-900 dark:text-base-100'
					: 'text-base-300 hover:text-base-700 dark:text-base-600 dark:hover:text-base-0'}"
				on:click={() => select(value)}>{label}</button
			>
		{/each}
	</div>
	<div class="min-h-0 flex-1">
		{#key tab}
			<Tasks mine={tab} />
		{/key}
	</div>
</div>
