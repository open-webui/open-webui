<script lang="ts">
	import Info from '$lib/components/icons/Info.svelte';
	import { getContext } from 'svelte';

	const i18n = getContext('i18n');

	export let content: unknown = '';

	// 원문 오류(내부 URL·모델명·업스트림 상세)는 화면에 노출하지 않고 콘솔에만 남긴다.
	$: if (content) {
		console.error('Chat Error:', content);
	}
</script>

<div
	class="my-1.5 flex w-full items-start gap-2 rounded-2xl bg-base-1000/[0.03] px-3 py-2 text-base-500 dark:bg-base-0/[0.04] dark:text-base-400"
>
	<Info className="mt-0.5 size-4 shrink-0 text-base-400 dark:text-base-500" strokeWidth="1.8" />

	<div class="min-w-0 text-[0.8125rem] leading-5 text-base-500 dark:text-base-400">
		{$i18n.t('An error occurred. Please contact the administrator.')}
	</div>
</div>
