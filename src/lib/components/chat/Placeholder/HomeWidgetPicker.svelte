<script lang="ts">
	import type i18nType from '$lib/i18n';
	import { getContext, onDestroy } from 'svelte';
	import { toast } from 'svelte-sonner';

	import SearchInput from '$lib/components/chat/MessageInput/InputMenu/SearchInput.svelte';

	type Choice = { id: string; name: string };

	/** What there is to pick from, such as notes a widget can be about. */
	export let search: (query: string) => Promise<Choice[]>;
	export let placeholder: string;
	export let onPick: (id: string) => void;

	const i18n: typeof i18nType = getContext('i18n');

	let query = '';
	let found: Choice[] | null = null;
	let timer: ReturnType<typeof setTimeout>;

	const load = async (text: string) => {
		const result = await search(text.trim()).catch((error) => {
			toast.error(`${error}`);
			return [];
		});
		if (text === query) found = result;
	};
	const loadSoon = (text: string) => {
		clearTimeout(timer);
		timer = setTimeout(() => load(text), found ? 200 : 0);
	};
	$: loadSoon(query);
	onDestroy(() => clearTimeout(timer));
</script>

<SearchInput bind:value={query} {placeholder} />
{#if found?.length}
	<div role="menu" class="max-h-56 overflow-y-auto scrollbar-thin">
		{#each found as { id, name } (id)}
			<button
				type="button"
				role="menuitem"
				class="flex h-[1.6875rem] w-full items-center rounded-xl px-2 text-start text-[0.8125rem] hover:bg-base-50/60 dark:hover:bg-base-800/60"
				on:click={() => onPick(id)}
			>
				<span class="truncate" dir="auto">{name || $i18n.t('Untitled')}</span>
			</button>
		{/each}
	</div>
{:else if found}
	<p class="px-2 py-1 text-[0.8125rem] text-base-400 dark:text-base-500">
		{$i18n.t('No results found')}
	</p>
{/if}
