<script lang="ts">
	import Fuse from 'fuse.js';

	import { createEventDispatcher, onDestroy, onMount } from 'svelte';
	import { tick, getContext } from 'svelte';

	import { WEBUI_API_BASE_URL, WEBUI_BASE_URL } from '$lib/constants';
	import Tooltip from '$lib/components/common/Tooltip.svelte';
	import {
		resolveLocalizedModelDescription,
		resolveLocalizedModelName
	} from '$lib/utils/localizedContent';
	import { getChatContext } from '$lib/components/chat/context';

	const { models } = getChatContext();

	const i18n = getContext<typeof import('$lib/i18n').default>('i18n');

	export let query = '';
	export let onSelect = (e) => {};

	let selectedIdx = 0;
	export let filteredItems = [];

	$: fuse = new Fuse(
		($models ?? [])
			.filter((model) => !model?.info?.meta?.hidden)
			.map((model) => {
				const _item = {
					...model,
					modelName: resolveLocalizedModelName(model, $i18n.language),
					tags: model?.info?.meta?.tags?.map((tag) => tag.name).join(' '),
					desc: resolveLocalizedModelDescription(model, $i18n.language)
				};
				return _item;
			}),
		{
			keys: ['value', 'tags', 'modelName'],
			threshold: 0.5
		}
	);

	$: filteredItems = query
		? fuse.search(query).map((e) => {
				return e.item;
			})
		: ($models ?? []).filter((model) => !model?.info?.meta?.hidden);

	$: if (query) {
		selectedIdx = 0;
	}

	export const selectUp = () => {
		selectedIdx = Math.max(0, selectedIdx - 1);
	};

	export const selectDown = () => {
		selectedIdx = Math.min(selectedIdx + 1, filteredItems.length - 1);
	};

	export const select = async () => {
		const model = filteredItems[selectedIdx];
		if (model) {
			onSelect({ type: 'model', data: model });
		}
	};
</script>

<div class="px-2 py-1 text-[0.6875rem] text-base-500 dark:text-base-400">
	{$i18n.t('Models')}
</div>

{#if filteredItems.length > 0}
	{#each filteredItems as model, modelIdx}
		<Tooltip content={model.id} placement="top-start">
			<button
				class="flex h-[1.6875rem] w-full items-center rounded-xl px-2 text-start text-[0.8125rem] hover:bg-base-50/40 dark:hover:bg-base-800/40 {modelIdx ===
				selectedIdx
					? 'bg-base-50/40 dark:bg-base-800/40 selected-command-option-button'
					: ''}"
				type="button"
				on:click={() => {
					onSelect({ type: 'model', data: model });
				}}
				on:mousemove={() => {
					selectedIdx = modelIdx;
				}}
				on:focus={() => {}}
				data-selected={modelIdx === selectedIdx}
			>
				<div class="flex min-w-0 items-center text-base-1000 dark:text-base-100">
					<img
						src={`${WEBUI_API_BASE_URL}/models/model/profile/image?id=${model.id}&lang=${$i18n.language}&v=${model.info?.updated_at}`}
						alt={resolveLocalizedModelName(model, $i18n.language) ?? model.id}
						class="me-2 size-4.5 rounded object-cover"
						on:error={(e) => {
							// LICENSE covers this Open WebUI fallback logo.
							// Do not alter, remove, obscure, or replace it except as LICENSE permits:
							// https://docs.openwebui.com/license.
							if (!e.currentTarget.src.endsWith('/favicon.png'))
								e.currentTarget.src = '/favicon.png';
						}}
					/>
					<div class="min-w-0 truncate">
						{resolveLocalizedModelName(model, $i18n.language)}
					</div>
				</div>
			</button>
		</Tooltip>
	{/each}
{/if}
