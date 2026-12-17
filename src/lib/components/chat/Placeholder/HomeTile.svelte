<script lang="ts">
	import type { Snippet } from 'svelte';

	export let title: string;
	/** Where the title leads. */
	export let href: string | undefined = undefined;
	export let aside = '';
	export let children: Snippet;
</script>

<section class="flex h-full flex-col overflow-hidden px-5 py-2.5 text-[0.8125rem]">
	<h3
		class="mb-1 flex h-5 shrink-0 items-center justify-between gap-3 text-xs text-base-400 dark:text-base-500"
	>
		{#if href}
			<a {href} dir="auto" class="truncate hover:text-base-600 dark:hover:text-base-300">{title}</a>
		{:else}
			<span class="truncate">{title}</span>
		{/if}
		<span class="shrink-0 tabular-nums">{aside}</span>
	</h3>
	<div class="min-h-0 flex-1 overflow-hidden">{@render children()}</div>
</section>
