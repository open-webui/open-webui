<script lang="ts">
	import { Pagination } from 'bits-ui';
	import { createEventDispatcher, getContext, tick } from 'svelte';

	import ChevronLeft from '../icons/ChevronLeft.svelte';
	import ChevronRight from '../icons/ChevronRight.svelte';

	export let page = 0;
	export let count = 0;
	export let perPage = 20;

	const i18n = getContext('i18n');

	let paginationElement: HTMLDivElement;

	const pageChangeHandler = async () => {
		const refocus = paginationElement?.contains(document.activeElement);

		await tick();
		if (
			refocus &&
			(document.activeElement === document.body || document.activeElement?.matches(':disabled'))
		) {
			paginationElement.querySelector<HTMLElement>('[aria-current="page"]')?.focus();
		}
	};
</script>

<div class="flex justify-center" bind:this={paginationElement}>
	<Pagination.Root bind:page {count} {perPage} onPageChange={pageChangeHandler}>
		{#snippet children({ pages, currentPage })}
			<div class="my-1.5 flex items-center">
				<Pagination.PrevButton
					aria-label={$i18n.t('Previous page')}
					class="me-1.5 inline-flex size-6 items-center justify-center rounded-lg text-base-500 transition-colors hover:text-base-900 disabled:cursor-not-allowed disabled:text-base-300 dark:text-base-400 dark:hover:text-base-0 dark:disabled:text-base-700"
				>
					<ChevronLeft className="size-3.5" strokeWidth="2" />
				</Pagination.PrevButton>
				<div class="flex items-center gap-0.5">
					{#each pages as page (page.key)}
						{#if page.type === 'ellipsis'}
							<div class="px-1 text-xs text-base-400 dark:text-base-500">…</div>
						{:else}
							<Pagination.Page
								{page}
								aria-current={page.value === currentPage ? 'page' : undefined}
								class="inline-flex h-6 min-w-6 items-center justify-center rounded-lg px-1.5 text-xs tabular-nums text-base-500 transition-colors hover:text-base-900 disabled:cursor-not-allowed disabled:opacity-50 data-selected:bg-base-1000/[0.04] data-selected:text-base-900 dark:text-base-400 dark:hover:text-base-0 dark:data-selected:bg-base-0/[0.06] dark:data-selected:text-base-0"
							>
								{page.value}
							</Pagination.Page>
						{/if}
					{/each}
				</div>
				<Pagination.NextButton
					aria-label={$i18n.t('Next page')}
					class="ms-1.5 inline-flex size-6 items-center justify-center rounded-lg text-base-500 transition-colors hover:text-base-900 disabled:cursor-not-allowed disabled:text-base-300 dark:text-base-400 dark:hover:text-base-0 dark:disabled:text-base-700"
				>
					<ChevronRight className="size-3.5" strokeWidth="2" />
				</Pagination.NextButton>
			</div>
		{/snippet}
	</Pagination.Root>
</div>
