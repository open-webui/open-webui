<script lang="ts">
	import { getContext } from 'svelte';
	import { settings } from '$lib/stores';
	import type { ChatChild } from '$lib/apis/chats';
	import type { AppLayoutContext } from '$lib/types';
	import { formatElapsedShort } from '$lib/utils';

	import ChevronDown from '$lib/components/icons/ChevronDown.svelte';

	const i18n = getContext<any>('i18n');
	const appLayout = getContext<AppLayoutContext | undefined>('appLayout');

	export let threads: ChatChild[] = [];

	let expanded = false;

	// What will bring the chat back on its own. Of the timers, only the next one.
	$: subagents = threads.filter(({ type, status }) => type === 'subagent' && status !== 'done');
	$: processes = threads.filter(({ type }) => type === 'process');
	$: timer = threads
		.filter(({ type, due_at }) => type === 'timer' && due_at)
		.sort((a, b) => a.due_at! - b.due_at!)[0];
	$: pending = [...subagents, ...processes, ...(timer ? [timer] : [])];

	const time = (child: ChatChild) =>
		new Date(child.due_at! * 1000).toLocaleTimeString([], { timeStyle: 'short' });
</script>

{#if pending.length}
	<div
		class="mx-auto -mt-1 mb-3 w-full px-3.5 text-[0.90625rem] {($settings?.widescreenMode ?? null)
			? 'max-w-full'
			: 'max-w-[58rem]'}"
	>
		<div class="ps-1 @lg:ps-10">
			<button
				type="button"
				class="group flex max-w-full min-w-0 items-center gap-1.5 py-0.5 text-start text-base-500 transition hover:text-base-700 dark:hover:text-base-300"
				aria-expanded={expanded}
				on:click={() => (expanded = !expanded)}
			>
				<span
					class="min-w-0 truncate {pending.some(({ status }) => status === 'running')
						? 'shimmer'
						: ''}"
				>
					{[
						subagents.length && $i18n.t('{{count}} subagents', { count: subagents.length }),
						processes.length && $i18n.t('{{count}} commands', { count: processes.length }),
						timer && `${$i18n.t('Timer')} ${time(timer)}`
					]
						.filter(Boolean)
						.join(' · ')}
				</span>
				<ChevronDown
					strokeWidth="3.5"
					className="size-3 shrink-0 transition {expanded
						? 'rotate-180'
						: 'opacity-0 group-hover:opacity-100 group-focus-visible:opacity-100'}"
				/>
			</button>
			{#if expanded}
				<ul
					class="my-1 border-s border-base-100 ps-2.5 text-xs text-base-500 dark:border-base-800 dark:text-base-400"
				>
					{#each pending as child (child.id)}
						<li class="flex min-h-6 items-center gap-2">
							<button
								type="button"
								class="flex min-w-0 flex-1 items-center gap-2 text-start enabled:hover:text-base-700 dark:enabled:hover:text-base-300"
								disabled={child.type !== 'subagent' || !appLayout?.openPageTab}
								on:click={() =>
									appLayout?.openPageTab?.({ href: `/c/${child.id}`, label: child.title })}
							>
								{#if child.type === 'process'}
									<code class="truncate">{child.title}</code>
								{:else}
									<span dir="auto" class="truncate">{child.title}</span>
								{/if}
							</button>
							<span class="shrink-0 tabular-nums text-base-400 dark:text-base-600">
								{child.due_at ? time(child) : formatElapsedShort(child.created_at)}
							</span>
						</li>
					{/each}
				</ul>
			{/if}
		</div>
	</div>
{/if}
