<script lang="ts">
	import { getContext } from 'svelte';
	import { settings } from '$lib/stores';
	import type { ChatChild } from '$lib/apis/chats';

	const i18n = getContext<any>('i18n');

	export let threads: ChatChild[] = [];
	export let onOpen: (() => void) | null = null;

	// What will bring the chat back on its own. Of the timers, only the next one.
	$: subagents = threads.filter(({ type, status }) => type === 'subagent' && status !== 'done');
	$: processes = threads.filter(({ type }) => type === 'process');
	$: timer = threads
		.filter(({ type, due_at }) => type === 'timer' && due_at)
		.sort((a, b) => a.due_at! - b.due_at!)[0];
	$: running = [...subagents, ...processes].some(({ status }) => status === 'running');
	$: label = [
		subagents.length && $i18n.t('{{count}} subagents', { count: subagents.length }),
		processes.length && $i18n.t('{{count}} commands', { count: processes.length }),
		timer &&
			`${$i18n.t('Timer')} ${new Date(timer.due_at! * 1000).toLocaleTimeString([], { timeStyle: 'short' })}`
	]
		.filter(Boolean)
		.join(' · ');
</script>

{#if label}
	<div
		class="mx-auto -mt-1 mb-3 w-full px-3.5 text-[0.90625rem] {($settings?.widescreenMode ?? null)
			? 'max-w-full'
			: 'max-w-[58rem]'}"
	>
		<div class="ps-1 @lg:ps-10">
			<button
				type="button"
				class="flex max-w-full min-w-0 py-0.5 text-start text-base-500 transition enabled:hover:text-base-700 dark:enabled:hover:text-base-300"
				disabled={!onOpen}
				on:click={() => onOpen?.()}
			>
				<span class="min-w-0 truncate {running ? 'shimmer' : ''}">{label}</span>
			</button>
		</div>
	</div>
{/if}
