<script lang="ts">
	import TagList from './Tags/TagList.svelte';
	import { getContext, createEventDispatcher, tick } from 'svelte';
	import { mobile } from '$lib/stores';
	import { v4 as uuidv4 } from 'uuid';
	import { focusIfLost, withListFocus } from '$lib/utils/listFocus';
	const dispatch = createEventDispatcher();

	const i18n = getContext('i18n');

	type Tag = { name: string };

	export let tags: Tag[] = [];
	export let suggestionTags: (Tag | string | null | undefined)[] = [];
	export let disabled = false;
	export let placeholder = '';
	export let ariaLabel = '';

	let inputValue = '';
	let containerElement: HTMLDivElement | null = null;
	let inputElement: HTMLInputElement | null = null;
	let popupElement: HTMLDivElement | null = null;
	let suggestionsOpen = false;
	let suggestionIndex = -1;
	const listboxId = `tag-suggestions-${uuidv4()}`;

	$: tagNames = new Set((tags ?? []).map((tag) => tag.name.toLowerCase()));
	$: filteredSuggestionTags = (suggestionTags ?? [])
		.map((tag) => (typeof tag === 'string' ? tag : (tag?.name ?? '')).trim())
		.filter(
			(name) =>
				name &&
				!tagNames.has(name.toLowerCase()) &&
				name.toLowerCase().includes(inputValue.trim().toLowerCase())
		);
	$: if (suggestionsOpen && filteredSuggestionTags.length > 0) {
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
		if (!containerElement || !inputElement || !popupElement) return;
		const rect = containerElement.getBoundingClientRect();
		popupElement.style.width = `${rect.width}px`;
		popupElement.style.top = `${inputElement.getBoundingClientRect().bottom + 4}px`;
		popupElement.style.left = `${Math.max(8, Math.min(rect.left, window.innerWidth - popupElement.offsetWidth - 8))}px`;
	};

	const addTag = (tagName = inputValue) => {
		const value = tagName.trim();
		if (value !== '') {
			if (!tagNames.has(value.toLowerCase())) {
				dispatch('add', value);
			}
			inputValue = '';
		}

		suggestionsOpen = false;
	};

	const removeTag = async (tagName: string) => {
		if (!containerElement) return;
		await withListFocus(containerElement, tagName, () => void dispatch('delete', tagName));
		if (!$mobile && tags.length === 0) focusIfLost(inputElement);
		suggestionsOpen = false;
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

<div bind:this={containerElement} class="flex flex-wrap items-center gap-1 w-full">
	<TagList {tags} {disabled} on:delete={(e) => removeTag(e.detail)} />

	{#if !disabled}
		<div class="flex-1 min-w-24">
			<input
				bind:this={inputElement}
				bind:value={inputValue}
				class="w-full {tags.length > 0
					? 'px-0.5'
					: ''} text-xs bg-transparent outline-hidden placeholder:text-base-300 dark:placeholder:text-base-700"
				placeholder={placeholder || $i18n.t('Add a tag...')}
				aria-label={ariaLabel || $i18n.t('Add a tag')}
				role="combobox"
				aria-autocomplete="list"
				aria-controls={listboxId}
				aria-expanded={suggestionsOpen && filteredSuggestionTags.length > 0}
				aria-activedescendant={suggestionsOpen && filteredSuggestionTags[suggestionIndex]
					? `${listboxId}-${suggestionIndex}`
					: undefined}
				autocomplete="off"
				on:focus={() => {
					suggestionsOpen = true;
					suggestionIndex = -1;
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
						if (filteredSuggestionTags.length === 0) return;
						event.preventDefault();
						suggestionsOpen = true;
						suggestionIndex = Math.max(
							0,
							Math.min(
								filteredSuggestionTags.length - 1,
								suggestionIndex + (event.key === 'ArrowDown' ? 1 : -1)
							)
						);
						tick().then(() =>
							document
								.getElementById(`${listboxId}-${suggestionIndex}`)
								?.scrollIntoView({ block: 'nearest' })
						);
					} else if (event.key === 'Enter' || event.key === ' ') {
						event.preventDefault();
						addTag(
							event.key === 'Enter' && suggestionsOpen && filteredSuggestionTags[suggestionIndex]
								? filteredSuggestionTags[suggestionIndex]
								: inputValue
						);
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

			{#if suggestionsOpen && filteredSuggestionTags.length > 0}
				<div
					use:portal
					bind:this={popupElement}
					id={listboxId}
					class="fixed min-w-48 max-h-48 overflow-y-auto rounded-2xl border border-base-200 bg-base-0 p-0.5 shadow-lg dark:border-base-800 dark:bg-base-850"
					role="listbox"
					style="z-index: 9999; top: 0; left: 0;"
				>
					{#each filteredSuggestionTags as tag, index (tag)}
						<button
							type="button"
							id="{listboxId}-{index}"
							class="flex w-full items-center rounded-xl px-2 py-[0.3125rem] text-start text-xs text-base-700 transition-colors hover:bg-base-50 dark:text-base-200 dark:hover:bg-base-800 {suggestionIndex ===
							index
								? 'bg-base-50 dark:bg-base-800'
								: ''}"
							role="option"
							aria-selected={suggestionIndex === index}
							tabindex="-1"
							on:mousedown={(event) => {
								event.preventDefault();
							}}
							on:click={() => {
								addTag(tag);
							}}
						>
							<span class="truncate">{tag}</span>
						</button>
					{/each}
				</div>
			{/if}
		</div>
	{/if}
</div>
