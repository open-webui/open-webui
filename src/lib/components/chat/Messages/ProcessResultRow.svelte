<script lang="ts">
	import { getContext } from 'svelte';
	import type { Readable } from 'svelte/store';

	import ChevronDown from '$lib/components/icons/ChevronDown.svelte';

	const i18n = getContext<Readable<{ t: (value: string) => string }>>('i18n');

	export let content: string;

	let expanded: Record<number, boolean> = {};

	// The report written by insert_process_message; several that finished together share one message.
	$: reports = content
		.split(/^\[BACKGROUND PROCESS COMPLETE - .*\]$/m)
		.filter((report) => report.trim())
		.map((report) => {
			const [head, ...output] = report.split('--- OUTPUT ---');
			const field = (pattern: RegExp) => head.match(pattern)?.[1]?.trim() ?? '';
			return {
				command: field(/^Command: ([\s\S]*)\nStatus: /m) || field(/^Command: (.*)$/m),
				status: field(/^Status: (\S+)/m),
				exitCode: field(/Exit code: (\S+)/),
				output: output.join('--- OUTPUT ---').trim()
			};
		});

	const label = (report: { status: string; exitCode: string }) =>
		report.status === 'unknown'
			? $i18n.t('Command lost')
			: report.exitCode === '0'
				? $i18n.t('Command finished')
				: $i18n.t('Command failed');
</script>

<div class="w-full min-w-0 text-[0.90625rem]">
	{#each reports as report, index}
		<button
			type="button"
			class="group flex max-w-full min-w-0 items-center gap-1.5 py-0.5 text-start text-base-500 transition hover:text-base-700 dark:hover:text-base-300"
			aria-expanded={!!expanded[index]}
			on:click={() => (expanded[index] = !expanded[index])}
		>
			<span class="min-w-0 truncate">{label(report)} · <code>{report.command}</code></span>
			{#if report.status !== 'unknown' && report.exitCode !== '0'}
				<span class="shrink-0 text-xs tabular-nums">{report.exitCode}</span>
			{/if}
			<ChevronDown
				strokeWidth="3.5"
				className="size-3 shrink-0 transition {expanded[index]
					? 'rotate-180'
					: 'opacity-0 group-hover:opacity-100 group-focus-visible:opacity-100'}"
			/>
		</button>
		{#if expanded[index]}
			<pre
				class="my-1 whitespace-pre-wrap break-words border-s border-base-100 ps-2.5 font-mono text-xs text-base-500 dark:border-base-800 dark:text-base-400">{report.output ||
					$i18n.t('No output')}</pre>
		{/if}
	{/each}
</div>
