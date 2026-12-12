<script lang="ts">
	import { createEventDispatcher, getContext, tick } from 'svelte';
	import Tooltip from '$lib/components/common/Tooltip.svelte';

	type Voice = {
		id: string;
		name?: string;
		description?: string;
		meta?: {
			description?: string;
		};
	};

	export let id = 'tts-voice';
	export let value = '';
	export let voices: Voice[] = [];
	export let placeholder = '';
	export let className = 'w-full';
	export let selectedIds: string[] | null = null;
	// Opt-in for a full list: no cap, a wider popup, and descriptions beside names.
	export let limit: number | null = 8;
	export let minWidth = 0;
	export let showDescription = false;
	export let popupClassName =
		'max-w-[min(12rem,calc(100vw-1rem))] max-h-48 rounded-2xl border border-base-200 bg-base-0 p-0.5 shadow-lg dark:border-base-800 dark:bg-base-850';

	const i18n: any = getContext('i18n');

	const dispatch = createEventDispatcher<{
		select: Voice;
		enableall: Voice[];
	}>();
	const listboxId = `${id}-options`;

	let inputElement: HTMLInputElement | null = null;
	let popupElement: HTMLDivElement | null = null;
	let suggestionsOpen = false;
	let suggestionIndex = -1;

	$: query = value.trim().toLowerCase();
	$: matchedVoices = (voices ?? []).filter((voice) => {
		const id = voice.id.toLowerCase();
		const name = (voice.name ?? '').toLowerCase();
		const description = (voice.description ?? voice.meta?.description ?? '').toLowerCase();

		return (
			query === '' || id.includes(query) || name.includes(query) || description.includes(query)
		);
	});
	$: optionVoices =
		selectedIds === null && limit !== null ? matchedVoices.slice(0, limit) : matchedVoices;
	$: optionOffset = selectedIds !== null && matchedVoices.length > 0 ? 1 : 0;
	$: if (suggestionsOpen && optionVoices.length > 0) {
		tick().then(positionPopup);
	}

	const portal = (node: HTMLElement) => {
		document.body.appendChild(node);
		return {
			destroy() {
				node.remove();
			}
		};
	};

	const positionPopup = () => {
		if (!inputElement || !popupElement) return;

		const rect = inputElement.getBoundingClientRect();
		popupElement.style.width = `${Math.max(rect.width, minWidth)}px`;
		const width = popupElement.offsetWidth;
		const height = popupElement.offsetHeight;
		const spaceBelow = window.innerHeight - rect.bottom - 4;
		const spaceAbove = rect.top - 4;

		// Open above when the list doesn't fit below and there is more room above.
		if (spaceBelow < height && spaceAbove > spaceBelow) {
			popupElement.style.top = 'auto';
			popupElement.style.bottom = `${window.innerHeight - rect.top + 4}px`;
		} else {
			popupElement.style.top = `${rect.bottom + 4}px`;
			popupElement.style.bottom = 'auto';
		}
		popupElement.style.left = `${Math.max(8, Math.min(rect.left, window.innerWidth - width - 8))}px`;
	};

	const selectVoice = (voice: Voice) => {
		if (selectedIds === null) {
			value = voice.id;
		}
		suggestionsOpen = false;
		dispatch('select', voice);
	};

	const enableVoices = () => {
		suggestionsOpen = false;
		dispatch('enableall', matchedVoices);
	};

	const handlePointerDown = (event: PointerEvent) => {
		if (!suggestionsOpen) return;

		const target = event.target as Node;
		if (inputElement?.contains(target) || popupElement?.contains(target)) {
			return;
		}

		suggestionsOpen = false;
	};
</script>

<svelte:window
	on:pointerdown={handlePointerDown}
	on:scroll|capture={positionPopup}
	on:resize={positionPopup}
/>

<input
	bind:this={inputElement}
	bind:value
	id={`${id}-input`}
	class="{className} block h-5 py-0 text-xs leading-5 bg-transparent outline-hidden"
	type="text"
	{placeholder}
	role="combobox"
	aria-autocomplete="list"
	aria-controls={listboxId}
	aria-expanded={suggestionsOpen && optionVoices.length > 0}
	aria-activedescendant={suggestionsOpen &&
	optionVoices.length > 0 &&
	suggestionIndex >= 0 &&
	suggestionIndex < optionVoices.length + optionOffset
		? `${listboxId}-${suggestionIndex}`
		: undefined}
	autocomplete="off"
	on:focus={() => {
		suggestionsOpen = true;
		suggestionIndex = -1;
		positionPopup();
	}}
	on:click={() => {
		suggestionsOpen = true;
		positionPopup();
	}}
	on:input={() => {
		suggestionsOpen = true;
		suggestionIndex = -1;
		positionPopup();
	}}
	on:keydown={(event) => {
		if (event.isComposing || event.keyCode === 229) return;
		if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
			if (optionVoices.length === 0) return;
			event.preventDefault();
			suggestionsOpen = true;
			suggestionIndex = Math.max(
				0,
				Math.min(
					optionVoices.length + optionOffset - 1,
					suggestionIndex + (event.key === 'ArrowDown' ? 1 : -1)
				)
			);
			tick().then(() =>
				document
					.getElementById(`${listboxId}-${suggestionIndex}`)
					?.scrollIntoView({ block: 'nearest' })
			);
		} else if (event.key === 'Enter' && suggestionsOpen && suggestionIndex >= 0) {
			event.preventDefault();
			if (suggestionIndex < optionOffset) {
				enableVoices();
			} else if (optionVoices[suggestionIndex - optionOffset]) {
				selectVoice(optionVoices[suggestionIndex - optionOffset]);
			}
			suggestionIndex = -1;
		} else if (event.key === 'Escape') {
			suggestionsOpen = false;
			suggestionIndex = -1;
		}
	}}
	on:blur={() => {
		setTimeout(() => {
			if (!popupElement?.contains(document.activeElement)) {
				suggestionsOpen = false;
			}
		}, 0);
	}}
/>

{#if suggestionsOpen && optionVoices.length > 0}
	<div
		use:portal
		bind:this={popupElement}
		id={listboxId}
		class="fixed overflow-y-auto {popupClassName}"
		role="listbox"
		style="z-index: 9999; top: 0; left: 0;"
	>
		{#if selectedIds !== null}
			{#if matchedVoices.length > 0}
				<button
					type="button"
					id="{listboxId}-0"
					class="flex w-full items-center justify-between gap-3 rounded-xl px-2 py-[0.3125rem] text-start text-xs text-base-700 transition-colors hover:bg-base-50 dark:text-base-200 dark:hover:bg-base-800 {suggestionIndex ===
					0
						? 'bg-base-50 dark:bg-base-800'
						: ''}"
					role="option"
					tabindex="-1"
					on:mousedown={(event) => {
						event.preventDefault();
					}}
					on:click={() => {
						enableVoices();
					}}
				>
					<span class="truncate"
						>{$i18n.t('Enable all ({{COUNT}})', { COUNT: matchedVoices.length })}</span
					>
				</button>
			{/if}
		{/if}
		{#each optionVoices as voice, index (voice.id)}
			<button
				type="button"
				id="{listboxId}-{index + optionOffset}"
				class="flex w-full items-center justify-between gap-3 rounded-xl px-2 py-[0.3125rem] text-start text-xs text-base-700 transition-colors hover:bg-base-50 dark:text-base-200 dark:hover:bg-base-800 {suggestionIndex ===
				index + optionOffset
					? 'bg-base-50 dark:bg-base-800'
					: ''}"
				role="option"
				aria-selected={selectedIds?.includes(voice.id) ?? value === voice.id}
				tabindex="-1"
				on:mousedown={(event) => {
					event.preventDefault();
				}}
				on:click={() => {
					selectVoice(voice);
				}}
			>
				{#if showDescription}
					<span class="flex min-w-0 flex-1 items-baseline gap-1.5">
						<span class="max-w-full shrink-0 truncate">{voice.name ?? voice.id}</span>
						{#if voice.description}
							<Tooltip
								as="span"
								className="min-w-0 truncate text-base-500 dark:text-base-400"
								content={voice.description}
								placement="top-start">{voice.description}</Tooltip
							>
						{/if}
					</span>
				{:else}
					<span class="truncate">{voice.id}</span>
					{#if voice.name && voice.name !== voice.id}
						<span class="truncate text-base-500 dark:text-base-400">{voice.name}</span>
					{/if}
				{/if}
				{#if selectedIds !== null && selectedIds.includes(voice.id)}
					<svg
						class="h-3.5 w-3.5 shrink-0 text-base-500 dark:text-base-400"
						aria-hidden="true"
						xmlns="http://www.w3.org/2000/svg"
						fill="none"
						viewBox="0 0 24 24"
					>
						<path
							stroke="currentColor"
							stroke-linecap="round"
							stroke-linejoin="round"
							stroke-width="3"
							d="m5 12 4.7 4.5 9.3-9"
						/>
					</svg>
				{/if}
			</button>
		{/each}
	</div>
{/if}
