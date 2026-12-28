<script lang="ts">
	import { getContext, onDestroy, tick } from 'svelte';
	import { positionSelectionToolbar } from '$lib/utils/selectionToolbar';
	const i18n = getContext<typeof import('$lib/i18n').default>('i18n');

	import ChatBubble from '$lib/components/icons/ChatBubble.svelte';
	import Annotation from '$lib/components/icons/Annotation.svelte';
	import LightBulb from '$lib/components/icons/LightBulb.svelte';

	export let id = '';
	export let range: Range | null = null;
	export let selectedText = '';
	export let onComment: (() => void) | null = null;

	export let actions = [];
	export let onSetInputText = (text) => {};

	let floatingInput = false;
	let selectedAction = null;

	let floatingInputValue = '';

	const portal = (node: HTMLElement) => {
		document.body.appendChild(node);
		return {
			destroy() {
				node.remove();
			}
		};
	};

	$: DEFAULT_ACTIONS = [
		{
			id: 'ask',
			label: $i18n.t('Ask'),
			icon: ChatBubble,
			input: true,
			prompt: `{{SELECTED_CONTENT}}\n\n\n{{INPUT_CONTENT}}`
		},
		{
			id: 'explain',
			label: $i18n.t('Explain'),
			icon: LightBulb,
			prompt: `{{SELECTED_CONTENT}}\n\n\n${$i18n.t('Explain')}`
		}
	];

	$: displayActions = actions.length ? actions : DEFAULT_ACTIONS;

	const actionHandler = (actionId) => {
		let selectedContent = selectedText
			.split('\n')
			.map((line) => `> ${line}`)
			.join('\n');

		let selectedAction = displayActions.find((action) => action.id === actionId);
		if (!selectedAction) {
			return;
		}

		let prompt = selectedAction?.prompt ?? '';

		// Handle: {{variableId|tool:id="toolId"}} pattern
		// This regex captures variableId and toolId from {{variableId|tool:id="toolId"}}
		const varToolPattern = /\{\{(.*?)\|tool:id="([^"]+)"\}\}/g;
		prompt = prompt.replace(varToolPattern, (match, variableId, toolId) => {
			return variableId; // Replace with just variableId
		});

		// legacy {{TOOL:toolId}} pattern (for backward compatibility)
		let toolIdPattern = /\{\{TOOL:([^\}]+)\}\}/g;

		// Remove all TOOL placeholders from the prompt
		prompt = prompt.replace(toolIdPattern, '');

		if (prompt.includes('{{INPUT_CONTENT}}') && floatingInput) {
			prompt = prompt.replace('{{INPUT_CONTENT}}', () => floatingInputValue);
			floatingInputValue = '';
		}

		prompt = prompt.replace('{{CONTENT}}', () => selectedText);
		prompt = prompt.replace('{{SELECTED_CONTENT}}', () => selectedContent);

		// Prepopulate the main chat input instead of inline streaming
		onSetInputText(prompt);
		closeHandler();
	};

	export const closeHandler = () => {
		selectedAction = null;
		floatingInput = false;
		floatingInputValue = '';
	};

	const paintSelection = (range: Range | null) => {
		const highlights = (window.CSS as any)?.highlights;
		const HighlightClass = (window as any).Highlight;
		if (!highlights || !HighlightClass) return;
		if (range) highlights.set('floating-selection', new HighlightClass(range));
		else highlights.delete('floating-selection');
	};

	$: paintSelection(floatingInput ? range : null);
	onDestroy(() => paintSelection(null));
</script>

<div
	use:portal
	use:positionSelectionToolbar={range}
	id={`floating-buttons-${id}`}
	class="fixed max-w-[calc(100vw-1rem)] rounded-lg text-xs z-9999"
	style:display={range ? undefined : 'none'}
>
	{#if !floatingInput}
		<div
			class="flex flex-row flex-wrap shrink-0 p-0.5 bg-base-0 dark:bg-base-850 dark:text-base-100 text-medium rounded-xl shadow-xl border border-base-100 dark:border-base-800"
		>
			{#each displayActions as action}
				<button
					aria-label={action.label}
					class="px-1.5 py-[0.0625rem] min-h-9 sm:min-h-0 hover:bg-base-50 dark:hover:bg-base-800 rounded-xl flex items-center gap-1 min-w-fit transition"
					on:click={async () => {
						selectedAction = action;

						if (action.prompt.includes('{{INPUT_CONTENT}}')) {
							floatingInput = true;
							floatingInputValue = '';

							await tick();
							setTimeout(() => {
								const input = document.getElementById('floating-message-input');
								if (input) {
									input.focus();
								}
							}, 0);
						} else {
							actionHandler(action.id);
						}
					}}
				>
					{#if action.icon}
						<svelte:component this={action.icon} className="size-3 shrink-0" />
					{/if}
					<div class="shrink-0">{action.label}</div>
				</button>
			{/each}
			{#if onComment}<button
					type="button"
					aria-label={$i18n.t('Comment')}
					class="px-1.5 py-[0.0625rem] min-h-9 sm:min-h-0 hover:bg-base-50 dark:hover:bg-base-800 rounded-xl flex items-center gap-1 min-w-fit transition"
					on:mousedown|preventDefault
					on:click={onComment}
					><Annotation className="size-3 shrink-0" /><span>{$i18n.t('Comment')}</span></button
				>{/if}
		</div>
	{:else}
		<div
			class="py-1 flex dark:text-base-100 bg-base-0 dark:bg-base-850 border border-base-100 dark:border-base-800 w-72 max-w-full rounded-full shadow-xl"
		>
			<input
				type="text"
				id="floating-message-input"
				class="ms-5 min-w-0 bg-transparent outline-hidden w-full flex-1 text-sm"
				placeholder={$i18n.t('Ask a question')}
				aria-label={$i18n.t('Ask a question')}
				bind:value={floatingInputValue}
				on:keydown={(e) => {
					if (e.isComposing || e.keyCode === 229) return;
					if (e.key === 'Enter') {
						actionHandler(selectedAction?.id);
					}
				}}
			/>

			<div class="ms-1 me-1">
				<button
					aria-label={$i18n.t('Submit question')}
					class="{floatingInputValue !== ''
						? 'bg-base-1000 text-base-0 hover:bg-base-900 dark:bg-base-0 dark:text-base-1000 dark:hover:bg-base-100 '
						: 'text-base-0 bg-base-200 dark:text-base-900 dark:bg-base-700 disabled'} transition rounded-full p-1.5 m-0.5 self-center"
					on:click={() => {
						actionHandler(selectedAction?.id);
					}}
				>
					<svg
						xmlns="http://www.w3.org/2000/svg"
						viewBox="0 0 16 16"
						fill="currentColor"
						class="size-4"
					>
						<path
							fill-rule="evenodd"
							d="M8 14a.75.75 0 0 1-.75-.75V4.56L4.03 7.78a.75.75 0 0 1-1.06-1.06l4.5-4.5a.75.75 0 0 1 1.06 0l4.5 4.5a.75.75 0 0 1-1.06 1.06L8.75 4.56v8.69A.75.75 0 0 1 8 14Z"
							clip-rule="evenodd"
						/>
					</svg>
				</button>
			</div>
		</div>
	{/if}
</div>

<style>
	:global(::highlight(floating-selection)) {
		background-color: #fbbf2466;
	}
</style>
