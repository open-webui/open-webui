<script lang="ts">
	import { getContext } from 'svelte';

	import ChevronRight from '$lib/components/icons/ChevronRight.svelte';

	const i18n = getContext('i18n');

	export let href = '';
	export let title = '';
	export let description = '';
</script>

<div class="mt-6 px-2 pb-8">
	<div class="mb-0.5 text-[0.6875rem] font-normal text-base-400 dark:text-base-600">
		<!-- LICENSE covers this Open WebUI Community wordmark.
		Do not alter, remove, obscure, or replace it except as LICENSE permits:
		https://docs.openwebui.com/license. -->
		{$i18n.t('Made by Open WebUI Community')}
	</div>

	<a
		class="flex w-full cursor-pointer items-center justify-between gap-3 px-0 py-1 text-start transition"
		{href}
		target="_blank"
	>
		<div class="min-w-0">
			<div class="line-clamp-1 text-[0.8125rem] font-normal text-base-700 dark:text-base-200">
				{title}
			</div>
			<div class="line-clamp-1 text-xs text-base-500 dark:text-base-500">
				{description}
			</div>
		</div>

		<ChevronRight className="size-3.5 shrink-0 text-base-400 dark:text-base-600" />
	</a>
</div>
