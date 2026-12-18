<script context="module" lang="ts">
	// What a model says about itself, under its own field names like the Vector Database explorer's metadata:
	// tags, then sections of fields, then long texts folded away. fromOllama and fromGguf build it from Ollama's
	// /api/show and from GGUF headers (runtimes' /{id}/models/{name}).
	export type Entry = [string, unknown];
	export type Section = { title: string; entries: Entry[] };
	export type Metadata = { tags: string[]; sections: Section[]; texts: Entry[] };

	// Fields worth a row: scalars, lists of scalars, and arrays given as their length.
	const shown = (value: unknown) =>
		Array.isArray(value)
			? value.length > 0 && value.every((item) => item !== null && typeof item !== 'object')
			: typeof value === 'object'
				? typeof (value as { count?: unknown } | null)?.count === 'number'
				: value !== undefined && value !== '';

	const OLLAMA_TEXTS = ['template', 'license', 'modelfile'];

	export const fromOllama = (info: any): Metadata => ({
		tags: info?.capabilities ?? [],
		sections: [
			{
				title: '',
				entries: [
					...Object.entries(info?.details ?? {}),
					...Object.entries(info ?? {}).filter(
						([key]) =>
							![...OLLAMA_TEXTS, 'licenses', 'capabilities', 'parameters', 'modified_at'].includes(
								key
							)
					)
				].filter(([, value]) => shown(value))
			},
			{
				title: '',
				entries: Object.entries(info?.model_info ?? {}).filter(([, value]) => shown(value))
			},
			{
				title: 'parameters',
				entries: (info?.parameters ?? '')
					.split('\n')
					.map((line: string) => line.trim())
					.filter(Boolean)
					.map((line: string) => {
						const [key, ...value] = line.split(/\s+/);
						return [key, value.join(' ')];
					})
			}
		],
		texts: OLLAMA_TEXTS.map((key): Entry => [key, info?.[key]]).filter(([, value]) => value)
	});

	const CHAT_TEMPLATE = 'tokenizer.chat_template';

	export const fromGguf = (
		files: {
			file: string;
			version: number;
			tensor_count: number;
			metadata: Record<string, unknown>;
		}[]
	): Metadata => ({
		tags: [
			...new Set([
				...files.flatMap((file) => {
					const tags = file.metadata['general.tags'];
					return Array.isArray(tags) ? tags.map(String) : [];
				}),
				...(files.some((file) => file.metadata['general.type'] === 'mmproj') ? ['vision'] : [])
			])
		],
		sections: files.map((file) => ({
			title: files.length > 1 ? file.file : '',
			entries: [
				['gguf.version', file.version] as Entry,
				['gguf.tensor_count', file.tensor_count] as Entry,
				...Object.entries(file.metadata).filter(
					([key, value]) => key !== CHAT_TEMPLATE && shown(value)
				)
			]
		})),
		texts: files
			.filter((file) => file.metadata[CHAT_TEMPLATE])
			.map((file): Entry => [CHAT_TEMPLATE, file.metadata[CHAT_TEMPLATE]])
	});
</script>

<script lang="ts">
	import { getContext } from 'svelte';
	import Collapsible from '$lib/components/common/Collapsible.svelte';

	const i18n = getContext<any>('i18n');

	export let tags: string[] = [];
	export let sections: Section[] = [];
	export let texts: Entry[] = [];

	const formatValue = (value: unknown) =>
		Array.isArray(value)
			? value.join(', ')
			: typeof value === 'object' && value !== null
				? $i18n.t('{{count}} items', { count: (value as { count: number }).count })
				: Number.isInteger(value)
					? (value as number).toLocaleString()
					: String(value);
</script>

{#if tags.length}
	<div class="flex flex-wrap items-center gap-1.5 pb-1">
		{#each tags as tag (tag)}
			<span
				class="rounded-full bg-base-100 px-1.5 py-0.5 text-[0.625rem] leading-none text-base-500 dark:bg-base-0/6 dark:text-base-400"
				>{tag}</span
			>
		{/each}
	</div>
{/if}

{#each sections.filter((section) => section.entries.length) as section, index (index)}
	{#if section.title}
		<div class="pt-4 text-xs text-base-500 dark:text-base-400">{section.title}</div>
	{/if}
	<dl
		class="grid grid-cols-[auto_minmax(0,1fr)] gap-x-4 gap-y-1 border-b border-base-50 pb-4 text-xs dark:border-base-850/30 {section.title
			? 'pt-1'
			: 'pt-4'}"
	>
		{#each section.entries as [key, value], row (row)}
			<dt class="text-base-500 dark:text-base-400">{key}</dt>
			<dd class="break-all text-base-700 dark:text-base-300">{formatValue(value)}</dd>
		{/each}
	</dl>
{/each}

{#each texts as [key, value], index (index)}
	<Collapsible
		title={key}
		className="border-b border-base-50 py-2 dark:border-base-850/30"
		buttonClassName="flex w-full py-1 text-xs text-base-500 transition hover:text-base-700 dark:text-base-400 dark:hover:text-base-200"
		chevronClassName="size-3.5"
		chevronStrokeWidth="2"
	>
		<pre
			slot="content"
			tabindex="0"
			role="region"
			aria-label={key}
			class="mt-1 max-h-80 overflow-auto whitespace-pre-wrap break-words rounded-lg bg-base-50 p-3 font-mono text-[0.6875rem] text-base-700 scrollbar-hover dark:bg-base-0/[0.03] dark:text-base-300">{value}</pre>
	</Collapsible>
{/each}
